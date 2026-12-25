"""Quality predictions: on demand, live and historical."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import select

from backend.api.batches import enrich
from backend.api.deps import DB, Body, Config, PlantTime, Scope, need_batch
from backend.database.models import Batch, Prediction, ProductionPhase
from backend.prediction.engine import active_models, predict, predict_course, prediction_dict

router = APIRouter(prefix="/api/predictions", tags=["Predictions"])


class PredictIn(Body):
    batch_id: str
    phase: str | None = Field(None, description="Use readings up to the end of this phase")
    progress: float | None = Field(None, gt=0, le=2, description="Use readings up to this share of the planned duration")
    until: PlantTime | None = Field(None, description="Use readings up to this time")
    store: bool = True


@router.post("/run")
def run(body: PredictIn, db: DB, scope: Scope, cfg: Config):
    """Predict final quality from the whole batch, a phase, or a partial batch."""
    b = need_batch(db, body.batch_id, scope)
    return predict(db, b, cfg, phase=body.phase, progress=body.progress, until=body.until, store=body.store)


@router.get("/course")
def course(batch_id: str, db: DB, scope: Scope, cfg: Config, by: Literal["progress", "phase"] = "progress", step: int = Query(5, ge=1, le=50)):
    """What the models in use say at every earlier point of a batch: after each `step` per cent of the planned time, or at the end of each phase.

    The values are the same as from /run with `progress` or `phase`. One request answers all points, and nothing is stored."""
    b = need_batch(db, batch_id, scope)
    if by == "phase":
        points = [{"phase": name} for name in db.scalars(select(ProductionPhase.name).where(ProductionPhase.batch_pk == b.id).order_by(ProductionPhase.position))]
    else:
        points = [{"progress": at / 100} for at in range(step, 100, step) if at < b.progress * 100 - 1]
    return {"batch_id": b.batch_id, "scope": scope, "demo": scope == "demo", "points": [p | r for p, r in zip(points, predict_course(db, b, cfg, points))]}


@router.get("/live")
def live(db: DB, scope: Scope, cfg: Config):
    """Running batches with their newest predictions."""
    rows = db.scalars(select(Batch).where(Batch.scope == scope, Batch.status == "running").order_by(Batch.start_time)).all()
    return {"scope": scope, "demo": scope == "demo", "has_models": bool(active_models(db, scope, cfg)), "server_time": datetime.now(), "batches": enrich(db, rows, cfg)}


@router.get("/history")
def history(batch_id: str, db: DB, scope: Scope, cfg: Config, target: str | None = None, trigger: str | None = None, limit: int = Query(500, ge=1, le=5000)):
    """Stored predictions of one batch, oldest first."""
    b = need_batch(db, batch_id, scope)
    q = select(Prediction).where(Prediction.batch_pk == b.id)
    if target:
        q = q.where(Prediction.target == target)
    if trigger:
        q = q.where(Prediction.trigger == trigger)
    rows = list(db.scalars(q.order_by(Prediction.id.desc()).limit(limit)))
    return [prediction_dict(p, cfg) for p in reversed(rows)]
