"""Batch records, readings, phases and lab results."""
from __future__ import annotations

from typing import Annotated, Literal

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, or_, select

from backend.anomaly.service import suspect_readings
from backend.api.deps import DB, Body, Config, Name, PlantTime, Scope, ScopeName, need_batch, need_target
from backend.database.models import Anomaly, Batch, ProductionPhase, QualityMeasurement
from backend.database.session import active_scope
from backend.ingestion.service import complete_batch, get_batch, load_readings, record_quality
from backend.prediction.engine import latest_predictions, spec_status
from backend.preprocessing.cleaning import clean_batch, rolling_features

router = APIRouter(prefix="/api/batches", tags=["Batches"])
SORTS = {"start_time": Batch.start_time, "batch_id": Batch.batch_id, "progress": Batch.progress}


class BatchIn(Body):
    batch_id: Annotated[Name, Field(min_length=1, max_length=80)]
    product: Name | None = Field(None, max_length=80)
    start_time: PlantTime | None = None


class BatchPatch(Body):
    status: Literal["running", "completed"] | None = None
    product: Name | None = Field(None, max_length=80)


def batch_dict(b: Batch) -> dict:
    keys = ("batch_id", "scope", "product", "line", "status", "start_time", "end_time", "current_phase", "progress", "n_readings", "dataset_id")
    return {k: getattr(b, k) for k in keys} | {"demo": b.scope == "demo"}


def enrich(db, batches: list[Batch], cfg) -> list[dict]:
    ids = [b.id for b in batches]
    preds = latest_predictions(db, ids, cfg)
    quality: dict[int, list] = {}
    for m in db.scalars(select(QualityMeasurement).where(QualityMeasurement.batch_pk.in_(ids))):
        if t := cfg.targets.get(m.target):
            quality.setdefault(m.batch_pk, []).append({"target": m.target, "label": t.label, "unit": t.unit, "decimals": t.decimals, "value": m.value, "lsl": t.lsl, "usl": t.usl,
                                                       "status": spec_status(m.value, None, None, t), "measured_at": m.measured_at})
    counts = dict(db.execute(select(Anomaly.batch_pk, func.count()).where(Anomaly.batch_pk.in_(ids), Anomaly.acknowledged.is_(False)).group_by(Anomaly.batch_pk)).all())
    suspect = suspect_readings(db, ids, cfg)
    return [batch_dict(b) | {"predictions": preds.get(b.id, []), "quality": quality.get(b.id, []), "open_anomalies": counts.get(b.id, 0), "suspect": suspect.get(b.id, [])} for b in batches]


