"""Which data and settings a model was trained with. Used for the version history and to skip training that would change nothing."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from importlib import metadata

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import ProcessConfig
from backend.database.models import Batch, DataVersion, ModelRecord, QualityMeasurement
from backend.ml.algorithms import LABELS
from backend.ml.keras_runtime import cached

PIPELINE = 2  # raise this when cleaning, features or algorithm settings change in the code, so that older models count as outdated
LIBRARIES = {"ridge": ["scikit-learn"], "random_forest": ["scikit-learn"], "xgboost": ["xgboost"], "catboost": ["catboost"], "lstm": ["keras", "tensorflow"]}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def settings_hash(cfg: ProcessConfig) -> str:
    """Everything in the settings that changes what a model learns or how it is judged."""
    t = cfg.training
    return _hash([PIPELINE, cfg.feature_signature(), t.cv_folds, t.test_fraction, t.snapshots_per_phase, t.lstm_epochs, t.interval_coverage])


def libraries(algorithm: str) -> dict[str, str]:
    out = {}
    for name in LIBRARIES[algorithm]:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return out


def labelled(db: Session, scope: str) -> pd.DataFrame:
    """One row per finished batch and lab result. Stored readings never change, so their count and the time a batch was created identify them."""
    q = (select(QualityMeasurement.target, Batch.batch_id, Batch.created_at, Batch.start_time, Batch.end_time, Batch.n_readings, QualityMeasurement.value)
         .join(Batch, Batch.id == QualityMeasurement.batch_pk).where(Batch.scope == scope, Batch.status == "completed", Batch.n_readings > 1)
         .order_by(Batch.start_time, Batch.id, QualityMeasurement.target))
    return pd.DataFrame(db.execute(q).all(), columns=["target", "batch_id", "created_at", "start_time", "end_time", "n_readings", "value"])


def data_hash(rows: pd.DataFrame, target: str | None = None) -> str:
    rows = rows if target is None else rows[rows.target == target]
    return _hash(rows.astype(str).to_numpy().tolist())


def record_version(db: Session, scope: str, source: str, rows: pd.DataFrame | None = None) -> DataVersion | None:
    """The data version for the current training data. A new one is only written when something changed."""
    rows = labelled(db, scope) if rows is None else rows
    if rows.empty:
        return None
    last = db.scalar(select(DataVersion).where(DataVersion.scope == scope).order_by(DataVersion.number.desc()).limit(1))
    mark = data_hash(rows)
    if last and last.fingerprint == mark:
        return last
    batches = rows.drop_duplicates("batch_id")
    version = DataVersion(scope=scope, number=(last.number if last else 0) + 1, fingerprint=mark, source=source[:300], batches=len(batches), readings=int(batches.n_readings.sum()),
                          measurements={k: int(v) for k, v in rows.target.value_counts().sort_index().items()},
                          first_batch=batches.start_time.iloc[0], last_batch=batches.start_time.iloc[-1])
    db.add(version)
    db.commit()
    return version


@dataclass
class Plan:
    """What a training request means for one target."""
    batches: int
    data_hash: str
    settings_hash: str
    todo: list[str] = field(default_factory=list)
    fresh: list[ModelRecord] = field(default_factory=list)  # models of the newest version that already used exactly this data and these settings
    notes: dict[str, str] = field(default_factory=dict)


def plan_training(db: Session, scope: str, cfg: ProcessConfig, rows: pd.DataFrame, targets: list[str], algorithms: list[str], force: bool = False) -> dict[str, Plan]:
    out, marks = {}, settings_hash(cfg)
    newest = dict(db.execute(select(ModelRecord.target, func.max(ModelRecord.version)).where(ModelRecord.scope == scope).group_by(ModelRecord.target)).all())
    runtime = cached()
    for t in targets:
        n = int((rows.target == t).sum())
        p = out[t] = Plan(n, data_hash(rows, t), marks)
        if n < cfg.training.min_batches:
            continue
        if not force and t in newest:
            models = db.scalars(select(ModelRecord).where(ModelRecord.scope == scope, ModelRecord.target == t, ModelRecord.version == newest[t])).all()
            same = [(m.info.get("data_hash"), m.info.get("settings_hash"), m.info.get("libraries")) == (p.data_hash, marks, libraries(m.algorithm)) for m in models]
            p.fresh = list(models) if all(same) else []
        have = {m.algorithm for m in p.fresh}
        for a in algorithms:
            if a in have:
                continue
            if a == "lstm" and n < cfg.training.min_batches_lstm:
                p.notes[a] = f"skipped: {n} batches, {cfg.training.min_batches_lstm} needed for sequence learning"
            elif a == "lstm" and runtime and not runtime["backend"]:
                p.notes[a] = f"skipped: no working Keras backend ({runtime['attempts']})"
            else:
                p.todo.append(a)
    return out


def up_to_date_text(plans: dict[str, Plan], cfg: ProcessConfig) -> str:
    names = ", ".join(f"{cfg.targets[t].label} (version {p.fresh[0].version}, {', '.join(LABELS[m.algorithm] for m in p.fresh)})" for t, p in plans.items() if p.fresh)
    return f"Nothing to train: the data and the settings have not changed since these models were trained: {names}."
