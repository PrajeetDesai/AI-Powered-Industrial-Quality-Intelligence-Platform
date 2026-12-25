"""Dataset uploads, column mapping and ingestion history."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import delete, func, select

from backend.anomaly.service import detect_all
from backend.api.deps import DB, Body, Config, Scope
from backend.core.config import MAX_UPLOAD_MB
from backend.database.models import Batch, Dataset, DataVersion, ModelRecord
from backend.database.session import SessionLocal, load_config
from backend.ingestion.reader import read_path
from backend.ingestion.service import process_dataset, store_upload
from backend.ml.versions import record_version

router = APIRouter(prefix="/api/datasets", tags=["Datasets"])


class Mapping(Body):
    batch_id: str | None = None
    timestamp: str | None = None
    phase: str | None = None
    product: str | None = None
    line: str | None = None
    sensors: dict[str, str | None] = {}
    targets: dict[str, str | None] = {}
    phase_map: dict[str, str] = {}
    dayfirst: bool = False


class ProcessIn(Body):
    mapping: Mapping
    completed: bool = True


def _dict(d: Dataset, full: bool = False) -> dict:
    keys = ("id", "filename", "sha256", "size_bytes", "scope", "status", "summary", "created_at", "processed_at")
    return {k: getattr(d, k) for k in keys} | ({"columns": d.columns, "mapping": d.mapping, "issues": d.issues or []} if full else {})


def _preview(df) -> dict:
    few = [c for c in df.columns if df[c].nunique(dropna=True) <= 25]
    return {"rows": len(df), "sheets": df.attrs.get("sheets", []), "sample": [{c: None if pd.isna(v) else str(v) for c, v in zip(df.columns, row)} for row in df.head(8).itertuples(index=False, name=None)],
            "distinct": {c: sorted(df[c].dropna().astype(str).unique().tolist()) for c in few}}


def _need(db, dataset_id: int) -> Dataset:
    if d := db.get(Dataset, dataset_id):
        return d
    raise HTTPException(404, "Dataset not found.")


@router.get("")
def list_datasets(db: DB, scope: Scope):
    """All uploads, newest first. `batches_kept` counts the batches an upload created that still exist."""
    kept = dict(db.execute(select(Batch.dataset_id, func.count(Batch.id)).where(Batch.scope == scope, Batch.dataset_id.is_not(None)).group_by(Batch.dataset_id)).all())
    return [_dict(d) | {"batches_kept": kept.get(d.id, 0)} for d in db.scalars(select(Dataset).where(Dataset.scope == scope).order_by(Dataset.id.desc()))]


@router.get("/versions")
def versions(db: DB, scope: Scope):
    """How the training data developed, and which model versions were trained on each state of it."""
    used: dict[int, dict[str, list[int]]] = {}
    for target, version, info in db.execute(select(ModelRecord.target, ModelRecord.version, ModelRecord.info).where(ModelRecord.scope == scope).order_by(ModelRecord.version)):
        used.setdefault(info.get("data_version"), {}).setdefault(target, []).append(version)
    keys = ("number", "fingerprint", "source", "batches", "readings", "measurements", "first_batch", "last_batch", "created_at")
    return [{k: getattr(v, k) for k in keys} | {"models": {t: sorted(set(n)) for t, n in used.get(v.number, {}).items()}}
            for v in db.scalars(select(DataVersion).where(DataVersion.scope == scope).order_by(DataVersion.number.desc()))]


@router.get("/template")
def template(cfg: Config):
    """Empty CSV with one column per configured field."""
    cols = ["Batch ID", "Timestamp", "Phase", "Product", "Line", *(d.label for d in cfg.sensors.values()), *(d.label for d in cfg.targets.values())]
    return Response("\ufeff" + ",".join(cols) + "\n", media_type="text/csv", headers={"Content-Disposition": "attachment; filename=industrial_ai_template.csv"})


@router.post("/upload", status_code=201)
def upload(file: UploadFile, db: DB, cfg: Config):
    """Store the original CSV or Excel file and return a preview with a suggested mapping. Uploads are always production data."""
    data = file.file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {MAX_UPLOAD_MB} MB.")
    ds, df = store_upload(db, file.filename or "upload", data, "production", cfg)
    same = db.scalar(select(Dataset).where(Dataset.sha256 == ds.sha256, Dataset.scope == "production", Dataset.id != ds.id, Dataset.status == "processed").limit(1))
    return _dict(ds, True) | {"preview": _preview(df), "duplicate_of": _dict(same) if same else None}


@router.get("/{dataset_id}")
def get_dataset(dataset_id: int, db: DB, preview: bool = False):
    d = _need(db, dataset_id)
    return _dict(d, True) | ({"preview": _preview(read_path(d.stored_path))} if preview else {})


def _detect(scope: str, ids: list[int]) -> None:
    with SessionLocal() as db:
        detect_all(db, scope, load_config(db), only=ids)


@router.post("/{dataset_id}/process")
def process(dataset_id: int, body: ProcessIn, db: DB, cfg: Config, tasks: BackgroundTasks):
    """Validate the file with the given mapping and store batches, readings and lab results."""
    d = _need(db, dataset_id)
    if d.scope != "production":
        raise HTTPException(409, "Demo datasets are generated and cannot be processed again.")
    result = process_dataset(db, d, body.mapping.model_dump(), cfg, body.completed)
    record_version(db, d.scope, f"Import of {d.filename}")
    if result["summary"]["readings_added"]:
        tasks.add_task(_detect, d.scope, sorted(result["changed"]))
    return _dict(d, True) | {k: result[k] for k in ("status", "summary", "issues")}


@router.get("/{dataset_id}/original")
def original(dataset_id: int, db: DB):
    """Download the untouched original file."""
    d = _need(db, dataset_id)
    if not Path(d.stored_path).exists():
        raise HTTPException(404, "The original file is missing on disk.")
    return FileResponse(d.stored_path, filename=d.filename, media_type="application/octet-stream")


@router.delete("/{dataset_id}")
def remove(dataset_id: int, db: DB, remove_batches: bool = False):
    """Delete an upload. Its batches stay unless `remove_batches` is set."""
    d = _need(db, dataset_id)
    n = db.scalar(select(func.count(Batch.id)).where(Batch.dataset_id == d.id)) if remove_batches else 0
    if remove_batches:
        db.execute(delete(Batch).where(Batch.dataset_id == d.id))
    path = Path(d.stored_path)
    db.delete(d)
    db.commit()
    record_version(db, d.scope, f"Deleted the import of {d.filename}")
    path.unlink(missing_ok=True)
    return {"deleted": dataset_id, "batches_removed": n, "at": datetime.now()}