@router.get("")
def list_batches(db: DB, scope: Scope, cfg: Config, search: str = "", status: Literal["running", "completed"] | None = None, product: str | None = None,
                 result: Literal["out_of_spec"] | None = None, sort: Literal["start_time", "batch_id", "progress"] = "start_time", desc: bool = True,
                 page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500), brief: bool = Query(False, description="Leave out predictions, lab results and anomalies")):
    q = select(Batch).where(Batch.scope == scope)
    if search:
        s = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        q = q.where(or_(Batch.batch_id.ilike(f"%{s}%", escape="\\"), Batch.product.ilike(f"%{s}%", escape="\\")))
    if status:
        q = q.where(Batch.status == status)
    if product:
        q = q.where(Batch.product == product)
    if result:
        bad = [((QualityMeasurement.target == k) & or_(*(c for c in (QualityMeasurement.value < t.lsl if t.lsl is not None else None,
                QualityMeasurement.value > t.usl if t.usl is not None else None) if c is not None))) for k, t in cfg.targets.items() if t.lsl is not None or t.usl is not None]
        q = q.where(Batch.id.in_(select(QualityMeasurement.batch_pk).where(or_(*bad)))) if bad else q.where(False)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    col = SORTS[sort]
    rows = db.scalars(q.order_by(col.desc() if desc else col.asc(), Batch.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    products = db.scalars(select(Batch.product).where(Batch.scope == scope, Batch.product.is_not(None)).distinct().order_by(Batch.product)).all()
    return {"total": total, "page": page, "page_size": page_size, "products": products, "items": [batch_dict(b) for b in rows] if brief else enrich(db, rows, cfg)}


@router.post("", status_code=201)
def create(body: BatchIn, db: DB):
    """Register a production batch before its first reading."""
    if get_batch(db, body.batch_id, "production"):
        raise HTTPException(409, f"Batch '{body.batch_id}' already exists.")
    b = Batch(batch_id=body.batch_id, scope="production", product=body.product, start_time=body.start_time, progress=0.0, n_readings=0, status="running")
    db.add(b)
    db.commit()
    return batch_dict(b)


@router.get("/{batch_id:path}/readings")
def readings(batch_id: str, db: DB, scope: Scope, cfg: Config, cleaned: bool = False, rolling: str | None = None):
    """Sensor curves. `rolling=<sensor>` adds trailing mean, min, max, std and rate of change for that sensor."""
    df = load_readings(db, need_batch(db, batch_id, scope).id)
    if df.empty:
        return {"ts": [], "elapsed": [], "phase": [], "sensors": {}, "rolling": None, "cleaning": None}
    clean, report = clean_batch(df, cfg)
    src = clean if cleaned else df

    def col(s: pd.Series):
        return [None if pd.isna(v) else round(float(v), 5) for v in s]
    roll = None
    if rolling:
        if rolling not in cfg.sensors:
            raise HTTPException(404, f"Unknown sensor '{rolling}'.")
        roll = {k: col(v) for k, v in rolling_features(clean, rolling, cfg.preprocessing.rolling_window).items()} | {"window": cfg.preprocessing.rolling_window}
    return {"ts": src.ts.tolist(), "elapsed": src.elapsed.round(2).tolist(), "phase": src.phase.tolist(), "rolling": roll, "cleaning": report,
            "sensors": {s: col(src[s]) for s in cfg.sensors if s in src and src[s].notna().any()}}


@router.post("/{batch_id:path}/quality")
def add_quality(batch_id: str, values: dict[str, float], db: DB, cfg: Config, scope: ScopeName | None = None):
    """Record lab results and close the batch. Simulated results need an explicit `scope=demo`."""
    if scope is None and active_scope(db) == "demo":
        raise HTTPException(409, "Demo batches get simulated lab results. Switch to production data to enter real ones.")
    b = need_batch(db, batch_id, scope or "production")
    if not values:
        raise HTTPException(422, "Enter at least one value.")
    for k, v in values.items():
        t = cfg.targets[need_target(cfg, k)]
        if not t.valid_min <= v <= t.valid_max:
            raise HTTPException(422, f"{t.label} must be between {t.valid_min:g} and {t.valid_max:g}.")
    record_quality(db, b, values)
    complete_batch(b)
    db.commit()
    return enrich(db, [b], cfg)[0]


@router.get("/{batch_id:path}")
def detail(batch_id: str, db: DB, scope: Scope, cfg: Config):
    b = need_batch(db, batch_id, scope)
    phases = db.scalars(select(ProductionPhase).where(ProductionPhase.batch_pk == b.id).order_by(ProductionPhase.position))
    return enrich(db, [b], cfg)[0] | {"phases": [{k: getattr(p, k) for k in ("name", "position", "start_time", "end_time", "n_readings", "stats")} for p in phases],
                                      "planned_phases": [p.model_dump(include={"name", "planned_minutes"}) for p in cfg.phases]}


@router.patch("/{batch_id:path}")
def update(batch_id: str, body: BatchPatch, db: DB, scope: Scope, cfg: Config):
    b = need_batch(db, batch_id, scope)
    if body.product is not None:
        b.product = body.product or None
    if body.status == "completed":
        complete_batch(b)
    elif body.status == "running":
        b.status = "running"
        b.progress = round(min(0.99, (b.end_time - b.start_time).total_seconds() / 60 / cfg.planned_total), 4) if b.start_time and b.end_time else 0.0
    db.commit()
    return batch_dict(b)


@router.delete("/{batch_id:path}")
def remove(batch_id: str, db: DB, scope: Scope):
    """Delete a batch with its readings, predictions and anomalies. Uploaded original files are kept."""
    db.delete(need_batch(db, batch_id, scope))
    db.commit()
    return {"deleted": batch_id}
