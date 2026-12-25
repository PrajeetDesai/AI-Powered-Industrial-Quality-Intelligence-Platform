"""Demo loading and a live feed that replays synthetic readings through the normal ingestion path."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.anomaly.service import detect_all, drop_baseline
from backend.core.config import MODEL_DIR, REPORT_DIR, UPLOAD_DIR, ProcessConfig
from backend.database.models import Batch, Dataset, DataVersion, ModelRecord, Prediction, Report, TrainingJob
from backend.database.session import SessionLocal, load_config
from backend.demo.generator import make_batch, make_files
from backend.ingestion.service import complete_batch, ingest_frame, process_dataset, record_quality, store_upload
from backend.ml.versions import record_version
from backend.prediction.engine import forget_bundle
from backend.prediction.live import after_ingest

log = logging.getLogger("industrial_ai.demo")
RUNNING = 3


def _number(batch_id: str) -> int:
    return int(batch_id.removeprefix("DEMO-"))


def _mapping(cfg: ProcessConfig, cols) -> dict:
    return {"batch_id": "batch_id", "timestamp": "timestamp", "phase": "phase", "product": "product",
            "sensors": {s: s for s in cfg.sensors if s in cols}, "targets": {}, "phase_map": {}}


def load_demo(db: Session, cfg: ProcessConfig, n: int = 220) -> dict:
    """Replace the demo scope with fresh synthetic data. Production data is never touched."""
    clear_demo(db)
    now = datetime.now().replace(second=0, microsecond=0)
    sensors_csv, labs_csv = make_files(n, now - timedelta(hours=5))
    out = {}
    for name, data in (("DEMO_sensor_history.csv", sensors_csv), ("DEMO_lab_results.csv", labs_csv)):
        ds, _ = store_upload(db, name, data, "demo", cfg)
        process_dataset(db, ds, ds.mapping, cfg)
        out[name] = ds.summary
    for j, share in enumerate((0.85, 0.55, 0.3)):
        df, _ = make_batch(n + 1 + j, now - timedelta(minutes=round(270 * share / 5) * 5))
        ingest_frame(db, df.iloc[: round(len(df) * share)], _mapping(cfg, df.columns), cfg, "demo", check_future=False)
    record_version(db, "demo", "Demo data")
    out["anomalies"] = detect_all(db, "demo", cfg)
    return out


def clear_demo(db: Session) -> None:
    for d in db.scalars(select(Dataset).where(Dataset.scope == "demo")):
        for f in UPLOAD_DIR.glob(f"{d.id:05d}_{d.sha256[:10]}*"):
            f.unlink(missing_ok=True)
    for m in db.scalars(select(ModelRecord).where(ModelRecord.scope == "demo")):
        forget_bundle(m.path)
        (MODEL_DIR / m.path).unlink(missing_ok=True)
    for r in db.scalars(select(Report).where(Report.scope == "demo")):
        (REPORT_DIR / r.path).unlink(missing_ok=True)
    for table in (Prediction, ModelRecord, DataVersion, Batch, Dataset, Report, TrainingJob):
        db.execute(delete(table).where(table.scope == "demo"))
    db.commit()
    drop_baseline("demo")


def tick() -> int:
    """Advance every running demo batch by one reading; finish batches and start new ones."""
    with SessionLocal() as db:
        cfg = load_config(db)
        mine = (Batch.scope == "demo", Batch.batch_id.like("DEMO-%"))  # batches from simulate.py advance on their own
        running = list(db.scalars(select(Batch).where(*mine, Batch.status == "running").order_by(Batch.id)))
        rows, touched = [], []
        for b in running:
            df, lab = make_batch(_number(b.batch_id), b.start_time)
            nxt = df[df.timestamp > pd.Timestamp(b.end_time)].head(1)
            if len(nxt):
                rows.append(nxt)
            else:
                complete_batch(b)
                record_quality(db, b, {t: v for t, v in lab.items() if t in cfg.targets})
                touched.append(b)
        db.commit()
        if len(running) - len(touched) < RUNNING and db.scalar(select(func.count(Batch.id)).where(*mine)):
            last = max(_number(x) for x in db.scalars(select(Batch.batch_id).where(*mine)))
            start = db.scalar(select(func.max(Batch.end_time)).where(*mine)) + timedelta(minutes=10)
            rows.append(make_batch(last + 1, start)[0].head(1))
        if rows:
            df = pd.concat(rows, ignore_index=True)
            touched += ingest_frame(db, df, _mapping(cfg, df.columns), cfg, "demo", check_future=False, live=True)["batches"]
        after_ingest(db, touched, cfg)
        return len(rows)


class Simulator:
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.interval, self.ticks, self.error = 3.0, 0, None

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def start(self, interval: float) -> None:
        self.interval, self.error = interval, None
        if not self.running:
            self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        task, self.task = self.task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _loop(self):
        while True:
            try:
                await run_in_threadpool(tick)
                self.ticks += 1
                self.error = None
            except Exception as exc:  # keep the feed alive and show the reason in the UI
                log.exception("demo tick failed")
                self.error = str(exc)
            await asyncio.sleep(self.interval)

    def status(self) -> dict:
        return {"running": self.running, "interval_seconds": self.interval, "ticks": self.ticks, "error": self.error}


simulator = Simulator()
