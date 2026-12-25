"""What the live pages rely on: notifications, their settings, automatic predictions and odd input that must not break the reports."""
import io
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import openpyxl
import pandas as pd
import pytest

from backend.database.models import Anomaly, Batch
from backend.database.session import SessionLocal

BASE = {"temperature": 50.0, "pressure": 2.0}


def send(client, batch, ts, **values):
    r = client.post("/api/sensors/readings", json={"readings": [{"batch_id": batch, "timestamp": ts.isoformat(), "phase": "Reaction", "values": BASE | values}]})
    assert r.status_code == 201, r.text
    return r.json()["batches"][0]


def notes(client):
    r = client.get("/api/anomalies/notifications", params={"scope": "production"}).json()
    return r["serious_open"], [(i["batch_id"], i["variable"], i["severity"]) for i in r["items"]]


@pytest.fixture
def live(client):
    before = client.get("/api/settings").json()["live"]
    yield client
    client.put("/api/settings/live", json=before)


def test_live_settings(live):
    assert live.get("/api/settings").json()["live"] == {"refresh_seconds": 5, "notify_severity": "high"}
    assert live.put("/api/settings/live", json={"refresh_seconds": 2, "notify_severity": "critical"}).json() == {"refresh_seconds": 2, "notify_severity": "critical"}
    assert live.get("/api/settings").json()["live"]["refresh_seconds"] == 2
    for bad in ({"refresh_seconds": 0, "notify_severity": "all"}, {"refresh_seconds": 5, "notify_severity": "loud"}, {"refresh_seconds": 5}):
        assert live.put("/api/settings/live", json=bad).status_code == 422
    assert live.get("/api/settings").json()["live"]["refresh_seconds"] == 2


def test_notifications(live):
    start = datetime.now().replace(microsecond=0) - timedelta(minutes=30)
    serious, items = notes(live)
    assert not [i for i in items if i[0] == "NOTE-1"]
    send(live, "NOTE-1", start)
    assert notes(live) == (serious, items)  # a normal reading is no news
    b = send(live, "NOTE-1", start + timedelta(minutes=5), temperature=900.0)
    assert [(a["variable"], a["severity"], a["value"]) for a in b["new_anomalies"]] == [("temperature", "critical", 900.0)]
    assert notes(live) == (serious + 1, [("NOTE-1", "temperature", "critical"), *items])
    b = send(live, "NOTE-1", start + timedelta(minutes=10), temperature=905.0)
    assert notes(live)[0] == serious + 1  # the same event goes on, so it is not announced again

    for choice, shown in (("off", False), ("critical", True), ("all", True)):
        live.put("/api/settings/live", json={"refresh_seconds": 5, "notify_severity": choice})
        assert (("NOTE-1", "temperature", "critical") in notes(live)[1]) == shown
    with SessionLocal() as db:  # after 15 minutes it is no longer news, but it stays open
        a = db.query(Anomaly).join(Batch, Anomaly.batch_pk == Batch.id).filter(Batch.batch_id == "NOTE-1").one()
        a.created_at, number = datetime.now() - timedelta(minutes=16), a.id
        db.commit()
    assert notes(live) == (serious + 1, items)
    assert live.patch(f"/api/anomalies/{number}", json={"acknowledged": True}).json()["acknowledged"]
    assert notes(live) == (serious, items)


def test_finished_batches_are_no_news(live):
    start = datetime.now().replace(microsecond=0) - timedelta(minutes=30)
    before = notes(live)
    send(live, "NOTE-2", start, temperature=900.0)
    assert notes(live)[0] == before[0] + 1
    assert live.patch("/api/batches/NOTE-2", params={"scope": "production"}, json={"status": "completed"}).json()["status"] == "completed"
    assert notes(live) == before


def test_times_with_an_offset_become_plant_time(client):
    start = datetime.now().replace(microsecond=0) - timedelta(minutes=30)
    aware = start.astimezone(timezone(timedelta(hours=-7)))
    r = client.post("/api/batches", json={"batch_id": " NEW\n1 ", "product": "P\x07", "start_time": aware.isoformat()})
    assert r.status_code == 201 and (r.json()["batch_id"], r.json()["product"], r.json()["start_time"]) == ("NEW 1", "P", start.isoformat())
    assert client.post("/api/batches", json={"batch_id": "NEW 1"}).status_code == 409
    for bad in ({"batch_id": " \t"}, {"batch_id": "x" * 81}, {"batch_id": "Y", "start_time": "1970-01-01T00:00:00Z"}, {"batch_id": "Y", "start_time": "0001-01-01T00:00:00+14:00"}):
        assert client.post("/api/batches", json=bad).status_code == 422
    send(client, "NEW 1", start, temperature=900.0)
    recent, none = (client.get("/api/anomalies", params={"scope": "production", "search": "NEW 1", "since": (aware + timedelta(minutes=m)).isoformat()}).json()["total"] for m in (0, 1))
    assert (recent, none) == (1, 0)


@pytest.mark.parametrize("fmt", ["pdf", "xlsx", "csv", "html"])
def test_reports_survive_odd_names(client, fmt):
    """Batch names come from outside: control characters, markup, formulas, other scripts and very long words."""
    name = "=1+1 <b>&amp;\u202e批次-ü " + "W" * 40
    r = client.post("/api/sensors/readings", json={"readings": [{"batch_id": "\x00" + name + "\x0b", "product": "<script>alert(1)</script>", "timestamp": "2025-05-05T06:00:00", "values": BASE}]})
    if r.status_code == 201:
        assert r.json()["batches"][0]["batch_id"] == name
        assert client.post(f"/api/batches/{quote(name, safe='')}/quality?scope=production", json={"moisture": 11.0}).status_code == 200
    for body in ({"kind": "batch", "batch_id": name}, {"kind": "quality"}):
        made = client.post("/api/reports", params={"scope": "production"}, json=body | {"format": fmt})
        assert made.status_code == 201, made.text
        file = client.get(f"/api/reports/{made.json()['id']}/file")
        assert file.status_code == 200 and len(file.content) > 200
        if fmt == "xlsx":
            cells = [c.value for ws in openpyxl.load_workbook(io.BytesIO(file.content)) for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
            assert not [c for c in cells if c.startswith("=")] and any("批次" in c for c in cells)
        if fmt == "html":
            assert "<script>" not in file.text and "&lt;script&gt;" in file.text


def test_dates_far_away_are_reported(client):
    df = pd.DataFrame({"Batch ID": ["FAR"] * 6, "Temperature": range(6),
                       "Timestamp": ["0001-01-01", "1985-05-05", "9999-12-31T23:59:59Z", "2025-05-05 06:00:00.123456789", "2025-05-05 07:00", "nonsense"]})
    d = client.post("/api/datasets/upload", files={"file": ("far.csv", df.to_csv(index=False).encode())}).json()
    s = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]}).json()["summary"]
    assert s["rows_accepted"] == 2 and {k: s["issue_counts"][k] for k in ("timestamp is before 1990", "timestamp is in the future", "missing or invalid timestamp")} == {
        "timestamp is before 1990": 1, "timestamp is in the future": 1, "missing or invalid timestamp": 2}
