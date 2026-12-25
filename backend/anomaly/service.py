"""Keeps the anomaly baseline and the anomalies table up to date."""
from __future__ import annotations

import threading
from datetime import datetime

import joblib
import pandas as pd
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.anomaly.detector import METHOD_LABEL, expected, find_events, fit_baseline, isolation_scores, phase_minutes, prepare
from backend.core.config import MODEL_DIR, ProcessConfig
from backend.database.models import Anomaly, Batch
from backend.ingestion.service import count_completed, load_readings
from backend.ml.dataset import iter_batches

_lock, _write_lock = threading.Lock(), threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}


def _path(scope: str):
    return MODEL_DIR / f"anomaly_{scope}.joblib"


def _signature(cfg: ProcessConfig) -> str:
    return str(("v4", cfg.feature_signature()["phases"], [(k, d.min, d.max) for k, d in cfg.sensors.items()], cfg.anomaly.contamination))


def refit_baseline(db: Session, scope: str, cfg: ProcessConfig) -> dict | None:
    frames = [f for _, f in iter_batches(db, scope) if len(f) >= 3]
    if len(frames) < cfg.anomaly.min_batches:
        return None
    base = fit_baseline(frames, cfg) | {"signature": _signature(cfg), "fitted_at": datetime.now()}
    joblib.dump(base, _path(scope), compress=3)
    return base


def get_baseline(db: Session, scope: str, cfg: ProcessConfig) -> dict | None:
    """Load the baseline; refit it when missing, when settings changed or when completed batches grew by a quarter."""
    with _lock:
        path = _path(scope)
        base = None
        if path.exists():
            stamp = path.stat().st_mtime
            if scope not in _cache or _cache[scope][0] != stamp:
                _cache[scope] = (stamp, joblib.load(path))
            base = _cache[scope][1]
        if base is None or base["signature"] != _signature(cfg) or count_completed(db, scope) > base["n_batches"] * 1.25:
            base = refit_baseline(db, scope, cfg)
            if base:
                _cache[scope] = (path.stat().st_mtime, base)
        return base


def drop_baseline(scope: str) -> None:
    _cache.pop(scope, None)
    _path(scope).unlink(missing_ok=True)


def detect_batch(db: Session, batch: Batch, cfg: ProcessConfig) -> list[Anomaly]:
    """Run detection on one batch and return the anomalies that are new since the last run."""
    return _check(db, batch, cfg, get_baseline(db, batch.scope, cfg))[1]


def _check(db: Session, batch: Batch, cfg: ProcessConfig, base: dict | None) -> tuple[int, list[Anomaly]]:
    with _write_lock:  # readings of one batch may arrive in parallel; each event must be stored once
        raw = load_readings(db, batch.id)
        if raw.empty:
            return 0, []
        p = prepare(raw, base, cfg) if base else raw
        events = find_events(raw, p, isolation_scores(p, base) if base else None, base, cfg, batch.status == "completed")
        new = _sync(db, batch, events)
        db.commit()
        return len(events), new


def detect_all(db: Session, scope: str, cfg: ProcessConfig, only: list[int] | None = None) -> dict:
    """Check every batch. With `only`, just these batches, unless a new baseline makes all earlier results outdated."""
    before = _cache[scope][1]["fitted_at"] if scope in _cache else None
    base = get_baseline(db, scope, cfg)
    if only is not None and (len(only) > 5000 or (base and base["fitted_at"] != before)):
        only = None
    items = list(iter_batches(db, scope, only=only))
    running = db.scalars(select(Batch).where(Batch.scope == scope, Batch.status == "running", Batch.n_readings > 0, *([Batch.id.in_(only)] if only is not None else []))).all()
    prepared, iso, total = [f for _, f in items], [None] * len(items), 0
    if base and items:
        prepared = [prepare(f, base, cfg) for _, f in items]
        flat = isolation_scores(pd.concat(prepared, ignore_index=True), base)
        ends = pd.Series([len(f) for f in prepared]).cumsum().tolist()
        iso = [flat[e - len(f):e] for e, f in zip(ends, prepared)]
    work = [(batch, find_events(raw, p, s, base, cfg, True)) for (batch, raw), p, s in zip(items, prepared, iso)]
    for i in range(0, len(work), 25):  # short transactions, so live readings are not kept waiting
        with _write_lock:
            for batch, events in work[i:i + 25]:
                total += len(events)
                _sync(db, batch, events)
            db.commit()
    for batch in running:  # read again right before the check: new readings may have arrived meanwhile
        total += _check(db, batch, cfg, base)[0]
    return {"batches": len(items) + len(running), "anomalies": total, "baseline_batches": base["n_batches"] if base else 0}


