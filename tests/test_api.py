"""End to end through the HTTP API on production-scope data, including one real training run."""
import io
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from conftest import history

ROOT = Path(__file__).resolve().parents[1]


def upload(client, name, df):
    r = client.post("/api/datasets/upload", files={"file": (name, df.to_csv(index=False).encode(), "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def loaded(client):
    readings, labs = history(45)
    d = upload(client, "readings.csv", readings)
    assert set(d["mapping"]["sensors"]) == {"temperature", "pressure", "agitator_speed", "flow_rate", "inline_ph", "viscosity", "humidity"}
    r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]}).json()
    assert r["status"] == "processed" and r["summary"]["batches_created"] == 45
    raw = client.get(f"/api/datasets/{d['id']}/original").content
    assert raw == readings.to_csv(index=False).encode()  # the original is untouched
    q = upload(client, "lab.csv", labs)
    r = client.post(f"/api/datasets/{q['id']}/process", json={"mapping": q["mapping"]}).json()
    assert r["summary"]["measurements"] == 135
    return client


@pytest.fixture(scope="module")
def trained(loaded):
    c = loaded
    assert c.post("/api/predictions/run", json={"batch_id": "24/0001"}).status_code == 409  # no model yet
    job = c.post("/api/models/train", json={"algorithms": ["ridge", "xgboost"]}).json()
    assert c.post("/api/models/train", json={}).status_code == 409  # one at a time
    for _ in range(3600):  # up to 30 minutes: on a busy computer training is slow
        j = c.get(f"/api/models/jobs/{job['id']}").json()
        if j["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert j["status"] == "completed", j
    return c


def test_upload_problems(client):
    assert client.post("/api/datasets/upload", files={"file": ("x.txt", b"a")}).status_code == 422
    d = upload(client, "../../evil.csv", pd.DataFrame({"foo": [1], "bar": [2]}))
    assert d["filename"] == "evil.csv"
    r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]})
    assert r.status_code == 422 and "Batch ID" in r.json()["detail"]
    assert client.delete(f"/api/datasets/{d['id']}").status_code == 200


def test_batches(loaded):
    c = loaded
    page = c.get("/api/batches", params={"search": "24/00", "page_size": 10}).json()
    assert page["total"] == 45 and len(page["items"]) == 10
    d = c.get("/api/batches/24%2F0007").json()
    assert d["batch_id"] == "24/0007" and [p["name"] for p in d["phases"]] == ["Charging", "Heating", "Reaction", "Cooling", "Finishing"] and len(d["quality"]) == 3
    r = c.get("/api/batches/24%2F0007/readings", params={"rolling": "temperature"}).json()
    assert len(r["ts"]) == 54 and set(r["rolling"]) >= {"mean", "min", "max", "std", "rate"}
    assert c.get("/api/batches/nope").status_code == 404
    assert c.get("/api/analysis/quality-history", params={"target": "moisture"}).json()["points"]


def test_training_and_selection(trained):
    models = trained.get("/api/models").json()
    assert {m["target"] for m in models} == {"final_ph", "specific_gravity", "moisture"} and len(models) == 6
    for t in ("final_ph", "specific_gravity", "moisture"):
        mine = [m for m in models if m["target"] == t]
        active = [m for m in mine if m["active"]]
        assert len(active) == 1 and active[0]["metrics"]["cv"]["rmse"] == min(m["metrics"]["cv"]["rmse"] for m in mine)
        assert active[0]["info"]["test_batches"] == 9 and set(active[0]["metrics"]["by_phase"]) == {"Charging", "Heating", "Reaction", "Cooling", "Finishing"}
    other = next(m for m in models if not m["active"])
    assert trained.post(f"/api/models/{other['id']}/activate").json()["active"]
    assert trained.delete(f"/api/models/{other['id']}").status_code == 409


