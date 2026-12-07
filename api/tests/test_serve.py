"""The production entry point, run for real: HTTPS and the HTTP redirect, over IPv4 and IPv6."""

import http.client
import json
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from test_renderer import BUILT_RENDERER, short_socket_path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def has_ipv6() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as sock:
            sock.bind(("::1", 0))
        return True
    except OSError:
        return False


LOOPBACKS = ["127.0.0.1"] + (["::1"] if has_ipv6() else [])


class Server:
    def __init__(self, process: subprocess.Popen[bytes], https_port: int, http_port: int) -> None:
        self.process = process
        self.https_port = https_port
        self.http_port = http_port


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    yield from start_server(tmp_path, {})


def start_server(tmp_path: Path, extra_env: dict[str, str]) -> Iterator[Server]:
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("needs openssl to make a test certificate")
    cert, key = tmp_path / "fullchain.pem", tmp_path / "privkey.pem"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-keyout", str(key), "-out", str(cert)],
        check=True,
        capture_output=True,
    )
    web_dist = tmp_path / "dist"
    web_dist.mkdir()
    (web_dist / "index.html").write_text("<!doctype html><title>Recipes</title>")
    https_port, http_port = free_port(), free_port()
    env = {
        **os.environ,
        "HTTPS_PORT": str(https_port),
        "HTTP_PORT": str(http_port),
        "TLS_CERT_FILE": str(cert),
        "TLS_KEY_FILE": str(key),
        "WEB_DIST_DIR": str(web_dist),
        "ACME_WEBROOT": str(tmp_path / "acme"),
        **extra_env,
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "recipes_api.serve"], env=env, stderr=subprocess.PIPE
    )
    try:
        wait_until_listening(process, https_port)
        yield Server(process, https_port, http_port)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


def wait_until_listening(process: subprocess.Popen[bytes], port: int) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            assert process.stderr is not None
            pytest.fail(f"server exited: {process.stderr.read().decode()}")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    pytest.fail("server did not start listening")


def get(connection: http.client.HTTPConnection, path: str) -> http.client.HTTPResponse:
    connection.request("GET", path, headers={"Host": "next.sinhanishant.com"})
    response = connection.getresponse()
    response.read()
    connection.close()
    return response


@pytest.mark.parametrize("address", LOOPBACKS)
def test_https_serves_the_app(server: Server, address: str) -> None:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection(address, server.https_port, context=context, timeout=5)

    response = get(connection, "/recipes")

    assert response.status == 200
    assert response.getheader("server") is None


@pytest.mark.parametrize("address", LOOPBACKS)
def test_http_redirects_to_https(server: Server, address: str) -> None:
    connection = http.client.HTTPConnection(address, server.http_port, timeout=5)

    response = get(connection, "/recipes?scale=2")

    assert response.status == 301
    assert response.getheader("location") == "https://next.sinhanishant.com/recipes?scale=2"


def test_sigterm_stops_both_servers_cleanly(server: Server) -> None:
    server.process.send_signal(signal.SIGTERM)

    assert server.process.wait(timeout=10) == 0


# ---------- the renderer, the container's second process (#82) ----------


@pytest.fixture
def server_with_renderer(tmp_path: Path) -> Iterator[tuple[Server, str]]:
    if shutil.which("node") is None or not BUILT_RENDERER.is_file():
        pytest.skip("needs Node and the built renderer (npm run build in web/)")
    for socket_path in short_socket_path():
        env = {"RENDERER_SCRIPT": str(BUILT_RENDERER), "RENDERER_SOCKET": socket_path}
        for server in start_server(tmp_path, env):
            yield server, socket_path


def health(server: Server) -> dict[str, str]:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection("127.0.0.1", server.https_port, context=context, timeout=5)
    connection.request("GET", "/recipes/api/health")
    body: dict[str, str] = json.loads(connection.getresponse().read())
    connection.close()
    return body


def test_serve_runs_the_renderer_and_stops_it_on_sigterm(server_with_renderer: tuple[Server, str]) -> None:
    server, socket_path = server_with_renderer
    deadline = time.monotonic() + 15
    # The health says whether the renderer answers (a 503 here, with no database).
    while health(server)["renderer"] != "ok":
        assert time.monotonic() < deadline, "the renderer never answered"
        time.sleep(0.1)

    server.process.send_signal(signal.SIGTERM)

    assert server.process.wait(timeout=10) == 0
    # Node removes its socket when it closes: it was stopped, not left running.
    assert not Path(socket_path).exists()
