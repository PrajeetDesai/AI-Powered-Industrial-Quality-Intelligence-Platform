"""Who may use the API, what a bad request can do, and how problems are recorded."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from backend.core import config, security
from backend.core.logs import LOG_FILE, recent
from backend.main import app

KEY, GATEWAY = "k" * 32, "g" * 32
READING = {"readings": [{"batch_id": "GATE-1", "timestamp": "2025-05-05T10:00:00", "values": {"temperature": 25}}]}


@pytest.fixture
def protected(client, monkeypatch):
    monkeypatch.setattr(config, "API_KEY", KEY)
    monkeypatch.setattr(config, "INGEST_KEY", GATEWAY)
    async def no_wait(_):
        return None
    monkeypatch.setattr(security.asyncio, "sleep", no_wait)
    client.cookies.clear()
    yield client
    client.cookies.clear()


def test_every_endpoint_needs_the_key(protected):
    paths = protected.get("/openapi.json").json()["paths"]
    calls = [(m, p) for p, ms in paths.items() for m in ms if p not in security.OPEN]
    assert len(calls) > 45
    for m, p in calls:
        url = p.replace("{dataset_id}", "1").replace("{model_id}", "1").replace("{report_id}", "1").replace("{anomaly_id}", "1").replace("{job_id}", "1").replace("{batch_id}", "x")
        assert protected.request(m, url).status_code == 401, (m, p)
    assert protected.get("/api/health").status_code == 200  # tells nothing but "ok"
    assert protected.get("/api/settings", headers={"X-API-Key": "wrong" * 6}).status_code == 401
    assert protected.get("/api/settings", headers={"X-API-Key": KEY}).json()["protected"]


def test_gateway_key_may_only_send_readings(protected):
    h = {"X-API-Key": GATEWAY}
    assert protected.post("/api/sensors/readings", json=READING, headers=h).status_code == 201
    for m, p in (("GET", "/api/batches"), ("DELETE", "/api/batches/GATE-1"), ("POST", "/api/models/train"), ("GET", "/api/settings")):
        assert protected.request(m, p, headers=h).status_code == 403
    assert protected.delete("/api/batches/GATE-1", params={"scope": "production"}, headers={"X-API-Key": KEY}).status_code == 200


def test_browser_session(protected, monkeypatch):
    assert protected.get("/api/session").json() == {"protected": True, "signed_in": False}
    assert protected.post("/api/session", json={"key": "nope"}).status_code == 401
    r = protected.post("/api/session", json={"key": KEY})
    cookie = r.headers["set-cookie"].lower()
    assert r.json()["signed_in"] and "httponly" in cookie and "samesite=strict" in cookie and KEY not in cookie
    assert protected.get("/api/batches").status_code == 200
    value = protected.cookies[security.COOKIE]
    expiry, _, signature = value.partition(".")
    for forged in (f"{int(expiry) + 9999}.{signature}", f"{expiry}.{'0' * 64}", "abc", f"{expiry}."):
        protected.cookies.set(security.COOKIE, forged)
        assert protected.get("/api/batches").status_code == 401, forged
    protected.cookies.clear()
    protected.cookies.set(security.COOKIE, value)
    assert protected.get("/api/batches").status_code == 200
    monkeypatch.setattr(config, "API_KEY", "n" * 32)  # a new key ends every session
    assert protected.get("/api/batches").status_code == 401
    monkeypatch.setattr(config, "API_KEY", KEY)
    protected.delete("/api/session")
    protected.cookies.clear()
    assert protected.get("/api/batches").status_code == 401
    monkeypatch.setattr(security.time, "time", lambda: time.time_ns() / 1e9 + config.SESSION_HOURS * 3600 + 1)
    protected.cookies.set(security.COOKIE, value)
    assert protected.get("/api/batches").status_code == 401  # expired


def test_without_a_key_only_this_computer_is_served(client):
    other = TestClient(app, base_url="http://localhost:8090", client=("192.168.1.20", 50000))
    assert other.get("/api/batches").status_code == 403
    assert client.get("/api/batches", headers={"Host": "evil.example"}).status_code == 403  # a website that points its name at 127.0.0.1
    assert client.get("/api/batches", headers={"Host": "127.0.0.1:8090"}).status_code == 200


def test_other_websites_cannot_change_anything(client):
    body = {"demo_mode": False}
    assert client.put("/api/settings/view", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    for origin in ("http://localhost:6173", "http://localhost:8090"):  # the pages, and the documentation page itself
        assert client.put("/api/settings/view", json=body, headers={"Origin": origin}).status_code == 200
    r = client.get("/api/settings", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers  # the browser keeps the answer from that site
    r = client.get("/api/settings", headers={"Origin": "http://localhost:6173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:6173" and r.headers["access-control-allow-credentials"] == "true"


def test_unsafe_setups_do_not_start(monkeypatch):
    def problem(**values):
        with monkeypatch.context() as m:
            for k, v in ({"API_KEY": "", "INGEST_KEY": "", "HOST": "127.0.0.1"} | values).items():
                m.setattr(config, k, v)
            return security.setup_problem()
    assert problem() is None and problem(API_KEY=KEY, INGEST_KEY=GATEWAY, HOST="0.0.0.0") is None
    assert "too short" in problem(API_KEY="short") and "opens the platform to the network" in problem(HOST="0.0.0.0")
    assert "only works together" in problem(INGEST_KEY=GATEWAY) and "must be different" in problem(API_KEY=KEY, INGEST_KEY=KEY)


def test_errors_are_logged_with_a_reference(client, monkeypatch):
    from backend.api import reports

    def broken(*_):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(reports, "create_report", broken)
    r = client.post("/api/reports", json={"kind": "quality"}, headers={"Origin": "http://localhost:6173"})
    assert r.status_code == 500 and "disk on fire" not in r.text and r.headers["access-control-allow-origin"]
    ref = r.json()["detail"].rstrip(".").rsplit(" ", 1)[1]
    text = LOG_FILE.read_text(encoding="utf-8")
    assert ref in text and "RuntimeError: disk on fire" in text and "Traceback" in text
    client.delete("/api/batches/x%0A2026-01-01%2000:00:00%20ERROR%20forged%20entry")
    assert not [x for x in LOG_FILE.read_text(encoding="utf-8").splitlines() if x.startswith("2026-01-01")]
    assert ref in recent[0]["message"] and ref in json.dumps(client.get("/api/system").json()["recent_problems"])


def test_secrets_are_not_in_answers_or_log(protected):
    h = {"X-API-Key": KEY}
    for p in ("/api/settings", "/api/system", "/api/session"):
        assert KEY not in protected.get(p, headers=h).text and GATEWAY not in protected.get(p, headers=h).text
    refused = protected.post("/api/session", json={"key": [KEY]})  # an answer about wrong input does not repeat the input
    assert refused.status_code == 422 and KEY not in refused.text and refused.json()["detail"][0]["loc"] == ["body", "key"]
    assert KEY not in LOG_FILE.read_text(encoding="utf-8") and GATEWAY not in LOG_FILE.read_text(encoding="utf-8")


def test_too_large_requests_are_refused(client):
    r = client.post("/api/sensors/readings", content=b"{}", headers={"Content-Length": str(10**9), "Content-Type": "application/json"})
    assert r.status_code == 413


WEIRD = ["nope", "0", "-1", "9" * 25, "1e400", "nan", "a/b", "%00", "'; DROP TABLE batches;--", "<b>", "ü" * 300]
BODIES = [None, b"", b"[]", b"{}", b"null", b"3", b'"text"', b"{bad", b'{"x": 1}', b'{"readings": []}', b'{"readings": [{"timestamp": "x", "values": {}}]}', b'{"readings": [{"timestamp": 1e300, "values": {"temperature": 1e999}}]}',
          b'{"readings": [{"batch_id": "\\u0000", "timestamp": "0001-01-01", "values": {"temperature": null}}]}', b'{"readings": [{"batch_id": "Z", "timestamp": "9999-12-31T23:59:59", "values": {"temperature": 1}}]}',
          b'{"moisture": 1e999}', b'{"moisture": "x"}', b'{"batch_id": "nope", "phase": "nope", "progress": -5}', b'{"batch_id": "x", "until": "0001-01-01T00:00:00+14:00"}', b'{"targets": ["nope"], "algorithms": ["nope"]}',
          b'{"kind": "batch", "format": "pdf"}', b'{"kind": "quality", "format": "exe"}', b'{"mapping": {}}', b'{"mapping": {"batch_id": 5}}', b'{"interval_seconds": 0}', b'{"batches": 3}', b'{"refresh_seconds": 0, "notify_severity": "x"}',
          b'{"phases": [], "sensors": {}, "targets": {}}', b'{"acknowledged": "maybe"}', b'{"batch_id": " ", "start_time": "0001-01-01T00:00:00+14:00"}', b'{"status": "exploded"}', b'{"key": ""}']


def test_no_request_can_break_the_server(client):
    """Every operation with odd paths, odd parameters and odd bodies answers with a clear refusal, never with a server error."""
    spec, bad, calls = client.get("/openapi.json").json()["paths"], [], 0
    client.post("/api/sensors/readings", json=READING)

    def call(method, url, **kw):
        nonlocal calls
        calls += 1
        r = client.request(method, url, **kw)
        if r.status_code >= 500:
            bad.append((method, url, kw, r.text[:200]))
    for path, methods in spec.items():
        for method, op in methods.items():
            names = [p["name"] for p in op.get("parameters", []) if p["in"] == "path"]
            urls = [path.replace(f"{{{names[0]}}}", w) for w in ["1", "GATE-1", *WEIRD]] if names else [path]
            plain = [None] if "requestBody" not in op else [b for b in BODIES if not (path == "/api/demo/load" and b == b"{}")]  # that would generate and train for minutes
            for url in urls:
                for body in plain if url == urls[0] else plain[:4]:
                    call(method, url, **({} if body is None else {"content": body, "headers": {"Content-Type": "application/json"}}))
            for q in [p["name"] for p in op.get("parameters", []) if p["in"] == "query"]:
                for w in WEIRD:
                    call(method, urls[1 if names else 0], params={q: w})
    assert calls > 800 and not bad, bad[:10]
    assert client.get("/api/health").json() == {"status": "ok"}
