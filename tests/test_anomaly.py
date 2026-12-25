import numpy as np
import pytest

from backend.anomaly.detector import find_events, fit_baseline, isolation_scores, prepare
from conftest import raw_batch


@pytest.fixture(scope="module")
def baseline():
    from backend.core.config import default_config
    cfg = default_config()
    return cfg, fit_baseline([raw_batch(i)[0] for i in range(1, 41)], cfg)


def events(raw, base, cfg, finished=True):
    p = prepare(raw, base, cfg)
    return find_events(raw, p, isolation_scores(p, base), base, cfg, finished)


def typical(base, cfg):
    """A batch that follows the learned profile exactly."""
    raw, _ = raw_batch(1)
    p = prepare(raw, base, cfg)
    for s in cfg.sensors:
        raw[s] = p[f"{s}__mid"]
    return raw


def test_typical_batch_is_quiet(baseline):
    cfg, base = baseline
    assert events(typical(base, cfg), base, cfg) == []


def _impossible(raw, p):
    raw.loc[20, "temperature"] = 400


def _excursion(raw, p):
    raw.loc[25, "pressure"] += 20 * p["pressure__sig"][25]


def _overshoot(raw, p):
    raw.loc[21:26, "temperature"] += 7


def _offset(raw, p):
    raw["humidity"] += 3 * p["humidity__sig"].min()


def _drift(raw, p):
    raw.loc[18:30, "flow_rate"] += np.linspace(0, 3.3, 13) * p["flow_rate__sig"][18:30].min()


def _slow(raw, p):
    late = (raw.phase == "Reaction").cumsum() * 4
    raw["elapsed"] += late
    raw["ts"] += np.array(late, dtype="timedelta64[m]")


@pytest.mark.parametrize("method,variable,change", [("range_check", "temperature", _impossible), ("control_limit", "pressure", _excursion), ("batch_change", "temperature", _overshoot),
                                                    ("sustained_shift", "humidity", _offset), ("trend", "flow_rate", _drift), ("phase_deviation", "phase_duration", _slow)])
def test_each_method_finds_its_fault(baseline, method, variable, change):
    cfg, base = baseline
    raw = typical(base, cfg)
    change(raw, prepare(raw, base, cfg))
    found = [e for e in events(raw, base, cfg) if e["variable"] == variable]
    assert method in {e["method"] for e in found}, [(e["method"], e["score"]) for e in found]
    e = next(e for e in found if e["method"] == method)
    assert e["explanation"] and e["phase"] in cfg.phase_names and e["first"] <= e["ts"] <= e["last"]
    if method == "control_limit":
        assert e["ts"] == raw.ts[25] and np.isclose(e["value"], raw.pressure[25]) and e["severity"] == "critical"
        assert e["baseline_low"] < e["baseline"] < e["baseline_high"] < e["value"]


def test_normal_batches_rarely_alarm(baseline):
    cfg, base = baseline
    per_batch = [events(raw_batch(i, fault="none")[0], base, cfg) for i in range(100, 140)]
    assert np.mean([len(e) for e in per_batch]) < 1
    assert np.mean([any(x["severity"] != "warning" for x in e) for e in per_batch]) < 0.1


@pytest.mark.parametrize("fault,variable", [("overshoot", "temperature"), ("agitator", "agitator_speed"), ("spike", "pressure"), ("drift", "inline_ph"), ("stuck", "temperature")])
def test_real_faults_are_found(baseline, fault, variable):
    cfg, base = baseline
    found = [any(e["variable"] == variable and e["severity"] != "warning" for e in events(raw_batch(i, fault=fault)[0], base, cfg)) for i in range(100, 120)]
    assert np.mean(found) >= 0.9


def test_isolation_forest_sees_unusual_combination(baseline):
    cfg, base = baseline
    raw = typical(base, cfg)
    p = prepare(raw, base, cfg)
    for k, s in enumerate(cfg.sensors):  # every value stays inside its own limits
        raw.loc[24, s] += (-1) ** k * min(3.2 * p[f"{s}__sig"][24], 5 * p[f"{s}__csig"][24])
    assert [e["method"] for e in events(raw, base, cfg)] == ["isolation_forest"]


def test_only_range_checks_without_baseline(cfg):
    raw, _ = raw_batch(1)
    raw.loc[3, "inline_ph"] = 20
    ev = find_events(raw, raw, None, None, cfg, False)
    assert [e["method"] for e in ev] == ["range_check"]
