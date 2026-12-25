"""Training as a user does it: all five algorithms, a fourth quality parameter, version history, no needless training, no leakage,
explanations checked against the stored models, and the contents of the reports."""
import io
import time

import numpy as np
import openpyxl
import pandas as pd
import pytest

from backend.core.config import default_config
from backend.database.models import Batch, ModelRecord
from backend.database.session import SessionLocal, load_config
from backend.features.engineering import feature_sensor
from backend.ml.dataset import build_training_data
from backend.ml.training import _evaluate
from backend.ml.validation import chronological_split, expanding_folds, overfitting
from backend.prediction.engine import load_bundle, snapshot_for
from conftest import history

N, FOURTH, LABEL = 64, "water_activity", "Water activity"
ALL = ["ridge", "random_forest", "xgboost", "catboost", "lstm"]


def upload(client, name, df):
    d = client.post("/api/datasets/upload", files={"file": (name, df.to_csv(index=False).encode())}).json()
    r = client.post(f"/api/datasets/{d['id']}/process", json={"mapping": d["mapping"]})
    assert r.status_code == 200, r.text
    return r.json()


def train(client, **body):
    r = client.post("/api/models/train", json=body)
    if r.status_code == 200:
        return r.json()
    assert r.status_code == 202, r.text
    for _ in range(3600):  # up to 30 minutes: on a busy computer training is slow
        j = client.get(f"/api/models/jobs/{r.json()['id']}").json()
        if j["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert j["status"] == "completed", j
    return j["result"]


def models(client, target):
    return client.get("/api/models", params={"target": target}).json()


@pytest.fixture(scope="module")
def plant(client):
    """64 finished batches and four quality parameters. Short LSTM training: these tests check behaviour, not accuracy."""
    cfg = client.get("/api/settings").json()["config"]
    cfg["targets"][FOURTH] = {"label": LABEL, "unit": "", "lsl": 0.4, "usl": 0.8, "valid_min": 0, "valid_max": 1, "decimals": 3}
    cfg["training"]["lstm_epochs"] = 3
    assert client.put("/api/settings/config", json=cfg).status_code == 200
    readings, labs = history(N)
    humidity = readings.groupby("batch_id").humidity.mean()  # no other sensor follows it, so the true cause of this parameter is known
    labs[LABEL] = (0.3 + 0.005 * labs.Lot.map(humidity) + np.random.default_rng(1).normal(0, 0.004, N)).round(4)
    upload(client, "readings.csv", readings)
    upload(client, "lab.csv", labs)
    client.first = train(client, targets=["moisture", FOURTH], algorithms=["ridge"])
    return client


def test_first_training(plant):
    r = plant.first
    assert set(r["targets"]) == {"moisture", FOURTH} and r["data_version"] == plant.get("/api/datasets/versions").json()[0]["number"]
    m = models(plant, FOURTH)
    assert [(x["algorithm"], x["version"], x["active"], x["selected"]) for x in m] == [("ridge", 1, True, True)]
    info = m[0]["info"]
    assert info["train_batches"] + info["test_batches"] == N and info["libraries"]["scikit-learn"] and info["overfitting"]["level"] in ("low", "moderate", "high")
    for part in ("train", "cv", "test", "test_partial"):
        assert m[0]["metrics"][part]["rmse"] >= m[0]["metrics"][part]["mae"] > 0 and m[0]["metrics"][part]["r2"] <= 1
    assert plant.get("/api/datasets/versions").json()[0]["models"] == {"moisture": [1], FOURTH: [1]}


def test_nothing_is_trained_twice(plant):
    before = models(plant, FOURTH)
    r = train(plant, targets=["moisture", FOURTH], algorithms=["ridge"])
    assert r["up_to_date"] and "have not changed" in r["message"] and models(plant, FOURTH) == before
    ready = {t["target"]: t["up_to_date"] for t in plant.get("/api/models/readiness").json()["targets"]}
    assert ready[FOURTH] is False  # the other algorithms are still missing


def test_missing_algorithms_join_the_same_version(plant):
    old = models(plant, FOURTH)[0]
    r = train(plant, targets=[FOURTH], algorithms=ALL)
    t = r["targets"][FOURTH]
    assert set(t["algorithms"]) == set(ALL) - {"ridge"} and t["kept"] == ["ridge"] and t["version"] == 1, r
    m = models(plant, FOURTH)
    assert {x["algorithm"] for x in m} == set(ALL) and {x["version"] for x in m} == {1} and next(x for x in m if x["algorithm"] == "ridge")["id"] == old["id"]
    best = min(m, key=lambda x: x["metrics"]["cv"]["rmse"])
    assert [x["id"] for x in m if x["active"]] == [best["id"]] == [x["id"] for x in m if x["selected"]]
    assert {t["target"]: t["up_to_date"] for t in plant.get("/api/models/readiness").json()["targets"]}[FOURTH]


@pytest.mark.parametrize("algorithm", ALL)
def test_explanations_match_the_stored_model(plant, algorithm):
    """SHAP values must add up to what the stored model predicts, and must point the way the model really moves."""
    m = next(x for x in models(plant, FOURTH) if x["algorithm"] == algorithm)
    e = plant.get("/api/explain/batch", params={"batch_id": f"24/{N:04d}", "target": FOURTH, "model_id": m["id"], "limit": 100}).json()
    parts = [c["contribution"] for c in e["contributions"]]
    scale = max(1.0, abs(e["prediction"]))
    assert abs(e["base_value"] + sum(parts) + e["other"] - e["prediction"]) < 1e-3 * scale
    assert any(p > 0 for p in parts) and any(p < 0 for p in parts)
    with SessionLocal() as db:
        rec, batch = db.get(ModelRecord, m["id"]), db.query(Batch).filter_by(batch_id=f"24/{N:04d}", scope="production").one()
        bundle = load_bundle(rec)
        snap = snapshot_for(db, batch, bundle)[0]
        assert abs(bundle["model"].predict(snap)[0] - e["prediction"]) < 1e-3 * scale
        if algorithm == "ridge":  # for a linear model the exact answer is known: the change when one value is replaced by the background values
            back, names = bundle["background"], list(bundle["names"])
            for c in e["contributions"][:5]:
                j, X = names.index(c["feature"]), np.repeat(snap.X, len(back), axis=0)
                X[:, j] = back.X[:, j]
                many = back.take(np.arange(len(back)))
                many.X = X
                assert np.isclose(c["contribution"], e["prediction"] - bundle["model"].predict(many).mean(), atol=1e-6 * scale)
    g = plant.get("/api/explain/global", params={"target": FOURTH, "model_id": m["id"], "limit": 100}).json()
    values = [f["importance"] for f in g["features"]]
    assert values == sorted(values, reverse=True) and values[0] > 0 and min(values) >= 0
    ranked = [s["sensor"] for s in g["sensors"] if s["sensor"] in default_config().sensors]
    if algorithm != "lstm":  # three epochs are not enough for the LSTM to find it
        assert ranked[0] == "humidity"  # the result was computed from that sensor
    # Without SHAP: deal the curves of one sensor out to other batches and see how far the predictions of the stored model move.
    back = bundle["background"]
    done = back.take(np.flatnonzero(back.meta.complete))
    order, moved = np.random.default_rng(0).permutation(len(done)), {}
    for s in ranked:
        cols, k, mixed = [j for j, n in enumerate(done.names) if feature_sensor(n) == s], list(bundle["config"]["sensors"]).index(s), done.take(np.arange(len(done)))
        mixed.X, mixed.S = done.X.copy(), done.S.copy()
        mixed.X[:, cols], mixed.S[:, :, k] = done.X[order][:, cols], done.S[order][:, :, k]
        moved[s] = np.abs(bundle["model"].predict(mixed) - bundle["model"].predict(done)).mean()
    by_effect = sorted(moved, key=lambda s: -moved[s])
    assert ranked[0] in by_effect[:2] and moved[ranked[0]] > 2 * moved[ranked[-1]], (ranked, moved)


def test_explanations_differ_per_parameter(plant):
    top = [plant.get("/api/explain/global", params={"target": t}).json()["sensors"][0]["sensor"] for t in ("moisture", FOURTH)]
    assert top[1] == "humidity" != top[0]
    shares = {t["target"]: t["shares"] for t in plant.get("/api/explain/across-targets").json()["targets"]}
    assert set(shares) == {"moisture", FOURTH} and all(np.isclose(sum(s.values()), 1) and max(s, key=s.get) == best for s, best in zip((shares["moisture"], shares[FOURTH]), top))


def test_fourth_parameter_everywhere(plant):
    p = plant.post("/api/predictions/run", json={"batch_id": f"24/{N:04d}", "phase": "Reaction"}).json()["predictions"]
    assert [x["target"] for x in p] == ["moisture", FOURTH] and p[1]["label"] == LABEL and p[1]["lower"] < p[1]["value"] < p[1]["upper"]
    a = plant.get("/api/analysis/actual-vs-predicted", params={"target": FOURTH}).json()
    active = next(m for m in models(plant, FOURTH) if m["active"])
    assert a["metrics"]["n"] == active["info"]["test_batches"] and np.isclose(a["metrics"]["rmse"], active["metrics"]["test"]["rmse"])
    errors = pd.DataFrame(a["points"])
    assert np.allclose(errors.predicted - errors.actual, errors.error) and np.isclose((errors.error ** 2).mean() ** 0.5, a["metrics"]["rmse"]) and np.isclose(errors.error.abs().mean(), a["metrics"]["mae"])
    assert np.isclose(a["metrics"]["r2"], 1 - (errors.error ** 2).sum() / ((errors.actual - errors.actual.mean()) ** 2).sum())


def test_predictions_use_nothing_from_later_stages(plant):
    """The prediction for a stage of a finished batch equals the one for a batch that has only got that far."""
    readings, _ = history(N)
    full = readings[readings.batch_id == f"24/{N:04d}"]
    for i, phase in enumerate(("Charging", "Heating", "Reaction", "Cooling")):
        order = ["Charging", "Heating", "Reaction", "Cooling", "Finishing"]
        part = full[full.phase.isin(order[:i + 1])]
        rows = [{"batch_id": f"PART-{phase}", "timestamp": r.timestamp.isoformat(), "phase": r.phase, "product": r.product,
                 "values": {s: None if pd.isna(getattr(r, s)) else getattr(r, s) for s in default_config().sensors}} for r in part.itertuples()]
        live = plant.post("/api/sensors/readings", json={"readings": rows}).json()["batches"][0]["predictions"]
        then = plant.post("/api/predictions/run", json={"batch_id": f"24/{N:04d}", "phase": phase, "store": False}).json()["predictions"]
        assert [round(p["value"], 9) for p in live] == [round(p["value"], 9) for p in then] and all(p["phase"] == phase for p in live), phase
        plant.delete(f"/api/batches/PART-{phase}")


def test_shuffled_results_cannot_be_predicted(plant):
    """If anything about the result leaked into the features or splits, a model would still score on results dealt out at random."""
    with SessionLocal() as db:
        cfg = load_config(db)
        data, y = build_training_data(db, "production", cfg)
    ids = data.meta.batch_pk.drop_duplicates().tolist()
    dev_b, test_b = chronological_split(ids, 0.2)
    dev, test, folds = data.of(dev_b), data.of(test_b), expanding_folds(dev_b, 3)

    def r2(algo, label):
        a, b = (d.meta.batch_pk.map(label).to_numpy(float) for d in (dev, test))
        return _evaluate(algo, cfg, dev, a, test, b, folds)["cv"]["r2"]
    mixed = [dict(zip(ids, np.random.default_rng(seed).permutation(y.moisture[ids]))) for seed in range(3)]
    scores = {algo: (r2(algo, y.moisture), [r2(algo, m) for m in mixed]) for algo in ("ridge", "random_forest")}
    assert scores["ridge"][0] > 0.2  # with the real results there is something to learn
    for real, shuffled in scores.values():
        assert max(shuffled) < 0.1 and max(shuffled) < real, scores


def test_new_results_make_new_versions_and_old_ones_stay(plant):
    versions = plant.get("/api/datasets/versions").json()
    upload(plant, "correction.csv", pd.DataFrame({"Lot": ["24/0003"], "Moisture": [10.0]}))
    now = plant.get("/api/datasets/versions").json()
    assert len(now) == len(versions) + 1 and now[0]["fingerprint"] != versions[0]["fingerprint"] and now[0]["models"] == {}
    r = train(plant, targets=["moisture", FOURTH], algorithms=["ridge"])
    assert set(r["targets"]) == {"moisture"} and r["targets"]["moisture"]["version"] == 2 and r["current"] == {FOURTH: 1}  # only moisture changed
    m = models(plant, "moisture")
    assert [(x["version"], x["active"]) for x in m] == [(2, True), (1, False)] and m[0]["info"]["data_version"] == now[0]["number"]
    assert train(plant, targets=["moisture"], algorithms=["ridge"])["up_to_date"]
    assert train(plant, targets=["moisture"], algorithms=["ridge"], force=True)["targets"]["moisture"]["version"] == 3
    one = next(x for x in models(plant, "moisture") if x["version"] == 1)
    assert plant.post(f"/api/models/{one['id']}/activate").json()["active"]  # going back to an old version works
    p = plant.post("/api/predictions/run", json={"batch_id": f"24/{N:04d}", "store": False}).json()["predictions"][0]
    assert p["model_id"] == one["id"]
    two = next(x for x in models(plant, "moisture") if x["version"] == 2)
    assert plant.delete(f"/api/models/{two['id']}").status_code == 200 and plant.delete(f"/api/models/{one['id']}").status_code == 409
    assert [x["version"] for x in models(plant, "moisture")] == [3, 1]


def sheets(client, **body):
    r = client.post("/api/reports", json=body | {"format": "xlsx"}).json()
    book = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/reports/{r['id']}/file").content))
    return {s.title: pd.DataFrame(list(s.values)[1:], columns=[c.value for c in s[1]]) for s in book}


def test_an_early_stage_never_replaces_the_current_prediction(plant):
    bid = f"24/{N:04d}"
    now = plant.post("/api/predictions/run", json={"batch_id": bid}).json()["predictions"]
    early = plant.post("/api/predictions/run", json={"batch_id": bid, "phase": "Heating"}).json()["predictions"]  # asked for later, but knows less
    shown = plant.get(f"/api/batches/24%2F{N:04d}").json()["predictions"]
    assert [p["id"] for p in shown] == [p["id"] for p in now] and [p["value"] for p in shown] != [p["value"] for p in early]
    assert [p["target"] for p in now] == [m["target"] for m in plant.get("/api/dashboard/summary").json()["models"]] == ["moisture", FOURTH]  # the order of the settings, whatever was trained last
    assert {p["id"] for p in early} < {p["id"] for p in plant.get("/api/predictions/history", params={"batch_id": bid}).json()}  # the history keeps both
    table = sheets(plant, kind="batch", batch_id=bid)["Quality results"].set_index("Parameter")
    assert np.isclose(table.Predicted["Moisture"], now[0]["value"], atol=0.006) and table["Readings used"]["Moisture"] == f"Up to {now[0]['reading_ts'][:16].replace('T', ' ')}"


def test_batch_report_contents(plant):
    p = {x["label"]: x["value"] for x in plant.post("/api/predictions/run", json={"batch_id": f"24/{N:04d}"}).json()["predictions"]}
    s = sheets(plant, kind="batch", batch_id=f"24/{N:04d}")
    assert list(s) == ["About", "Batch", "Quality results", "Prediction by phase", "Production phases", "Important process variables", "Anomalies", "Model performance"]
    assert s["About"].Data[0] == "Production data" and s["Batch"].Batch[0] == f"24/{N:04d}" and len(s["Production phases"]) == 5
    q = s["Quality results"].set_index("Parameter")
    lab = {x["label"]: x["value"] for x in plant.get(f"/api/batches/24%2F{N:04d}").json()["quality"]}
    for name, near in (("Moisture", 0.006), (LABEL, 0.0006)):
        assert np.isclose(q["Lab result"][name], lab[name], atol=near) and np.isclose(q.Error[name], p[name] - lab[name], atol=2 * near)
    assert q.Forecast["Final pH"] == "No prediction" and q["Lab status"]["Final pH"] in ("In spec", "Out of spec")
    assert s["Prediction by phase"].iloc[:, 0].tolist() == ["Charging", "Heating", "Reaction", "Cooling", "Finishing", "Lab result"]
    assert set(s["Important process variables"].Effect) <= {"Raises the prediction", "Lowers the prediction"} and set(s["Model performance"]["In use"]) == {"Yes"}


def test_other_reports_contents(plant):
    q = sheets(plant, kind="quality")
    e = q["Prediction errors"].set_index("Parameter")
    active = next(m for m in models(plant, FOURTH) if m["active"])
    assert np.isclose(e.RMSE[LABEL], active["metrics"]["test"]["rmse"], atol=1e-4) and e.Batches[LABEL] == active["info"]["test_batches"]
    b = q["Batches"].set_index("Batch")
    shown = b[f"{LABEL} predicted"].notna()
    assert len(b) == N and shown.sum() == active["info"]["test_batches"] and not shown["24/0001"]  # no prediction next to batches the model was trained with
    m = sheets(plant, kind="models")
    assert len(m["Models"]) == len(plant.get("/api/models").json()) and set(m["Models"].Overfitting) <= {"low", "moderate", "high"} and len(m["Data versions"]) >= 2
    a = sheets(plant, kind="anomalies")
    assert {"Batch", "Time", "Variable", "Detected", "Baseline", "Severity", "Explanation"} <= set(a["Anomalies"].columns)


@pytest.mark.parametrize("kind", ["batch", "quality", "anomalies", "models"])
def test_every_format(plant, kind):
    for fmt, start in (("pdf", b"%PDF-"), ("xlsx", b"PK"), ("csv", b"\xef\xbb\xbf#"), ("html", b"<!DOCTYPE html>")):
        r = plant.post("/api/reports", json={"kind": kind, "format": fmt, "batch_id": f"24/{N:04d}" if kind == "batch" else None})
        assert r.status_code == 201, r.text
        f = plant.get(f"/api/reports/{r.json()['id']}/file", params={"inline": True})
        assert f.content.startswith(start) and len(f.content) > 500 and "DEMO" not in r.json()["filename"]
        assert f.headers["content-disposition"].startswith("inline" if fmt in ("pdf", "html") else "attachment")


def test_overfitting_levels():
    def level(train, cv, holdout=1.0, rmse=1.0):
        return overfitting({"r2": train, "rmse": 1.0}, {"r2": cv, "rmse": 1.0}, {"r2": 0.5, "rmse": holdout * rmse})
    assert level(0.85, 0.80)["level"] == "low" and level(0.95, 0.70)["level"] == "moderate" and level(0.99, 0.35)["level"] == "high"
    assert level(0.60, 0.70)["level"] == "low" and level(None, None)["level"] == "unknown"
    assert level(0.8, 0.8, 1.3)["drift"] and not level(0.8, 0.8, 1.1)["drift"] and "process may have changed" in level(0.8, 0.8, 1.3)["text"]
