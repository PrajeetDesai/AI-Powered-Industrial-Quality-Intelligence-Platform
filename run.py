"""Starts Industrial AI: the web pages, the API and its documentation. Stop everything with Ctrl+C.

`python run.py --backend-only` leaves out the web pages."""
from __future__ import annotations

import asyncio
import os
import socket
import sys
import threading

try:
    import uvicorn
    from uvicorn.protocols.http.auto import AutoHTTPProtocol

    from backend.core.config import BACKEND_PORT, DOCS_PORT, FRONTEND_PORT, HOST
except ImportError as exc:
    sys.exit(f"Dependencies are missing ({exc}). Install them with: .venv\\Scripts\\python -m pip install -r requirements.txt")

from backend.core.security import setup_problem
from frontend_server import make_servers, on_each_address


class Protocol(AutoHTTPProtocol):
    """On Windows the event loop chosen below can watch 512 sockets and would stop beyond that, so surplus connections are closed at once."""
    MOST = 400
    connections: set[asyncio.Protocol]  # kept by uvicorn: everything that is connected right now

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        super().connection_made(transport)
        if os.name == "nt" and len(self.connections) > self.MOST and isinstance(transport, asyncio.Transport):
            transport.abort()


def make_api() -> uvicorn.Server:
    # Python's default loop on Windows stops listening for good when a client disconnects while it is being accepted.
    # Idle connections stay open longer than the pages wait between two refreshes, otherwise every refresh needs a new one.
    return uvicorn.Server(uvicorn.Config("backend.main:app", host=HOST, port=BACKEND_PORT, log_level="warning",
                                         loop="asyncio:SelectorEventLoop", http=Protocol, timeout_keep_alive=30))


def _listen(port: int) -> list[socket.socket]:
    def one(address: str) -> socket.socket:
        s = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM)
        # On Windows two programs could otherwise share a port unnoticed; elsewhere this allows a quick restart.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)  # notices clients that vanished without closing their connection
        try:
            s.bind((address, port))
        except OSError:
            s.close()
            raise
        return s
    return on_each_address(one)


def main() -> None:
    if sys.argv[1:] not in ([], ["--backend-only"]):
        sys.exit("usage: run.py [--backend-only]")
    if problem := setup_problem():
        sys.exit(problem)
    port, with_pages = FRONTEND_PORT, len(sys.argv) == 1
    try:
        pages = make_servers() if with_pages else []
        port = BACKEND_PORT
        sockets = _listen(BACKEND_PORT)
    except OSError as exc:
        sys.exit(f"Port {port} is in use. If Industrial AI is already running, open http://localhost:{FRONTEND_PORT}.\nDetails: {exc}")
    docs = BACKEND_PORT
    if DOCS_PORT not in (0, BACKEND_PORT):
        try:
            sockets += _listen(DOCS_PORT)
            docs = DOCS_PORT
        except OSError:
            print(f"\n  Note: port {DOCS_PORT} is in use, so the documentation is only on port {BACKEND_PORT}.", flush=True)
    for server in pages:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    web = f"\n  Industrial AI   http://localhost:{FRONTEND_PORT}" if with_pages else ""
    print(f"{web}\n  API             http://localhost:{BACKEND_PORT}\n  API docs        http://localhost:{docs}/docs\n", flush=True)
    api = make_api()
    try:
        api.run(sockets=sockets)
    except KeyboardInterrupt:
        pass
    finally:
        for server in pages:
            server.shutdown()
    if not api.started:
        sys.exit(1)


if __name__ == "__main__":
    main()
