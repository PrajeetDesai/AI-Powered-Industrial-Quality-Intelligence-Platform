"""What happens automatically after new sensor readings arrive."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.anomaly.service import anomaly_dict, detect_batch
from backend.core.config import ProcessConfig
from backend.database.models import Batch
from backend.prediction.engine import PredictionUnavailable, predict


def after_ingest(db: Session, batches: list[Batch], cfg: ProcessConfig, changed: set[int] | None = None) -> list[dict]:
    """Check the touched batches for anomalies and refresh their quality predictions.

    Batches that are not in `changed` only got data they already had. Their prediction is returned, but not stored once more."""
    out = []
    for b in batches:
        new = changed is None or b.id in changed
        item = {"batch_id": b.batch_id, "line": b.line, "progress": b.progress, "phase": b.current_phase, "predictions": [], "prediction_note": None}
        item["new_anomalies"] = [anomaly_dict(a, b.batch_id, cfg) for a in detect_batch(db, b, cfg)] if new else []
        try:
            item["predictions"] = predict(db, b, cfg, trigger="auto", store=new)["predictions"]
        except PredictionUnavailable as exc:
            item["prediction_note"] = str(exc)
        out.append(item)
    return out
