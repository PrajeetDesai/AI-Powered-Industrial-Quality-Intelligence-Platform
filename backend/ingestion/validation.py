"""Row-level validation: IDs, timestamps, duplicates, numeric and physical-range checks."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from backend.core.config import ProcessConfig

MAX_ISSUES = 300
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
TIME = "datetime64[us]"  # what the database stores; also covers the years 1 to 9999, so odd dates are reported instead of failing


def clean_text(s: str) -> str:
    """One line without control characters, which spreadsheets and PDF files cannot hold."""
    return _CONTROL.sub(" ", s).strip()


class Issues:
    """Counts every problem and keeps the first few hundred with their row numbers."""

    def __init__(self):
        self.items: list[dict] = []
        self.counts: Counter = Counter()

    def add(self, reason: str, rows, column: str | None = None, values=None):
        rows = list(rows)
        self.counts[reason] += len(rows)
        for i, r in enumerate(rows[: max(0, MAX_ISSUES - len(self.items))]):
            v = None if values is None else str(values[i])[:60]
            self.items.append({"row": int(r), "column": column, "value": v, "reason": reason})


def parse_timestamps(s: pd.Series, dayfirst: bool = False) -> pd.Series:
    """Naive plant-local time. Handles text, Excel serial days and epoch seconds or milliseconds."""
    num = pd.to_numeric(s, errors="coerce") if not pd.api.types.is_datetime64_any_dtype(s) else pd.Series(np.nan, s.index)
    if num.notna().any() and num.notna().sum() >= s.notna().sum() * 0.9:
        med = num.median()
        if 20000 < med < 80000:
            return pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce").dt.round("s")
        if med > 1e9:
            unit = "ms" if med > 1e11 else "s"
            utc = pd.to_datetime(num, unit=unit, utc=True, errors="coerce")
            return utc.dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None)
        return pd.Series(pd.NaT, s.index)
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None) if s.dt.tz is not None else s
    text = s.astype("string").str.strip()
    offset = text.str.contains(r"\d(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False) & text.str.contains(":", regex=False, na=False)
    out = pd.Series(pd.NaT, s.index, dtype=TIME)
    if offset.any():
        aware = pd.to_datetime(text[offset], format="mixed", utc=True, errors="coerce")
        out[offset] = aware.dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None).astype(TIME)
    # ISO dates are unambiguous, so they are parsed first and the day-first option never touches them.
    iso = text.str.match(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", na=False) & ~offset
    for mask, first in ((iso, False), (~iso & ~offset & text.notna(), dayfirst)):
        if mask.any():
            out[mask] = pd.to_datetime(text[mask], format="mixed", dayfirst=first, errors="coerce").astype(TIME)
    return out


def _clean_ids(s: pd.Series) -> pd.Series:
    out = s.astype("string").str.replace(_CONTROL, " ", regex=True).str.strip().str.replace(r"^(\d+)\.0$", r"\1", regex=True)  # Excel turns 1207 into 1207.0
    return out.mask(out.isin(["", "nan", "None", "NaT"]))


def validate_frame(df: pd.DataFrame, mapping: dict, cfg: ProcessConfig, *, check_future: bool = True):
    """Return (clean frame with canonical columns, Issues). Row numbers are spreadsheet rows (header = 1).

    With mapping["auto_batch"], rows without a batch ID are kept for identify_batches()."""
    issues = Issues()
    out = pd.DataFrame(index=df.index)
    out["_row"] = df.index.to_numpy() + 2
    for col, size in (("batch_id", 80), ("product", 80), ("phase", 80), ("line", 40)):
        out[col] = _clean_ids(df[mapping[col]]).str[:size] if mapping.get(col) else pd.Series(pd.NA, df.index, dtype="string")
    has_time = bool(mapping.get("timestamp"))
    out["ts"] = parse_timestamps(df[mapping["timestamp"]], mapping.get("dayfirst", False)) if has_time else pd.NaT

    bad = out.batch_id.isna() & (not mapping.get("auto_batch"))
    issues.add("missing batch ID", out._row[bad], mapping.get("batch_id"))
    if has_time:
        raw = df[mapping["timestamp"]]
        bad_ts = out.ts.isna() & ~bad
        issues.add("missing or invalid timestamp", out._row[bad_ts], mapping["timestamp"], raw[bad_ts].tolist())
        limit = datetime.now() + timedelta(minutes=10)
        future = (out.ts > limit) & ~bad if check_future else pd.Series(False, df.index)
        issues.add("timestamp is in the future", out._row[future], mapping["timestamp"], raw[future].tolist())
        old = (out.ts < datetime(1990, 1, 1)) & ~bad
        issues.add("timestamp is before 1990", out._row[old], mapping["timestamp"], raw[old].tolist())
        bad |= bad_ts | future | old

    for group, defs, lo, hi in (("sensors", cfg.sensors, "min", "max"), ("targets", cfg.targets, "valid_min", "valid_max")):
        for key, col in (mapping.get(group) or {}).items():
            raw = df[col]
            num = pd.to_numeric(raw, errors="coerce").replace([np.inf, -np.inf], np.nan).astype(float)
            text = num.isna() & raw.notna() & (raw.astype("string").str.strip() != "")
            issues.add("not a number", out._row[text], col, raw[text].tolist())
            d = defs[key]
            if group == "sensors":
                # Kept as received: an impossible reading is evidence of a sensor fault. Cleaning ignores it later.
                out_of_range = (num < d.min) | (num > d.max)
                issues.add("outside sensor range", out._row[out_of_range], col, num[out_of_range].tolist())
            else:
                out_of_range = (num < getattr(d, lo)) | (num > getattr(d, hi))
                issues.add("quality value outside valid range", out._row[out_of_range], col, num[out_of_range].tolist())
                num = num.mask(out_of_range)
            out[key] = num

    sensors = list((mapping.get("sensors") or {}))
    if sensors:
        empty = out[sensors].isna().all(axis=1) & ~bad
        targets = list(mapping.get("targets") or {})
        if targets:
            empty &= out[targets].isna().all(axis=1)
        issues.add("no usable values in row", out._row[empty])
        bad |= empty
    if has_time and sensors:
        source = out.batch_id.fillna("line " + out.line.fillna(""))
        dup = pd.DataFrame({"source": source, "ts": out.ts})[~bad].duplicated(keep="last")
        dup = dup[dup].index
        issues.add("duplicate batch and timestamp", out._row[dup])
        bad.loc[dup] = True
        issues.counts["batches re-sorted by time"] += sum(not g.is_monotonic_increasing for _, g in out[~bad].groupby("batch_id", sort=False).ts)
    return out[~bad].copy(), issues


def known_phases(names: pd.Series, cfg: ProcessConfig, phase_map: dict | None) -> pd.Series:
    """Configured phase for each phase text, by name, alias or the user's own matching. Unknown text gives a missing value."""
    lookup = {a.lower(): p.name for p in cfg.phases for a in (p.name, *p.aliases)}
    lookup |= {str(k).lower(): v for k, v in (phase_map or {}).items() if v in cfg.phase_names}
    return names.astype("string").str.lower().map(lookup)


def assign_phases(df: pd.DataFrame, start: datetime, cfg: ProcessConfig, phase_map: dict, issues: Issues | None = None) -> pd.Series:
    """Map phase text to the configured phases; derive it from planned durations when absent or unknown."""
    known = known_phases(df.phase, cfg, phase_map)
    unknown = known.isna() & df.phase.notna()
    if issues is not None and unknown.any():
        issues.add("unknown phase, derived from elapsed time", df._row[unknown], "phase", df.phase[unknown].tolist())
    elapsed = (df.ts - start).dt.total_seconds() / 60
    return known.astype(object).where(known.notna(), elapsed.map(cfg.phase_at))
