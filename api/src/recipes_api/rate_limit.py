"""Request limits (spec §12, Abuse protection), counted in memory.

- **Reader API:** 60 requests a minute per IP, with 429 beyond. Counted for every path under
  `/recipes/api/` except the Admin API and the health check, so a Reader route added later is
  limited without wiring. The health check is left out so the Route 53 checkers and
  ops/deploy.sh, which probe it, never see a 429. Static files, the web app's pages and the
  personal site aren't counted (nor photos, which come from Supabase's CDN).
- **Publishing:** 10 runs an hour for the whole app (there is one Author), refused with a
  plain message. A run is a publish that happened: one refused for a Must fix, a missing
  Recipe or a database error isn't counted.

In memory, because production is one process: `serve.py` runs one uvicorn server per port in
one Python process, with no workers (ops/restart.sh runs one container). A restart clears the
counts, which is accepted. A second process would need a shared store; that is not v1.
Memory follows the clients seen in the last window or two (about 60 timestamps per busy
client); a flood from very many addresses grows it, part of the accepted flood risk.

**The client is the socket's peer address.** There is no proxy: uvicorn terminates TLS itself
and Docker publishes the ports with NAT on a network with IPv6 (ops/README.md), which keeps
real client addresses on IPv4 and IPv6. `serve.py` sets `proxy_headers=False`, and nothing
here reads `X-Forwarded-For`, which any client can set. IPv6 clients are counted per /64,
since one home or server usually gets a whole /64.

**For the future Reader chat:** a `Limit` takes any window, so its 30 messages per IP a day
is `Limit(30, 24 * 60 * 60)` keyed by `client_key`, and the daily spend cap is a key-less
count. `ReaderLimit` is plain ASGI middleware (not Starlette's `BaseHTTPMiddleware`), so
streamed responses pass straight through.
"""

import ipaddress
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

READER_PER_MINUTE = 60
PUBLISHING_PER_HOUR = 10
IPV6_PREFIX = 64

READER_API = "/recipes/api/"
ADMIN_API = "/recipes/api/admin/"
HEALTH = "/recipes/api/health"

READER_REFUSED = "Too many requests. Wait a minute and try again."


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    # Whole seconds until a hit would be allowed; 0 when this one was.
    retry_after: int = 0


class Limit:
    """At most `count` hits per key in any `window` seconds (a sliding window). Refused hits
    aren't counted, so a client that keeps trying is let back in once its window clears.
    Thread-safe: sync routes run in a thread pool."""

    def __init__(self, count: int, window: float, clock: Callable[[], float] = time.monotonic) -> None:
        if count < 1 or window <= 0:
            raise ValueError("a limit allows at least 1 hit in a positive window")
        self.count = count
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._next_sweep = clock() + window

    def hit(self, key: str = "") -> Verdict:
        """Counts a hit, unless the key is at its limit."""
        return self._verdict(key, count=True)

    def check(self, key: str = "") -> Verdict:
        """Whether a hit would be allowed, without counting one."""
        return self._verdict(key, count=False)

    def _verdict(self, key: str, count: bool) -> Verdict:
        with self._lock:
            now = self._clock()
            self._forget_quiet_keys(now)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.count:
                return Verdict(False, max(1, math.ceil(hits[0] + self.window - now)))
            if count:
                hits.append(now)
            return Verdict(True)

    def used(self, key: str = "") -> int:
        """How many hits the key has in the current window."""
        with self._lock:
            cutoff = self._clock() - self.window
            return sum(1 for t in self._hits.get(key, ()) if t > cutoff)

    def tracked(self) -> int:
        """How many keys are held in memory."""
        with self._lock:
            return len(self._hits)

    def _forget_quiet_keys(self, now: float) -> None:
        # At most once a window, so memory follows the clients of the last window or two.
        if now < self._next_sweep:
            return
        self._next_sweep = now + self.window
        cutoff = now - self.window
        self._hits = {key: hits for key, hits in self._hits.items() if hits and hits[-1] > cutoff}


@dataclass(frozen=True)
class Limits:
    """The app's limits, on `app.state.limits`."""

    reader: Limit
    publishing: Limit

    @classmethod
    def default(cls, clock: Callable[[], float] = time.monotonic) -> "Limits":
        return cls(
            reader=Limit(READER_PER_MINUTE, 60, clock),
            publishing=Limit(PUBLISHING_PER_HOUR, 60 * 60, clock),
        )


def client_key(host: str | None) -> str:
    """Who a request is counted against: its IPv4 address, or its IPv6 address's /64."""
    if not host:
        return "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host  # not an address (the test client's "testclient")
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, IPV6_PREFIX), strict=False))
    return str(address)


def is_reader_api(path: str) -> bool:
    return path.startswith(READER_API) and not path.startswith(ADMIN_API) and path != HEALTH


def _refused(detail: str, verdict: Verdict) -> JSONResponse:
    return JSONResponse(
        {"detail": detail},
        429,
        headers={"Retry-After": str(verdict.retry_after), "Cache-Control": "no-store"},
    )


class ReaderLimit:
    """ASGI middleware: counts Reader API requests per client and answers 429 past the limit."""

    def __init__(self, app: ASGIApp, limit: Limit) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and is_reader_api(scope["path"]):
            client = scope.get("client")
            verdict = self.limit.hit(client_key(client[0] if client else None))
            if not verdict.allowed:
                await _refused(READER_REFUSED, verdict)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def publishing_refused(request: Request) -> JSONResponse | None:
    """The 429 to answer a Publish with once the hourly limit is reached, else None. Doesn't
    count the run: `count_publishing_run` does, once it has published."""
    limits: Limits = request.app.state.limits
    verdict = limits.publishing.check()
    if verdict.allowed:
        return None
    minutes = max(1, math.ceil(verdict.retry_after / 60))
    wait = "a minute" if minutes == 1 else f"{minutes} minutes"
    detail = f"Publishing is limited to {limits.publishing.count} runs an hour. Try again in {wait}."
    return _refused(detail, verdict)


def count_publishing_run(request: Request) -> None:
    limits: Limits = request.app.state.limits
    limits.publishing.hit()
