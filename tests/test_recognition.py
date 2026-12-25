"""Batches that arrive without a batch ID, the mock sensor feed, and readings that arrive in parallel."""
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pandas as pd
import pytest

from backend.demo.generator import make_batch
from simulate import simulate

SENSORS = ["temperature", "pressure", "agitator_speed", "flow_rate", "inline_ph", "viscosity", "humidity"]
DAY = datetime(2025, 6, 2, 6)


def reading(line, ts, phase=None, temperature=50.0, **more):
    return {"line": line, "timestamp": ts.isoformat(), "phase": phase, "values": {"temperature": temperature}} | more


def send(client, *readings, ok=201):
    r = client.post("/api/sensors/readings", json={"readings": list(readings)})
    assert r.status_code == ok, r.text
    return r.json()


def batches(client, line):
    items = client.get("/api/batches", params={"search": f"AUTO-{line}-", "page_size": 100, "desc": False}).json()["items"]
    return [(b["batch_id"], b["n_readings"], b["status"]) for b in items]


def minutes(n):
    return DAY + timedelta(minutes=n)


def test_new_batch_when_the_process_returns_to_the_first_phase(client):
    first = send(client, reading("P1", minutes(0), "Charging"), reading("P1", minutes(5), "Heating"))["batches"][0]
    assert first["batch_id"] == "AUTO-P1-20250602-060000" and first["line"] == "P1" and first["phase"] == "Heating"
    assert send(client, reading("P1", minutes(10), "Reaction"))["batches"][0]["batch_id"] == first["batch_id"]
    send(client, reading("P1", minutes(12), "Charging"))  # only two minutes later, but the process started again
    assert batches(client, "P1") == [("AUTO-P1-20250602-060000", 3, "completed"), ("AUTO-P1-20250602-061200", 1, "running")]


def test_new_batch_after_a_long_pause(client):
    send(client, *(reading("P2", minutes(n)) for n in (0, 5, 10, 100, 105)))  # 90 minutes stay one batch, the limit is 120
    send(client, *(reading("P2", minutes(n)) for n in (240, 245)))
    assert [n for _, n, _ in batches(client, "P2")] == [5, 2]


def test_a_later_phase_continues_after_a_pause(client):
    send(client, reading("P3", minutes(0), "Charging"), reading("P3", minutes(20), "Heating"), reading("P3", minutes(200), "Reaction"))
    assert [n for _, n, _ in batches(client, "P3")] == [3]


def test_new_batch_when_the_product_changes(client):
    send(client, reading("P4", minutes(0), product="A"), reading("P4", minutes(5), product="A"), reading("P4", minutes(10), product="B"))
    assert [n for _, n, _ in batches(client, "P4")] == [2, 1]


def test_late_readings_join_the_right_batch(client):
    send(client, *(reading("P5", minutes(n), "Charging") for n in (10, 15, 20)))
    send(client, *(reading("P5", minutes(n), "Charging") for n in (300, 305)))
    late = send(client, reading("P5", minutes(12), "Charging"), reading("P5", minutes(310), "Heating"))
    assert [b["batch_id"] for b in late["batches"]] == ["AUTO-P5-20250602-110000"] and late["accepted"] == 1
    # The other reading belongs to the first batch. That one is finished, so its data and predictions stay as they are.
    assert [(i["row"], i["value"], i["reason"]) for i in late["issues"]] == [(0, "AUTO-P5-20250602-061000", "batch is already completed")]
    assert [n for _, n, _ in batches(client, "P5")] == [3, 3]


def test_a_late_first_reading_of_a_running_batch(client):
    one = send(client, reading("P6", minutes(10), "Charging"))["batches"][0]["batch_id"]
    two = send(client, reading("P6", minutes(5), "Charging"))["batches"][0]["batch_id"]
    assert one == two and batches(client, "P6")[0][1] == 2


def test_lines_are_independent_and_repeats_are_harmless(client):
    data = [reading(line, minutes(n + shift), "Charging" if n < 10 else "Heating") for n in range(0, 30, 5) for line, shift in (("L1", 0), ("L2", 2))]
    send(client, *data)
    before = batches(client, "L1"), batches(client, "L2")
    assert [n for _, n, _ in before[0] + before[1]] == [6, 6]
    r = client.post("/api/sensors/readings", json={"readings": data})
    assert r.status_code == 200 and (r.json()["accepted"], r.json()["already_stored"], r.json()["rejected"]) == (0, len(data), 0)  # the same data again changes nothing
    assert (batches(client, "L1"), batches(client, "L2")) == before


