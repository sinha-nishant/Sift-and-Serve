"""Production entry point: `python -m recipes_api.serve` (the Docker image's command).

One process, two uvicorn servers (spec §2, HTTPS without a web server):

- HTTPS_PORT (8443): the app, with the Let's Encrypt certificate.
- HTTP_PORT (8080): `redirect.py`, a 301 to HTTPS except Let's Encrypt's challenge.

The container runs as a non-root user, so it listens on unprivileged ports; Docker publishes
host 443 and 80 to them. Each port gets an IPv4 and an IPv6 socket: asyncio makes a `::`
socket IPv6-only, so binding `::` alone would drop IPv4.

The container's second process is the recipe page renderer (#82, renderer.py): `node` on
RENDERER_SCRIPT, listening on RENDERER_SOCKET, both set by the image. This process starts it,
starts it again if it exits (recipe pages are served without it meanwhile), and stops it on
the way out. Neither set (local runs, tests): no renderer.
"""

import asyncio
import contextlib
import logging
import os
import signal
import socket
from collections.abc import Iterator, Mapping

import uvicorn

from recipes_api.main import create_app
from recipes_api.redirect import create_redirect_app
from recipes_api.renderer import renderer_process_from_env

logger = logging.getLogger("uvicorn.error")


class _Server(uvicorn.Server):
    """A uvicorn server that leaves signal handling to `serve`, which stops both servers."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def bind(port: int) -> list[socket.socket]:
    """Listening sockets on every IPv4 and IPv6 address. IPv6 is skipped if the host has none."""
    sockets = []
    for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind((address, port))
        except OSError as exc:
            sock.close()
            if family == socket.AF_INET6:
                logger.warning("No IPv6 on port %d: %s", port, exc)
                continue
            raise
        sockets.append(sock)
    return sockets


def configs(env: Mapping[str, str]) -> tuple[uvicorn.Config, uvicorn.Config]:
    """The HTTPS server's config, then the HTTP server's."""
    https = uvicorn.Config(
        create_app(),
        port=int(env.get("HTTPS_PORT", "8443")),
        ssl_certfile=env.get("TLS_CERT_FILE", "/tls/fullchain.pem"),
        ssl_keyfile=env.get("TLS_KEY_FILE", "/tls/privkey.pem"),
        # Clients connect directly (no proxy), so never trust X-Forwarded-* headers.
        proxy_headers=False,
        server_header=False,
    )
    http = uvicorn.Config(
        create_redirect_app(),
        port=int(env.get("HTTP_PORT", "8080")),
        lifespan="off",
        proxy_headers=False,
        server_header=False,
    )
    return https, http


async def serve(env: Mapping[str, str]) -> None:
    renderer = renderer_process_from_env(env)
    renderer_task = asyncio.create_task(renderer.run()) if renderer else None
    try:
        await _serve(env)
    finally:
        if renderer and renderer_task:
            await renderer.stop()
            await renderer_task


async def _serve(env: Mapping[str, str]) -> None:
    servers = [_Server(config) for config in configs(env)]

    def stop() -> None:
        for server in servers:
            server.should_exit = True

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop)

    tasks = []
    for server in servers:
        scheme = "https" if server.config.is_ssl else "http"
        sockets = bind(server.config.port)
        for sock in sockets:
            host, port = sock.getsockname()[:2]
            logger.info("Listening for %s on %s port %d", scheme, host, port)
        tasks.append(asyncio.create_task(server.serve(sockets=sockets)))

    # If either server stops, stop the other, so the container exits and Docker restarts it.
    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    stop()
    await asyncio.gather(*tasks)
    for task in done:
        task.result()


def main() -> None:
    asyncio.run(serve(os.environ))


if __name__ == "__main__":
    main()
