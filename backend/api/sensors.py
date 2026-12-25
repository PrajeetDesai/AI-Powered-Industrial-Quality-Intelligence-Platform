"""Real-time sensor ingestion. Data flows one way, into the platform; nothing is ever written to plant equipment."""
from __future__ import annotations

from typing import Annotated

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field

from backend.api.deps import DB, Body, Config, ScopeName
from backend.ingestion.service import STORED, ingest_frame
from backend.prediction.live import after_ingest

router = APIRouter(prefix="/api/sensors", tags=["Sensors"])


class Reading(Body):
    batch_id: str | None = Field(None, max_length=80, description="Leave it out to let the platform recognise the batch from the phase sequence and pauses of the line")
    line: str | None = Field(None, max_length=40, description="Production line or equipment. Needed when several lines send readings without a batch ID")
    timestamp: str | int | float = Field(description="ISO 8601 (plant-local when no offset is given) or epoch seconds")
    values: dict[str, float | None] = Field(min_length=1, examples=[{"temperature": 81.4, "inline_ph": 7.3}])
    phase: str | None = None
    product: str | None = None


class ReadingsIn(Body):
    readings: list[Reading] = Field(min_length=1, max_length=5000)


@router.post("/readings", status_code=201, responses={200: {"description": "Nothing new: every reading was already stored"}})
def ingest(body: ReadingsIn, response: Response, db: DB, cfg: Config, scope: Annotated[ScopeName, Query(description="`demo` keeps simulated readings apart from production data")] = "production"):
    """Validate and store readings, then refresh predictions and anomaly checks for the affected batches.

    Unknown batches are created. Repeating a request is safe: a reading is stored once and then counted as `already_stored`. Readings go to the production data whatever
    the pages currently show, unless `scope=demo` marks them as simulated."""
    ignored = sorted({k for r in body.readings for k in r.values if k not in cfg.sensors})
    keys = [s for s in cfg.sensors if any(s in r.values for r in body.readings)]
    if not keys:
        raise HTTPException(422, f"No known sensor in the request. Configured sensors: {', '.join(cfg.sensors)}")
    fields = ("batch_id", "timestamp", "phase", "product", "line")
    df = pd.DataFrame([{**{f: getattr(r, f) for f in fields}, **{k: r.values.get(k) for k in keys}} for r in body.readings])
    mapping = {f: f for f in fields} | {"sensors": {k: k for k in keys}, "targets": {}, "phase_map": {}, "auto_batch": True}
    res = ingest_frame(db, df, mapping, cfg, scope, live=True, check_future=scope == "production")
    for i in res["issues"]:
        i["row"] -= 2  # position in the request instead of a spreadsheet row
    accepted, repeated = res["summary"]["rows_accepted"], res["summary"]["issue_counts"].get(STORED, 0)
    if not accepted and not repeated:
        raise HTTPException(422, {"message": "No reading was accepted.", "issues": res["issues"][:50]})
    if not accepted:
        response.status_code = 200
    return {"accepted": accepted, "already_stored": repeated, "rejected": res["summary"]["rows_rejected"] - repeated, "ignored_sensors": ignored, "issues": res["issues"][:50],
            "batches": after_ingest(db, res["batches"], cfg, res["changed"])}
