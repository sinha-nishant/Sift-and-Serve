"""Request limits (spec §12, Abuse protection), counted in memory by the `limits` library.

- **Reader API:** 60 requests a minute per IP, with 429 beyond. Counted for every path under
  `/recipes/api/` except the Admin API and the health check, so a Reader route added later is
  limited without wiring. The health check is left out so the Route 53 checkers and
  ops/deploy.sh, which probe it, never see a 429. Static files, the web app's pages and the
  personal site aren't counted (nor photos, which come from Supabase's CDN).
- **Publishing:** 10 runs an hour per Author (spec §12, §17), keyed by the signed-in Author's
  user id and refused with a plain message. A run is a publish that happened: one refused for
  a Must fix, a missing Recipe or a database error isn't counted.

Each `Limit` is a `limits` moving window (`MovingWindowRateLimiter` on `MemoryStorage`): at
most `count` hits per key in any `window` seconds, the same sliding behaviour as a log of
timestamps, not a fixed window that resets on the clock. Refused hits aren't counted, so a
client that keeps trying is let back in once its window clears. The storage drops expired
hits itself (a timer thread), so memory follows the clients seen in the last window; a flood
from very many addresses grows it, part of the accepted flood risk. The library reads
`time.time()`, so tests freeze and move it with time-machine (fakes.frozen_time).

In memory, because production is one process: `serve.py` runs one uvicorn server per port in
one Python process, with no workers (ops/restart.sh runs one container). A restart clears the
counts, which is accepted. A second process would need a shared store (`limits` offers Redis
and others); that is not v1.

**The client is the socket's peer address.** There is no proxy: uvicorn terminates TLS itself
and Docker publishes the ports with NAT on a network with IPv6 (ops/README.md), which keeps
real client addresses on IPv4 and IPv6. `serve.py` sets `proxy_headers=False`, and nothing
here reads `X-Forwarded-For`, which any client can set. IPv6 clients are counted per /64,
since one home or server usually gets a whole /64.

**Recipe chat** (docs/spec-reader-chat.md §10): its routes are Reader API routes, so the 60
a minute covers them. Its own limits (15 AI calls a day per account or IP, 10 per chat) are
not a `Limit`: they are counted in Postgres from `chat_calls` (`chat_limits.py`), since every
deploy restarts this process and the counts must survive it; anonymous callers are keyed by an
HMAC of `client_key`. There is no spend cap. `ReaderLimit` is plain ASGI middleware (not
Starlette's `BaseHTTPMiddleware`), so chat's streamed responses pass straight through.
"""

import ipaddress
import math
import time
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse
from limits import RateLimitItemPerSecond
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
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
    """At most `count` hits per key in any `window` seconds (a `limits` moving window), in its
    own memory. Thread-safe (the storage locks per key): sync routes run in a thread pool."""

    def __init__(self, count: int, window: int) -> None:
        if count < 1 or window <= 0:
            raise ValueError("a limit allows at least 1 hit in a positive window")
        self.count = count
        self._item = RateLimitItemPerSecond(count, window)
        self._limiter = MovingWindowRateLimiter(MemoryStorage())

    def hit(self, key: str = "") -> Verdict:
        """Counts a hit, unless the key is at its limit."""
        if self._limiter.hit(self._item, key):
            return Verdict(True)
        return self._refused(key)

    def check(self, key: str = "") -> Verdict:
        """Whether a hit would be allowed, without counting one."""
        if self._limiter.test(self._item, key):
            return Verdict(True)
        return self._refused(key)

    def used(self, key: str = "") -> int:
        """How many hits the key has in the current window."""
        return self.count - self._limiter.get_window_stats(self._item, key).remaining

    def _refused(self, key: str) -> Verdict:
        # The window's reset is when its oldest hit ages out.
        reset = self._limiter.get_window_stats(self._item, key).reset_time
        return Verdict(False, max(1, math.ceil(reset - time.time())))


@dataclass(frozen=True)
class Limits:
    """The app's limits, on `app.state.limits`."""

    reader: Limit
    publishing: Limit

    @classmethod
    def default(cls) -> "Limits":
        return cls(reader=Limit(READER_PER_MINUTE, 60), publishing=Limit(PUBLISHING_PER_HOUR, 60 * 60))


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


def publishing_refused(request: Request, author_id: str) -> JSONResponse | None:
    """The 429 to answer the Author's Publish with once their hourly limit is reached, else
    None. Doesn't count the run: `count_publishing_run` does, once it has published."""
    limits: Limits = request.app.state.limits
    verdict = limits.publishing.check(author_id)
    if verdict.allowed:
        return None
    minutes = max(1, math.ceil(verdict.retry_after / 60))
    wait = "a minute" if minutes == 1 else f"{minutes} minutes"
    detail = f"Publishing is limited to {limits.publishing.count} runs an hour. Try again in {wait}."
    return _refused(detail, verdict)


def count_publishing_run(request: Request, author_id: str) -> None:
    limits: Limits = request.app.state.limits
    limits.publishing.hit(author_id)
