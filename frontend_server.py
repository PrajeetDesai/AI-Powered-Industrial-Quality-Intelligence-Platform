"""Serves the static frontend with Python's standard library. No Node.js and no build step.

Every page names its styles, scripts and photos with the version of the files, for example /v/3f0c2a91bd/css/layout.css. So a browser loads
each of them once and keeps it. When a file changes, the next page that opens names a new version, and the browser loads the new files."""
from __future__ import annotations

import errno
import hashlib
import io
import logging
import os
import re
import socket
import socketserver
import sys
import time
from collections.abc import Callable, Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from backend.core.config import ADDRESSES, BACKEND_PORT, FRONTEND_PORT

DIRECTORY = Path(__file__).resolve().parent / "frontend"
log = logging.getLogger("industrial_ai")
VERSIONED = re.compile(r"/v/[0-9a-f]{10}(?=/)")
OWN_FILES = re.compile(r'(?<=")/(?=(?:css|js|vendor|photos)/|favicon\.svg)')
_version = (0.0, "")


def _files(folder: str | Path) -> Iterator[tuple[str, int, int]]:
    """Name, size and time of every file. The listing of a folder has all of it on Windows, so no file has to be opened."""
    with os.scandir(folder) as entries:
        for e in entries:
            if e.is_dir():
                yield from _files(e.path)
            else:
                yield e.path, e.stat().st_size, e.stat().st_mtime_ns


def version() -> str:
    """A short name for the present state of all files. It is worked out again after a second, so changes show without a restart."""
    global _version
    now = time.monotonic()
    if not _version[1] or now - _version[0] > 1:
        state = sorted(_files(DIRECTORY))
        _version = now, hashlib.sha256(repr((BACKEND_PORT, state)).encode()).hexdigest()[:10]
    return _version[1]


class Handler(SimpleHTTPRequestHandler):
    # Windows may map .js to text/plain in the registry, and browsers refuse such modules.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8"}
    protocol_version = "HTTP/1.1"  # one connection serves many files
    timeout = 120  # a connection that stays silent does not keep its thread forever; browsers give up on it earlier
    disable_nagle_algorithm = True  # otherwise the last part of a file may wait for an answer to the part before
    wbufsize = 1 << 16
    keep = False  # whether the browser may keep the answer without asking again

    def send_head(self) -> Any:
        self.path = self.path.split("?")[0]
        if found := VERSIONED.match(self.path):
            self.path = self.path[found.end():]
        self.keep = bool(found)
        if self.path == "/js/config.js":  # the pages learn the API port from the same setting as the API
            return self._text(f"export const API_PORT = {BACKEND_PORT};\n")
        file = Path(self.translate_path(self.path), "index.html" if self.path.endswith("/") else "")
        if file.suffix == ".html" and file.is_file():
            self.keep = False
            return self._text(OWN_FILES.sub(f"/v/{version()}/", file.read_text(encoding="utf-8")))
        return super().send_head()

    def _text(self, text: str) -> io.BytesIO:
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type("x.js" if self.path.endswith(".js") else "x.html"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        self.keep = False
        super().send_error(code, message, explain)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if self.keep else "no-cache")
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
