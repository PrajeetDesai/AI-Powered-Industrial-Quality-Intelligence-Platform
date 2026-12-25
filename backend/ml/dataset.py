"""Training table: several partial-batch snapshots per finished batch, labelled with the final lab result."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import ProcessConfig
from backend.database.models import Batch, QualityMeasurement, SensorReading
from backend.features.engineering import array_features, array_sequence, cutoffs, feature_names, snapshot_features, snapshot_sequence, to_arrays
from backend.ingestion.service import readings_frame
from backend.preprocessing.cleaning import clean_batch


@dataclass
class Snapshots:
    X: np.ndarray  # (n, features)
    S: np.ndarray  # (n, steps, sensors + 1)
    meta: pd.DataFrame  # batch_pk, start, phase, progress, complete
    names: list[str]

    def take(self, mask) -> "Snapshots":
        return Snapshots(self.X[mask], self.S[mask], self.meta.iloc[mask].reset_index(drop=True), self.names)

    def of(self, batches) -> "Snapshots":
        return self.take(self.meta.batch_pk.isin(batches).to_numpy())

    def __len__(self):
        return len(self.X)


def make_snapshot(df: pd.DataFrame, cfg: ProcessConfig, batch_pk: int = 0, complete: bool = False, start=None) -> Snapshots:
    """One snapshot from cleaned readings, built exactly like a training row."""
    meta = pd.DataFrame([{"batch_pk": batch_pk, "start": start, "phase": df.phase.iloc[-1], "complete": complete,
                          "progress": min(1.0, float(df.elapsed.iloc[-1]) / cfg.planned_total)}])
    return Snapshots(snapshot_features(df, cfg)[None], snapshot_sequence(df, cfg)[None], meta, feature_names(cfg))


def iter_batches(db: Session, scope: str, *, only: list[int] | None = None):
    """Yield (finished batch, raw readings) in chronological order with one streaming query."""
    where = [Batch.scope == scope, Batch.status == "completed"] + ([Batch.id.in_(only)] if only is not None else [])
    batches = {b.id: b for b in db.scalars(select(Batch).where(*where, Batch.n_readings > 0))}
    q = (select(SensorReading.batch_pk, SensorReading.ts, SensorReading.phase, SensorReading.values)
         .join(Batch, Batch.id == SensorReading.batch_pk)
         .where(*where)
         .order_by(Batch.start_time, Batch.id, SensorReading.ts))
    for pk, rows in groupby(db.execute(q).yield_per(5000), key=lambda r: r[0]):
        if pk in batches:  # a batch may finish between the two queries
            yield batches[pk], readings_frame([r[1:] for r in rows])


def build_training_data(db: Session, scope: str, cfg: ProcessConfig) -> tuple[Snapshots, pd.DataFrame]:
    """Return snapshots and a (batch_pk x target) table of lab results."""
    q = select(QualityMeasurement).join(Batch, Batch.id == QualityMeasurement.batch_pk).where(Batch.scope == scope)
    y: dict[int, dict] = {}
    for m in db.scalars(q):
        y.setdefault(m.batch_pk, {})[m.target] = m.value
    X, S, meta = [], [], []
    for batch, raw in iter_batches(db, scope):
        if batch.id not in y or len(raw) < 2:
            continue
        df, _ = clean_batch(raw, cfg)
        t, V, ph = to_arrays(df, cfg)
        for e in cutoffs(df, cfg):  # each snapshot sees the first e readings and nothing else
            X.append(array_features(t[:e], V[:e], ph[:e], cfg))
            S.append(array_sequence(t[:e], V[:e], ph[:e], cfg))
            meta.append((batch.id, batch.start_time, df.phase.iloc[e - 1], e == len(df), min(1.0, float(t[e - 1]) / cfg.planned_total)))
    names = feature_names(cfg)
    if set(names) & set(cfg.targets):
        raise ValueError("a quality target is used as a feature")
    steps = (0, cfg.training.sequence_steps, len(cfg.sensors) + 1)
    data = Snapshots(np.array(X) if X else np.empty((0, len(names))), np.array(S) if S else np.empty(steps),
                     pd.DataFrame(meta, columns=["batch_pk", "start", "phase", "complete", "progress"]), names)
    return data, pd.DataFrame.from_dict(y, orient="index")
