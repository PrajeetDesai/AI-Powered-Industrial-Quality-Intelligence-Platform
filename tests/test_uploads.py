"""Uploaded files: what is accepted, how it is read, and that nothing is imported twice or changed."""
import base64
import hashlib
import io
import os
import sqlite3
import subprocess
import sys
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from backend.core import config
from backend.demo.generator import make_batch
from backend.ingestion import reader
from backend.ingestion.reader import IngestionError, read_table

ROOT = Path(__file__).resolve().parents[1]
# A real workbook in the old .xls format, compressed: sheets Data and Notes, a text and a number as batch ID, Excel dates, empty cells
OLD_XLS = ("eNrtWF1IVEEU/uburu6aq7ubVprIIqRlSkgPRqGrsqlBayZBPwR11Qst6rqt20O9ZNk+BkFP/bwIBvViRdAPJeRTPQRGPQRBoAW9+BQUBKm3M+fe618KLqhg3O8yZ86cmTNn7syZM3Pv+zH/+ODjwg"
           "ksQi0cmNE9yJgnE5Q8VsEHqtd1yVq5m5JuY0PB46aFzHDhpfddplxDud4TUPDIOUoU+ErpNOJo6Y1pwXVEA49BFXIMNcJJvqfgLqUcFPC4Akw7mG5m+pDbvmJax5LrTGuo7bg4hbFQS/k+049PKCVc"
           "l0NU4BnrfGZJFfLxVvrx5RvCaOtCfSKqdm+wimJnNoZAS9qkxbSELOfjnty0JwmVkUhlOBxsbt4fiYwjjxZ9CL/0IPDT2t2vg7Z8feUCJP+9UJ65jNxNS7lYflNxAv3Qzwrp0ilko94pa5wIq0k1BS"
           "+iHMtdtJWTWt8U6nmvu4y43aAmO84FD4UpvB+L9mh9SbUnvol4rSdO3pO8kNCoUWM0pnYH482kd+RweE9VdZY8EDiA+BYEEC9vq2yinchl3s+by0emph78+BBpbw2dYUk/HxrG0bJDvgF0XJEapJwD"
           "Y/wWLWeN3Uyvcq/bmS9kmkevQnlpa77JNA5wm2tcW0p29jI+hsrm8TuJT00efV6c+hbaRfxw08SlvOFPoUGU0FHXSfryGUCFqBC3b0m8CFm5MIPQF6YF/wQkt+Izx66b52cuppHFrJ+pUZKzI2ZLij"
           "lXRslBJYfZl1iiL8F9ydkZwTYeawDVnq3CjwNlsuZPluxDaivc90JtZVbboRihMICiN+eL7rd9r5M6jkUWR1DMMj8K+13U9g5besKWJtlSrRLAU9ktheA5rJ6fYFk/mcNG8xOeMyw1ZzZs2LBhw4YN"
           "G2sAwddCmFc943tAXs0yzf8605Rm7N8k/y3a0EtPkj4mDyJGeQIX0/KfLXAJqy+xQh3rf6HEcbKeQBfaeRxdafsvXa3F/PdZsaJv9bZQuvZn0hnnGtv/C3wCE58=")


def upload(client, name, data, ok=201):
    r = client.post("/api/datasets/upload", files={"file": (name, data)})
    assert r.status_code == ok, r.text
    return r.json()


def process(client, d, ok=200, **mapping):
    r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"] | mapping})
    assert r.status_code == ok, r.text
    return r.json()


def excel(df, **sheets):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer) as w:
        for name, t in ({"Data": df} | sheets).items():
            t.to_excel(w, sheet_name=name, index=False)
    return buffer.getvalue()


def zipped(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "."), data)
    return buffer.getvalue()


SMALL = pd.DataFrame({"Batch ID": ["A"], "Moisture": [10.5]})


