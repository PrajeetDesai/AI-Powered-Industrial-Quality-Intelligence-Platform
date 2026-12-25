"""Model training, comparison and activation."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select, update

from backend.api.deps import DB, Body, Config, Scope, need_target
from backend.core.config import MODEL_DIR
from backend.database.models import ModelRecord, TrainingJob
from backend.ml.algorithms import LABELS
from backend.ml.jobs import running_job, start_job, sync_jobs
from backend.ml.versions import labelled, plan_training, up_to_date_text
from backend.prediction.engine import forget_bundle

router = APIRouter(prefix="/api/models", tags=["Models"])


class TrainIn(Body):
    targets: list[str] | None = None
    algorithms: list[Literal["ridge", "random_forest", "xgboost", "catboost", "lstm"]] | None = None
    force: bool = Field(False, description="Train again even when the data and the settings have not changed")


def job_dict(j: TrainingJob) -> dict:
    return {k: getattr(j, k) for k in ("id", "scope", "status", "progress", "message", "params", "result", "error", "created_at", "finished_at")}


def model_dict(m: ModelRecord, cfg) -> dict:
    t = cfg.targets.get(m.target)
    return {k: getattr(m, k) for k in ("id", "scope", "target", "algorithm", "version", "active", "selected", "metrics", "info", "created_at")} | {
        "algorithm_label": LABELS.get(m.algorithm, m.algorithm), "target_label": t.label if t else m.target, "unit": t.unit if t else "", "demo": m.scope == "demo"}


@router.get("")
def list_models(db: DB, scope: Scope, cfg: Config, target: str | None = None, latest: bool = False):
    """All stored models, or with `latest` only the newest training run of each target."""
    q = select(ModelRecord).where(ModelRecord.scope == scope).order_by(ModelRecord.target, ModelRecord.version.desc(), ModelRecord.id)
    if target:
        q = q.where(ModelRecord.target == need_target(cfg, target))
    rows = list(db.scalars(q))
    if latest:
        top = {m.target: max(x.version for x in rows if x.target == m.target) for m in rows}
        rows = [m for m in rows if m.version == top[m.target] or m.active]
    return [model_dict(m, cfg) for m in rows]


@router.get("/readiness")
def readiness(db: DB, scope: Scope, cfg: Config):
    """How much labelled data each target has, compared with what training needs."""
    tc = cfg.training
    plans = plan_training(db, scope, cfg, labelled(db, scope), list(cfg.targets), tc.algorithms)
    return {"min_batches": tc.min_batches, "min_batches_lstm": tc.min_batches_lstm, "algorithms": [{"key": a, "label": LABELS[a]} for a in LABELS], "default_algorithms": tc.algorithms,
            "targets": [{"target": k, "label": t.label, "batches": plans[k].batches, "ready": plans[k].batches >= tc.min_batches,
                         "up_to_date": bool(plans[k].fresh and not plans[k].todo)} for k, t in cfg.targets.items()]}


@router.post("/train", status_code=202)
def train(body: TrainIn, db: DB, scope: Scope, cfg: Config):
    """Start training in a background process. Poll /api/models/jobs/{id} for progress.

    Models that already used exactly this data and these settings are kept. If nothing is left to train, the answer is 200 with `up_to_date`."""
    for t in body.targets or []:
        need_target(cfg, t)
    if job := running_job(db):
        raise HTTPException(409, f"Training job {job.id} is still running.")
    plans = plan_training(db, scope, cfg, labelled(db, scope), body.targets or list(cfg.targets), body.algorithms or cfg.training.algorithms, body.force)
    if not any(p.batches >= cfg.training.min_batches for p in plans.values()):
        have = ", ".join(f"{cfg.targets[t].label} {p.batches}" for t, p in plans.items())
        raise HTTPException(409, f"Training needs at least {cfg.training.min_batches} completed batches with lab results. Available: {have}.")
    if not any(p.todo for p in plans.values()):
        notes = "; ".join(sorted({f"{LABELS[a]}: {n}" for p in plans.values() for a, n in p.notes.items()}))
        if not any(p.fresh for p in plans.values()):
            raise HTTPException(409, f"Nothing can be trained. {notes}")
        return JSONResponse({"up_to_date": True, "message": up_to_date_text(plans, cfg) + (f" {notes}." if notes else "")})
    return job_dict(start_job(db, scope, body.model_dump()))


@router.get("/jobs")
def jobs(db: DB, scope: Scope, limit: int = 10):
    sync_jobs(db)
    return [job_dict(j) for j in db.scalars(select(TrainingJob).where(TrainingJob.scope == scope).order_by(TrainingJob.id.desc()).limit(min(limit, 100)))]


@router.get("/jobs/{job_id}")
def job(job_id: int, db: DB):
    sync_jobs(db)
    if j := db.get(TrainingJob, job_id):
        return job_dict(j)
    raise HTTPException(404, "Training job not found.")


def _need(db, model_id: int) -> ModelRecord:
    if m := db.get(ModelRecord, model_id):
        return m
    raise HTTPException(404, "Model not found.")


@router.post("/{model_id}/activate")
def activate(model_id: int, db: DB, cfg: Config):
    """Use this model for its target instead of the automatically selected one."""
    m = _need(db, model_id)
    if not (MODEL_DIR / m.path).exists():
        raise HTTPException(409, "The model file is missing. Train the models again.")
    db.execute(update(ModelRecord).where(ModelRecord.scope == m.scope, ModelRecord.target == m.target).values(active=False))
    m.active = True
    db.commit()
    return model_dict(m, cfg)


@router.delete("/{model_id}")
def remove(model_id: int, db: DB):
    m = _need(db, model_id)
    if m.active:
        raise HTTPException(409, "This model is in use. Activate another one first.")
    forget_bundle(m.path)
    (MODEL_DIR / m.path).unlink(missing_ok=True)
    db.delete(m)
    db.commit()
    return {"deleted": model_id}
