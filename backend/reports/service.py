"""Report generation. Every report is a list of titled tables (content.py) written as PDF, Excel, CSV or a web page."""
from __future__ import annotations

import html
import re
from datetime import datetime

import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.core.config import REPORT_DIR, ProcessConfig
from backend.database.models import Report
from backend.ingestion.service import get_batch
from backend.reports.content import Section, anomaly_sections, batch_sections, model_sections, number_text, quality_sections

KINDS = {"batch": "Batch report", "quality": "Quality summary", "anomalies": "Anomaly log", "models": "Model performance"}
DEMO_NOTE = "DEMO DATA: synthetic values generated for demonstration. These are not real manufacturing results or predictions."


class ReportError(ValueError):
    pass


def create_report(db: Session, scope: str, cfg: ProcessConfig, kind: str, fmt: str, batch_id: str | None = None) -> Report:
    if kind == "batch":
        batch = get_batch(db, batch_id or "", scope)
        if not batch:
            raise ReportError("Choose an existing batch for a batch report.")
        title, sections = f"Batch report {batch.batch_id}", batch_sections(db, batch, cfg)
    else:
        title, sections = KINDS[kind], {"quality": quality_sections, "anomalies": anomaly_sections, "models": model_sections}[kind](db, scope, cfg)
    if all(s.table.empty for s in sections):
        raise ReportError("There is no data for this report yet.")
    created, note = datetime.now(), DEMO_NOTE if scope == "demo" else None
    batch_part = f"_{re.sub(r'[^A-Za-z0-9-]+', '-', batch_id)[:40].strip('-')}" if kind == "batch" else ""
    name = f"{'DEMO_' if scope == 'demo' else ''}{kind}{batch_part}_{created:%Y%m%d-%H%M%S-%f}.{fmt}"
    # The file is written before the database entry: a failed report leaves nothing behind in the list.
    path = REPORT_DIR / name
    try:
        if fmt == "pdf":
            from backend.reports.pdf import write_pdf
            write_pdf(path, title, sections, note, created)
        elif fmt == "html":
            path.write_text(_html(title, sections, note, created), encoding="utf-8")
        else:
            sections = [s._replace(table=_safe(s.table)) for s in sections]
            (_excel if fmt == "xlsx" else _csv)(path, title, sections, note, created)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    rep = Report(title=title, kind=kind, format=fmt, scope=scope, path=name, params={"batch_id": batch_id} if kind == "batch" else {}, created_at=created)
    db.add(rep)
    db.commit()
    return rep


def _safe(t: pd.DataFrame) -> pd.DataFrame:
    """No control characters, and nothing that a spreadsheet program would run as a formula."""
    def text(v):
        v = ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v
        return "'" + v if isinstance(v, str) and v and v[0] in "=+-@\t\r" else v
    return t.map(text).rename(columns=text)


def _excel(path, title: str, sections: list[Section], note: str | None, created: datetime) -> None:
    about = _safe(pd.DataFrame({"Report": [title], "Created": [f"{created:%Y-%m-%d %H:%M}"], "Data": [note or "Production data"]}))
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        for name, t in [("About", about), *((s.name, s.table) for s in sections)]:
            (t if len(t.columns) else pd.DataFrame({"Result": ["None recorded."]})).to_excel(w, sheet_name=name[:31], index=False)
            sheet = w.sheets[name[:31]]
            sheet.freeze_panes = "A2"
            for i, column in enumerate(sheet.iter_cols(max_row=min(sheet.max_row, 300)), 1):
                size = max((len(str(c.value)) for c in column if c.value is not None), default=8)
                sheet.column_dimensions[get_column_letter(i)].width = min(70, max(9, size + 2))
                column[0].font, column[0].fill = Font(bold=True), PatternFill("solid", fgColor="F1F4F5")
                if size > 68:
                    for c in column[1:]:
                        c.alignment = Alignment(wrap_text=True, vertical="top")


def _csv(path, title: str, sections: list[Section], note: str | None, created: datetime) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(f"# {title}, created {created:%Y-%m-%d %H:%M}\n" + (f"# {note}\n" if note else ""))
        for s in sections:
            f.write(f"\n# {s.name}\n")
            if s.table.empty:
                f.write("None recorded.\n")
            else:
                s.table.to_csv(f, index=False)


def _html(title: str, sections: list[Section], note: str | None, created: datetime) -> str:
    body = ""
    for s in sections:
        body += f"<h2>{html.escape(s.name)}</h2>" + (f"<p class=n>{html.escape(s.note)}</p>" if s.note else "")
        if s.table.empty:
            body += "<p>None recorded.</p>"
            continue
        head = "".join(f"<th>{html.escape(str(c))}</th>" for c in s.table.columns)
        rows = "".join("<tr>" + "".join(f"<td>{html.escape(number_text(v))}</td>" for v in r) + "</tr>" for r in s.table.itertuples(index=False))
        body += f"<div class=w><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>"
    banner = f"<p class=demo>{html.escape(note)}</p>" if note else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(title)}</title><style>
body{{font:14px/1.5 system-ui,"Segoe UI",sans-serif;color:#191919;max-width:1200px;margin:32px auto;padding:0 24px}}
h1{{font-size:24px;margin:0}}h2{{font-size:16px;margin:28px 0 8px}}.n{{color:#5c6368;font-size:13px;margin:0 0 8px}}.w{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%;font-size:12.5px}}th,td{{text-align:left;padding:6px 10px;border-bottom:1px solid #e0e0e0;vertical-align:top}}
th{{background:#f4f5f6}}td{{font-variant-numeric:tabular-nums}}.demo{{background:#fff3d1;border:1px solid #d9a400;padding:10px 14px;font-weight:600}}
@media print{{body{{margin:0;max-width:none}}tr{{break-inside:avoid}}}}</style></head><body>
<h1>{html.escape(title)}</h1><p>Industrial AI, created {created:%Y-%m-%d %H:%M}</p>{banner}{body}</body></html>"""
