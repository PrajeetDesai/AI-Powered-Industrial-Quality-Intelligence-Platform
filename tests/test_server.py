"""The real server process started with run.py: it has to survive clients that vanish and floods of connections."""
import logging
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
from http.client import HTTPConnection
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

import frontend_server
from backend.core.config import ROOT
from backend.core.logs import recent, setup_logging
from frontend_server import Server, on_each_address


def _free_ports(n):
    held = [socket.create_server(("127.0.0.1", 0)) for _ in range(n)]
    ports = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    return ports


def _addresses():
    def probe(address):
        with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET) as s:
            s.bind((address, 0))
        return address
    return on_each_address(probe)


def _status(address, port, path="/api/health"):
    host = f"[{address}]" if ":" in address else address
    try:
        with urlopen(f"http://{host}:{port}{path}", timeout=10) as r:
            return r.status
    except HTTPError as e:
        return e.code
    except OSError as e:  # refused, reset or no answer
        return type(e).__name__


def _start(folder, *options):
    api, docs, web = _free_ports(3)
    env = os.environ | {"INDUSTRIAL_AI_DATA_DIR": str(folder), "INDUSTRIAL_AI_HOST": "127.0.0.1", "INDUSTRIAL_AI_BACKEND_PORT": str(api),
                        "INDUSTRIAL_AI_DOCS_PORT": str(docs), "INDUSTRIAL_AI_FRONTEND_PORT": str(web)}
    log = open(folder / "console.txt", "w", encoding="utf-8")
    process = subprocess.Popen([sys.executable, "run.py", *options], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    log.close()
    end = time.time() + 90
    while _status("127.0.0.1", api) != 200:
        assert process.poll() is None and time.time() < end, (folder / "console.txt").read_text(encoding="utf-8")
        time.sleep(0.2)
    return process, api, docs, web


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    process, *ports = _start(tmp_path_factory.mktemp("server"))
    yield ports
    process.kill()
    process.wait(20)


def test_every_address_answers(server):
    api, docs, web = server
    for a in _addresses():
        assert [_status(a, api), _status(a, api, "/docs"), _status(a, docs, "/docs"), _status(a, web, "/")] == [200] * 4
        assert _status(a, web, "/../run.py") == _status(a, web, "/js/") == 404


def test_browsers_keep_the_files_of_a_page(server):
    """A page names its files with their version. So a browser loads them once, and over one connection."""
    api, _, web = server
    line = HTTPConnection("127.0.0.1", web, timeout=10)

    def get(path, method="GET"):
        line.request(method, path)
        r = line.getresponse()
        return r.status, r.headers["Cache-Control"], r.read().decode("utf-8", "replace")
    forever = "public, max-age=31536000, immutable"
    status, cache, page = get("/")
    first = line.sock
    files = re.findall(r'(?:href|src)="(/[^"]+\.(?:css|js|woff2|jpg|svg))"', page)
    assert (status, cache) == (200, "no-cache") and len(files) > 10 and len({re.match(r"/v/[0-9a-f]{10}/", f)[0] for f in files}) == 1  # one version for the whole page
    for f in files:
        assert get(f, "HEAD") == (200, forever, "") and get(f)[:2] == (200, forever)
    version = files[0][:13]
    assert get(f"{version}/js/config.js") == (200, forever, f"export const API_PORT = {api};\n") == (200, forever, get("/js/config.js")[2])
    assert get("/js/config.js")[1] == get("/css/theme.css")[1] == get(f"{version}/pages/reports.html")[1] == "no-cache"  # without a version, or a page itself
    assert line.sock is first
    for path in (f"{version}/nothing.js", f"{version}/../run.py", f"{version}/js/", "/v/123/css/theme.css"):
        assert get(path)[:2] == (404, "no-cache"), path
    line.close()


def test_the_version_follows_the_files(tmp_path, monkeypatch):
    (tmp_path / "a.css").write_text("a{}")
    monkeypatch.setattr(frontend_server, "DIRECTORY", tmp_path)

    def version():
        monkeypatch.setattr(frontend_server, "_version", (0.0, ""))
        return frontend_server.version()
    one = version()
    assert one == version()
    (tmp_path / "b.css").write_text("b{}")
    two = version()
    os.utime(tmp_path / "b.css", (1, 1))  # saved again with the same name and size
    three = version()
    monkeypatch.setattr(frontend_server, "BACKEND_PORT", 1)
    assert len({one, two, three, version()}) == 4


def test_clients_that_vanish_do_not_stop_the_servers(server):
    """With Python's default loop on Windows a single connection that was dropped while being accepted closed the port for good."""
    api, docs, web = server
    targets, end = [(a, p, "/" if p == web else "/api/health") for a in _addresses() for p in (api, docs, web)], time.time() + 4

    def drop(n):
        while time.time() < end:
            n += 1
            address, port, path = targets[n % len(targets)]
            with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET) as s:
                s.settimeout(5)
                try:
                    s.connect((address, port))
                    if n // len(targets) % 3:
                        s.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))  # reset instead of a proper end
                except OSError:
                    pass  # judged below
    threads = [threading.Thread(target=drop, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {t: _status(*t) for t in targets} == dict.fromkeys(targets, 200)


def test_a_flood_of_connections_does_not_stop_the_api(server):
    """Windows can watch 512 sockets at once. Connections beyond the limit are closed, and the API is there when the flood ends."""
    api, held = server[0], []
    try:
        for _ in range(700):
            held.append(socket.create_connection(("127.0.0.1", api), 5))
        time.sleep(0.5)
    finally:
        for s in held:
            s.close()
    end = time.time() + 10
    while (status := _status("127.0.0.1", api)) != 200 and time.time() < end:
        time.sleep(0.2)
    assert status == 200


def test_backend_only(tmp_path):
    process, api, docs, web = _start(tmp_path, "--backend-only")
    try:
        assert _status("127.0.0.1", docs, "/docs") == 200 and _status("127.0.0.1", web, "/") != 200
    finally:
        process.kill()
        process.wait(20)
    wrong = subprocess.run([sys.executable, "run.py", "--backend"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert wrong.returncode and "usage" in wrong.stderr


def test_page_server_reports_failures_but_not_visitors_who_leave():
    setup_logging()
    web = Server(("127.0.0.1", 0), None)
    try:
        before = len(recent)
        for error in (ConnectionResetError("left"), OSError("broken socket")):
            try:
                raise error
            except OSError:
                web.handle_error(None, ("127.0.0.1", 1))
        assert "broken socket" in recent[0]["message"] and "left" not in (recent[1]["message"] if before else "")
    finally:
        web.server_close()
    assert all(h.level <= logging.WARNING for h in logging.getLogger("asyncio").handlers), "errors of the event loop belong in the log too"
