"""Quality prediction for complete, phase-limited and partial batches, with history and uncertainty."""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from backend.core.config import MODEL_DIR, ProcessConfig
from backend.database.models import Batch, ModelRecord, Prediction
from backend.database.session import SessionLocal, load_config
from backend.features.engineering import array_features, array_sequence, cut, feature_names, to_arrays
from backend.ingestion.service import load_readings
from backend.ml.dataset import Snapshots, make_snapshot
from backend.preprocessing.cleaning import clean_batch

log = logging.getLogger("industrial_ai.prediction")
_cache: OrderedDict[str, dict] = OrderedDict()
_lock = threading.Lock()


class PredictionUnavailable(ValueError):
    pass


def load_bundle(rec: ModelRecord) -> dict:
    """Load a stored model with its own preprocessing configuration (small LRU cache)."""
    with _lock:
        if rec.path in _cache:
            _cache.move_to_end(rec.path)
            return _cache[rec.path]
        path = MODEL_DIR / rec.path
        if not path.exists():
            raise PredictionUnavailable(f"The model file for {rec.target} is missing. Train the models again.")
        try:
            bundle = joblib.load(path)
        except Exception as exc:
            log.exception("model file %s cannot be read", rec.path)
            raise PredictionUnavailable(f"The model file for {rec.target} cannot be read. Train the models again.") from exc
        _cache[rec.path] = bundle
        bundle["cfg"] = ProcessConfig(**bundle["config"])
        while len(_cache) > 12:
            _cache.popitem(last=False)
        return bundle


def forget_bundle(path: str) -> None:
    with _lock:
        _cache.pop(path, None)


def warm_up(scope: str) -> None:
    """Load the models in use and the explanation library before the first click. On older computers that import takes seconds."""
    time.sleep(2)  # the first page comes first
    try:
        with SessionLocal() as db:
            models = list(active_models(db, scope, load_config(db)).values())
            for m in models:
                load_bundle(m)
        if models:
            import shap  # noqa: F401
    except Exception as exc:  # nothing here is needed for the platform to work
        log.warning("warm-up stopped: %s", exc)


def active_models(db: Session, scope: str, cfg: ProcessConfig) -> dict[str, ModelRecord]:
    """The model in use for each quality parameter, in the order of the settings.

    Only models trained in the same scope: a demo model can never score a production batch."""
    found = {m.target: m for m in db.scalars(select(ModelRecord).where(ModelRecord.scope == scope, ModelRecord.active.is_(True)))}
    return {t: found[t] for t in cfg.targets if t in found}


def spec_status(value: float, lower: float | None, upper: float | None, tdef) -> str:
    if tdef is None or (tdef.lsl is None and tdef.usl is None):
        return "no_spec"
    lsl, usl = tdef.lsl if tdef.lsl is not None else -np.inf, tdef.usl if tdef.usl is not None else np.inf
    if not lsl <= value <= usl:
        return "out_of_spec"
    return "at_risk" if lower is not None and (lower < lsl or upper > usl) else "in_spec"


def snapshot_for(db: Session, batch: Batch, bundle: dict, *, phase=None, progress=None, until=None):
    """Clean and featurise a batch up to a cut-off using the configuration the model was trained with."""
    cfg = bundle["cfg"]
    raw = load_readings(db, batch.id)
    part = _known(raw, cfg, phase=phase, progress=progress, until=until)
    whole = len(part) == len(raw) and batch.status == "completed"
    df, report = clean_batch(part, cfg)
    return make_snapshot(df, cfg, batch.id, whole, batch.start_time), df, report, whole


def _known(raw: pd.DataFrame, cfg: ProcessConfig, **point) -> pd.DataFrame:
    """The readings a prediction for this point of the batch may use."""
    if point.get("phase") and point["phase"] not in cfg.phase_names:
        raise PredictionUnavailable(f"Unknown phase '{point['phase']}'.")
    part = cut(raw, cfg=cfg, **point) if len(raw) else raw
    if len(part) < 2:
        raise PredictionUnavailable("At least two sensor readings are needed at this point of the batch.")
    return part


def extrapolation(bundle: dict, x: np.ndarray) -> float:
    """Share of features outside the range seen in training; intervals are not reliable when this is large."""
    lo, hi = bundle["range"]
    pad = 0.05 * np.where(np.isfinite(hi - lo), hi - lo, 0)
    ok = np.isfinite(x) & np.isfinite(lo) & np.isfinite(hi)
    return float(((x < lo - pad) | (x > hi + pad))[ok].mean()) if ok.any() else 1.0


def predict(db: Session, batch: Batch, cfg: ProcessConfig, *, phase: str | None = None, progress: float | None = None,
            until: datetime | None = None, trigger: str = "manual", store: bool = True) -> dict:
    rows, snaps, report, last = [], {}, {}, None
    for target, rec in _models(db, batch, cfg).items():
        b = load_bundle(rec)
        key = str(b["cfg"].feature_signature())
        if key not in snaps:
            snaps[key] = snapshot_for(db, batch, b, phase=phase, progress=progress, until=until)
        snap, df, report, whole = snaps[key]
        last = df.iloc[-1]
        mode = "batch" if whole else "phase" if phase else "partial"
        rows.append(_result(batch, rec, b, cfg, float(b["model"].predict(snap)[0]), snap.X[0], last, mode, trigger))
    if store:
        db.add_all(rows)
        db.commit()
    return {"batch_id": batch.batch_id, "scope": batch.scope, "demo": batch.scope == "demo", "phase": last.phase if last is not None else None,
            "reading_ts": last.ts if last is not None else None, "cleaning": report, "predictions": [prediction_dict(r, cfg) for r in rows]}


