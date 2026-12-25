"""Actual-versus-predicted analysis and quality history."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from backend.api.deps import DB, Config, Scope, need_target
from backend.api.models import model_dict
from backend.database.models import Batch, EvaluationPoint, ModelRecord, Prediction, QualityMeasurement
from backend.ml.validation import metrics
from backend.prediction.engine import active_models

router = APIRouter(prefix="/api/analysis", tags=["Analysis"])


@router.get("/actual-vs-predicted")
def actual_vs_predicted(target: str, db: DB, scope: Scope, cfg: Config, source: Literal["holdout", "live"] = "holdout", stage: str = "complete", model_id: int | None = None):
    """Compare lab results with predictions that never saw them.

    `holdout`: newest batches kept out of training. `live`: predictions stored before the lab result was known.
    `stage`: `complete` (last prediction of the batch), `all`, or a phase name."""
    t = cfg.targets[need_target(cfg, target)]
    if stage not in ("complete", "all", *cfg.phase_names):
        raise HTTPException(422, f"Unknown stage '{stage}'.")
    model = db.get(ModelRecord, model_id) if model_id else active_models(db, scope, cfg).get(target)
    if model and (model.scope != scope or model.target != target):
        raise HTTPException(404, "That model does not predict this parameter.")
    points = []
    if source == "holdout":
        if not model:
            raise HTTPException(404, "No trained model for this quality parameter yet.")
        q = select(EvaluationPoint, Batch.batch_id, Batch.start_time).join(Batch, Batch.id == EvaluationPoint.batch_pk).where(EvaluationPoint.model_id == model.id)
        rows = [(p, bid, st, p.actual, p.predicted, p.complete) for p, bid, st in db.execute(q.order_by(Batch.start_time, EvaluationPoint.progress))]
    else:
        q = (select(Prediction, Batch.batch_id, Batch.start_time, QualityMeasurement.value)
             .join(Batch, Batch.id == Prediction.batch_pk)
             .join(QualityMeasurement, (QualityMeasurement.batch_pk == Prediction.batch_pk) & (QualityMeasurement.target == Prediction.target))
             .where(Prediction.scope == scope, Prediction.target == target, Prediction.in_training.is_(False), Prediction.created_at <= QualityMeasurement.measured_at)
             .order_by(Batch.start_time, Prediction.reading_ts, Prediction.id))
        if model_id:
            q = q.where(Prediction.model_id == model_id)
        raw = db.execute(q).all()
        last = {p.batch_pk: p.id for p, *_ in raw}
        rows = [(p, bid, st, y, p.value, last[p.batch_pk] == p.id) for p, bid, st, y in raw]
    for p, bid, st, y, yhat, complete in rows:
        if stage == "all" or (stage == "complete" and complete) or p.phase == stage:
            points.append({"batch_id": bid, "start_time": st, "phase": p.phase, "progress": p.progress, "actual": y, "predicted": yhat, "error": yhat - y,
                           "lower": p.lower, "upper": p.upper, "inside": p.lower is not None and p.lower <= y <= p.upper})
    m = metrics([p["actual"] for p in points], [p["predicted"] for p in points])
    m["coverage"] = sum(p["inside"] for p in points) / len(points) if points else None
    return {"target": target, "label": t.label, "unit": t.unit, "decimals": t.decimals, "lsl": t.lsl, "usl": t.usl, "source": source, "stage": stage,
            "model": model_dict(model, cfg) if model else None, "metrics": m, "points": points, "demo": scope == "demo"}


@router.get("/quality-history")
def quality_history(target: str, db: DB, scope: Scope, cfg: Config, limit: int = Query(100, ge=1, le=2000)):
    """Measured lab results over time with specification limits."""
    t = cfg.targets[need_target(cfg, target)]
    q = (select(Batch.batch_id, Batch.start_time, Batch.product, QualityMeasurement.value).join(QualityMeasurement, QualityMeasurement.batch_pk == Batch.id)
         .where(Batch.scope == scope, QualityMeasurement.target == target).order_by(Batch.start_time.desc(), Batch.id.desc()).limit(limit))
    pts = [{"batch_id": a, "start_time": b, "product": c, "value": v} for a, b, c, v in reversed(db.execute(q).all())]
    return {"target": target, "label": t.label, "unit": t.unit, "decimals": t.decimals, "lsl": t.lsl, "usl": t.usl, "points": pts}