def plant_file(n=3, line="Reactor 7"):
    """An export without batch IDs: n batches, one after the other, 40 minutes apart."""
    frames, start = [], DAY + timedelta(days=30)
    for i in range(n):
        df, _ = make_batch(900 + i, start)
        frames.append(df.drop(columns=["batch_id", "product"]).assign(line=line))
        start = df.timestamp.iloc[-1].to_pydatetime() + timedelta(minutes=40)
    return pd.concat(frames, ignore_index=True)


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_files_without_batch_ids(client, kind):
    df, buffer = plant_file(line=f"R {kind}"), io.BytesIO()
    df.to_csv(buffer, index=False) if kind == "csv" else df.to_excel(buffer, index=False)
    d = client.post("/api/datasets/upload", files={"file": (f"export.{kind}", buffer.getvalue())}).json()
    assert d["mapping"]["batch_id"] is None and d["mapping"]["line"] == "line" and len(d["mapping"]["sensors"]) == 7
    for added in (162, 0):  # the second time every reading is already stored
        r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]}).json()
        assert r["status"] == "processed" and r["summary"]["readings_added"] == added and r["summary"]["issue_counts"].get("reading already stored", 0) == 162 - added
        assert client.get(f"/api/datasets/{d['id']}").json()["summary"]["readings_added"] == 162  # the record of the real import stays
        assert len(batches(client, f"R-{kind}")) == 3 and all(n == 54 and s == "completed" for _, n, s in batches(client, f"R-{kind}"))
    first = client.get(f"/api/batches/{batches(client, f'R-{kind}')[0][0]}").json()
    assert first["line"] == f"R {kind}" and [p["n_readings"] for p in first["phases"]] == [6, 10, 18, 12, 8]


def test_parallel_readings_of_one_batch(client):
    """Several gateways send parts of the same new batch at once: every reading and every anomaly is stored exactly once."""
    df, _ = make_batch(950, datetime(2025, 9, 1, 6), "overshoot")
    df.loc[30, "temperature"] = 900.0
    parts = [df.iloc[i::9] for i in range(9)]

    def post(part):
        rows = [{"batch_id": "PARALLEL-1", "timestamp": r.timestamp.isoformat(), "phase": r.phase, "values": {s: None if pd.isna(getattr(r, s)) else getattr(r, s) for s in SENSORS}} for r in part.itertuples()]
        return client.post("/api/sensors/readings", json={"readings": rows}).status_code
    with ThreadPoolExecutor(9) as pool:
        assert set(pool.map(post, parts)) == {201}
    b = client.get("/api/batches/PARALLEL-1").json()
    assert b["n_readings"] == 54 and [p["n_readings"] for p in b["phases"]] == [6, 10, 18, 12, 8]
    found = client.get("/api/anomalies", params={"search": "PARALLEL-1", "page_size": 100}).json()["items"]
    keys = [(a["variable"], a["method"], a["timestamp"]) for a in found]
    assert ("temperature", "range_check", df.timestamp[30].isoformat()) in keys and len(keys) == len(set(keys))


def test_mock_sensor_feed(client):
    """simulate.py over the real endpoints: batches are recognised, closed with lab results and kept apart from production data."""
    lines, before = [], client.get("/api/batches", params={"scope": "production"}).json()["total"]
    for i in range(16):  # finished normal batches, so that the anomaly detection knows what is usual
        df, lab = make_batch(700 + i, DAY + timedelta(hours=6 * i), "none")
        rows = [{"batch_id": f"USUAL-{i}", "timestamp": r.timestamp.isoformat(), "phase": r.phase, "values": {s: None if pd.isna(getattr(r, s)) else getattr(r, s) for s in SENSORS}} for r in df.itertuples()]
        assert client.post("/api/sensors/readings?scope=demo", json={"readings": rows}).status_code == 201
        assert client.post(f"/api/batches/USUAL-{i}/quality?scope=demo", json=lab).status_code == 200

    def call(method, path, body=None):
        r = client.request(method, path, json=body)
        assert r.status_code < 400, r.text
        return r.json()
    made = simulate(call, lines=2, batches=2, interval=0, fault="stuck", seed=5, say=lines.append, wait=lambda _: None)
    assert len(set(made)) == 4 and all(m.startswith(("AUTO-SIM-1-", "AUTO-SIM-2-")) for m in made)
    again = simulate(call, lines=1, batches=1, interval=0, fault="none", seed=6, say=lines.append, wait=lambda _: None)
    assert again[0] not in made  # a second run carries on after the first
    named = simulate(call, lines=1, batches=1, interval=0, with_ids=True, lab=False, seed=7, say=lines.append, wait=lambda _: None)
    items = {b["batch_id"]: b for b in client.get("/api/batches", params={"scope": "demo", "page_size": 100}).json()["items"] if "SIM-" in b["batch_id"]}
    assert set(items) == {*made, *again, *named}
    for bid in (*made, *again):
        assert items[bid]["n_readings"] == 54 and items[bid]["status"] == "completed" and len(items[bid]["quality"]) == 3 and items[bid]["demo"]
    assert items[named[0]]["status"] == "running" and named[0].startswith("SIM-1-") and not items[named[0]]["quality"]
    assert client.get("/api/batches", params={"scope": "production"}).json()["total"] == before
    assert any("finished. Simulated lab results" in x for x in lines)
    assert sum(x.strip().startswith("critical: Temperature") for x in lines) >= 4  # the sensor that is stuck at 0 degrees, once per batch
    client.delete("/api/demo")
