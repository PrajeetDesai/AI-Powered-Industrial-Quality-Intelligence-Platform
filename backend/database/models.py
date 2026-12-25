"""SQLAlchemy ORM tables. `scope` keeps synthetic demo data and production data strictly apart."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _pk():
    return mapped_column(Integer, primary_key=True)


def _now():
    return mapped_column(DateTime, default=datetime.now)


def _batch_fk():
    return mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class Dataset(Base):
    """Data ingestion history. `stored_path` is the untouched original upload."""
    __tablename__ = "datasets"
    id: Mapped[int] = _pk()
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    scope: Mapped[str] = mapped_column(String(12), index=True)
    status: Mapped[str] = mapped_column(String(12), default="uploaded")  # uploaded | processed | failed
    columns: Mapped[list] = mapped_column(JSON, default=list)
    mapping: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[dict | None] = mapped_column(JSON)
    issues: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _now()
    processed_at: Mapped[datetime | None] = mapped_column(DateTime)


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("scope", "batch_id"),)
    id: Mapped[int] = _pk()
    batch_id: Mapped[str] = mapped_column(String(80), index=True)
    scope: Mapped[str] = mapped_column(String(12), index=True)
    product: Mapped[str | None] = mapped_column(String(80))
    line: Mapped[str | None] = mapped_column(String(40), index=True)  # production line or equipment
    status: Mapped[str] = mapped_column(String(12), default="running", index=True)  # running | completed
    start_time: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime)
    current_phase: Mapped[str | None] = mapped_column(String(40))
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    n_readings: Mapped[int] = mapped_column(Integer, default=0)
    dataset_id: Mapped[int | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _now()


class ProductionPhase(Base):
    __tablename__ = "production_phases"
    __table_args__ = (UniqueConstraint("batch_pk", "name"),)
    id: Mapped[int] = _pk()
    batch_pk: Mapped[int] = _batch_fk()
    name: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime] = mapped_column(DateTime)
    n_readings: Mapped[int] = mapped_column(Integer)
    stats: Mapped[dict] = mapped_column(JSON)


class SensorReading(Base):
    """One row per timestamp; `values` maps sensor key -> number or null, exactly as received."""
    __tablename__ = "sensor_readings"
    __table_args__ = (UniqueConstraint("batch_pk", "ts"),)
    id: Mapped[int] = _pk()
    batch_pk: Mapped[int] = _batch_fk()
    ts: Mapped[datetime] = mapped_column(DateTime)
    phase: Mapped[str] = mapped_column(String(40))
    values: Mapped[dict] = mapped_column(JSON)


class QualityMeasurement(Base):
    __tablename__ = "quality_measurements"
    __table_args__ = (UniqueConstraint("batch_pk", "target"),)
    id: Mapped[int] = _pk()
    batch_pk: Mapped[int] = _batch_fk()
    target: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[float] = mapped_column(Float)
    measured_at: Mapped[datetime] = _now()


class DataVersion(Base):
    """What the training data looked like: a new row whenever finished batches or lab results changed since the last one."""
    __tablename__ = "data_versions"
    __table_args__ = (UniqueConstraint("scope", "number"),)
    id: Mapped[int] = _pk()
    scope: Mapped[str] = mapped_column(String(12), index=True)
    number: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(300), default="")
    batches: Mapped[int] = mapped_column(Integer)
    readings: Mapped[int] = mapped_column(Integer)
    measurements: Mapped[dict] = mapped_column(JSON)  # target -> number of labelled batches
    first_batch: Mapped[datetime | None] = mapped_column(DateTime)
    last_batch: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _now()


class ModelRecord(Base):
    """`version` counts training runs per target. `info` names the data version, settings and libraries behind it."""
    __tablename__ = "models"
    id: Mapped[int] = _pk()
    scope: Mapped[str] = mapped_column(String(12), index=True)
    target: Mapped[str] = mapped_column(String(40), index=True)
    algorithm: Mapped[str] = mapped_column(String(30))
    version: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)  # best cross-validated model of its run
    path: Mapped[str] = mapped_column(String(300))
    metrics: Mapped[dict] = mapped_column(JSON)
    info: Mapped[dict] = mapped_column(JSON)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("training_jobs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _now()


class TrainingJob(Base):
    __tablename__ = "training_jobs"
    id: Mapped[int] = _pk()
    scope: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | completed | failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(String(300), default="Queued")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    pid: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (Index("ix_pred_current", "batch_pk", "target", "reading_ts", "id"),)
    id: Mapped[int] = _pk()
    batch_pk: Mapped[int] = _batch_fk()
    scope: Mapped[str] = mapped_column(String(12), index=True)
    target: Mapped[str] = mapped_column(String(40))
    value: Mapped[float] = mapped_column(Float)
    lower: Mapped[float | None] = mapped_column(Float)
    upper: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(12))  # in_spec | at_risk | out_of_spec | no_spec
    phase: Mapped[str] = mapped_column(String(40))
    progress: Mapped[float] = mapped_column(Float)
    reading_ts: Mapped[datetime] = mapped_column(DateTime)
    model_id: Mapped[int | None] = mapped_column(ForeignKey("models.id", ondelete="SET NULL"))
    algorithm: Mapped[str] = mapped_column(String(30))
    trigger: Mapped[str] = mapped_column(String(12))  # auto | manual
    mode: Mapped[str] = mapped_column(String(10))  # batch | phase | partial
    in_training: Mapped[bool] = mapped_column(Boolean, default=False)
    extrapolation: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = _now()


class EvaluationPoint(Base):
    """Out-of-sample holdout predictions, the basis of actual-versus-predicted analysis."""
    __tablename__ = "evaluation_points"
    id: Mapped[int] = _pk()
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    batch_pk: Mapped[int] = _batch_fk()
    phase: Mapped[str] = mapped_column(String(40))
    progress: Mapped[float] = mapped_column(Float)
    complete: Mapped[bool] = mapped_column(Boolean, default=False)
    actual: Mapped[float] = mapped_column(Float)
    predicted: Mapped[float] = mapped_column(Float)
    lower: Mapped[float | None] = mapped_column(Float)
    upper: Mapped[float | None] = mapped_column(Float)


class FeatureImportance(Base):
    __tablename__ = "feature_importance"
    id: Mapped[int] = _pk()
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    feature: Mapped[str] = mapped_column(String(120))
    sensor: Mapped[str] = mapped_column(String(40))
    importance: Mapped[float] = mapped_column(Float)  # mean |SHAP|, in target units
    direction: Mapped[float] = mapped_column(Float)  # correlation of feature value with its SHAP value


class Anomaly(Base):
    __tablename__ = "anomalies"
    id: Mapped[int] = _pk()
    batch_pk: Mapped[int] = _batch_fk()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    phase: Mapped[str] = mapped_column(String(40))
    variable: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[float] = mapped_column(Float)
    baseline: Mapped[float | None] = mapped_column(Float)
    baseline_low: Mapped[float | None] = mapped_column(Float)
    baseline_high: Mapped[float | None] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    severity: Mapped[str] = mapped_column(String(10), index=True)  # warning | high | critical
    method: Mapped[str] = mapped_column(String(24), index=True)
    explanation: Mapped[str] = mapped_column(Text)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _now()


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = _pk()
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    format: Mapped[str] = mapped_column(String(8))
    scope: Mapped[str] = mapped_column(String(12), index=True)
    path: Mapped[str] = mapped_column(String(300))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _now()
