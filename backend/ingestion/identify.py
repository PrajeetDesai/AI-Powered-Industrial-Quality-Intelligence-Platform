"""Works out which batch a reading belongs to when the source sends no batch ID.

Readings are followed per production line in time order. A new batch starts when
  - the process returns to its first phase, or the product changes,
  - the last batch of the line is closed, or nothing arrived for `gap_minutes`, and the reading is not from a later phase,
  - the pause is longer than a whole planned batch.
The ID comes from the line and the time of the first reading, so sending the same data twice gives the same batches."""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import ProcessConfig
from backend.database.models import Batch
from backend.ingestion.validation import known_phases

DEFAULT_LINE = "main"


@dataclass
class _Run:
    batch_id: str
    start: datetime
    end: datetime
    position: int | None = None
    product: str | None = None
    closed: bool = False


def auto_id(line: str, start: datetime) -> str:
    return f"AUTO-{re.sub(r'[^\w-]+', '-', line).strip('-') or DEFAULT_LINE}-{start:%Y%m%d-%H%M%S}"


def _starts_new(last: _Run, ts: datetime, position: int | None, product: str | None, cfg: ProcessConfig) -> bool:
    if ts <= last.end:
        return False
    minutes, at_start = (ts - last.end).total_seconds() / 60, position in (None, 0)
    return ((position == 0 and (last.position or 0) > 0) or (at_start and (last.closed or minutes > cfg.identification.gap_minutes))
            or minutes > cfg.planned_total or bool(product and last.product and product != last.product))


def _known(db: Session, scope: str, line: str, since: datetime, order: dict[str, int]) -> list[_Run]:
    """Stored batches of this line from the one running at `since` onwards."""
    mine = (Batch.scope == scope, Batch.line == line, Batch.start_time.is_not(None))
    first = select(func.max(Batch.start_time)).where(*mine, Batch.start_time <= since).scalar_subquery()
    rows = db.scalars(select(Batch).where(*mine, Batch.start_time >= func.coalesce(first, since)).order_by(Batch.start_time))
    return [_Run(b.batch_id, b.start_time, b.end_time or b.start_time, order.get(b.current_phase), b.product, b.status == "completed") for b in rows]


def identify_batches(db: Session, rows: pd.DataFrame, cfg: ProcessConfig, scope: str, phase_map: dict) -> pd.Series:
    """Batch IDs for rows (ts, phase, line, product) that came without one."""
    order = {name: i for i, name in enumerate(cfg.phase_names)}
    data = pd.DataFrame({"ts": rows.ts, "phase": known_phases(rows.phase, cfg, phase_map), "product": rows["product"]}).sort_values("ts", kind="stable")
    out = pd.Series(index=rows.index, dtype=object)
    for line, g in data.groupby(rows.line.fillna(DEFAULT_LINE).reindex(data.index), sort=False):
        runs = _known(db, scope, line, g.ts.iloc[0].to_pydatetime(), order)
        starts = [r.start for r in runs]
        ids = []
        for ts, phase, product in zip(g.ts.dt.to_pydatetime(), g.phase, g["product"]):
            position, product = order.get(phase) if isinstance(phase, str) else None, str(product) if pd.notna(product) else None
            at = bisect_right(starts, ts) - 1
            if at < 0 or _starts_new(runs[at], ts, position, product, cfg):
                at += 1
                if at < len(runs) and position in (None, 0) and (starts[at] - ts).total_seconds() / 60 <= cfg.identification.gap_minutes:
                    runs[at].start = starts[at] = ts  # a first reading that arrived late
                else:
                    runs.insert(at, _Run(auto_id(line, ts), ts, ts, position, product))
                    starts.insert(at, ts)
            run = runs[at]
            if ts >= run.end:
                run.end, run.position, run.product = ts, position if position is not None else run.position, product or run.product
            ids.append(run.batch_id)
        out[g.index] = ids
    return out
