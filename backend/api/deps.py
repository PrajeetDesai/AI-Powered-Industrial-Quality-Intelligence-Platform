"""Shared request dependencies."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict
from sqlalchemy.orm import Session

from backend.core.config import ProcessConfig
from backend.database.models import Batch
from backend.database.session import active_scope, get_db, load_config
from backend.ingestion.service import get_batch
from backend.ingestion.validation import clean_text

ScopeName = Literal["demo", "production"]
DB = Annotated[Session, Depends(get_db)]


class Body(BaseModel):
    """Base of every request body. A misspelt field is refused instead of being ignored silently."""
    model_config = ConfigDict(extra="forbid")


def _plant_time(t: datetime) -> datetime:
    if not 1990 <= t.year <= 2100:
        raise ValueError("the date must be between 1990 and 2100")
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


PlantTime = Annotated[datetime, AfterValidator(_plant_time)]  # stored times are plant-local and carry no offset
Name = Annotated[str, AfterValidator(clean_text)]


def _scope(db: DB, scope: Annotated[ScopeName | None, Query(description="Defaults to the view chosen in Settings")] = None) -> str:
    return scope or active_scope(db)


def _config(db: DB) -> ProcessConfig:
    return load_config(db)


Scope = Annotated[str, Depends(_scope)]
Config = Annotated[ProcessConfig, Depends(_config)]


def need_batch(db: Session, batch_id: str, scope: str) -> Batch:
    if b := get_batch(db, batch_id, scope):
        return b
    raise HTTPException(404, f"Batch '{batch_id}' was not found in the {scope} data.")


def need_target(cfg: ProcessConfig, target: str) -> str:
    if target not in cfg.targets:
        raise HTTPException(404, f"Quality parameter '{target}' is not configured.")
    return target
