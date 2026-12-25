import io
from datetime import datetime, timedelta

import pandas as pd
import pytest

from backend.ingestion.reader import IngestionError, read_table, suggest_mapping
from backend.ingestion.validation import parse_timestamps, validate_frame


def test_timestamp_formats():
    s = pd.Series(["2025-03-04 10:00", "2025-03-04T10:00:00", "04/03/2025 10:00", "nonsense", None])
    out = parse_timestamps(s, dayfirst=True)
    assert out[:3].tolist() == [pd.Timestamp(2025, 3, 4, 10)] * 3 and out[3:].isna().all()
    assert parse_timestamps(pd.Series(["04/03/2025 10:00"]))[0] == pd.Timestamp(2025, 4, 3, 10)  # month first by default
    now = datetime(2025, 3, 4, 10)
    assert parse_timestamps(pd.Series([now.timestamp()]))[0] == pd.Timestamp(now)
    assert parse_timestamps(pd.Series([now.timestamp() * 1000]))[0] == pd.Timestamp(now)
    assert parse_timestamps(pd.Series([45720.5]))[0] == pd.Timestamp(2025, 3, 4, 12)  # Excel serial day
    aware = now.astimezone().isoformat()
    assert parse_timestamps(pd.Series([aware]))[0] == pd.Timestamp(now)


def test_validation_reports_every_problem(cfg):
    future = (datetime.now() + timedelta(days=30)).isoformat()
    df = pd.DataFrame({"b": ["A", "A", "A", None, "A", "A", "A"], "t": ["2025-01-01 00:00", "2025-01-01 00:00", "bad", "2025-01-01 00:05", future, "2025-01-01 00:10", "2025-01-01 00:15"],
                       "x": ["20", "21", "22", "23", "24", "abc", "999"]})
    out, issues = validate_frame(df, {"batch_id": "b", "timestamp": "t", "sensors": {"temperature": "x"}}, cfg)
    c = issues.counts
    assert c["duplicate batch and timestamp"] == 1 and c["missing or invalid timestamp"] == 1 and c["missing batch ID"] == 1
    assert c["timestamp is in the future"] == 1 and c["not a number"] == 1 and c["outside sensor range"] == 1
    assert out.temperature.tolist() == [21, 999]  # last duplicate wins; the impossible value is kept as evidence
    assert {i["row"] for i in issues.items if i["reason"] == "not a number"} == {7}  # spreadsheet row number


def test_mapping_suggestion_covers_demo_columns(cfg):
    from backend.demo.generator import make_files
    readings, labs = make_files(1, datetime(2025, 1, 1))
    m = suggest_mapping(list(read_table(readings, ".csv").columns), cfg)
    assert set(m["sensors"]) == set(cfg.sensors) and all(m[k] for k in ("batch_id", "timestamp", "phase", "product"))
    assert set(suggest_mapping(list(read_table(labs, ".csv").columns), cfg)["targets"]) == set(cfg.targets)


def test_reader_rejects_bad_files():
    for data, ext in ((b"a,b\n", ".csv"), (b"x", ".exe"), (b"not excel", ".xlsx")):
        with pytest.raises(IngestionError):
            read_table(data, ext)


def test_reader_formats():
    df = pd.DataFrame({"Batch ID": ["007"], "pH": [7.1]})
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    assert read_table(buf.getvalue(), ".xlsx").shape == (1, 2)
    semi = read_table("Batch ID;pH\n007;7.1\n".encode(), ".csv")
    assert semi["Batch ID"][0] == "007" and float(semi.pH[0]) == 7.1  # leading zeros survive
