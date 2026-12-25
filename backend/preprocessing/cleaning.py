"""Cleaning of one batch. Works on a copy and is strictly causal: no step looks at a later reading, so
cleaning a full batch and then cutting it gives the same result as cleaning the partial batch (no leakage)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backend.core.config import ProcessConfig


def find_spikes(v: np.ndarray, window: int, sigma: float, floor: float, max_run: int = 2) -> np.ndarray:
    """Flag sudden jumps relative to the recent step size. A jump that persists for more than `max_run`
    readings is accepted as a real process change, so ramps and set-point changes survive."""
    flags, steps, last, run = np.zeros(len(v), bool), [], None, 0
    for i, x in enumerate(v):
        if x != x:
            continue
        if last is not None:
            step = abs(x - last)
            recent = sorted(steps[-window:])
            if len(recent) >= 3 and run < max_run and step > sigma * max(floor, 1.4826 * recent[len(recent) // 2]):
                flags[i] = True
                run += 1
                continue
            steps.append(step)
        last, run = x, 0
    return flags


def clean_batch(df: pd.DataFrame, cfg: ProcessConfig) -> tuple[pd.DataFrame, dict]:
    """Return (cleaned copy, report). The stored readings are never modified."""
    p = cfg.preprocessing
    out = df.sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True).copy()
    report = {"missing_filled": 0, "still_missing": 0, "range_violations": 0, "spikes": 0}
    for key, d in cfg.sensors.items():
        if key not in out:
            out[key] = np.nan
        s = out[key].astype(float)
        impossible = (s < d.min) | (s > d.max)
        report["range_violations"] += int(impossible.sum())
        s = s.mask(impossible)
        spike = find_spikes(s.to_numpy(), p.spike_window, p.spike_sigma, 0.01 * (d.max - d.min))
        report["spikes"] += int(spike.sum())
        if p.spike_action == "replace":
            s = s.mask(spike)
        filled = s.ffill(limit=p.forward_fill_limit) if p.forward_fill_limit else s
        report["missing_filled"] += int(filled.notna().sum() - s.notna().sum())
        report["still_missing"] += int(filled.isna().sum())
        out[key] = filled
    return out, report


def rolling_features(df: pd.DataFrame, sensor: str, window: int) -> pd.DataFrame:
    """Trailing rolling mean, min, max, standard deviation and rate of change per hour."""
    s = df[sensor].astype(float)
    r = s.rolling(window, min_periods=1)
    hours = df.elapsed / 60
    return pd.DataFrame({"mean": r.mean(), "min": r.min(), "max": r.max(), "std": r.std(),
                         "rate": s.diff() / hours.diff().replace(0, np.nan)})
