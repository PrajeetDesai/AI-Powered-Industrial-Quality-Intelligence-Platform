"""Leakage-safe splits, error metrics and conformal prediction intervals."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def chronological_split(batches: list[int], test_fraction: float) -> tuple[list[int], list[int]]:
    """The newest batches form the holdout. Whole batches only, so snapshots of one batch never straddle a split."""
    n_test = max(3, round(len(batches) * test_fraction))
    return batches[:-n_test], batches[-n_test:]


def expanding_folds(batches: list[int], k: int) -> list[tuple[list[int], list[int]]]:
    """Train on the past, validate on the next block. The first half is always training data."""
    start = len(batches) // 2
    return [(batches[: b[0]], batches[b[0]: b[-1] + 1]) for b in np.array_split(np.arange(start, len(batches)), k) if len(b)]


def assert_no_leakage(train: list[int], later: list[int], start: dict) -> None:
    if set(train) & set(later):
        raise ValueError("a batch appears on both sides of a split")
    if max(start[b] for b in train) > min(start[b] for b in later):
        raise ValueError("training data is newer than evaluation data")


def metrics(actual, predicted) -> dict:
    a, p = np.asarray(actual, float), np.asarray(predicted, float)
    if not a.size:
        return {"n": 0, "mae": None, "rmse": None, "r2": None, "bias": None, "max_error": None}
    e = p - a
    ss = float(((a - a.mean()) ** 2).sum())
    return {"n": int(a.size), "mae": float(np.abs(e).mean()), "rmse": float(np.sqrt((e ** 2).mean())),
            "r2": float(1 - (e ** 2).sum() / ss) if a.size > 1 and ss > 0 else None, "bias": float(e.mean()), "max_error": float(np.abs(e).max())}


def conformal_widths(residuals: np.ndarray, phases: pd.Series, coverage: float) -> dict[str, float]:
    """Half-width per phase: the finite-sample quantile of absolute out-of-fold errors at that stage."""
    def q(r):
        r = np.sort(np.abs(r))
        return float(r[min(len(r), math.ceil((len(r) + 1) * coverage)) - 1])
    out = {"*": q(residuals)}
    for p in phases.unique():
        r = residuals[(phases == p).to_numpy()]
        if len(r) >= 15:
            out[str(p)] = q(r)
    return out


def overfitting(train: dict, cv: dict, holdout: dict) -> dict:
    """Compare the fit on training batches with the errors on batches the model had not seen (same kind of snapshots in all three).

    Low, moderate and high stand for an R² gap up to 0.15, up to 0.30 and above. `drift` means that the newest batches are
    predicted clearly worse than the validation batches, which points to a process change rather than to overfitting."""
    if train["r2"] is None or cv["r2"] is None:
        return {"level": "unknown", "r2_gap": None, "drift": False, "text": "All results are the same, so this cannot be judged."}
    gap, drift = train["r2"] - cv["r2"], bool(holdout["rmse"] is not None and cv["rmse"] and holdout["rmse"] > 1.2 * cv["rmse"])
    level = "high" if gap > 0.30 else "moderate" if gap > 0.15 else "low"
    text = f"R² is {train['r2']:.2f} on training batches and {cv['r2']:.2f} on unseen validation batches. " + {
        "low": "The model generalises: it does about as well on batches it has not seen.",
        "moderate": "The model learned part of the training batches by heart. Judge it by the validation and holdout errors only.",
        "high": "The model learned the training batches by heart to a large extent. Its training error says nothing about new batches."}[level]
    if drift:
        text += f" The newest batches are predicted {holdout['rmse'] / cv['rmse']:.1f} times worse than the validation batches: the process may have changed."
    return {"level": level, "r2_gap": round(gap, 4), "drift": drift, "text": text}
