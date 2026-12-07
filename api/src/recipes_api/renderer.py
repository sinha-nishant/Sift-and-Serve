"""The recipe page renderer (#82, spec §11, §14): a published Recipe's page as HTML, rendered
by the web app's own React components in a small Node process (web/src/server) next to uvicorn
in the container.

FastAPI stays in front: it reads the Recipe, fills in the head tags (share.py) and picks the
status. For a published Recipe it posts the Reader API's page at Hobbyist 1× with grams to the
renderer over a Unix socket and puts the HTML into `#root`. The renderer is a help, never a
dependency: when it is down, slow or failing, `render` logs a warning and returns None, and the
page is served as before (the head tags and the empty shell), so the web app loads the Recipe
itself.

- `SocketRenderer`: the Node renderer at RENDERER_SOCKET, with a short timeout.
- `NoRenderer`: no renderer configured (local development, tests): every page as before.
- `RendererProcess`: runs `node` on the renderer's script and starts it again if it exits
  (serve.py; the container's second process).
"""

import asyncio
import http.client
import json
import logging
import os
import socket
import time
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol

logger = logging.getLogger("uvicorn.error")

# Long enough for a render (a few ms warm), short enough that a stuck renderer barely delays
# the page. It applies to each step: connecting, sending, and each read.
TIMEOUT_SECONDS = 0.3

RendererStatus = Literal["ok", "unavailable", "off"]


class Renderer(Protocol):
    def render(self, page: Mapping[str, Any]) -> str | None:
        """The page's HTML for `#root`, or None to serve the page without it."""
        ...

    def status(self) -> RendererStatus:
        """For the health endpoint: "ok", "unavailable", or "off" when there is none."""
        ...


class NoRenderer:
    def render(self, page: Mapping[str, Any]) -> str | None:
        return None

    def status(self) -> RendererStatus:
        return "off"


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("renderer", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect(self._path)
        except OSError:
            sock.close()
            raise
        self.sock = sock


class RendererFailed(Exception):
    pass


class SocketRenderer:
    def __init__(self, socket_path: str, timeout: float = TIMEOUT_SECONDS) -> None:
        self.socket_path = socket_path
        self.timeout = timeout

    def _call(self, method: str, path: str, body: bytes | None = None) -> str:
        connection = _UnixConnection(self.socket_path, self.timeout)
        try:
            headers = {"Content-Type": "application/json"} if body is not None else {}
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8")
        finally:
            connection.close()
        if response.status != 200:
            raise RendererFailed(f"HTTP {response.status}: {text[:200]}")
        return text

    def render(self, page: Mapping[str, Any]) -> str | None:
        started = time.monotonic()
        try:
            return self._call("POST", "/render", json.dumps(page, ensure_ascii=False).encode("utf-8"))
        except (OSError, http.client.HTTPException, RendererFailed, UnicodeDecodeError) as exc:
            # A timeout is an OSError (TimeoutError) too.
            logger.warning(
                "Renderer didn't render %r (%s after %.0f ms); serving the page without its HTML",
                page.get("slug"),
                type(exc).__name__ if not isinstance(exc, RendererFailed) else exc,
                (time.monotonic() - started) * 1000,
            )
            return None

    def status(self) -> RendererStatus:
        try:
            return "ok" if self._call("GET", "/health") == "ok" else "unavailable"
        except (OSError, http.client.HTTPException, RendererFailed, UnicodeDecodeError):
            return "unavailable"


def renderer_from_env(env: Mapping[str, str]) -> Renderer:
    """The renderer at RENDERER_SOCKET (the image sets it), or none (local development)."""
    path = env.get("RENDERER_SOCKET")
    return SocketRenderer(path) if path else NoRenderer()


# ---------- the renderer's process (serve.py) ----------


class RendererProcess:
    """Runs the renderer, `command`, as a child process and starts it again whenever it exits,
    waiting `delay` seconds first (doubling each quick exit, up to `max_delay`), until `stop`.
    Its output goes to the app's own (the container's log)."""

    def __init__(
        self,
        command: Sequence[str],
        env: Mapping[str, str],
        delay: float = 1.0,
        max_delay: float = 60.0,
        stop_timeout: float = 5.0,
    ) -> None:
        self.command = list(command)
        self.env = dict(env)
        self.delay = delay
        self.max_delay = max_delay
        self.stop_timeout = stop_timeout
        self.starts = 0
        self._process: asyncio.subprocess.Process | None = None
        self._stopping = asyncio.Event()

    async def run(self) -> None:
        delay = self.delay
        while not self._stopping.is_set():
            started = time.monotonic()
            try:
                self._process = await asyncio.create_subprocess_exec(*self.command, env=self.env)
            except OSError as exc:
                logger.warning("Couldn't start the renderer (%s): %s", self.command[0], exc)
            else:
                self.starts += 1
                # `stop` may come before the child has even spawned, so the ending is done here.
                exited = asyncio.ensure_future(self._process.wait())
                stopping = asyncio.ensure_future(self._stopping.wait())
                await asyncio.wait({exited, stopping}, return_when=asyncio.FIRST_COMPLETED)
                stopping.cancel()
                if self._stopping.is_set():
                    await self._end(self._process)
                    return
                logger.warning(
                    "The renderer exited with %s; starting it again in %.0f s", exited.result(), delay
                )
            if time.monotonic() - started > self.max_delay:
                delay = self.delay  # it ran a good while: this is a fresh failure
            try:
                await asyncio.wait_for(self._stopping.wait(), delay)
            except TimeoutError:
                pass
            delay = min(delay * 2, self.max_delay)

    async def _end(self, process: asyncio.subprocess.Process) -> None:
        if process.returncode is not None:
            return
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), self.stop_timeout)
        except TimeoutError:
            process.kill()
            await process.wait()

    async def stop(self) -> None:
        """Asks `run` to end the renderer and return; await `run`'s task for it to finish."""
        self._stopping.set()


def renderer_process_from_env(env: Mapping[str, str]) -> RendererProcess | None:
    """The renderer's process when the image says where its script is (RENDERER_SCRIPT) and
    where to listen (RENDERER_SOCKET), else None. The child gets only what it needs: not the
    app's secrets."""
    script, socket_path = env.get("RENDERER_SCRIPT"), env.get("RENDERER_SOCKET")
    if not script or not socket_path:
        return None
    child_env = {
        "PATH": env.get("PATH", os.defpath),
        "RENDERER_SOCKET": socket_path,
        # React's production build (the bundle holds both).
        "NODE_ENV": "production",
    }
    # Its heap is a few MB; the cap keeps a leak from taking the server's memory.
    return RendererProcess(["node", "--max-old-space-size=128", script], child_env)
