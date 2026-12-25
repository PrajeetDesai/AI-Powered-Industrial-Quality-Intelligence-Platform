"""Trains, compares and stores one set of candidate models per quality target."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable

import joblib
import numpy as np
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.core.config import MODEL_DIR, ProcessConfig
from backend.database.models import EvaluationPoint, FeatureImportance, ModelRecord
from backend.explainability.shap_service import global_importance
from backend.ml.algorithms import LABELS, make_model
from backend.ml.dataset import build_training_data
from backend.ml.keras_runtime import detect
from backend.ml.validation import assert_no_leakage, chronological_split, conformal_widths, expanding_folds, metrics, overfitting
from backend.ml.versions import labelled, libraries, plan_training, record_version


class NotEnoughData(ValueError):
    pass


def train_all(db: Session, scope: str, cfg: ProcessConfig, *, targets: list[str] | None = None, algorithms: list[str] | None = None, force: bool = False,
              job_id: int | None = None, progress: Callable[[float, str], None] = lambda p, m: None) -> dict:
    """Train what is missing. Models that already used exactly this data and these settings are kept, unless `force` is set."""
    tc = cfg.training
    targets = [t for t in (targets or cfg.targets) if t in cfg.targets]
    algorithms = list(dict.fromkeys(algorithms or tc.algorithms))
    progress(2, "Checking which models need training")
    rows = labelled(db, scope)
    plans = plan_training(db, scope, cfg, rows, targets, algorithms, force)
    version = record_version(db, scope, "Training", rows)
    result: dict = {"targets": {}, "skipped": {}, "current": {}, "scope": scope, "data_version": version.number if version else None}
    for target, plan in plans.items():
        if plan.batches < tc.min_batches:
            result["skipped"][target] = f"{plan.batches} completed batches with a {cfg.targets[target].label} result; {tc.min_batches} are needed"
        elif not plan.todo:
            if plan.fresh:
                result["current"][target] = plan.fresh[0].version
            else:
                result["skipped"][target] = f"no algorithm could be trained: {plan.notes}"
    work = {t: p for t, p in plans.items() if p.batches >= tc.min_batches and p.todo}
    total, done = max(1, sum(len(p.todo) for p in work.values())), 0
    if work:
        progress(3, "Building features from completed batches")
        data, y = build_training_data(db, scope, cfg)
        start = dict(zip(data.meta.batch_pk, data.meta.start))

    for target, plan in work.items():
        label = cfg.targets[target].label
        have = set(y.index[y[target].notna()])
        batches = [b for b in data.meta.batch_pk.drop_duplicates() if b in have]
        dev_b, test_b = chronological_split(batches, tc.test_fraction)
        folds = expanding_folds(dev_b, tc.cv_folds)
        for tr, va in [*folds, (dev_b, test_b)]:
            assert_no_leakage(tr, va, start)
        dev, test = data.of(dev_b), data.of(test_b)
        y_dev, y_test = (d.meta.batch_pk.map(y[target]).to_numpy(float) for d in (dev, test))
        runs, notes = {}, dict(plan.notes)
        for algo in plan.todo:
            progress(5 + 85 * done / total, f"{label}: {LABELS[algo]}")
            done += 1
            if algo == "lstm" and not (rt := detect())["backend"]:
                notes[algo] = f"skipped: no working Keras backend ({rt['attempts']})"
                continue
            t0 = time.perf_counter()
            try:
                runs[algo] = _evaluate(algo, cfg, dev, y_dev, test, y_test, folds)
                runs[algo]["seconds"] = round(time.perf_counter() - t0, 1)
            except Exception as exc:  # one failing library must not lose the other models
                notes[algo] = f"failed: {type(exc).__name__}: {exc}"[:300]
        if not runs:
            result["skipped"][target] = f"no algorithm could be trained: {notes}"
            continue
        # Selection uses cross-validation only. The holdout stays untouched, so its errors are an honest estimate.
        # Models kept from an earlier run used the same batches and folds, so their errors can be compared directly.
        scores = {m.algorithm: m.metrics["cv"]["rmse"] for m in plan.fresh} | {a: r["cv"]["rmse"] for a, r in runs.items()}
        best = min(scores, key=scores.get)
        progress(5 + 85 * done / total, f"{label}: saving models and SHAP importance")
        number = _save(db, scope, cfg, target, runs, best, plan, version.number, dev_b, test_b, test, y_test, job_id, dev)
        result["targets"][target] = {
            "best": best, "version": number, "notes": notes, "kept": [m.algorithm for m in plan.fresh], "train_batches": len(dev_b), "test_batches": len(test_b),
            "algorithms": {a: {"train_rmse": r["train"]["rmse"], "cv_rmse": r["cv"]["rmse"], "test": r["test"], "overfitting": r["overfitting"]["level"], "seconds": r["seconds"]} for a, r in runs.items()}}
    if not result["targets"] and not result["current"]:
        raise NotEnoughData("; ".join(f"{cfg.targets[t].label}: {m}" for t, m in result["skipped"].items()) or "no targets selected")
    return result


def _evaluate(algo, cfg, dev, y_dev, test, y_test, folds) -> dict:
    residuals = np.full(len(dev), np.nan)
    pred = np.full(len(dev), np.nan)
    fold_rmse = []
    for tr, va in folds:
        mt, mv = dev.meta.batch_pk.isin(tr).to_numpy(), dev.meta.batch_pk.isin(va).to_numpy()
        pred[mv] = make_model(algo, cfg).fit(dev.take(mt), y_dev[mt]).predict(dev.take(mv))
        fold_rmse.append(metrics(y_dev[mv], pred[mv])["rmse"])
    ok = ~np.isnan(pred)
    residuals = pred[ok] - y_dev[ok]
    model = make_model(algo, cfg).fit(dev, y_dev)
    p_test = model.predict(test)
    widths = conformal_widths(residuals, dev.meta.phase[ok], cfg.training.interval_coverage)
    half = np.array([widths.get(p, widths["*"]) for p in test.meta.phase])
    complete = test.meta.complete.to_numpy(bool)
    train, cv, partial = metrics(y_dev, model.predict(dev)), metrics(y_dev[ok], pred[ok]), metrics(y_test, p_test)
    by_phase = {p: metrics(y_test[m], p_test[m]) for p in cfg.phase_names if (m := (test.meta.phase == p).to_numpy()).any()}
    return {"model": model, "widths": widths, "p_test": p_test, "half": half, "train": train, "cv": cv | {"fold_rmse": fold_rmse}, "overfitting": overfitting(train, cv, partial),
            "test": metrics(y_test[complete], p_test[complete]), "test_partial": partial, "by_phase": by_phase,
            "coverage": float((np.abs(p_test - y_test) <= half).mean())}


def _save(db, scope, cfg, target, runs, best, plan, data_version, dev_b, test_b, test, y_test, job_id, dev) -> int:
    mine = (ModelRecord.scope == scope, ModelRecord.target == target)
    version = plan.fresh[0].version if plan.fresh else (db.scalar(select(func.max(ModelRecord.version)).where(*mine)) or 0) + 1
    db.commit()
    lo, hi = np.nanmin(np.where(np.isnan(dev.X), np.inf, dev.X), axis=0), np.nanmax(np.where(np.isnan(dev.X), -np.inf, dev.X), axis=0)
    sample = test.take(np.linspace(0, len(test) - 1, min(len(test), 200)).astype(int))
    ready = []
    for algo, r in runs.items():  # everything slow happens before the first write, so live readings never wait for the database
        path = MODEL_DIR / f"{scope}_{target}_v{version}_{algo}.joblib"
        bundle = {"algorithm": algo, "target": target, "scope": scope, "model": r["model"], "names": dev.names, "config": cfg.model_dump(),
                  "widths": r["widths"], "coverage": cfg.training.interval_coverage, "train_batches": set(dev_b), "range": (lo, hi),
                  "background": dev.take(np.linspace(0, len(dev) - 1, min(len(dev), 200)).astype(int))}
        joblib.dump(bundle, path, compress=3)
        beats_mean = (r["cv"]["r2"] or 0) > 0
        rec = ModelRecord(
            scope=scope, target=target, algorithm=algo, version=version, active=False, selected=False, path=path.name, job_id=job_id,
            metrics={k: r[k] for k in ("train", "cv", "test", "test_partial", "by_phase", "coverage")},
            info={"train_batches": len(dev_b), "test_batches": len(test_b), "features": len(dev.names), "seconds": r["seconds"],
                  "interval_coverage": cfg.training.interval_coverage, "widths": r["widths"], "validation": "expanding window by batch, newest batches held out",
                  "overfitting": r["overfitting"], "data_version": data_version, "data_hash": plan.data_hash, "settings_hash": plan.settings_hash, "libraries": libraries(algo),
                  "warning": None if beats_mean else "Not better than predicting the historical average. Do not rely on it.",
                  "note": f"Only {len(test_b)} batches were held out, so the holdout errors are a rough estimate." if len(test_b) < 10 else None},
            created_at=datetime.now())
        ready.append((rec, r, global_importance(bundle, sample)))
    db.execute(update(ModelRecord).where(*mine).values(active=False))
    db.execute(update(ModelRecord).where(*mine, ModelRecord.version == version).values(selected=False))
    db.add_all(rec for rec, _, _ in ready)
    db.flush()
    db.execute(update(ModelRecord).where(*mine, ModelRecord.version == version, ModelRecord.algorithm == best).values(active=True, selected=True))
    for rec, r, importance in ready:
        db.add_all(EvaluationPoint(model_id=rec.id, batch_pk=int(m.batch_pk), phase=m.phase, progress=float(m.progress), complete=bool(m.complete),
                                   actual=float(a), predicted=float(p), lower=float(p - h), upper=float(p + h))
                   for m, a, p, h in zip(test.meta.itertuples(), y_test, r["p_test"], r["half"]))
        db.add_all(FeatureImportance(model_id=rec.id, **row) for row in importance)
    db.commit()
    return version
