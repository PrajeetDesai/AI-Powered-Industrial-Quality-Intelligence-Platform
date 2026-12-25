import numpy as np

from backend.features.engineering import cutoffs, feature_names, snapshot_features, snapshot_sequence
from backend.ml.validation import assert_no_leakage, chronological_split, conformal_widths, expanding_folds, metrics
from backend.preprocessing.cleaning import clean_batch, rolling_features
from conftest import raw_batch


def test_cleaning_is_causal_and_keeps_raw(cfg):
    raw, _ = raw_batch(3)
    raw.loc[20, "pressure"] = 14.0  # spike
    raw.loc[25, "temperature"] = 500  # impossible
    before = raw.copy(deep=True)
    full, report = clean_batch(raw, cfg)
    assert raw.equals(before) and report["spikes"] >= 1 and report["range_violations"] == 1
    assert full.pressure[20] < 5 and full.temperature[25] < 200
    for n in (5, 21, 26, 40):  # cleaning a partial batch gives exactly the same rows
        part, _ = clean_batch(raw.iloc[:n], cfg)
        assert np.allclose(part[list(cfg.sensors)], full[list(cfg.sensors)].iloc[:n], equal_nan=True)


def test_ramps_are_not_spikes(cfg):
    raw, _ = raw_batch(8)
    raw["temperature"] = np.concatenate([np.full(6, 25.0), 25 + 7.0 * np.arange(1, 9), np.full(len(raw) - 14, 81.0)])
    clean, _ = clean_batch(raw, cfg)
    assert np.allclose(clean.temperature, raw.temperature)


def test_features_ignore_the_future(cfg):
    raw, _ = raw_batch(5)
    clean, _ = clean_batch(raw, cfg)
    changed = clean.copy()
    changed.loc[30:, list(cfg.sensors)] = 1.0
    a, b = (snapshot_features(d.iloc[:30], cfg) for d in (clean, changed))
    assert np.array_equal(a, b, equal_nan=True) and len(a) == len(feature_names(cfg))
    sa, sb = (snapshot_sequence(d.iloc[:30], cfg) for d in (clean, changed))
    assert np.array_equal(sa, sb, equal_nan=True) and np.isnan(sa[-1]).all()


def test_feature_values(cfg):
    raw, _ = raw_batch(5)
    clean, _ = clean_batch(raw, cfg)
    f = dict(zip(feature_names(cfg), snapshot_features(clean, cfg)))
    react = clean[clean.phase == "Reaction"]
    assert np.isclose(f["temperature|Reaction|mean"], react.temperature.mean())
    assert np.isclose(f["temperature|Reaction|std"], react.temperature.std(ddof=0))
    assert np.isclose(f["pressure|all|max"], clean.pressure.max()) and np.isclose(f["viscosity|all|last"], clean.viscosity.iloc[-1])
    assert np.isclose(f["inline_ph|Reaction|slope"], np.polyfit(react.elapsed / 60, react.inline_ph, 1)[0])
    early = dict(zip(feature_names(cfg), snapshot_features(clean.iloc[:8], cfg)))
    assert np.isnan(early["temperature|Reaction|mean"]) and early["process|phase"] == 1
    r = rolling_features(clean, "temperature", 6)
    assert np.isclose(r["mean"][20], clean.temperature[15:21].mean()) and np.isclose(r["rate"][20], (clean.temperature[20] - clean.temperature[19]) * 12)
    assert cutoffs(clean, cfg)[-1] == len(clean)


def test_splits_and_metrics():
    ids = list(range(100))
    dev, test = chronological_split(ids, 0.2)
    assert test == list(range(80, 100))
    start = {i: i for i in ids}
    for tr, va in expanding_folds(dev, 3):
        assert max(tr) < min(va)
        assert_no_leakage(tr, va, start)
    for tr, va in (([1, 2], [2, 3]), ([5], [4])):
        try:
            assert_no_leakage(tr, va, start)
        except ValueError:
            continue
        raise AssertionError("leak not detected")
    m = metrics([1, 2, 3], [1, 2, 5])
    assert np.isclose(m["mae"], 2 / 3) and np.isclose(m["rmse"], (4 / 3) ** 0.5) and np.isclose(m["r2"], -1)
    import pandas as pd
    w = conformal_widths(np.arange(1, 101) / 100, pd.Series(["A"] * 100), 0.9)
    assert np.isclose(w["A"], 0.91)
