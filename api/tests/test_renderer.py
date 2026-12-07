"""The recipe page renderer's client and process (#82): a fake renderer on a Unix socket for
the client's answers and failures, Python stand-ins for the process, and the real built
renderer (web/dist-server) when it has been built and Node is installed."""

import asyncio
import json
import logging
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingUnixStreamServer
from typing import Any

import pytest
from test_reader import brownie, page

from recipes_api.renderer import (
    NoRenderer,
    RendererProcess,
    SocketRenderer,
    renderer_from_env,
    renderer_process_from_env,
)

BUILT_RENDERER = Path(__file__).resolve().parents[2] / "web" / "dist-server" / "main.js"


def short_socket_path() -> Iterator[str]:
    """A Unix socket path short enough for macOS's 104-byte limit (pytest's tmp_path isn't)."""
    folder = tempfile.mkdtemp(prefix="rnd", dir="/tmp")
    try:
        yield f"{folder}/r.sock"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def socket_path() -> Iterator[str]:
    yield from short_socket_path()


Handler = Callable[[BaseHTTPRequestHandler, bytes], tuple[int, str]]


@pytest.fixture
def fake(socket_path: str) -> Iterator[Callable[[Handler], list[dict[str, Any]]]]:
    """Starts a fake renderer answering with `handler`; returns the requests it gets."""
    servers: list[ThreadingUnixStreamServer] = []

    def start(handler: Handler) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []

        class Fake(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                seen.append({"method": self.command, "path": self.path, "body": body})
                status, text = handler(self, body)
                data = text.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

            def log_message(self, format: str, *args: Any) -> None:
                pass

            # A Unix socket has no client address for BaseHTTPRequestHandler to print.
            def address_string(self) -> str:
                return "renderer"

        server = ThreadingUnixStreamServer(socket_path, Fake)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return seen

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_it_returns_the_renderers_html_for_the_page(socket_path: str, fake: Any) -> None:
    seen = fake(lambda req, body: (200, "<main>Fudgy Brownies</main>"))
    recipe = page(brownie())

    html = SocketRenderer(socket_path).render(recipe)

    assert html == "<main>Fudgy Brownies</main>"
    assert seen[0]["method"] == "POST" and seen[0]["path"] == "/render"
    assert json.loads(seen[0]["body"]) == recipe


def test_a_renderer_that_isnt_there_is_no_html_and_a_warning(
    socket_path: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert SocketRenderer(socket_path).render({"slug": "brownies"}) is None
    assert "Renderer didn't render 'brownies'" in caplog.text
    assert "serving the page without its HTML" in caplog.text


def test_a_slow_renderer_is_given_up_on_quickly(
    socket_path: str, fake: Any, caplog: pytest.LogCaptureFixture
) -> None:
    def slow(req: BaseHTTPRequestHandler, body: bytes) -> tuple[int, str]:
        time.sleep(2)
        return 200, "<main>too late</main>"

    fake(slow)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        html = SocketRenderer(socket_path, timeout=0.3).render({"slug": "brownies"})

    assert html is None
    assert time.monotonic() - started < 1.0
    assert "TimeoutError" in caplog.text


def test_a_renderer_error_is_no_html_and_a_warning(
    socket_path: str, fake: Any, caplog: pytest.LogCaptureFixture
) -> None:
    fake(lambda req, body: (500, "Could not render"))
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert SocketRenderer(socket_path).render({"slug": "brownies"}) is None
    assert "HTTP 500: Could not render" in caplog.text


def test_status_says_whether_the_renderer_answers(socket_path: str, fake: Any) -> None:
    assert SocketRenderer(socket_path).status() == "unavailable"
    fake(lambda req, body: (200, "ok"))
    assert SocketRenderer(socket_path).status() == "ok"
    assert NoRenderer().status() == "off"
    assert NoRenderer().render({"slug": "brownies"}) is None


def test_the_renderer_comes_from_the_environment() -> None:
    assert isinstance(renderer_from_env({}), NoRenderer)
    renderer = renderer_from_env({"RENDERER_SOCKET": "/tmp/r.sock"})
    assert isinstance(renderer, SocketRenderer) and renderer.socket_path == "/tmp/r.sock"

    assert renderer_process_from_env({"RENDERER_SOCKET": "/tmp/r.sock"}) is None
    process = renderer_process_from_env(
        {"RENDERER_SOCKET": "/tmp/r.sock", "RENDERER_SCRIPT": "/app/web/renderer/main.js",
         "PATH": "/usr/bin", "SUPABASE_SECRET_KEY": "not for the renderer"}
    )
    assert process is not None
    assert process.command == ["node", "--max-old-space-size=128", "/app/web/renderer/main.js"]
    # Only what it needs: none of the app's secrets.
    assert process.env == {"PATH": "/usr/bin", "RENDERER_SOCKET": "/tmp/r.sock", "NODE_ENV": "production"}


# ---------- the process ----------


def test_the_process_is_started_again_when_it_exits(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> int:
        process = RendererProcess([sys.executable, "-c", "pass"], {}, delay=0.05, max_delay=0.1)
        task = asyncio.create_task(process.run())
        while process.starts < 3:
            await asyncio.sleep(0.02)
        await process.stop()
        await asyncio.wait_for(task, 5)
        return process.starts

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert asyncio.run(scenario()) >= 3
    assert "The renderer exited with 0; starting it again" in caplog.text


def test_stop_ends_a_running_renderer() -> None:
    async def scenario() -> int | None:
        process = RendererProcess([sys.executable, "-c", "import time; time.sleep(60)"], {})
        task = asyncio.create_task(process.run())
        while process.starts < 1:
            await asyncio.sleep(0.02)
        await process.stop()
        await asyncio.wait_for(task, 5)
        assert process._process is not None
        return process._process.returncode

    assert asyncio.run(scenario()) is not None


def test_stop_while_the_renderer_is_starting_still_ends_it() -> None:
    async def scenario() -> int | None:
        process = RendererProcess([sys.executable, "-c", "import time; time.sleep(60)"], {})
        task = asyncio.create_task(process.run())
        await asyncio.sleep(0)  # run() is now waiting for the child to spawn
        await process.stop()
        await asyncio.wait_for(task, 5)
        assert process._process is not None
        return process._process.returncode

    assert asyncio.run(scenario()) is not None


def test_a_renderer_that_cant_start_is_tried_again(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        process = RendererProcess(["/no/such/node"], {}, delay=0.05)
        task = asyncio.create_task(process.run())
        await asyncio.sleep(0.2)
        await process.stop()
        await asyncio.wait_for(task, 5)

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        asyncio.run(scenario())
    assert caplog.text.count("Couldn't start the renderer") >= 2


# ---------- the real renderer ----------


@pytest.fixture
def built_renderer(socket_path: str) -> Iterator[SocketRenderer]:
    node = shutil.which("node")
    if node is None or not BUILT_RENDERER.is_file():
        pytest.skip("needs Node and the built renderer (npm run build in web/)")
    process = subprocess.Popen(
        [node, str(BUILT_RENDERER)], env={"RENDERER_SOCKET": socket_path, "NODE_ENV": "production"}
    )
    try:
        renderer = SocketRenderer(socket_path, timeout=5)
        deadline = time.monotonic() + 10
        while renderer.status() != "ok":
            assert process.poll() is None, "the renderer exited"
            assert time.monotonic() < deadline, "the renderer didn't start"
            time.sleep(0.05)
        yield renderer
    finally:
        process.terminate()
        process.wait(5)


def test_the_built_renderer_renders_the_reader_apis_page(built_renderer: SocketRenderer) -> None:
    recipe = {**page(brownie()), "photo": None, "scales": [], "levels": ["hobbyist"]}

    html = built_renderer.render(recipe)

    assert html is not None
    assert f">{recipe['title']}</h1>" in html
    assert "Loading" not in html


def test_a_socket_path_fits(socket_path: str) -> None:
    # The fixtures' paths must bind on macOS and Linux alike.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(socket_path)
