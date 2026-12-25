"""SHAP explanations for every algorithm. Contributions always satisfy: base value + sum(contributions) = prediction."""
from __future__ import annotations

import numpy as np

from backend.features.engineering import feature_sensor
from backend.ml.dataset import Snapshots


def shap_matrix(bundle: dict, d: Snapshots) -> tuple[np.ndarray, float, list[str], np.ndarray]:
    """Return (SHAP values n x f, base value, feature names, feature values n x f)."""
    import shap
    algo, model = bundle["algorithm"], bundle["model"]
    if algo == "lstm":
        return _lstm_shap(shap, bundle, d)
    if algo == "ridge":
        prep, ridge = model.est[:-1], model.est[-1]
        background = prep.transform(bundle["background"].X)
        ex = shap.LinearExplainer(ridge, shap.maskers.Independent(background, max_samples=len(background)))
        return np.asarray(ex.shap_values(prep.transform(d.X))), float(np.ravel(ex.expected_value)[0]), bundle["names"], d.X
    if algo == "random_forest":
        est, X = model.est[-1], model.est[:-1].transform(d.X)
    else:
        est, X = model.est, d.X
    ex = shap.TreeExplainer(est)
    vals = np.asarray(ex.shap_values(X))
    return vals, float(np.ravel(ex.expected_value)[0]), bundle["names"], d.X


def _lstm_shap(shap, bundle: dict, d: Snapshots):
    """Shapley values per sensor: a sensor is 'removed' by replacing its whole curve with the training average."""
    model, cfg_sensors = bundle["model"], list(bundle["config"]["sensors"])
    names = [f"{s}|all|sequence" for s in cfg_sensors] + ["process|phase"]
    k = len(names)
    S = bundle["background"].S
    seen_n = np.isfinite(S).sum(axis=0)
    base_curve = np.where(seen_n, np.where(np.isfinite(S), S, 0).sum(axis=0) / np.maximum(seen_n, 1), model.mean)
    vals, base = np.zeros((len(d), k)), 0.0
    for i, seq in enumerate(d.S):
        seen = ~np.isnan(seq).all(axis=1)

        def f(z, seq=seq, seen=seen):
            batch = np.where(np.asarray(z)[:, None, :] > 0.5, np.where(np.isnan(seq), base_curve, seq)[None], base_curve[None])
            batch[:, ~seen] = np.nan
            return model.predict_sequences(batch)

        ex = shap.KernelExplainer(f, np.zeros((1, k)), silent=True)
        vals[i] = np.ravel(ex.shap_values(np.ones((1, k)), nsamples=2 ** k, silent=True))
        base = float(np.ravel(ex.expected_value)[0])
    with np.errstate(all="ignore"):
        feats = np.array([[np.nanmean(c) if np.isfinite(c).any() else np.nan for c in s.T] for s in d.S])
    return vals, base, names, feats


def global_importance(bundle: dict, sample: Snapshots) -> list[dict]:
    if bundle["algorithm"] == "lstm":
        sample = sample.take(np.linspace(0, len(sample) - 1, min(len(sample), 20)).astype(int))
    vals, _, names, X = shap_matrix(bundle, sample)
    rows = []
    for j, name in enumerate(names):
        v, x = vals[:, j], X[:, j]
        ok = np.isfinite(x)
        moving = ok.sum() > 3 and np.std(x[ok]) > 1e-12 and np.std(v[ok]) > 1e-12
        rows.append({"feature": name, "sensor": feature_sensor(name), "importance": float(np.abs(v).mean()),
                     "direction": float(np.corrcoef(x[ok], v[ok])[0, 1]) if moving else 0.0})
    return sorted(rows, key=lambda r: -r["importance"])


def explain_one(bundle: dict, d: Snapshots) -> dict:
    vals, base, names, X = shap_matrix(bundle, d)
    rows = [{"feature": n, "sensor": feature_sensor(n), "contribution": float(v), "value": float(x) if np.isfinite(x) else None}
            for n, v, x in zip(names, vals[0], X[0])]
    return {"base_value": base, "prediction": base + sum(r["contribution"] for r in rows), "contributions": sorted(rows, key=lambda r: -abs(r["contribution"]))}
