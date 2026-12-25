"""Anomaly detection and statistical process monitoring."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import case, func, select

from backend.anomaly.detector import METHOD_LABEL
from backend.anomaly.service import anomaly_dict, control_chart, detect_all, detect_batch, drop_baseline
from backend.api.deps import DB, Body, Config, PlantTime, Scope, need_batch
from backend.database.models import Anomaly, Batch
from backend.database.session import live_settings

router = APIRouter(prefix="/api/anomalies", tags=["Anomalies"])
Severity = Literal["warning", "high", "critical"]


class DetectIn(Body):
    batch_id: str | None = None
    refit: bool = False


class Ack(Body):
    acknowledged: bool


def _filtered(scope, search, severity, method, variable, phase, acknowledged, since):
    q = select(Anomaly, Batch.batch_id).join(Batch, Batch.id == Anomaly.batch_pk).where(Batch.scope == scope)
    for col, v in ((Anomaly.severity, severity), (Anomaly.method, method), (Anomaly.variable, variable), (Anomaly.phase, phase)):
        if v:
            q = q.where(col == v)
    if search:
        q = q.where(Batch.batch_id.icontains(search, autoescape=True))
    if acknowledged is not None:
        q = q.where(Anomaly.acknowledged.is_(acknowledged))
    return q.where(Anomaly.ts >= since) if since else q


@router.get("")
def list_anomalies(db: DB, scope: Scope, cfg: Config, search: str = "", severity: Severity | None = None, method: str | None = None, variable: str | None = None,
                   phase: str | None = None, acknowledged: bool | None = None, since: PlantTime | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500)):
    q = _filtered(scope, search, severity, method, variable, phase, acknowledged, since)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.execute(q.order_by(Anomaly.ts.desc(), Anomaly.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"total": total, "page": page, "page_size": page_size, "items": [anomaly_dict(a, bid, cfg) for a, bid in rows]}


@router.get("/summary")
def summary(db: DB, scope: Scope, cfg: Config):
    def count(col):
        return dict(db.execute(select(col, func.count()).join(Batch, Batch.id == Anomaly.batch_pk).where(Batch.scope == scope).group_by(col)).all())
    by_var, by_method = count(Anomaly.variable), count(Anomaly.method)
    opened = db.execute(select(func.sum(case((Anomaly.acknowledged.is_(False), 1), else_=0)), func.count(func.distinct(case((Anomaly.acknowledged.is_(False), Anomaly.batch_pk)))))
                        .join(Batch, Batch.id == Anomaly.batch_pk).where(Batch.scope == scope)).one()
    order = {p: i for i, p in enumerate(cfg.phase_names)}
    return {"open": int(opened[0] or 0), "batches_affected": opened[1], "by_severity": {s: count(Anomaly.severity).get(s, 0) for s in ("critical", "high", "warning")},
            "by_method": [{"key": k, "label": METHOD_LABEL.get(k, k), "count": v} for k, v in sorted(by_method.items(), key=lambda x: -x[1])],
            "by_variable": [{"key": k, "label": cfg.sensors[k].label if k in cfg.sensors else "Phase duration", "count": v} for k, v in sorted(by_var.items(), key=lambda x: -x[1])],
            "by_phase": [{"key": k, "label": k, "count": v} for k, v in sorted(count(Anomaly.phase).items(), key=lambda x: order.get(x[0], 99))]}


@router.get("/notifications")
def notifications(db: DB, scope: Scope, cfg: Config):
    """What the pages pop up: anomalies of running batches from the last 15 minutes, from the severity chosen in Settings."""
    wanted = {"all": ("warning", "high", "critical"), "high": ("high", "critical"), "critical": ("critical",)}.get(live_settings(db)["notify_severity"], ())
    mine = select(Anomaly, Batch.batch_id).join(Batch, Batch.id == Anomaly.batch_pk).where(Batch.scope == scope, Batch.status == "running", Anomaly.acknowledged.is_(False))
    rows = db.execute(mine.where(Anomaly.severity.in_(wanted), Anomaly.created_at >= datetime.now() - timedelta(minutes=15)).order_by(Anomaly.id.desc()).limit(20)).all() if wanted else []
    serious = db.scalar(select(func.count()).select_from(mine.where(Anomaly.severity.in_(("high", "critical"))).subquery()))
    return {"serious_open": serious, "items": [anomaly_dict(a, bid, cfg) | {"created_at": a.created_at} for a, bid in rows]}


@router.post("/detect")
def detect(body: DetectIn, db: DB, scope: Scope, cfg: Config):
    """Run detection on one batch or on all of them; `refit` relearns the baseline from completed batches first."""
    if body.refit:
        drop_baseline(scope)
    if body.batch_id:
        b = need_batch(db, body.batch_id, scope)
        return {"batches": 1, "new_anomalies": [anomaly_dict(a, b.batch_id, cfg) for a in detect_batch(db, b, cfg)]}
    return detect_all(db, scope, cfg)


@router.get("/control-chart")
def chart(batch_id: str, sensor: str, db: DB, scope: Scope, cfg: Config):
    """One sensor of one batch against its time-aligned expected value and control limits."""
    if sensor not in cfg.sensors:
        raise HTTPException(404, f"Unknown sensor '{sensor}'.")
    b = need_batch(db, batch_id, scope)
    events = db.scalars(select(Anomaly).where(Anomaly.batch_pk == b.id, Anomaly.variable == sensor).order_by(Anomaly.ts))
    d = cfg.sensors[sensor]
    return control_chart(db, b, sensor, cfg) | {"batch_id": batch_id, "sensor": sensor, "label": d.label, "unit": d.unit, "anomalies": [anomaly_dict(a, b.batch_id, cfg) for a in events]}


@router.patch("/{anomaly_id}")
def acknowledge(anomaly_id: int, body: Ack, db: DB, cfg: Config):
    a = db.get(Anomaly, anomaly_id)
    if not a:
        raise HTTPException(404, "This anomaly no longer exists.")
    a.acknowledged = body.acknowledged
    db.commit()
    return anomaly_dict(a, db.get(Batch, a.batch_pk).batch_id, cfg)
