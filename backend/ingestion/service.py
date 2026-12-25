"""Turning validated rows into batches, readings, phases and quality measurements."""
from __future__ import annotations

import hashlib
import logging
import math
import threading
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from backend.core.config import UPLOAD_DIR, ProcessConfig
from backend.database.models import Batch, Dataset, ProductionPhase, QualityMeasurement, SensorReading
from backend.ingestion.identify import DEFAULT_LINE, identify_batches
from backend.ingestion.reader import IngestionError, read_path, read_table, suggest_mapping
from backend.ingestion.validation import assign_phases, validate_frame

log = logging.getLogger("industrial_ai.ingestion")
_ingest_lock = threading.Lock()  # parallel requests for the same new batch must not collide
CHUNK = 25  # batches per transaction, so that live readings get their turn during a large import
STORED = "reading already stored"


def store_upload(db: Session, filename: str, data: bytes, scope: str, cfg: ProcessConfig) -> tuple[Dataset, pd.DataFrame]:
    """Save the original file byte for byte under a generated name and record it."""
    name = Path(filename.replace("\\", "/")).name[:255] or "upload"
    ext = Path(name).suffix.lower()
    df = read_table(data, ext)
    sha = hashlib.sha256(data).hexdigest()
    ds = Dataset(filename=name, stored_path="", sha256=sha, size_bytes=len(data), scope=scope,
                 columns=list(df.columns), mapping=suggest_mapping(list(df.columns), cfg))
    db.add(ds)
    db.flush()
    path = UPLOAD_DIR / f"{ds.id:05d}_{sha[:10]}{ext}"
    path.write_bytes(data)
    ds.stored_path = str(path)
    db.commit()
    return ds, df


def check_mapping(mapping: dict, columns: list[str], cfg: ProcessConfig) -> dict:
    m = {k: mapping.get(k) or None for k in ("batch_id", "timestamp", "phase", "product", "line")}
    m["sensors"] = {k: c for k, c in (mapping.get("sensors") or {}).items() if c}
    m["targets"] = {k: c for k, c in (mapping.get("targets") or {}).items() if c}
    m["phase_map"] = mapping.get("phase_map") or {}
    m["dayfirst"] = bool(mapping.get("dayfirst"))
    m["auto_batch"] = not m["batch_id"]
    if m["auto_batch"] and not (m["timestamp"] and m["sensors"]):
        raise IngestionError("Map a column to Batch ID. Batches can only be recognised without it when the file has a Timestamp and sensor columns.")
    if m["sensors"] and not m["timestamp"]:
        raise IngestionError("Sensor columns need a Timestamp column.")
    if not m["sensors"] and not m["targets"]:
        raise IngestionError("Map at least one sensor or one quality parameter.")
    for group, known in (("sensors", cfg.sensors), ("targets", cfg.targets)):
        if unknown := set(m[group]) - set(known):
            raise IngestionError(f"Unknown {group}: {sorted(unknown)}")
    used = [m[k] for k in ("batch_id", "timestamp", "phase", "product", "line") if m[k]] + list(m["sensors"].values()) + list(m["targets"].values())
    if missing := [c for c in used if c not in columns]:
        raise IngestionError(f"Columns not in the file: {missing}")
    if twice := sorted({c for c in used if used.count(c) > 1}):
        raise IngestionError(f"Columns mapped more than once: {twice}")
    return m


def process_dataset(db: Session, ds: Dataset, mapping: dict, cfg: ProcessConfig, completed: bool = True) -> dict:
    """Import a stored file and return the result of this run, see `ingest_frame`.

    The dataset keeps the record of its import. A repeated import that changes nothing does not overwrite it."""
    df = read_path(ds.stored_path)
    m = check_mapping(mapping, list(df.columns), cfg)
    result = ingest_frame(db, df, m, cfg, ds.scope, dataset_id=ds.id, completed=completed, check_future=ds.scope != "demo")
    result["status"] = "processed" if result["summary"]["rows_accepted"] or result["summary"]["measurements"] or result["summary"]["issue_counts"].get(STORED) else "failed"
    if result["changed"] or ds.status != "processed":
        ds.mapping, ds.summary, ds.issues, ds.status, ds.processed_at = m, result["summary"], result["issues"], result["status"], datetime.now()
    db.commit()
    log.info("import of %s: %s of %s rows, %s batches, issues %s", ds.filename, result["summary"]["rows_accepted"], result["summary"]["rows_total"],
             result["summary"]["batches_touched"], {k: n for k, n in result["summary"]["issue_counts"].items() if n})
    return result