def _sync(db: Session, batch: Batch, events: list[dict]) -> list[Anomaly]:
    """Update events that still exist, add new ones and drop outdated ones. Acknowledged rows are never changed."""
    old = list(db.scalars(select(Anomaly).where(Anomaly.batch_pk == batch.id)))
    kept, new = set(), []
    for e in events:
        first, last = e.pop("first"), e.pop("last")
        match = next((o for o in old if o.id not in kept and o.variable == e["variable"] and o.method == e["method"] and first <= o.ts <= last), None)
        if match:
            kept.add(match.id)
            if not match.acknowledged:
                db.execute(update(Anomaly).where(Anomaly.id == match.id).values(**e))
        else:
            new.append(Anomaly(batch_pk=batch.id, created_at=datetime.now(), **e))
    if gone := [o.id for o in old if o.id not in kept and not o.acknowledged]:
        db.execute(delete(Anomaly).where(Anomaly.id.in_(gone)))
    db.add_all(new)
    db.flush()
    return new


def anomaly_dict(a: Anomaly, batch_id: str, cfg: ProcessConfig) -> dict:
    d = cfg.sensors.get(a.variable)
    return {"id": a.id, "batch_id": batch_id, "timestamp": a.ts, "phase": a.phase, "variable": a.variable,
            "label": d.label if d else "Phase duration" if a.variable == "phase_duration" else a.variable,
            "unit": d.unit if d else "min" if a.variable == "phase_duration" else "", "value": a.value, "baseline": a.baseline,
            "baseline_low": a.baseline_low, "baseline_high": a.baseline_high, "severity": a.severity, "method": a.method,
            "method_label": METHOD_LABEL.get(a.method, a.method), "explanation": a.explanation, "acknowledged": a.acknowledged, "score": a.score}


def control_chart(db: Session, batch: Batch, sensor: str, cfg: ProcessConfig) -> dict:
    raw = load_readings(db, batch.id)
    base = get_baseline(db, batch.scope, cfg)
    out = {"ts": raw.ts.tolist(), "elapsed": raw.elapsed.round(2).tolist(), "phase": raw.phase.tolist(),
           "value": _none(raw[sensor]) if sensor in raw else [None] * len(raw), "center": None, "low": None, "high": None,
           "reference_batches": base["n_batches"] if base else 0}
    if base and len(raw):
        minutes, mid, sig = phase_minutes(raw), pd.Series(index=raw.index, dtype=float), pd.Series(index=raw.index, dtype=float)
        for ph in raw.phase.unique():
            m = (raw.phase == ph).to_numpy()
            mid[m], sig[m] = expected(base, ph, sensor, minutes[m])
        k = cfg.anomaly.z_warning
        out |= {"center": _none(mid), "low": _none(mid - k * sig), "high": _none(mid + k * sig)}
    return out


def _none(s: pd.Series) -> list:
    return [None if pd.isna(v) else round(float(v), 5) for v in s]


def suspect_readings(db, ids: list[int], cfg) -> dict[int, list[str]]:
    """Variables with a critical anomaly per batch. Acknowledging one does not make the readings any better, so all count."""
    out: dict[int, list[str]] = {}
    for pk, var in db.execute(select(Anomaly.batch_pk, Anomaly.variable).where(Anomaly.batch_pk.in_(ids), Anomaly.severity == "critical").distinct().order_by(Anomaly.variable)):
        out.setdefault(pk, []).append(cfg.sensors[var].label if var in cfg.sensors else "Phase duration")
    return out
