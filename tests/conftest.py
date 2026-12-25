"""Tests always use a temporary data folder and no access key, whatever .env says. They never touch the project's own database."""
import logging
import os
import shutil
import tempfile

FOLDER = os.environ["INDUSTRIAL_AI_DATA_DIR"] = tempfile.mkdtemp(prefix="industrial_ai_test_")
os.environ["INDUSTRIAL_AI_API_KEY"] = os.environ["INDUSTRIAL_AI_INGEST_KEY"] = ""

from datetime import datetime, timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.anomaly.service import drop_baseline  # noqa: E402
from backend.core.config import MODEL_DIR, REPORT_DIR, UPLOAD_DIR, default_config  # noqa: E402
from backend.database.models import Base  # noqa: E402
from backend.database.session import SessionLocal, engine, init_db  # noqa: E402
from backend.demo.generator import make_batch  # noqa: E402
from backend.main import app  # noqa: E402
from backend.prediction.engine import _cache as loaded_models  # noqa: E402

# The tests empty the database they run on, so nothing starts unless that is the temporary one.
assert Path(engine.url.database).resolve().parent == Path(FOLDER).resolve(), "the tests must never use the project's own data"


def pytest_unconfigure():
    engine.dispose()
    for handler in logging.getLogger("industrial_ai").handlers:
        handler.close()  # Windows cannot delete files that are still open
    shutil.rmtree(FOLDER, ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def empty_platform():
    """Every test file starts without data, so its results do not depend on the files that ran before it."""
    init_db()
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    for scope in ("demo", "production"):
        drop_baseline(scope)
    loaded_models.clear()
    for folder in (UPLOAD_DIR, MODEL_DIR, REPORT_DIR):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(exist_ok=True)


@pytest.fixture(scope="session")
def client():
    with TestClient(app, base_url="http://localhost:8090", client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def db():
    init_db()
    with SessionLocal() as s:
        yield s


@pytest.fixture
def cfg():
    return default_config()


def raw_batch(i=1, start=datetime(2025, 3, 1, 6), fault=None):
    """Readings in the shape load_readings() returns, plus the lab results."""
    df, lab = make_batch(i, start, fault)
    df = df.rename(columns={"timestamp": "ts"}).drop(columns=["batch_id", "product"])
    df.insert(2, "elapsed", (df.ts - df.ts.iloc[0]).dt.total_seconds() / 60)
    return df, lab


def history(n, first=1, end=None):
    """n synthetic batches under plant-like IDs, to exercise the production path."""
    import pandas as pd
    end = end or datetime.now() - timedelta(days=1)
    frames, labs = [], []
    for j in range(n):
        df, lab = make_batch(first + j, end - timedelta(hours=6 * (n - j)))
        df["batch_id"] = f"24/{first + j:04d}"
        frames.append(df)
        labs.append({"Lot": f"24/{first + j:04d}", "Lab pH": lab["final_ph"], "SG": lab["specific_gravity"], "Moisture": lab["moisture"]})
    return pd.concat(frames, ignore_index=True), pd.DataFrame(labs)