def ingest_frame(db: Session, df: pd.DataFrame, mapping: dict, cfg: ProcessConfig, scope: str, *,
                 dataset_id: int | None = None, completed: bool = False, check_future: bool = True,
                 live: bool = False) -> dict:
    """Shared by file uploads, the sensor API and the demo simulator, so all data is validated the same way."""
    clean, issues = validate_frame(df, mapping, cfg, check_future=check_future)
    sensors, targets = list(mapping.get("sensors") or {}), list(mapping.get("targets") or {})
    auto = clean.batch_id.isna()
    totals = {"rows_accepted": 0, "readings_added": 0, "measurements": 0, "batches_created": 0}
    touched: dict[int, Batch] = {}
    changed: set[int] = set()  # batches with new readings, new lab results or a new status; repeated data changes nothing
    if auto.any():
        with _ingest_lock:
            clean.loc[auto, "batch_id"] = identify_batches(db, clean[auto], cfg, scope, mapping.get("phase_map") or {})
        clean.loc[auto, "line"] = clean.line[auto].fillna(DEFAULT_LINE)
    named = set(clean.batch_id[auto])  # batches whose ID was worked out here
    groups = list(clean.groupby("batch_id", sort=False))
    for i in range(0, len(groups), CHUNK):
        with _ingest_lock:
            part = groups[i:i + CHUNK]
            q = select(Batch).where(Batch.scope == scope, Batch.batch_id.in_([bid for bid, _ in part])).execution_options(populate_existing=True)
            found = {b.batch_id: b for b in db.scalars(q)}
            lab = _stored_quality(db, [b.id for b in found.values()]) if targets else {}
            for bid, g in part:
                batch = found.get(bid)
                if batch and live and batch.status == "completed":
                    known = _stored(db, batch, g.ts)
                    issues.add(STORED, g._row[known])
                    issues.add("batch is already completed", g._row[~known], "batch_id", [bid] * int((~known).sum()))
                    continue
                if created := batch is None:
                    batch = Batch(batch_id=str(bid), scope=scope, dataset_id=dataset_id, status="running", progress=0.0, n_readings=0)
                    db.add(batch)
                    db.flush()
                    totals["batches_created"] += 1
                for col in ("product", "line"):
                    if (seen := g[col].dropna()).size:
                        setattr(batch, col, str(seen.iloc[-1]))
                if sensors:
                    n = _add_readings(db, batch, g, sensors, mapping, cfg, issues)
                    totals["readings_added"] += n
                    totals["rows_accepted"] += n
                    if n:
                        changed.add(batch.id)
                for t in targets:
                    v = g[t].dropna()
                    if v.size:
                        if _set_quality(db, lab, batch, t, float(v.iloc[-1])):
                            changed.add(batch.id)
                        totals["measurements"] += 1
                if targets:
                    if not sensors:
                        totals["rows_accepted"] += int(g[targets].notna().any(axis=1).sum())
                    batch.end_time = batch.end_time or (g.ts.max().to_pydatetime() if g.ts.notna().any() else None)
                if created and bid in named and batch.start_time:  # the line moved on, so its earlier batches are finished
                    q = select(Batch).where(Batch.scope == scope, Batch.line == batch.line, Batch.status == "running", Batch.start_time < batch.start_time)
                    for old in db.scalars(q).all():
                        complete_batch(old)
                        touched[old.id] = old
                        changed.add(old.id)
                if completed and batch.status != "completed":
                    complete_batch(batch)
                    changed.add(batch.id)
                touched[batch.id] = batch
            db.commit()
    missing = {k: int(clean[k].isna().sum()) for k in sensors}
    return {
        "batches": list(touched.values()),
        "changed": changed,
        "issues": issues.items,
        "summary": {
            "rows_total": len(df), "rows_rejected": len(df) - totals["rows_accepted"], "batches_touched": len(touched), "batches_changed": len(changed), "batches_recognised": len(named), **totals,
            "missing_values": {k: v for k, v in missing.items() if v}, "issue_counts": dict(issues.counts),
        },
    }


def _stored(db: Session, batch: Batch, ts: pd.Series) -> pd.Series:
    """Which of these times the batch already has a reading for."""
    span = SensorReading.ts.between(ts.min().to_pydatetime(), ts.max().to_pydatetime())
    return ts.isin(set(db.scalars(select(SensorReading.ts).where(SensorReading.batch_pk == batch.id, span))))


