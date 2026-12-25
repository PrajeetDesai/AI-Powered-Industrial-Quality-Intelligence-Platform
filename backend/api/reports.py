"""Report creation and download."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select

from backend.api.deps import DB, Body, Config, Scope
from backend.core.config import REPORT_DIR
from backend.database.models import Report
from backend.reports.service import KINDS, ReportError, create_report

router = APIRouter(prefix="/api/reports", tags=["Reports"])
MIME = {"pdf": "application/pdf", "html": "text/html", "csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class ReportIn(Body):
    kind: Literal["batch", "quality", "anomalies", "models"]
    format: Literal["pdf", "html", "xlsx", "csv"] = "pdf"
    batch_id: str | None = None


def _dict(r: Report) -> dict:
    return {k: getattr(r, k) for k in ("id", "title", "kind", "format", "scope", "params", "created_at")} | {"kind_label": KINDS.get(r.kind, r.kind), "filename": r.path}


@router.get("")
def list_reports(db: DB, scope: Scope):
    return [_dict(r) for r in db.scalars(select(Report).where(Report.scope == scope).order_by(Report.id.desc()))]


@router.post("", status_code=201)
def create(body: ReportIn, db: DB, scope: Scope, cfg: Config):
    try:
        return _dict(create_report(db, scope, cfg, body.kind, body.format, body.batch_id))
    except ReportError as exc:
        raise HTTPException(409, str(exc)) from exc


def _need(db, report_id: int) -> Report:
    if r := db.get(Report, report_id):
        return r
    raise HTTPException(404, "Report not found.")


@router.get("/{report_id}/file")
def download(report_id: int, db: DB, inline: bool = False):
    r = _need(db, report_id)
    path = REPORT_DIR / r.path
    if not path.exists():
        raise HTTPException(404, "The report file is missing on disk.")
    # Reports hold uploaded text; the policy guarantees that an opened report can never run a script.
    return FileResponse(path, filename=r.path, media_type=MIME[r.format], content_disposition_type="inline" if inline and r.format in ("html", "pdf") else "attachment",
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"} if r.format == "html" else None)


@router.delete("/{report_id}")
def remove(report_id: int, db: DB):
    r = _need(db, report_id)
    (REPORT_DIR / r.path).unlink(missing_ok=True)
    db.delete(r)
    db.commit()
    return {"deleted": report_id}
