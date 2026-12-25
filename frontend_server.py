"""Serves the static frontend with Python's standard library. No Node.js and no build step."""
from __future__ import annotations

import errno
import logging
import os
import socket
import socketserver
import sys
from collections.abc import Callable
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from backend.core.config import ADDRESSES, BACKEND_PORT, FRONTEND_PORT

DIRECTORY = Path(__file__).resolve().parent / "frontend"
log = logging.getLogger("industrial_ai")


class Handler(SimpleHTTPRequestHandler):
    # Windows may map .js to text/plain in the registry, and browsers refuse such modules.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8"}
    timeout = 120  # a connection that stays silent does not keep its thread forever; browsers give up on it earlier

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/js/config.js":  # the pages learn the API port from the same setting as the API
            body = f"export const API_PORT = {BACKEND_PORT};\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def list_directory(self, path: str | os.PathLike[str]) -> None:
        self.send_error(404)

    def log_message(self, format: str, *args: Any) -> None:
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # the default of 5 refuses connections when several pages load at once
    allow_reuse_address = os.name != "nt"  # on Windows this would let two programs share the port unnoticed
    daemon_threads = True

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)  # without the name lookup of HTTPServer, which can take seconds
        self.server_name, self.server_port = self.socket.getsockname()[:2]

    def handle_error(self, request: socket.socket | tuple[bytes, socket.socket], client_address: Any) -> None:
        if not isinstance(sys.exception(), ConnectionError):  # a browser that leaves the page early is not a problem
            log.error("a request to the web pages failed", exc_info=True)


class Server6(Server):
    address_family = socket.AF_INET6


def on_each_address[T](open_one: Callable[[str], T]) -> list[T]:
    """Call open_one(address) for every address to serve. A computer without IPv6 simply has no ::1."""
    out: list[T] = []
    for address in ADDRESSES:
        try:
            out.append(open_one(address))
        except OSError as exc:
            if address != "::1" or exc.errno not in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT, 10047, 10049):
                raise
    return out


def make_servers() -> list[Server]:
    handler = partial(Handler, directory=str(DIRECTORY))
    return on_each_address(lambda a: (Server6 if ":" in a else Server)((a, FRONTEND_PORT), handler))


if __name__ == "__main__":
    import threading

    print(f"Frontend on http://localhost:{FRONTEND_PORT}")
    first, *others = make_servers()
    for server in others:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    first.serve_forever()