@pytest.mark.parametrize("name,data,reason", [
    ("a.csv", b"", "empty"), ("a.csv", b"  \n ", "empty"), ("a.csv", excel(SMALL), "Excel workbook with the ending .csv"), ("a.csv", b"\x00\x01\x02binary", "not a text file"),
    ("a.xlsx", b"Batch ID,pH\nA,7\n", "not an Excel workbook"), ("a.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 600, "password-protected"), ("a.xlsx", zipped(x__txt=b"hello"), "ZIP archive"),
    ("a.xls", b"Batch ID\tpH\nA\t7\n", "not an .xls workbook"), ("a.xls", excel(SMALL), "Rename it to .xlsx"), ("a.exe", b"MZ", "Unsupported file type"), ("a", b"x", "Unsupported file type"),
    ("a.csv", b"Batch ID,pH\n", "no data rows"), ("a.csv", b"\xff\xfe", "no data rows|could not be read|empty")])
def test_files_that_are_refused(client, name, data, reason):
    before = {p.name for p in config.UPLOAD_DIR.iterdir()}
    detail = upload(client, name, data, 422)["detail"]
    assert any(r in detail for r in reason.split("|")), detail
    assert {p.name for p in config.UPLOAD_DIR.iterdir()} == before  # a refused file is not kept


def test_size_limits(monkeypatch):
    bomb = zipped(**{"[Content_Types]__xml": b"<x/>", "xl/worksheets/sheet1__xml": b"0" * 3_000_000})
    assert len(bomb) < 10_000
    monkeypatch.setattr(reader, "MAX_UPLOAD_MB", 0.1)
    with pytest.raises(IngestionError, match="unpacks to more than"):
        read_table(bomb, ".xlsx")
    monkeypatch.setattr(reader, "MAX_ROWS", 3)
    with pytest.raises(IngestionError, match="The limit is 3 rows"):
        read_table(b"a,b\n1,2\n1,2\n1,2\n1,2\n", ".csv")


def test_too_large_file_is_refused(client, monkeypatch):
    from backend.api import datasets
    monkeypatch.setattr(datasets, "MAX_UPLOAD_MB", 0)
    assert client.post("/api/datasets/upload", files={"file": ("a.csv", b"a,b\n1,2\n")}).status_code == 413


def test_values_are_read_exactly():
    ids = ["000123", "24E01", "1207.0", "1e5", "TRUE", "NaN-7"]
    df = read_table(("Note,Batch ID,pH\n" + "".join(f"x,{i},7.10\n" for i in ids)).encode(), ".csv")
    assert df["Batch ID"].tolist() == ids  # not turned into numbers, whatever column they are in
    german = read_table("Charge;Dichte;Menge;Text\n007;1,052;1.250,5;a,b\n008;1,049;980,0;c\n".encode("cp1252"), ".csv")
    assert german.Charge.tolist() == ["007", "008"] and german.Dichte.astype(float).tolist() == [1.052, 1.049] and german.Menge.astype(float).tolist() == [1250.5, 980.0]
    assert german.Text.tolist() == ["a,b", "c"]
    for enc in ("utf-16", "utf-8-sig", "cp1252"):
        t = read_table("Batch ID\tTemperature (°C)\nä1\t20.5\n".encode(enc), ".csv")
        assert t.columns[1] == "Temperature (°C)" and t["Batch ID"][0] == "ä1"


def test_old_and_macro_workbooks(client):
    """Genuine .xls and .xlsm files are read like .xlsx."""
    with zipfile.ZipFile(io.BytesIO(excel(pd.DataFrame({"Batch ID": ["MAC/17", "MAC/17", 90119], "Timestamp": pd.to_datetime(["2025-03-01 06:00", "2025-03-01 06:05", "2025-03-01 12:00"]),
                                                        "Temperature": [25.1, None, 25.4], "Final pH": [7.02, None, 6.98]})))) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(b"openxmlformats-officedocument.spreadsheetml.sheet.main", b"ms-excel.sheet.macroEnabled.main")
    macro = io.BytesIO()
    with zipfile.ZipFile(macro, "w") as m:
        for name, data in parts.items():
            m.writestr(name, data)
    assert b"macroEnabled" in parts["[Content_Types].xml"]
    for name, data, ids in (("old.xls", zlib.decompress(base64.b64decode(OLD_XLS)), ["OLD/17", "90118"]), ("macro.xlsm", macro.getvalue(), ["MAC/17", "90119"])):
        d = upload(client, name, data)
        assert d["preview"]["rows"] == 3 and d["mapping"]["targets"]["final_ph"] == "Final pH"
        s = process(client, d)["summary"]
        assert (s["batches_created"], s["readings_added"], s["measurements"]) == (2, 2, 2), (name, s)  # the row without any value holds nothing to store
        first, second = (client.get(f"/api/batches/{i}").json() for i in ids)
        assert first["start_time"] == "2025-03-01T06:00:00" and second["start_time"] == "2025-03-01T12:00:00"
        assert [q["value"] for q in first["quality"] + second["quality"]] == [7.02, 6.98]
        assert client.get(f"/api/datasets/{d['id']}/original").content == data


def test_excel_sheets_and_blank_rows(client):
    df = pd.DataFrame({"Batch ID": ["S-1", None, "S-2"], "Moisture": [10.5, None, "wet"]})
    d = upload(client, "two.xlsx", excel(df, Other=SMALL))
    assert d["preview"]["sheets"] == ["Data", "Other"] and d["preview"]["rows"] == 2
    r = process(client, d)
    assert r["summary"]["measurements"] == 1 and [(i["row"], i["reason"]) for i in r["issues"]] == [(4, "not a number")]  # the row number of the workbook


@pytest.mark.parametrize("ext", ["csv", "xlsx"])
def test_original_file_stays_untouched_and_nothing_is_imported_twice(client, ext):
    readings, lab = make_batch(700 if ext == "csv" else 701, datetime(2025, 4, 1, 6))
    readings["batch_id"] = f"KEEP-{ext}"
    readings["Final pH"] = lab["final_ph"]
    data = readings.to_csv(index=False).encode() if ext == "csv" else excel(readings)
    d = upload(client, f"keep.{ext}", data)
    stored = next(config.UPLOAD_DIR.glob(f"{d['id']:05d}_*"))
    first = process(client, d)["summary"]
    assert (first["batches_created"], first["readings_added"], first["measurements"]) == (1, 54, 1)
    twin = upload(client, f"renamed.{ext}", data)
    assert twin["duplicate_of"]["id"] == d["id"]
    again = process(client, twin)
    assert again["summary"]["readings_added"] == 0 and again["summary"]["issue_counts"]["reading already stored"] == 54
    assert again["status"] == "processed" and again["summary"]["batches_changed"] == 0
    kept = {x["id"]: x["batches_kept"] for x in client.get("/api/datasets").json()}
    assert kept[d["id"]] == 1 and kept[twin["id"]] == 0
    b = client.get(f"/api/batches/KEEP-{ext}").json()
    assert b["n_readings"] == 54 and len(b["quality"]) == 1 and b["status"] == "completed"
    raw = client.get(f"/api/datasets/{d['id']}/original").content
    assert raw == data and hashlib.sha256(stored.read_bytes()).hexdigest() == d["sha256"] == hashlib.sha256(data).hexdigest()


def test_a_repeated_import_keeps_its_record_until_something_changes(client):
    readings, lab = make_batch(702, datetime(2025, 4, 2, 6))
    d = upload(client, "both.csv", readings.assign(batch_id="AGAIN", **{"Final pH": lab["final_ph"]}).to_csv(index=False).encode())

    def record():
        return client.get(f"/api/datasets/{d['id']}").json()["summary"]
    assert d["mapping"]["targets"]["final_ph"] == "Final pH"
    first = process(client, d, targets={})  # the lab column was overlooked
    assert (first["summary"]["readings_added"], first["summary"]["measurements"]) == (54, 0)
    added = process(client, d)
    assert added["status"] == "processed" and (added["summary"]["readings_added"], added["summary"]["measurements"], added["summary"]["batches_changed"]) == (0, 1, 1)
    assert record() == added["summary"] and len(client.get("/api/batches/AGAIN").json()["quality"]) == 1
    same = process(client, d)
    assert same["status"] == "processed" and same["summary"]["batches_changed"] == 0 and record() == added["summary"]
    wrong = process(client, d, timestamp="phase", phase=None)
    assert wrong["status"] == "failed" and record() == added["summary"]  # a failed attempt does not hide what is stored


def test_data_versions_follow_the_training_data(client):
    def versions():
        return client.get("/api/datasets/versions").json()
    d = upload(client, "lab.csv", b"Batch ID,Moisture\nKEEP-csv,10.5\n")
    n = len(versions())
    process(client, d)
    first_seen = client.get("/api/batches/KEEP-csv").json()["quality"]
    assert len(versions()) == n + 1 and versions()[0]["source"] == "Import of lab.csv" and versions()[0]["measurements"]["moisture"] == 1
    process(client, d)
    assert len(versions()) == n + 1  # the same results again are not a new state of the data
    process(client, upload(client, "corrected.csv", b"Batch ID,Moisture\nKEEP-csv,11.5\n"))
    now = client.get("/api/batches/KEEP-csv").json()["quality"]
    assert len(versions()) == n + 2 and versions()[0]["fingerprint"] != versions()[1]["fingerprint"]
    old, new = (next(q for q in x if q["target"] == "moisture") for x in (first_seen, now))
    assert (old["value"], new["value"]) == (10.5, 11.5) and new["measured_at"] == old["measured_at"]  # a correction does not make earlier predictions look late


def test_mapping_problems_are_explained(client):
    d = upload(client, "m.csv", b"Code,When,T\nA,2025-01-01,20\n")
    empty = {"batch_id": None, "timestamp": None, "phase": None, "product": None, "line": None, "sensors": {}, "targets": {}, "phase_map": {}, "dayfirst": False}
    for change, reason in (({}, "Batch ID"), ({"batch_id": "Code"}, "at least one sensor"), ({"batch_id": "Code", "sensors": {"temperature": "T"}}, "Timestamp"), ({"batch_id": "Code", "timestamp": "When", "sensors": {"nope": "T"}}, "Unknown sensors"),
                           ({"batch_id": "Code", "timestamp": "Nope", "sensors": {"temperature": "T"}}, "not in the file"), ({"batch_id": "Code", "timestamp": "Code", "sensors": {"temperature": "T"}}, "more than once")):
        r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": empty | change})
        assert r.status_code == 422 and reason in r.json()["detail"], (change, r.text)


def test_unknown_phases_can_be_matched(client):
    text = "Batch ID,Timestamp,Phase,Temperature\n" + "".join(f"PM-1,2025-02-01 0{h}:00,{p},50\n" for h, p in enumerate(["Fill", "Fill", "Cook-Up", "Rest"]))
    d = upload(client, "phases.csv", text.encode())
    r = process(client, d, phase_map={"Fill": "Charging", "Cook-Up": "Heating"})
    assert r["summary"]["issue_counts"]["unknown phase, derived from elapsed time"] == 1
    b = client.get("/api/batches/PM-1").json()
    assert [(p["name"], p["n_readings"]) for p in b["phases"]][:2] == [("Charging", 2), ("Heating", 1)] and len(b["phases"]) == 3


def test_a_database_of_the_first_version_is_upgraded(tmp_path):
    """Old databases get the new columns and tables on start; stored batches stay as they are."""
    code = """
import sqlite3
from backend.core.config import DB_PATH
from backend.database.session import SessionLocal, init_db, engine
from backend.database.models import Batch, DataVersion
from datetime import datetime
init_db()
with SessionLocal() as db:
    db.add(Batch(batch_id="OLD-1", scope="production", status="completed", progress=1.0, n_readings=3, start_time=datetime(2025, 1, 1)))
    db.commit()
engine.dispose()
con = sqlite3.connect(DB_PATH)
for x in con.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE '%line%'").fetchall():
    con.execute(f"DROP INDEX {x[0]}")
con.execute("ALTER TABLE batches DROP COLUMN line"); con.execute("DROP TABLE data_versions"); con.commit(); con.close()
init_db(); init_db()
with SessionLocal() as db:
    b = db.query(Batch).one()
    assert (b.batch_id, b.n_readings, b.line) == ("OLD-1", 3, None) and db.query(DataVersion).count() == 0
print("upgraded")
"""
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=os.environ | {"INDUSTRIAL_AI_DATA_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert "upgraded" in r.stdout, r.stderr[-1500:]


def test_a_database_with_an_earlier_name_is_taken_over(tmp_path):
    """The file was renamed in version 1.2. Everything stored must survive that, also what is only in the -wal file so far."""
    def run(code):
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=os.environ | {"INDUSTRIAL_AI_DATA_DIR": str(tmp_path)}, capture_output=True, text=True)
    add = "from backend.database.session import SessionLocal, init_db; from backend.database.models import Batch; init_db(); db = SessionLocal(); " \
          "db.add(Batch(batch_id='KEEP-1', scope='production', status='completed', progress=1.0, n_readings=3)); db.commit(); import os; os._exit(0)"  # ends like a crash
    look = "from backend.database.session import SessionLocal, init_db; from backend.database.models import Batch; init_db(); print([b.batch_id for b in SessionLocal().query(Batch)])"
    assert run(add).returncode == 0
    assert (tmp_path / "industrial_ai.db-wal").stat().st_size  # the batch is not in the database file itself yet
    for file in list(tmp_path.glob("industrial_ai.db*")):
        file.rename(tmp_path / file.name.replace("industrial_ai", "earlier"))
    (tmp_path / "other.db").write_text("not a database of the platform")

    user = sqlite3.connect(tmp_path / "earlier.db")  # a platform that is still running
    user.execute("SELECT count(*) FROM batches").fetchone()
    refused = run(look)
    user.close()
    assert refused.returncode == 1 and "Stop the platform" in refused.stderr and not (tmp_path / "industrial_ai.db").exists(), refused.stderr[-1500:]

    done = run(look)
    assert done.stdout.strip() == "['KEEP-1']", done.stderr[-1500:]
    assert sorted(p.name for p in tmp_path.glob("*.db")) == ["industrial_ai.db", "other.db"]
