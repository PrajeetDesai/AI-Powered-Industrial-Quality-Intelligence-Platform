"""Training jobs run in their own low-priority process: the API stays responsive and survives a native library crash.

`python -m backend.ml.jobs <job id>` is the worker entry point."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import traceback
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import LOG_DIR, ROOT
from backend.database.models import Batch, TrainingJob
from backend.database.session import SessionLocal, init_db, load_config

_children: dict[int, subprocess.Popen] = {}


def start_job(db: Session, scope: str, params: dict) -> TrainingJob:
    job = TrainingJob(scope=scope, params=params)
    db.add(job)
    db.commit()
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}
    with open(LOG_DIR / f"train_{job.id}.log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-m", "backend.ml.jobs", str(job.id)], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, **kw)
    _children[job.id] = proc
    job.pid = proc.pid
    db.commit()
    return job


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
    k.CloseHandle(ctypes.c_void_p(handle))
    return code.value == 259  # STILL_ACTIVE


def sync_jobs(db: Session) -> None:
    """Mark jobs whose worker died as failed. A worker outlives an API restart, so its process is checked."""
    for job in db.scalars(select(TrainingJob).where(TrainingJob.status.in_(["queued", "running"]))):
        proc = _children.get(job.id)
        if proc.poll() is not None if proc else not _alive(job.pid):
            db.refresh(job)
            if job.status in ("queued", "running"):
                job.status, job.finished_at, job.message = "failed", datetime.now(), "Training stopped unexpectedly"
                job.error = f"The training process ended (exit code {proc.returncode if proc else 'unknown'}). See data/logs/train_{job.id}.log."
    db.commit()


def running_job(db: Session) -> TrainingJob | None:
    sync_jobs(db)
    return db.scalar(select(TrainingJob).where(TrainingJob.status.in_(["queued", "running"])).limit(1))


def run_job(job_id: int) -> int:
    from backend.anomaly.service import detect_all
    from backend.ml.training import NotEnoughData, train_all
    from backend.prediction.engine import PredictionUnavailable, predict

    init_db()
    with SessionLocal() as db, SessionLocal() as status_db:
        job = status_db.get(TrainingJob, job_id)

        def progress(pct: float, message: str):
            job.progress, job.message = round(pct, 1), message
            status_db.commit()
            print(f"{datetime.now():%H:%M:%S} {pct:5.1f}% {message}", flush=True)

        job.status = "running"
        progress(1, "Starting")
        try:
            cfg = load_config(db)
            result = train_all(db, job.scope, cfg, targets=job.params.get("targets"), algorithms=job.params.get("algorithms"), force=bool(job.params.get("force")),
                               job_id=job_id, progress=progress)
            progress(92, "Checking all batches for anomalies")
            result["anomalies"] = detect_all(db, job.scope, cfg)
            progress(97, "Updating predictions of running batches")
            for b in db.scalars(select(Batch).where(Batch.scope == job.scope, Batch.status == "running")).all():
                try:
                    predict(db, b, cfg, trigger="auto")
                except PredictionUnavailable:
                    pass
            job.status, job.result = "completed", result
            progress(100, "Training complete")
            code = 0
        except Exception as exc:
            db.rollback()
            job.status, job.error = "failed", str(exc) if isinstance(exc, NotEnoughData) else f"{type(exc).__name__}: {exc}"
            progress(job.progress, "Not enough data" if isinstance(exc, NotEnoughData) else "Training failed")
            traceback.print_exc()
            code = 1
        job.finished_at = datetime.now()
        status_db.commit()
    return code


if __name__ == "__main__":
    sys.exit(run_job(int(sys.argv[1])))
