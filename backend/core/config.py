"""Paths, ports and the validated, user-configurable process definition."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")  # variables that are already set win over the file


def _int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip() or default
    try:
        return int(value)
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, not '{value}'.") from None


DATA_DIR = (ROOT / (os.getenv("INDUSTRIAL_AI_DATA_DIR", "").strip() or "data")).resolve()
UPLOAD_DIR, MODEL_DIR, REPORT_DIR, LOG_DIR = (DATA_DIR / d for d in ("uploads", "models", "reports", "logs"))
DB_PATH = DATA_DIR / "industrial_ai.db"
HOST = os.getenv("INDUSTRIAL_AI_HOST", "").strip() or "127.0.0.1"
LOCAL = {"127.0.0.1", "::1", "localhost"}
# Windows tries ::1 first for "localhost" and waits a second when nobody answers there, so both addresses are served.
ADDRESSES = ["127.0.0.1", "::1"] if HOST in LOCAL else [HOST]
BACKEND_PORT = _int("INDUSTRIAL_AI_BACKEND_PORT", 8090)
DOCS_PORT = _int("INDUSTRIAL_AI_DOCS_PORT", 8070)  # second address of the same API; 0 switches it off
FRONTEND_PORT = _int("INDUSTRIAL_AI_FRONTEND_PORT", 6173)
CORS_ORIGINS = [o.strip().rstrip("/") for o in (os.getenv("INDUSTRIAL_AI_CORS_ORIGINS", "").strip()
                or f"http://localhost:{FRONTEND_PORT},http://127.0.0.1:{FRONTEND_PORT}").split(",") if o.strip()]
MAX_UPLOAD_MB = _int("INDUSTRIAL_AI_MAX_UPLOAD_MB", 50)
MAX_ROWS = _int("INDUSTRIAL_AI_MAX_ROWS", 1_000_000)
API_KEY = os.getenv("INDUSTRIAL_AI_API_KEY", "").strip()  # full access
INGEST_KEY = os.getenv("INDUSTRIAL_AI_INGEST_KEY", "").strip()  # may only send sensor readings
SESSION_HOURS = _int("INDUSTRIAL_AI_SESSION_HOURS", 12)
LOG_LEVEL = os.getenv("INDUSTRIAL_AI_LOG_LEVEL", "").strip().upper() or "INFO"
ALGORITHMS = ("ridge", "random_forest", "xgboost", "catboost", "lstm")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

for _d in (UPLOAD_DIR, MODEL_DIR, REPORT_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)


class PhaseDef(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9 _\-]{0,39}$")
    planned_minutes: float = Field(gt=0, le=100000)
    aliases: list[str] = []


class SensorDef(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    unit: str = Field("", max_length=16)
    min: float
    max: float
    aliases: list[str] = []

    @model_validator(mode="after")
    def _range(self):
        if self.min >= self.max:
            raise ValueError("sensor min must be lower than max")
        return self


class TargetDef(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    unit: str = Field("", max_length=16)
    lsl: float | None = None
    usl: float | None = None
    valid_min: float
    valid_max: float
    decimals: int = Field(2, ge=0, le=6)
    aliases: list[str] = []

    @model_validator(mode="after")
    def _range(self):
        if self.valid_min >= self.valid_max:
            raise ValueError("valid_min must be lower than valid_max")
        if self.lsl is not None and self.usl is not None and self.lsl >= self.usl:
            raise ValueError("lower spec limit must be below upper spec limit")
        return self


class PreprocessingCfg(BaseModel):
    forward_fill_limit: int = Field(3, ge=0, le=100)
    spike_window: int = Field(7, ge=3, le=101)
    spike_sigma: float = Field(8, ge=3, le=50)
    spike_action: Literal["replace", "flag"] = "replace"
    rolling_window: int = Field(6, ge=2, le=200)


class IdentificationCfg(BaseModel):
    """How batches are told apart when readings arrive without a batch ID."""
    gap_minutes: float = Field(120, gt=0, le=100000)


class AnomalyCfg(BaseModel):
    z_warning: float = Field(3.5, ge=2)
    z_high: float = Field(5, ge=2)
    z_critical: float = Field(8, ge=2)
    change_z: float = Field(6, ge=3)
    shift_z: float = Field(2.5, ge=0.5)
    shift_points: int = Field(8, ge=3)
    trend_points: int = Field(7, ge=4)
    contamination: float = Field(0.01, gt=0, lt=0.5)
    min_batches: int = Field(15, ge=5)

    @model_validator(mode="after")
    def _order(self):
        if not self.z_warning < self.z_high < self.z_critical:
            raise ValueError("z limits must increase: warning < high < critical")
        return self


class TrainingCfg(BaseModel):
    algorithms: list[Literal["ridge", "random_forest", "xgboost", "catboost", "lstm"]] = list(ALGORITHMS)
    cv_folds: int = Field(3, ge=2, le=10)
    test_fraction: float = Field(0.2, ge=0.1, le=0.4)
    min_batches: int = Field(30, ge=15)
    min_batches_lstm: int = Field(60, ge=30)
    snapshots_per_phase: int = Field(2, ge=1, le=6)
    sequence_steps: int = Field(30, ge=8, le=200)
    lstm_epochs: int = Field(25, ge=1, le=300)
    interval_coverage: float = Field(0.9, ge=0.5, le=0.99)


class ProcessConfig(BaseModel):
    phases: list[PhaseDef] = Field(min_length=1, max_length=20)
    sensors: dict[str, SensorDef] = Field(min_length=1)
    targets: dict[str, TargetDef] = Field(min_length=1)
    preprocessing: PreprocessingCfg = PreprocessingCfg()
    identification: IdentificationCfg = IdentificationCfg()
    anomaly: AnomalyCfg = AnomalyCfg()
    training: TrainingCfg = TrainingCfg()

    @field_validator("sensors", "targets")
    @classmethod
    def _keys(cls, v):
        bad = [k for k in v if not KEY_RE.match(k)]
        if bad:
            raise ValueError(f"keys must be lowercase letters, digits and underscores: {bad}")
        return v

    @model_validator(mode="after")
    def _unique(self):
        names = [p.name.lower() for p in self.phases]
        if len(set(names)) != len(names):
            raise ValueError("phase names must be unique")
        if set(self.sensors) & set(self.targets):
            raise ValueError("a key cannot be both a sensor and a quality target (this would leak the answer)")
        return self

    # --- helpers used across the pipeline -------------------------------------------------
    @property
    def phase_names(self) -> list[str]:
        return [p.name for p in self.phases]

    @property
    def planned_total(self) -> float:
        return sum(p.planned_minutes for p in self.phases)

    def phase_at(self, elapsed: float) -> str:
        acc = 0.0
        for p in self.phases:
            acc += p.planned_minutes
            if elapsed < acc:
                return p.name
        return self.phases[-1].name

    def feature_signature(self) -> dict:
        """The part of the config a trained model depends on. Sensor limits count: cleaning drops values outside them."""
        return {"phases": [(p.name, p.planned_minutes) for p in self.phases], "sensors": [(k, d.min, d.max) for k, d in self.sensors.items()],
                "preprocessing": self.preprocessing.model_dump(), "sequence_steps": self.training.sequence_steps}


def default_config() -> ProcessConfig:
    return ProcessConfig(**json.loads((ROOT / "config" / "default_config.json").read_text(encoding="utf-8")))
