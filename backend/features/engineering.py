"""Feature extraction from a (possibly partial) cleaned batch. A snapshot only ever sees readings up to its cut-off."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backend.core.config import ProcessConfig

OVERALL = ("mean", "min", "max", "std", "last", "slope", "recent_rate", "rolling_mean")
PER_PHASE = ("mean", "std", "slope")
STAT_LABEL = {"mean": "mean", "min": "minimum", "max": "maximum", "std": "std dev", "last": "latest value", "slope": "rate of change",
              "recent_rate": "recent rate of change", "rolling_mean": "rolling average", "sequence": "full sequence"}
PROCESS_FEATURES = {"process|elapsed": "Elapsed time", "process|progress": "Planned progress", "process|phase": "Current phase"}


def feature_names(cfg: ProcessConfig) -> list[str]:
    names = list(PROCESS_FEATURES)
    for s in cfg.sensors:
        names += [f"{s}|all|{k}" for k in OVERALL]
        names += [f"{s}|{p}|{k}" for p in cfg.phase_names for k in PER_PHASE]
    return names


def feature_label(name: str, cfg: ProcessConfig) -> str:
    if name in PROCESS_FEATURES:
        return PROCESS_FEATURES[name]
    sensor, phase, stat = name.split("|")
    label = cfg.sensors[sensor].label if sensor in cfg.sensors else sensor
    return f"{label}, {'whole batch' if phase == 'all' else phase} {STAT_LABEL.get(stat, stat)}"


def feature_sensor(name: str) -> str:
    return name.split("|")[0]


def to_arrays(df: pd.DataFrame, cfg: ProcessConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(elapsed minutes, readings x sensors matrix, phase index) of a cleaned batch; slicing these is a cheap partial batch."""
    order = {n: i for i, n in enumerate(cfg.phase_names)}
    return df.elapsed.to_numpy(float), df[list(cfg.sensors)].to_numpy(float), np.array([order.get(p, len(order)) for p in df.phase], int)


def _stats(t: np.ndarray, V: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mean, standard deviation and slope per column, ignoring missing values. Columns without data give NaN."""
    ok = np.isfinite(V)
    n = ok.sum(axis=0)
    with np.errstate(all="ignore"):
        mean = np.where(ok, V, 0).sum(axis=0) / n
        dv = np.where(ok, V - mean, 0)
        dt = np.where(ok, t[:, None], 0)
        dt = np.where(ok, dt - dt.sum(axis=0) / n, 0)
        den = (dt * dt).sum(axis=0)
        slope = np.where((n >= 2) & (den > 1e-12), (dt * dv).sum(axis=0) / den, np.nan)
        return mean, np.sqrt((dv * dv).sum(axis=0) / n), slope


def array_features(t: np.ndarray, V: np.ndarray, ph: np.ndarray, cfg: ProcessConfig) -> np.ndarray:
    """Feature vector in the order of feature_names()."""
    hours, w, k = t / 60, cfg.preprocessing.rolling_window, len(cfg.phases)
    ok = np.isfinite(V)
    seen = ok.any(axis=0)
    mean, std, slope = _stats(hours, V)
    roll, _, recent = _stats(hours[-w:], V[-w:])
    lo = np.where(seen, np.where(ok, V, np.inf).min(axis=0), np.nan)
    hi = np.where(seen, np.where(ok, V, -np.inf).max(axis=0), np.nan)
    last = np.where(seen, V[len(V) - 1 - ok[::-1].argmax(axis=0), np.arange(V.shape[1])], np.nan)
    rows = [mean, lo, hi, std, last, slope, recent, roll]
    for i in range(k):
        m = ph == i
        rows += _stats(hours[m], V[m]) if m.any() else [np.full(V.shape[1], np.nan)] * len(PER_PHASE)
    return np.concatenate([[t[-1], min(t[-1] / cfg.planned_total, 2.0), float(ph[-1])], np.asarray(rows, float).T.ravel()])


def array_sequence(t: np.ndarray, V: np.ndarray, ph: np.ndarray, cfg: ProcessConfig) -> np.ndarray:
    """(steps, sensors + 1) time-binned matrix. Bins after the cut-off stay NaN and are masked by the LSTM."""
    n = cfg.training.sequence_steps
    bins = np.minimum((t / (cfg.planned_total * 1.2) * n).astype(int), n - 1)  # batches may overrun their plan
    out = np.full((n, V.shape[1] + 1), np.nan)
    used, first = np.unique(bins, return_index=True)
    ok = np.isfinite(V)
    with np.errstate(all="ignore"):
        out[used, :-1] = np.add.reduceat(np.where(ok, V, 0), first, axis=0) / np.add.reduceat(ok.astype(float), first, axis=0)
    out[used, -1] = ph[np.append(first[1:], len(ph)) - 1]
    for b in range(1, bins[-1] + 1):  # causal fill of gaps
        out[b] = np.where(np.isnan(out[b]), out[b - 1], out[b])
    return out


def snapshot_features(df: pd.DataFrame, cfg: ProcessConfig) -> np.ndarray:
    return array_features(*to_arrays(df, cfg), cfg)


def snapshot_sequence(df: pd.DataFrame, cfg: ProcessConfig) -> np.ndarray:
    return array_sequence(*to_arrays(df, cfg), cfg)


def cutoffs(df: pd.DataFrame, cfg: ProcessConfig) -> list[int]:
    """Row counts at which to snapshot a finished batch: evenly inside each phase and at each phase end."""
    k = cfg.training.snapshots_per_phase
    ends = []
    pos = np.arange(1, len(df) + 1)
    for p in cfg.phase_names:
        idx = pos[df.phase.to_numpy() == p]
        if idx.size:
            ends += [int(idx[min(idx.size - 1, max(0, round(idx.size * (j + 1) / k) - 1))]) for j in range(k)]
    ends.append(len(df))
    return sorted({e for e in ends if e >= 2})


def cut(df: pd.DataFrame, *, phase: str | None = None, progress: float | None = None, until=None, cfg: ProcessConfig) -> pd.DataFrame:
    """The part of a batch known at the end of `phase`, at a planned-progress fraction, or at a timestamp."""
    if phase:
        order = {n: i for i, n in enumerate(cfg.phase_names)}
        df = df[df.phase.map(lambda p: order.get(p, 99)) <= order[phase]]
    if progress is not None:
        df = df[df.elapsed <= progress * max(cfg.planned_total, 1e-9)]
    if until is not None:
        df = df[df.ts <= until]
    return df