def _models(db: Session, batch: Batch, cfg: ProcessConfig) -> dict[str, ModelRecord]:
    if models := active_models(db, batch.scope, cfg):
        return models
    kind = "demo" if batch.scope == "demo" else "production"
    raise PredictionUnavailable(f"No trained {kind} model yet. Train models on {kind} data first.")


def _result(batch: Batch, rec: ModelRecord, b: dict, cfg: ProcessConfig, value: float, x: np.ndarray, last, mode: str, trigger: str) -> Prediction:
    """One predicted value with its interval. `last` is the newest reading it was allowed to use."""
    half = b["widths"].get(last.phase, b["widths"]["*"])
    return Prediction(
        batch_pk=batch.id, scope=batch.scope, target=rec.target, value=value, lower=value - half, upper=value + half,
        status=spec_status(value, value - half, value + half, cfg.targets[rec.target]), phase=last.phase,
        progress=1.0 if mode == "batch" else round(float(min(0.99, last.elapsed / b["cfg"].planned_total)), 4), reading_ts=last.ts.to_pydatetime(),
        model_id=rec.id, algorithm=rec.algorithm, trigger=trigger, mode=mode, in_training=batch.id in b["train_batches"],
        extrapolation=round(extrapolation(b, x), 4), created_at=datetime.now())


def predict_course(db: Session, batch: Batch, cfg: ProcessConfig, points: list[dict]) -> list[dict]:
    """What predict() says for several points of a batch, in one go and without storing anything. A point is {"phase": name} or {"progress": share}.

    Cleaning only ever looks backwards. So the batch is cleaned once, and the first n rows are what cleaning the first n readings alone would give."""
    out: list[dict] = [{"predictions": []} for _ in points]
    raw, cleaned = load_readings(db, batch.id), {}
    for rec in _models(db, batch, cfg).values():
        b = load_bundle(rec)
        own, key = b["cfg"], str(b["cfg"].feature_signature())
        if key not in cleaned:
            whole = clean_batch(raw, own)[0] if len(raw) else raw
            cleaned[key] = whole, to_arrays(whole, own) if len(raw) else None
        df, arrays = cleaned[key]
        X, S, rows, at = [], [], [], []
        for i, point in enumerate(points):
            try:
                part = _known(raw, own, **point)
            except PredictionUnavailable as exc:
                out[i]["error"] = str(exc)
                continue
            n, (t, V, ph) = len(part), arrays
            if part.index[-1] != n - 1:  # phases that come back later leave gaps, so this part has to be cleaned on its own
                alone = clean_batch(part, own)[0]
                (t, V, ph), last = to_arrays(alone, own), alone.iloc[-1]
            else:
                last = df.iloc[n - 1]
            X.append(array_features(t[:n], V[:n], ph[:n], own))
            S.append(array_sequence(t[:n], V[:n], ph[:n], own))
            rows.append((last, "batch" if n == len(raw) and batch.status == "completed" else "phase" if point.get("phase") else "partial"))
            at.append(i)
        if not at:
            continue
        meta = pd.DataFrame({"batch_pk": batch.id, "start": batch.start_time, "phase": [r.phase for r, _ in rows], "complete": [m == "batch" for _, m in rows],
                             "progress": [min(1.0, float(r.elapsed) / own.planned_total) for r, _ in rows]})
        values = b["model"].predict(Snapshots(np.array(X), np.array(S), meta, feature_names(own)))
        for i, value, x, (last, mode) in zip(at, values, X, rows):
            out[i]["phase"] = last.phase
            out[i]["predictions"].append(prediction_dict(_result(batch, rec, b, cfg, float(value), x, last, mode, "course"), cfg))
    return out


def prediction_dict(p: Prediction, cfg: ProcessConfig) -> dict:
    t = cfg.targets.get(p.target)
    return {"id": p.id, "target": p.target, "label": t.label if t else p.target, "unit": t.unit if t else "", "decimals": t.decimals if t else 3,
            "value": p.value, "lower": p.lower, "upper": p.upper, "lsl": t.lsl if t else None, "usl": t.usl if t else None, "status": p.status,
            "phase": p.phase, "progress": p.progress, "reading_ts": p.reading_ts, "algorithm": p.algorithm, "model_id": p.model_id,
            "trigger": p.trigger, "mode": p.mode, "in_training": p.in_training, "extrapolation": p.extrapolation, "created_at": p.created_at,
            "demo": p.scope == "demo"}


def latest_predictions(db: Session, batch_pks: list[int], cfg: ProcessConfig) -> dict[int, list[dict]]:
    """The current prediction per target for each batch: the one that used the most readings.

    A prediction from part of a batch never replaces it, however late somebody asked for it."""
    out: dict[int, dict[str, dict]] = {}
    p = aliased(Prediction)
    for target in cfg.targets:
        current = select(p.id).where(p.batch_pk == Batch.id, p.target == target).order_by(p.reading_ts.desc(), p.id.desc()).limit(1).scalar_subquery()
        for i in range(0, len(batch_pks), 500):
            for row in db.scalars(select(Prediction).where(Prediction.id.in_(select(current).where(Batch.id.in_(batch_pks[i:i + 500]))))):
                out.setdefault(row.batch_pk, {})[target] = prediction_dict(row, cfg)
    return {k: [v[t] for t in cfg.targets if t in v] for k, v in out.items()}