def test_predictions(trained):
    c = trained
    whole = c.post("/api/predictions/run", json={"batch_id": "24/0045"}).json()
    assert len(whole["predictions"]) == 3 and not whole["demo"]
    for p in whole["predictions"]:
        assert p["lower"] < p["value"] < p["upper"] and p["mode"] == "batch" and not p["in_training"]
    phase = c.post("/api/predictions/run", json={"batch_id": "24/0045", "phase": "Heating"}).json()
    assert phase["phase"] == "Heating" and phase["predictions"][0]["mode"] == "phase"
    part = c.post("/api/predictions/run", json={"batch_id": "24/0045", "progress": 0.5}).json()
    assert part["phase"] == "Reaction" and part["predictions"][0]["mode"] == "partial"
    assert c.post("/api/predictions/run", json={"batch_id": "24/0001"}).json()["predictions"][0]["in_training"]
    assert len(c.get("/api/predictions/history", params={"batch_id": "24/0045", "target": "moisture"}).json()) == 3


def test_course_says_the_same_as_single_predictions(trained):
    c, bid = trained, "24/0044"
    stored = c.get("/api/predictions/history", params={"batch_id": bid}).json()
    for by, step, points in (("progress", 1, [n / 100 for n in range(1, 99)]), ("phase", 5, ["Charging", "Heating", "Reaction", "Cooling", "Finishing"])):
        course = c.get("/api/predictions/course", params={"batch_id": bid, "by": by, "step": step}).json()["points"]
        assert [p[by] for p in course] == points
        for p in course if by == "phase" else course[::9]:  # the first ones have too few readings
            one = c.post("/api/predictions/run", json={"batch_id": bid, by: p[by], "store": False}).json()
            if "error" in p:
                assert one["detail"] == p["error"] and p["predictions"] == []
                continue
            assert len(p["predictions"]) == 3 and p["phase"] == one["phase"]
            for a, b in zip(p["predictions"], one["predictions"]):
                assert (a["value"], a["lower"], a["upper"]) == pytest.approx((b["value"], b["lower"], b["upper"])) and {a[k] == b[k] for k in ("target", "model_id", "mode", "phase", "progress", "reading_ts", "status", "in_training")} == {True}
    assert "error" in c.get("/api/predictions/course", params={"batch_id": bid, "step": 1}).json()["points"][0]
    assert c.get("/api/predictions/history", params={"batch_id": bid}).json() == stored
    assert c.get("/api/predictions/course", params={"batch_id": "nope"}).status_code == 404


def test_short_list_of_batches(loaded):
    full, brief = (loaded.get("/api/batches", params={"page_size": 5, "brief": b}).json() for b in (False, True))
    left_out = set(full["items"][0]) - set(brief["items"][0])
    assert {"predictions", "quality", "open_anomalies"} <= left_out and [{k: v for k, v in b.items() if k not in left_out} for b in full["items"]] == brief["items"]