def _add_readings(db: Session, batch: Batch, g: pd.DataFrame, sensors: list[str], mapping: dict, cfg: ProcessConfig, issues) -> int:
    rows = g[g[sensors].notna().any(axis=1)].sort_values("ts")
    fresh = not batch.n_readings
    if len(rows) and not fresh:
        known = _stored(db, batch, rows.ts)
        issues.add(STORED, rows._row[known])
        rows = rows[~known]
    if not len(rows):
        return 0
    start = min(rows.ts.iloc[0].to_pydatetime(), batch.start_time or datetime.max)
    phases = assign_phases(rows, start, cfg, mapping.get("phase_map") or {}, issues)
    stored = [(t, p, {k: (None if v is None or math.isnan(v) else float(v)) for k, v in row.items()})
              for t, p, row in zip(rows.ts.dt.to_pydatetime(), phases, rows[sensors].to_dict("records"))]
    db.execute(insert(SensorReading), [{"batch_pk": batch.id, "ts": t, "phase": p, "values": v} for t, p, v in stored])
    refresh_batch(db, batch, cfg, readings_frame(stored) if fresh else None)
    return len(rows)


def _stored_quality(db: Session, batch_pks: list[int]) -> dict[tuple[int, str], QualityMeasurement]:
    return {(m.batch_pk, m.target): m for m in db.scalars(select(QualityMeasurement).where(QualityMeasurement.batch_pk.in_(batch_pks)))}


def _set_quality(db: Session, stored: dict, batch: Batch, target: str, value: float) -> bool:
    """Store a lab result and return whether it is new or different.

    A correction keeps the time of the first result: predictions made after that moment never count as made without knowing it."""
    if row := stored.get((batch.id, target)):
        same, row.value = row.value == value, value
        return not same
    stored[(batch.id, target)] = row = QualityMeasurement(batch_pk=batch.id, target=target, value=value)
    db.add(row)
    return True


def record_quality(db: Session, batch: Batch, values: dict[str, float]) -> None:
    stored = _stored_quality(db, [batch.id])
    for target, value in values.items():
        _set_quality(db, stored, batch, target, value)


def complete_batch(batch: Batch) -> None:
    batch.status, batch.progress = "completed", 1.0


def load_readings(db: Session, batch_pk: int) -> pd.DataFrame:
    """Raw readings in time order: ts, phase, elapsed minutes and one column per sensor."""
    rows = db.execute(select(SensorReading.ts, SensorReading.phase, SensorReading.values)
                      .where(SensorReading.batch_pk == batch_pk).order_by(SensorReading.ts)).all()
    return readings_frame(rows)


def readings_frame(rows) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["ts", "phase", "elapsed"])
    df = pd.DataFrame([r[2] for r in rows], dtype=float)
    ts = pd.Series(pd.to_datetime([r[0] for r in rows]))
    df.insert(0, "ts", ts)
    df.insert(1, "phase", [r[1] for r in rows])
    df.insert(2, "elapsed", (ts - ts.iloc[0]).dt.total_seconds() / 60)
    return df


def refresh_batch(db: Session, batch: Batch, cfg: ProcessConfig, df: pd.DataFrame | None = None) -> None:
    """Recompute start, end, phase, progress and per-phase statistics. `df` saves reading back what was just stored."""
    df = load_readings(db, batch.id) if df is None else df
    if df.empty:
        return
    batch.start_time, batch.end_time = df.ts.iloc[0].to_pydatetime(), df.ts.iloc[-1].to_pydatetime()
    batch.current_phase, batch.n_readings = df.phase.iloc[-1], len(df)
    if batch.status != "completed":
        batch.progress = round(min(0.99, float(df.elapsed.iloc[-1]) / cfg.planned_total), 4)
    db.execute(delete(ProductionPhase).where(ProductionPhase.batch_pk == batch.id))
    sensors = [c for c in df.columns if c in cfg.sensors]
    order = {n: i for i, n in enumerate(cfg.phase_names)}
    V, names, ts = df[sensors].to_numpy(float), df.phase.to_numpy(), df.ts.to_numpy()
    for name in dict.fromkeys(names):
        idx = np.flatnonzero(names == name)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # a sensor without data in this phase gives null
            rows = {k: f(V[idx], axis=0) for k, f in (("mean", np.nanmean), ("min", np.nanmin), ("max", np.nanmax), ("std", np.nanstd))}
        stats = {s: {k: (round(float(v[j]), 4) if np.isfinite(v[j]) else None) for k, v in rows.items()} for j, s in enumerate(sensors)}
        db.add(ProductionPhase(batch_pk=batch.id, name=name, position=order.get(name, 99), n_readings=len(idx), stats=stats,
                               start_time=pd.Timestamp(ts[idx[0]]).to_pydatetime(), end_time=pd.Timestamp(ts[idx[-1]]).to_pydatetime()))


def get_batch(db: Session, batch_id: str, scope: str) -> Batch | None:
    return db.scalar(select(Batch).where(Batch.scope == scope, Batch.batch_id == batch_id))


def count_completed(db: Session, scope: str) -> int:
    return db.scalar(select(func.count(Batch.id)).where(Batch.scope == scope, Batch.status == "completed", Batch.n_readings > 0)) or 0
