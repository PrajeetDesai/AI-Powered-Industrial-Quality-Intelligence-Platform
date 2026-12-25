"""What each report contains: titled tables, the same for every file format, plus figures for the PDF.

Predicted values of finished batches are only compared with lab results where the model had not seen the batch."""
from __future__ import annotations

from typing import NamedTuple

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from backend.anomaly.service import anomaly_dict, suspect_readings
from backend.core.config import ProcessConfig
from backend.database.models import Anomaly, Batch, DataVersion, EvaluationPoint, FeatureImportance, ModelRecord, Prediction, ProductionPhase, QualityMeasurement
from backend.explainability.shap_service import explain_one
from backend.features.engineering import feature_label
from backend.ml.algorithms import LABELS
from backend.ml.validation import metrics
from backend.prediction.engine import PredictionUnavailable, active_models, latest_predictions, load_bundle, predict, snapshot_for, spec_status

ERRORS = ("The holdout is the newest batches, kept out of training. Training, validation and holdout errors cover predictions at any time during a batch; "
          "the complete batch columns use all readings of the held-out batches.")
STATUS = {"in_spec": "In spec", "at_risk": "At risk", "out_of_spec": "Out of spec", "no_spec": "No limits"}


class Section(NamedTuple):
    name: str
    table: pd.DataFrame
    note: str = ""
    figures: list[dict] = []