def test_live_ingestion(trained):
    c = trained
    start = datetime.now() - timedelta(hours=2)
    df, _ = history(1, first=300, end=start + timedelta(hours=6))
    sensors = ["temperature", "pressure", "agitator_speed", "flow_rate", "inline_ph", "viscosity", "humidity"]

    def send(rows):
        return c.post("/api/sensors/readings", json={"readings": [{"batch_id": "LIVE-1", "timestamp": r.timestamp.isoformat(), "phase": r.phase, "values": {s: None if pd.isna(getattr(r, s)) else getattr(r, s) for s in sensors} | {"unknown": 1}} for r in rows]})
    rows = list(df.itertuples())
    first = send(rows[:1]).json()
    assert first["accepted"] == 1 and first["ignored_sensors"] == ["unknown"] and first["batches"][0]["prediction_note"]
    second = send(rows[1:5]).json()
    assert len(second["batches"][0]["predictions"]) == 3 and second["batches"][0]["predictions"][0]["trigger"] == "auto"
    again = send(rows[:2])  # a gateway repeats a request whose answer was lost
    assert again.status_code == 200 and (again.json()["accepted"], again.json()["already_stored"], again.json()["rejected"]) == (0, 2, 0)
    assert len(again.json()["batches"][0]["predictions"]) == 3 and again.json()["batches"][0]["new_anomalies"] == []
    hot = rows[5]._replace(temperature=999.0)
    assert any(a["method"] == "range_check" for a in send([hot]).json()["batches"][0]["new_anomalies"])
    live = c.get("/api/predictions/live").json()
    assert [b["batch_id"] for b in live["batches"]] == ["LIVE-1"] and live["has_models"]
    assert live["batches"][0]["suspect"] == ["Temperature"]  # shown as a warning next to the prediction
    assert c.post("/api/predictions/run", json={"batch_id": "LIVE-1", "save": False}).status_code == 422  # unknown option
    assert len(c.get("/api/predictions/history", params={"batch_id": "LIVE-1", "target": "moisture"}).json()) == 2
    future = {"batch_id": "LIVE-1", "timestamp": (datetime.now() + timedelta(days=2)).isoformat(), "values": {"temperature": 50}}
    assert c.post("/api/sensors/readings", json={"readings": [future]}).status_code == 422
    assert c.post("/api/batches/LIVE-1/quality", json={"moisture": 500}).status_code == 422
    done = c.post("/api/batches/LIVE-1/quality", json={"moisture": 11.2}).json()
    assert done["status"] == "completed"
    assert send(rows[6:7]).status_code == 422  # closed batches take no more live readings
    assert send(rows[:1]).json()["already_stored"] == 1  # a repeated one is still no error
    avp = c.get("/api/analysis/actual-vs-predicted", params={"target": "moisture", "source": "live"}).json()
    assert avp["metrics"]["n"] >= 1 and avp["points"][-1]["actual"] == 11.2


def test_analysis_and_explanations(trained):
    c = trained
    for t in ("final_ph", "specific_gravity", "moisture"):
        d = c.get("/api/analysis/actual-vs-predicted", params={"target": t}).json()
        assert d["metrics"]["n"] == 9 and all(k in d["metrics"] for k in ("mae", "rmse", "r2")) and len(d["points"]) == 9
        g = c.get("/api/explain/global", params={"target": t}).json()
        assert g["features"][0]["importance"] > 0 and g["sensors"]
        e = c.get("/api/explain/batch", params={"batch_id": "24/0045", "target": t, "limit": 5}).json()
        assert abs(e["base_value"] + sum(x["contribution"] for x in e["contributions"]) + e["other"] - e["prediction"]) < 1e-6
    assert len(c.get("/api/explain/across-targets").json()["targets"]) == 3


def test_anomalies(trained):
    c = trained
    r = c.post("/api/anomalies/detect", json={}).json()
    assert r["baseline_batches"] >= 45
    d = c.get("/api/anomalies").json()
    assert d["total"] > 0
    a = d["items"][0]
    assert all(a[k] is not None for k in ("batch_id", "timestamp", "variable", "value", "severity", "explanation")) and "baseline" in a
    assert c.patch(f"/api/anomalies/{a['id']}", json={"acknowledged": True}).json()["acknowledged"]
    c.post("/api/anomalies/detect", json={"batch_id": a["batch_id"]})
    assert c.get("/api/anomalies", params={"acknowledged": True}).json()["total"] == 1  # survives a new run
    ch = c.get("/api/anomalies/control-chart", params={"batch_id": "24/0045", "sensor": "temperature"}).json()
    assert len(ch["value"]) == len(ch["center"]) == 54


def test_reports(trained):
    c = trained
    for body in ({"kind": "quality", "format": "xlsx"}, {"kind": "batch", "batch_id": "24/0045", "format": "html"}, {"kind": "anomalies", "format": "csv"}, {"kind": "models", "format": "html"}):
        r = c.post("/api/reports", json=body)
        assert r.status_code == 201, r.text
        assert len(c.get(f"/api/reports/{r.json()['id']}/file").content) > 200
    assert c.post("/api/reports", json={"kind": "batch", "batch_id": "nope"}).status_code == 409


