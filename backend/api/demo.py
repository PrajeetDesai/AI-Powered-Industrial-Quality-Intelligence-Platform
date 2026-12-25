"""Demo mode: synthetic data and a simulated live feed. No API credentials are needed."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import func, select

from backend.api.deps import DB, Body, Config
from backend.database.models import Batch
from backend.database.session import set_setting
from backend.demo.simulator import clear_demo, load_demo, simulator
from backend.ml.jobs import running_job, start_job

router = APIRouter(prefix="/api/demo", tags=["Demo"])


class LoadIn(Body):
    batches: int = Field(220, ge=40, le=1000)
    train: bool = Field(True, description="Also train the demo models in the background")


class SimIn(Body):
    interval_seconds: float = Field(3, ge=1, le=600)


def _status(db) -> dict:
    n = db.scalar(select(func.count(Batch.id)).where(Batch.scope == "demo"))
    return {"loaded": bool(n), "batches": n, "simulator": simulator.status(), "label": "Synthetic demo data. Not real manufacturing measurements or predictions."}


@router.get("/status")
def status(db: DB):
    return _status(db)


@router.post("/load", status_code=201)
async def load(body: LoadIn, db: DB, cfg: Config):
    """Generate demo batches, switch the view to demo data and start demo training. Production data is not touched."""
    from starlette.concurrency import run_in_threadpool
    if job := running_job(db):
        raise HTTPException(409, f"Training job {job.id} is still running.")
    await simulator.stop()
    result = await run_in_threadpool(load_demo, db, cfg, body.batches)
    set_setting(db, "demo_mode", True)
    job = start_job(db, "demo", {}) if body.train else None
    return _status(db) | {"result": result, "job_id": job.id if job else None}


@router.delete("")
async def clear(db: DB):
    """Remove all demo batches, demo models and demo reports."""
    if job := running_job(db):
        raise HTTPException(409, f"Training job {job.id} is still running.")
    await simulator.stop()
    clear_demo(db)
    set_setting(db, "demo_mode", False)
    return _status(db)


@router.post("/simulator/start")
async def start(body: SimIn, db: DB):
    if not _status(db)["loaded"]:
        raise HTTPException(409, "Load the demo data first.")
    simulator.start(body.interval_seconds)
    return _status(db)


@router.post("/simulator/stop")
async def stop(db: DB):
    await simulator.stop()
    return _status(db)