def _table(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def number_text(v) -> str:
    """A cell as text, never in scientific notation."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if not isinstance(v, float):
        return str(v)
    s = f"{v:.7g}"
    return s if "e" not in s else f"{v:.7f}".rstrip("0").rstrip(".")


def _time(t) -> str:
    return f"{t:%Y-%m-%d %H:%M}" if t else ""


def _round(v, digits: int):
    return None if v is None else round(v, digits)


def _name(cfg: ProcessConfig, target: str) -> str:
    return cfg.targets[target].label if target in cfg.targets else target


# --- one batch ------------------------------------------------------------------------------------------------------
def batch_sections(db: Session, b: Batch, cfg: ProcessConfig) -> list[Section]:
    head = {"Batch": b.batch_id, "Product": b.product or "", "Line": b.line or "", "Status": b.status, "Start": _time(b.start_time), "Last reading": _time(b.end_time),
            "Phase": b.current_phase or "", "Progress": f"{b.progress:.0%}", "Readings": b.n_readings}
    lab = {m.target: m.value for m in db.scalars(select(QualityMeasurement).where(QualityMeasurement.batch_pk == b.id))}
    phases = list(db.scalars(select(ProductionPhase).where(ProductionPhase.batch_pk == b.id).order_by(ProductionPhase.position)))
    stages = _stages(db, b, cfg, phases)
    variables, bars = _batch_variables(db, b, cfg)
    seen = any(p["in_training"] for s in stages.values() for p in s)
    learned = "The models were trained with this batch, so these predictions look better than they would for a new batch." if seen else ""
    return [
        Section("Batch", _table([head])),
        Section("Quality results", _table(_quality_rows(db, b, cfg, lab, stages)), " ".join(t for t in ("The prediction is the one that used the most readings of this batch. Error is the predicted value minus the lab result.", learned) if t)),
        Section("Prediction by phase", _table(_stage_rows(cfg, stages, lab)), "What the models predict from the readings available at the end of each phase. " + learned),
        Section("Production phases", _table([{
            "Phase": p.name, "Start": _time(p.start_time), "End": _time(p.end_time), "Readings": p.n_readings,
            **{f"{cfg.sensors[s].label} mean ({cfg.sensors[s].unit})": _round(v.get("mean"), 3) for s, v in p.stats.items() if s in cfg.sensors}} for p in phases])),
        Section("Important process variables", _table(variables), "The readings that moved this batch's prediction most, away from the average prediction (SHAP values).", bars),
        Section("Anomalies", anomaly_table(db, Batch.id == b.id, cfg)),
        Section("Model performance", _table([_model_row(m, cfg) for m in _in_use(db, b.scope, cfg)]), ERRORS),
    ]


def _stages(db: Session, b: Batch, cfg: ProcessConfig, phases) -> dict[str, list[dict]]:
    out = {}
    for p in phases:
        if p.name in cfg.phase_names:
            try:
                out[p.name] = predict(db, b, cfg, phase=p.name, store=False)["predictions"]
            except PredictionUnavailable:
                pass
    return out


def _quality_rows(db: Session, b: Batch, cfg: ProcessConfig, lab: dict, stages: dict) -> list[dict]:
    pred = {p["target"]: p for p in latest_predictions(db, [b.id], cfg).get(b.id, [])}
    for p in (list(stages.values()) or [[]])[-1]:
        pred.setdefault(p["target"], p)
    bad = suspect_readings(db, [b.id], cfg).get(b.id)
    rows = []
    for k, t in cfg.targets.items():
        p, y = pred.get(k), lab.get(k)
        notes = [p and p["in_training"] and "Batch was in the training data",
                 p and bad and f"Critical anomaly in {', '.join(bad)}: check these readings before relying on the prediction"]
        rows.append({
            "Parameter": t.label, "Unit": t.unit, "Predicted": _round(p and p["value"], t.decimals), "Low": _round(p and p["lower"], t.decimals), "High": _round(p and p["upper"], t.decimals),
            "Lab result": _round(y, t.decimals), "Error": _round(p["value"] - y, t.decimals + 1) if p and y is not None else None, "Lower spec": t.lsl, "Upper spec": t.usl,
            "Forecast": STATUS[p["status"]] if p else "No prediction", "Lab status": STATUS[spec_status(y, None, None, t)] if y is not None else "Not measured",
            "Readings used": f"Up to {_time(p['reading_ts'])}" if p else "", "Model": LABELS.get(p["algorithm"], p["algorithm"]) if p else "", "Note": ". ".join(n for n in notes if n)})
    return rows


def _stage_rows(cfg: ProcessConfig, stages: dict, lab: dict) -> list[dict]:
    rows = []
    for name, predictions in stages.items():
        row = {"Readings up to the end of": name}
        for p in predictions:
            y = lab.get(p["target"])
            row[f"{p['label']} predicted"] = _round(p["value"], p["decimals"])
            if y is not None:
                row[f"{p['label']} error"] = _round(p["value"] - y, p["decimals"] + 1)
        rows.append(row)
    if rows and lab:
        rows.append({"Readings up to the end of": "Lab result"} | {f"{_name(cfg, k)} predicted": _round(v, cfg.targets[k].decimals) for k, v in lab.items() if k in cfg.targets})
    return rows


def _batch_variables(db: Session, b: Batch, cfg: ProcessConfig) -> tuple[list[dict], list[dict]]:
    rows, bars = [], []
    for target, m in active_models(db, b.scope, cfg).items():
        t = cfg.targets[target]
        try:
            bundle = load_bundle(m)
            top = explain_one(bundle, snapshot_for(db, b, bundle)[0])["contributions"][:6]
        except PredictionUnavailable:
            continue
        for c in top:
            rows.append({"Parameter": t.label, "Variable": feature_label(c["feature"], cfg), "Value in this batch": c["value"] if c["value"] is None else float(f"{c['value']:.4g}"),
                         "Contribution": float(f"{c['contribution']:.3g}"), "Unit": t.unit, "Effect": "Raises the prediction" if c["contribution"] > 0 else "Lowers the prediction"})
        bars.append({"type": "bars", "title": f"{t.label}: contribution to the prediction" + (f" ({t.unit})" if t.unit else ""), "labels": [feature_label(c["feature"], cfg) for c in top],
                     "values": [c["contribution"] for c in top]})
    return rows, bars


# --- all batches ----------------------------------------------------------------------------------------------------
def quality_sections(db: Session, scope: str, cfg: ProcessConfig) -> list[Section]:
    values: dict[int, dict] = {}
    for m in db.scalars(select(QualityMeasurement).join(Batch, Batch.id == QualityMeasurement.batch_pk).where(Batch.scope == scope)):
        values.setdefault(m.batch_pk, {})[m.target] = m.value
    batches = db.scalars(select(Batch).where(Batch.scope == scope, Batch.id.in_(select(QualityMeasurement.batch_pk))).order_by(Batch.start_time.desc())).all()
    summary, figures = [], []
    for k, t in cfg.targets.items():
        s = pd.Series({b.batch_id: values[b.id][k] for b in reversed(batches) if k in values[b.id]}, dtype=float)
        if s.size:
            ok = s.map(lambda x: spec_status(x, None, None, t) != "out_of_spec").mean()
            summary.append({"Parameter": t.label, "Unit": t.unit, "Batches": s.size, "Mean": round(s.mean(), t.decimals), "Std dev": round(s.std(), t.decimals + 1) if s.size > 1 else None,
                            "Min": s.min(), "Max": s.max(), "Lower spec": t.lsl, "Upper spec": t.usl, "In spec": f"{ok:.1%}"})
            figures.append({"type": "trend", "title": f"{t.label}, last {min(60, s.size)} batches" + (f" ({t.unit})" if t.unit else ""), "values": s.tail(60).tolist(),
                            "ends": (s.index[-min(60, s.size)], s.index[-1]), "lsl": t.lsl, "usl": t.usl, "decimals": t.decimals})
    unseen, errors = _unseen(db, scope, cfg)
    rows = [{"Batch": b.batch_id, "Product": b.product or "", "Start": _time(b.start_time), **{c: v for k, t in cfg.targets.items() for c, v in _compared(t, values[b.id].get(k), unseen.get((b.id, k))).items()}}
            for b in batches]
    return [Section("Summary", _table(summary), "Lab results against the specification limits.", figures),
            Section("Prediction errors", _table(errors), "Only predictions for batches the model had not seen: the newest batches, kept out of training, and live predictions stored before the lab result."),
            Section("Batches", _table(rows).dropna(axis=1, how="all") if rows else _table(rows), "Predicted values are only shown where the model had not seen the batch. Error is predicted minus lab result."),
            Section("Important process variables", _table(_global_variables(db, scope, cfg, 5)), "Average effect of each reading on the prediction (SHAP values)."),
            Section("Model performance", _table([_model_row(m, cfg) for m in _in_use(db, scope, cfg)]), ERRORS)]


def _compared(t, actual, predicted) -> dict:
    error = predicted - actual if actual is not None and predicted is not None else None
    return {f"{t.label} lab": _round(actual, t.decimals), f"{t.label} predicted": _round(predicted, t.decimals), f"{t.label} error": _round(error, t.decimals + 1)}


def _unseen(db: Session, scope: str, cfg: ProcessConfig) -> tuple[dict, list[dict]]:
    """Predictions made without knowing the result: {(batch, target): value} and their errors per source."""
    found, errors = {}, []
    for target, m in active_models(db, scope, cfg).items():
        points = {"Held-out batches": [(p.batch_pk, p.predicted, p.actual, p.lower, p.upper) for p in db.scalars(select(EvaluationPoint).where(EvaluationPoint.model_id == m.id, EvaluationPoint.complete.is_(True)))]}
        p = aliased(Prediction)  # the last prediction before the lab result, going by the readings it used
        last = (select(p.id).where(p.batch_pk == QualityMeasurement.batch_pk, p.target == target, p.in_training.is_(False), p.created_at <= QualityMeasurement.measured_at)
                .order_by(p.reading_ts.desc(), p.id.desc()).limit(1).scalar_subquery())
        q = (select(Prediction, QualityMeasurement.value).join(QualityMeasurement, (QualityMeasurement.batch_pk == Prediction.batch_pk) & (QualityMeasurement.target == Prediction.target))
             .where(Prediction.scope == scope, Prediction.target == target, Prediction.id == last))
        points["Live predictions"] = [(p.batch_pk, p.value, y, p.lower, p.upper) for p, y in db.execute(q)]
        for source, rows in points.items():
            if rows:
                e = metrics([r[2] for r in rows], [r[1] for r in rows])
                errors.append({"Parameter": cfg.targets[target].label, "Compared on": source, "Batches": e["n"], "MAE": _round(e["mae"], 4), "RMSE": _round(e["rmse"], 4), "R2": _round(e["r2"], 3),
                               "Average error": _round(e["bias"], 4), "Largest error": _round(e["max_error"], 4), "Inside interval": f"{sum(r[3] <= r[2] <= r[4] for r in rows) / len(rows):.0%}"})
                found = {(r[0], target): r[1] for r in rows} | found
    return found, errors


# --- anomalies ------------------------------------------------------------------------------------------------------
def anomaly_table(db: Session, where, cfg: ProcessConfig) -> pd.DataFrame:
    q = select(Anomaly, Batch.batch_id).join(Batch, Batch.id == Anomaly.batch_pk).where(where).order_by(Anomaly.ts.desc()).limit(5000)
    return _table([{"Batch": d["batch_id"], "Time": _time(d["timestamp"]), "Phase": d["phase"], "Variable": d["label"], "Detected": _round(d["value"], 4), "Baseline": _round(d["baseline"], 4),
                    "Unit": d["unit"], "Severity": d["severity"], "Method": d["method_label"], "Explanation": d["explanation"], "Acknowledged": "Yes" if d["acknowledged"] else "No"}
                   for a, bid in db.execute(q) for d in [anomaly_dict(a, bid, cfg)]])


def anomaly_sections(db: Session, scope: str, cfg: ProcessConfig) -> list[Section]:
    log = anomaly_table(db, Batch.scope == scope, cfg)
    summary = log if log.empty else (pd.crosstab(log.Variable, log.Severity).reindex(columns=["critical", "high", "warning"], fill_value=0)
                                     .assign(Total=lambda d: d.sum(axis=1)).sort_values("Total", ascending=False).reset_index().rename(columns=str.capitalize))
    return [Section("By variable", summary, "Number of anomalies per severity."), Section("Anomalies", log)]


# --- models ---------------------------------------------------------------------------------------------------------
def _in_use(db: Session, scope: str, cfg: ProcessConfig) -> list[ModelRecord]:
    return list(active_models(db, scope, cfg).values())


def _model_row(m: ModelRecord, cfg: ProcessConfig) -> dict:
    test, cv, train, any_time = m.metrics["test"], m.metrics["cv"], m.metrics.get("train") or {}, m.metrics["test_partial"]
    return {"Parameter": _name(cfg, m.target), "Algorithm": LABELS.get(m.algorithm, m.algorithm), "Version": m.version, "In use": "Yes" if m.active else "", "Training RMSE": _round(train.get("rmse"), 4),
            "Validation RMSE": _round(cv["rmse"], 4), "Holdout RMSE": _round(any_time["rmse"], 4), "Complete batch MAE": _round(test["mae"], 4), "Complete batch RMSE": _round(test["rmse"], 4),
            "Complete batch R2": _round(test["r2"], 3),
            "Overfitting": (m.info.get("overfitting") or {}).get("level", "not checked"), "Interval coverage": f"{m.metrics['coverage']:.0%}",
            "Training batches": m.info["train_batches"], "Holdout batches": m.info["test_batches"], "Data version": m.info.get("data_version"), "Trained": _time(m.created_at),
            "Remarks": " ".join(t for t in (m.info.get("warning"), m.info.get("note")) if t)}


def _global_variables(db: Session, scope: str, cfg: ProcessConfig, n: int) -> list[dict]:
    rows = []
    for m in _in_use(db, scope, cfg):
        for r in db.scalars(select(FeatureImportance).where(FeatureImportance.model_id == m.id).order_by(FeatureImportance.importance.desc()).limit(n)):
            rows.append({"Parameter": _name(cfg, m.target), "Variable": feature_label(r.feature, cfg), "Average effect": float(f"{r.importance:.3g}"), "Unit": cfg.targets[m.target].unit,
                         "High values": "raise the prediction" if r.direction > 0.2 else "lower the prediction" if r.direction < -0.2 else "have a mixed effect"})
    return rows


def model_sections(db: Session, scope: str, cfg: ProcessConfig) -> list[Section]:
    models = db.scalars(select(ModelRecord).where(ModelRecord.scope == scope).order_by(ModelRecord.target, ModelRecord.version.desc(), ModelRecord.id)).all()
    figures, by_phase = [], []
    for m in _in_use(db, scope, cfg):
        t = cfg.targets[m.target]
        by_phase.append({"Parameter": t.label, "Algorithm": LABELS.get(m.algorithm, m.algorithm), **{f"{p} RMSE": _round(e["rmse"], 4) for p, e in m.metrics["by_phase"].items()}})
        points = [(p.actual, p.predicted) for p in db.scalars(select(EvaluationPoint).where(EvaluationPoint.model_id == m.id, EvaluationPoint.complete.is_(True)))]
        figures.append({"type": "scatter", "title": f"{t.label}: actual (across) and predicted (up)", "points": points, "decimals": t.decimals})
    versions = [{"Data version": v.number, "Recorded": _time(v.created_at), "Reason": v.source, "Batches with results": v.batches, "Readings": v.readings, "First batch": _time(v.first_batch),
                 "Last batch": _time(v.last_batch), "Fingerprint": v.fingerprint[:12]} for v in db.scalars(select(DataVersion).where(DataVersion.scope == scope).order_by(DataVersion.number.desc()))]
    return [Section("Models", _table([_model_row(m, cfg) for m in models]), "The model with the lowest validation error is used. " + ERRORS + " Overfitting compares the fit on training batches with the validation batches.", figures),
            Section("Errors by phase", _table(by_phase), "Holdout RMSE of the models in use, by the phase in which they predict."),
            Section("Important process variables", _table(_global_variables(db, scope, cfg, 8)), "Average effect of each reading on the prediction (SHAP values)."),
            Section("Data versions", _table(versions), "Each version is a different state of the training data.")]
