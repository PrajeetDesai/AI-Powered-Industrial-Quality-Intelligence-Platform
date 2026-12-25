"""Every algorithm: fits, saves, reloads identically, and has SHAP values that add up to its prediction."""
import io
from datetime import datetime, timedelta

import joblib
import numpy as np
import pandas as pd
import pytest

from backend.explainability.shap_service import explain_one, global_importance
from backend.features.engineering import cutoffs
from backend.ml.algorithms import make_model
from backend.ml.dataset import Snapshots, make_snapshot
from backend.preprocessing.cleaning import clean_batch
from conftest import raw_batch


@pytest.fixture(scope="module")
def data():
    from backend.core.config import default_config
    cfg = default_config()
    cfg.training.lstm_epochs = 6
    snaps, y = [], []
    for i in range(1, 61):
        raw, lab = raw_batch(i, datetime(2025, 1, 1) + timedelta(hours=6 * i))
        df, _ = clean_batch(raw, cfg)
        for e in cutoffs(df, cfg)[1::2]:
            snaps.append(make_snapshot(df.iloc[:e], cfg, i, e == len(df), raw.ts[0]))
            y.append(lab["moisture"])
    d = Snapshots(np.concatenate([s.X for s in snaps]), np.concatenate([s.S for s in snaps]), pd.concat([s.meta for s in snaps], ignore_index=True), snaps[0].names)
    return cfg, d, np.array(y)


@pytest.mark.parametrize("algo", ["ridge", "random_forest", "xgboost", "catboost", "lstm"])
def test_algorithm(algo, data):
    cfg, d, y = data
    train, test = (d.meta.batch_pk <= 48).to_numpy(), (d.meta.batch_pk > 48).to_numpy()
    model = make_model(algo, cfg).fit(d.take(train), y[train])
    p = model.predict(d.take(test))
    assert np.isfinite(p).all()
    if algo != "lstm":  # six epochs on 48 batches only prove that the LSTM runs
        done = d.meta.complete[test].to_numpy(bool)
        rmse, naive = (np.sqrt(((v - y[test][done]) ** 2).mean()) for v in (p[done], y[train].mean()))
        assert rmse < 0.8 * naive  # clearly better than always predicting the historical average
    buf = io.BytesIO()
    joblib.dump(model, buf)
    buf.seek(0)
    again = joblib.load(buf)
    assert np.allclose(again.predict(d.take(test)), p, atol=1e-5)
    bundle = {"algorithm": algo, "model": again, "names": d.names, "config": cfg.model_dump(), "background": d.take(train)}
    one = d.take(np.flatnonzero(test)[-1:])
    ex = explain_one(bundle, one)
    assert np.isclose(ex["prediction"], again.predict(one)[0], atol=2e-3)
    assert ex["contributions"][0]["contribution"] != 0
    top = global_importance(bundle, d.take(np.flatnonzero(test)[:6]))
    assert top[0]["importance"] >= top[-1]["importance"] >= 0 and all(-1.001 <= r["direction"] <= 1.001 for r in top)


def test_lstm_ignores_padding(data):
    cfg, d, y = data
    m = make_model("lstm", cfg).fit(d, y)
    partial = d.take(np.array([0]))
    known = int((~np.isnan(partial.S[0]).all(axis=1)).sum())
    x = m._prep(partial.S)
    assert known < x.shape[1] and (x[0, known:] == m.MASK).all()
    assert np.allclose(m.model.predict(x, verbose=0), m.model.predict(x[:, :known], verbose=0), atol=1e-5)
