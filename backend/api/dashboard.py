"""Aggregates for the executive dashboard."""
from __future__ import annotations

import pandas as pd
from fastapi import APIRouter
from sqlalchemy import func, select

from backend.anomaly.service import anomaly_dict
from backend.api.anomalies import summary as anomaly_summary
from backend.api.batches import enrich
from backend.api.deps import DB, Config, Scope
from backend.api.models import model_dict
from backend.database.models import Anomaly, Batch, Dataset, QualityMeasurement
from backend.prediction.engine import active_models, spec_status

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])
RECENT = 30


@router.get("/summary")
def summary(db: DB, scope: Scope, cfg: Config):
    counts = dict(db.execute(select(Batch.status, func.count()).where(Batch.scope == scope).group_by(Batch.status)).all())
    q = (select(QualityMeasurement.target, QualityMeasurement.value, Batch.batch_id, Batch.start_time).join(Batch, Batch.id == QualityMeasurement.batch_pk)
         .where(Batch.scope == scope).order_by(Batch.start_time, Batch.id))
    df = pd.DataFrame(db.execute(q).all(), columns=["target", "value", "batch_id", "start_time"])
    quality, good = [], {}
    for k, t in cfg.targets.items():
        s = df[df.target == k]
        ok = s.value.map(lambda v: spec_status(v, None, None, t) != "out_of_spec").astype(bool) if len(s) else pd.Series(dtype=bool)
        for b, o in zip(s.batch_id, ok):
            good[b] = good.get(b, True) and bool(o)
        tail = s.tail(RECENT)
        prev = ok.iloc[-2 * RECENT:-RECENT]
        quality.append({"target": k, "label": t.label, "unit": t.unit, "decimals": t.decimals, "lsl": t.lsl, "usl": t.usl, "n": len(s),
                        "mean": float(tail.value.mean()) if len(tail) else None, "std": float(tail.value.std()) if len(tail) > 1 else None,
                        "in_spec": float(ok.tail(RECENT).mean()) if len(s) else None, "in_spec_previous": float(prev.mean()) if len(prev) >= 10 else None,
                        "recent": [{"batch_id": b, "value": v} for b, v in zip(tail.batch_id, tail.value)]})
    running = db.scalars(select(Batch).where(Batch.scope == scope, Batch.status == "running").order_by(Batch.progress.desc()).limit(20)).all()
    live = enrich(db, running, cfg)
    flags = [{p["status"] for p in b["predictions"]} for b in live]
    recent = db.execute(select(Anomaly, Batch.batch_id).join(Batch, Batch.id == Anomaly.batch_pk).where(Batch.scope == scope, Anomaly.acknowledged.is_(False))
                        .order_by(Anomaly.ts.desc()).limit(8))
    last = list(good.values())[-RECENT:]
    return {"scope": scope, "demo": scope == "demo", "batches": {"total": sum(counts.values()), "running": counts.get("running", 0), "completed": counts.get("completed", 0)},
            "right_first_time": sum(last) / len(last) if last else None, "window": RECENT, "quality": quality, "running": live,
            "at_risk": sum("at_risk" in f and "out_of_spec" not in f for f in flags), "out_of_spec": sum("out_of_spec" in f for f in flags),
            "anomalies": anomaly_summary(db, scope, cfg) | {"recent": [anomaly_dict(a, bid, cfg) for a, bid in recent]},
            "models": [model_dict(m, cfg) for m in active_models(db, scope, cfg).values()],
            "last_ingestion": db.scalar(select(func.max(Dataset.processed_at)).where(Dataset.scope == scope))}
