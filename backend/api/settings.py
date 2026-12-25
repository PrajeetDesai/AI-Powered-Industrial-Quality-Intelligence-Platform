"""Process configuration, view selection and system information."""
from __future__ import annotations

import os
import platform
import sys
from importlib import metadata
from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select

from backend.api.deps import DB, Body, Config
from backend.core import config
from backend.core.config import ProcessConfig, default_config
from backend.core.logs import LOG_FILE, recent
from backend.database.models import Batch
from backend.database.session import active_scope, live_settings, set_setting
from backend.ml.keras_runtime import cached

router = APIRouter(prefix="/api", tags=["Settings"])
PACKAGES = ("fastapi", "pandas", "numpy", "scikit-learn", "xgboost", "catboost", "keras", "tensorflow", "torch", "shap", "sqlalchemy")


class ViewIn(Body):
    demo_mode: bool


class LiveIn(Body):
    refresh_seconds: int = Field(ge=1, le=300)
    notify_severity: Literal["all", "high", "critical", "off"]


def _version(p: str) -> str | None:
    try:
        return metadata.version(p)
    except metadata.PackageNotFoundError:
        return None


@router.get("/health")
def health(db: DB):
    db.execute(select(1))
    return {"status": "ok"}


@router.get("/settings")
def get_settings(db: DB, cfg: Config):
    count = dict(db.execute(select(Batch.scope, func.count()).group_by(Batch.scope)).all())
    return {"demo_mode": active_scope(db) == "demo", "live": live_settings(db), "protected": bool(config.API_KEY), "max_upload_mb": config.MAX_UPLOAD_MB, "config": cfg.model_dump(), "batches": {"demo": count.get("demo", 0), "production": count.get("production", 0)}}


@router.put("/settings/config")
def put_config(body: ProcessConfig, db: DB):
    """Replace the process definition. Existing models keep the configuration they were trained with."""
    set_setting(db, "process_config", body.model_dump())
    return get_settings(db, body)


@router.post("/settings/reset")
def reset(db: DB):
    set_setting(db, "process_config", default_config().model_dump())
    return get_settings(db, default_config())


@router.put("/settings/view")
def set_view(body: ViewIn, db: DB, cfg: Config):
    """Switch every page between demo data and production data."""
    set_setting(db, "demo_mode", body.demo_mode)
    return get_settings(db, cfg)


@router.put("/settings/live")
def set_live(body: LiveIn, db: DB):
    """How often live pages refresh, and which anomalies pop up as a notification."""
    set_setting(db, "live", body.model_dump())
    return live_settings(db)


@router.get("/system")
def system():
    """Versions, access protection and the latest problems from the log."""
    rt = cached()
    return {"python": sys.version.split()[0], "platform": platform.platform(), "cpu_threads": os.cpu_count(), "packages": {p: _version(p) for p in PACKAGES},
            "keras_backend": rt["backend"] if rt else None, "keras_attempts": rt["attempts"] if rt else {},
            "protected": bool(config.API_KEY), "log_file": str(LOG_FILE), "recent_problems": list(recent),
            "plant_access": "read-only", "note": "The platform only receives data. It has no function that writes to a PLC, DCS or other equipment."}