def test_settings_and_scopes(trained):
    c = trained
    s = c.get("/api/settings").json()
    cfg = s["config"]
    cfg["targets"]["color"] = {"label": "Color", "valid_min": 0, "valid_max": 10}
    assert "color" in c.put("/api/settings/config", json=cfg).json()["config"]["targets"]
    cfg["targets"]["temperature"] = cfg["targets"].pop("color")
    assert c.put("/api/settings/config", json=cfg).status_code == 422  # a sensor cannot also be a target
    c.post("/api/settings/reset")
    assert c.get("/api/dashboard/summary").json()["batches"]["total"] == 46
    demo = c.get("/api/dashboard/summary", params={"scope": "demo"}).json()
    assert demo["demo"] and demo["batches"]["total"] == 0 and not demo["models"]  # production models never serve demo data or the reverse


def test_text_from_files_is_neutralised(client):
    evil = pd.DataFrame({"Batch ID": ["<script>alert(1)</script>"], "Timestamp": ["2025-01-01"], "Product": ["=cmd()"], "Temperature": [20], "Moisture": [11]})
    d = upload(client, "evil.csv", evil)
    client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]})
    r = client.post("/api/reports", json={"kind": "batch", "batch_id": "<script>alert(1)</script>", "format": "html"}).json()
    f = client.get(f"/api/reports/{r['id']}/file")
    assert "<script>" not in f.text and "default-src 'none'" in f.headers["content-security-policy"]
    x = client.post("/api/reports", json={"kind": "quality", "format": "csv"}).json()
    assert "'=cmd()" in client.get(f"/api/reports/{x['id']}/file").text
    client.delete(f"/api/datasets/{d['id']}", params={"remove_batches": True})


def test_no_way_to_write_to_the_plant(client):
    banned = re.compile(r"^\s*(?:import|from)\s+(pymodbus|opcua|asyncua|snap7|pycomm3|pylogix|paho|minimalmodbus)", re.M)
    assert not [p for p in (ROOT / "backend").rglob("*.py") if banned.search(p.read_text(encoding="utf-8"))]
    paths = client.get("/openapi.json").json()["paths"]
    assert not [p for p in paths if re.search(r"setpoint|actuat|command|plc|dcs|write", p, re.I)]


def test_demo_mode(client):
    from backend.database.session import SessionLocal, load_config
    from backend.demo.simulator import load_demo, tick
    with SessionLocal() as db:
        load_demo(db, load_config(db), 40)
    d = client.get("/api/batches", params={"scope": "demo", "page_size": 100}).json()
    assert d["total"] == 43 and all(b["demo"] and b["batch_id"].startswith("DEMO-") for b in d["items"])
    before = {b["batch_id"]: b["n_readings"] for b in d["items"] if b["status"] == "running"}
    assert tick() == 3
    after = {b["batch_id"]: b["n_readings"] for b in client.get("/api/batches", params={"scope": "demo", "status": "running"}).json()["items"]}
    assert all(after[k] == n + 1 for k, n in before.items())
    assert client.post("/api/predictions/run", params={"scope": "demo"}, json={"batch_id": "DEMO-0001"}).status_code == 409  # no demo model: production models are not used
    client.delete("/api/demo")
    assert client.get("/api/batches", params={"scope": "demo"}).json()["total"] == 0


def test_api_documentation_works_offline(client):
    page = client.get("/docs")
    assert page.status_code == 200 and "https://" not in page.text
    for asset in ("swagger-ui-bundle.js", "swagger-ui.css", "favicon.svg"):
        assert f"/static/docs/{asset}" in page.text and client.get(f"/static/docs/{asset}").status_code == 200
    assert "/api/sensors/readings" in client.get("/openapi.json").json()["paths"]
