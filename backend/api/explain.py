"""SHAP explanations."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend.api.deps import DB, Config, Scope, need_batch, need_target
from backend.api.models import model_dict
from backend.database.models import FeatureImportance, ModelRecord
from backend.explainability.shap_service import explain_one
from backend.features.engineering import feature_label
from backend.prediction.engine import active_models, load_bundle, snapshot_for

router = APIRouter(prefix="/api/explain", tags=["Explainability"])


def _model(db, scope: str, cfg, target: str, model_id: int | None) -> ModelRecord:
    m = db.get(ModelRecord, model_id) if model_id else active_models(db, scope, cfg).get(target)
    if not m or m.scope != scope or m.target != target:
        raise HTTPException(404, "No trained model for this quality parameter yet.")
    return m


def _sensor_label(key: str, cfg) -> str:
    return cfg.sensors[key].label if key in cfg.sensors else "Batch timing"


@router.get("/global")
def overall(target: str, db: DB, scope: Scope, cfg: Config, model_id: int | None = None, limit: int = 15):
    """Mean absolute SHAP value per feature and per sensor, measured on holdout batches, in units of the target."""
    m = _model(db, scope, cfg, need_target(cfg, target), model_id)
    rows = db.scalars(select(FeatureImportance).where(FeatureImportance.model_id == m.id).order_by(FeatureImportance.importance.desc())).all()
    sensors: dict[str, float] = {}
    for r in rows:
        sensors[r.sensor] = sensors.get(r.sensor, 0) + r.importance
    return {"model": model_dict(m, cfg), "features": [{"feature": r.feature, "label": feature_label(r.feature, cfg), "sensor": r.sensor, "importance": r.importance,
                                                       "direction": r.direction} for r in rows[:max(1, min(limit, 100))]],
            "sensors": [{"sensor": k, "label": _sensor_label(k, cfg), "importance": v} for k, v in sorted(sensors.items(), key=lambda x: -x[1])]}


@router.get("/across-targets")
def across(db: DB, scope: Scope, cfg: Config):
    """Share of total importance per sensor for every target, so targets with different units can be compared."""
    out = []
    for t, m in active_models(db, scope, cfg).items():
        total: dict[str, float] = {}
        for r in db.scalars(select(FeatureImportance).where(FeatureImportance.model_id == m.id)):
            total[r.sensor] = total.get(r.sensor, 0) + r.importance
        s = sum(total.values()) or 1
        out.append({"target": t, "label": cfg.targets[t].label, "shares": {k: v / s for k, v in total.items()}})
    keys = sorted({k for o in out for k in o["shares"]}, key=lambda k: -sum(o["shares"].get(k, 0) for o in out))
    return {"sensors": [{"sensor": k, "label": _sensor_label(k, cfg)} for k in keys], "targets": out}


@router.get("/batch")
def batch(batch_id: str, target: str, db: DB, scope: Scope, cfg: Config, phase: str | None = None, model_id: int | None = None, limit: int = 12):
    """Which readings pushed this batch's prediction up or down, relative to the average batch."""
    b = need_batch(db, batch_id, scope)
    m = _model(db, scope, cfg, need_target(cfg, target), model_id)
    bundle = load_bundle(m)
    snap, df, _, _ = snapshot_for(db, b, bundle, phase=phase)
    ex = explain_one(bundle, snap)
    rows = [r | {"label": feature_label(r["feature"], cfg)} for r in ex["contributions"]]
    sensors: dict[str, float] = {}
    for r in rows:
        sensors[r["sensor"]] = sensors.get(r["sensor"], 0) + r["contribution"]
    limit = max(1, min(limit, 100))
    return {"batch_id": batch_id, "phase": df.phase.iloc[-1], "model": model_dict(m, cfg), "in_training": b.id in bundle["train_batches"], "base_value": ex["base_value"],
            "prediction": ex["prediction"], "contributions": rows[:limit], "other": sum(r["contribution"] for r in rows[limit:]),
            "sensors": [{"sensor": k, "label": _sensor_label(k, cfg), "contribution": v} for k, v in sorted(sensors.items(), key=lambda x: -abs(x[1]))]}
