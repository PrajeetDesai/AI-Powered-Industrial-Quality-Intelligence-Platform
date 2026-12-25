"""Anomaly detection against a time-aligned baseline: statistical process monitoring plus Isolation Forest.

Batch sensors follow a trajectory (ramps, plateaus), so limits are not constant. The baseline holds the usual value and
spread of every sensor at each moment of each phase. A reading is judged twice:
  z   distance from the usual value, relative to the spread between batches (is this batch different from others?)
  cz  distance from the batch's own recent level, relative to the usual size of such moves (did something just change?)
The second check matters because set points differ between batches: a 6 degree overshoot can hide in that spread."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from backend.core.config import ProcessConfig

BINS = 10
RECENT = 6  # readings that define the batch's own recent level
METHOD_LABEL = {"range_check": "Sensor range", "control_limit": "Control limit", "batch_change": "Change within batch", "sustained_shift": "Sustained shift", "trend": "Trend",
                "isolation_forest": "Isolation Forest", "phase_deviation": "Phase deviation"}


def phase_minutes(df: pd.DataFrame) -> np.ndarray:
    """Minutes since the current phase began, for each reading of one batch."""
    t, ph, out = df.elapsed.to_numpy(float), df.phase.to_numpy(), np.zeros(len(df))
    for p in dict.fromkeys(ph):
        m = ph == p
        out[m] = t[m] - t[m].min()
    return out


def _profile(minutes: pd.Series, v: pd.Series, width: float, floor: float, n: int):
    """Usual value and robust spread over the time in the phase: (times, medians, sigmas), or None without data."""
    b = np.minimum((minutes / width).astype(int), BINS - 1)
    med = v.groupby(b).median().dropna()
    if not len(med):
        return None
    # Anchor each value at the average sampling time, not the bin centre: on a steep ramp half a bin is many degrees.
    at = minutes[v.notna()].groupby(b).mean()[med.index].to_numpy()
    gap = (v - np.interp(minutes, at, med)).abs()
    sig = gap.groupby(b).median()[med.index] * 1.4826 * (1 + 4 / n)  # small baselines underestimate the spread
    sig = np.maximum(sig, sig.rolling(3, center=True, min_periods=1).median())
    return at, med.to_numpy(), np.maximum(sig.to_numpy(), floor)


def _moves(residual: np.ndarray) -> np.ndarray:
    """Distance of each reading from the median of the preceding ones. Uses the past only."""
    r = pd.Series(residual)
    return (r - r.shift(1).rolling(RECENT, min_periods=2).median()).to_numpy()


def fit_baseline(frames: list[pd.DataFrame], cfg: ProcessConfig) -> dict:
    """Learn robust profiles (median, MAD) from completed batches, then one Isolation Forest per phase."""
    n = len(frames)
    allf = pd.concat([f.assign(_m=phase_minutes(f), _b=i) for i, f in enumerate(frames)], ignore_index=True)
    base = {"profiles": {}, "moves": {}, "phases": {}, "forests": {}, "n_batches": n, "sensors": list(cfg.sensors), "phase_names": cfg.phase_names}
    planned = {p.name: p.planned_minutes for p in cfg.phases}
    floors = {s: 0.002 * (d.max - d.min) for s, d in cfg.sensors.items()}
    known = [(ph, g) for ph, g in allf.groupby("phase") if ph in planned]
    for ph, g in known:
        for s, d in cfg.sensors.items():
            if s in g and (prof := _profile(g._m, g[s].where((g[s] >= d.min) & (g[s] <= d.max)), planned[ph] / BINS, floors[s], n)):
                base["profiles"][(ph, s)] = prof
    moves = pd.concat([prepare(f, base, cfg) for f in frames], ignore_index=True)
    for ph, g in moves.groupby("phase"):
        for s in cfg.sensors:
            if ph in planned and (prof := _profile(g._m, g[f"{s}__move"], planned[ph] / BINS, floors[s], n)):
                base["moves"][(ph, s)] = prof
    for ph, g in known:
        per = g.groupby("_b")
        stats = {s: per[s].mean() for s in cfg.sensors if s in g} | {"phase_duration": per._m.max()}
        for s, v in stats.items():
            v = v.dropna()
            if len(v) >= 5:
                med = float(v.median())
                floor = 0.002 * (cfg.sensors[s].max - cfg.sensors[s].min) if s in cfg.sensors else 0.05 * planned[ph]
                base["phases"][(ph, s)] = (med, max(float((v - med).abs().median() * 1.4826), floor))
    # moves already holds z for every row, and rows keep the order of the frames
    half = (allf._b % 2).to_numpy()
    for ph, g in moves.groupby("phase"):
        if len(g) >= 50:
            X, h = _iso_matrix(g, base), half[g.index]
            # The cut-off comes from batches the forest has not seen; on its own training rows it would be too tight.
            unseen = np.concatenate([_forest(X[h == k]).score_samples(X[h != k]) for k in (0, 1) if (h == k).any() and (h != k).any()])
            base["forests"][ph] = (_forest(X), float(np.quantile(unseen, cfg.anomaly.contamination)))
    return base


def _forest(X: np.ndarray) -> IsolationForest:
    return IsolationForest(n_estimators=100, random_state=42, n_jobs=1).fit(X)


def expected(base: dict, phase: str, sensor: str, minutes, kind: str = "profiles") -> tuple[np.ndarray, np.ndarray]:
    prof = base[kind].get((phase, sensor))
    if prof is None:
        nan = np.full(np.shape(minutes), np.nan)
        return nan, nan
    return np.interp(minutes, prof[0], prof[1]), np.interp(minutes, prof[0], prof[2])


def prepare(df: pd.DataFrame, base: dict, cfg: ProcessConfig) -> pd.DataFrame:
    """Add minutes in phase and, per sensor, both expectations with their spread and distance (z, cz)."""
    minutes, names = phase_minutes(df), df.phase.to_numpy()
    masks = [(ph, names == ph) for ph in dict.fromkeys(names)]
    cols = {"ts": df.ts.to_numpy(), "phase": names, "elapsed": df.elapsed.to_numpy(), "_m": minutes}
    for s, d in cfg.sensors.items():
        v = df[s].to_numpy(float) if s in df else np.full(len(df), np.nan)
        v = np.where((v >= d.min) & (v <= d.max), v, np.nan)
        mid, sig, usual, spread = (np.full(len(df), np.nan) for _ in range(4))
        for ph, m in masks:
            mid[m], sig[m] = expected(base, ph, s, minutes[m])
            usual[m], spread[m] = expected(base, ph, s, minutes[m], "moves")
        move = _moves(v - mid)
        cols |= {s: v, f"{s}__mid": mid, f"{s}__sig": sig, f"{s}__z": (v - mid) / sig,
                 f"{s}__move": move, f"{s}__csig": spread, f"{s}__own": v - move + usual, f"{s}__cz": (move - usual) / spread}
    return pd.DataFrame(cols)


def _iso_matrix(p: pd.DataFrame, base: dict) -> np.ndarray:
    z = np.column_stack([p[f"{s}__z"].to_numpy(float) if f"{s}__z" in p else np.zeros(len(p)) for s in base["sensors"]])
    return np.clip(np.nan_to_num(z, nan=0.0), -12, 12)


def isolation_scores(p: pd.DataFrame, base: dict) -> np.ndarray:
    """Negative means abnormal. Accepts rows from many batches at once, which is far faster than one call per batch."""
    out = np.ones(len(p))
    for ph, (forest, cutoff) in base["forests"].items():
        m = (p.phase == ph).to_numpy()
        if m.any():
            out[m] = forest.score_samples(_iso_matrix(p[m], base)) - cutoff
    return out


def _severity(z: float, cfg: ProcessConfig) -> str:
    a = cfg.anomaly
    return "critical" if abs(z) >= a.z_critical else "high" if abs(z) >= a.z_high else "warning"


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive index ranges of consecutive True values."""
    idx = np.flatnonzero(mask)
    if not idx.size:
        return []
    splits = np.flatnonzero(np.diff(idx) > 1) + 1
    return [(int(g[0]), int(g[-1])) for g in np.split(idx, splits)]


def _merge(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for i, j in runs:
        if out and i - out[-1][1] <= gap:
            out[-1] = (out[-1][0], j)
        else:
            out.append((i, j))
    return out


def _num(v: float) -> str:
    return f"{v:.4g}"


def find_events(raw: pd.DataFrame, p: pd.DataFrame, iso: np.ndarray, base: dict | None, cfg: ProcessConfig, finished: bool) -> list[dict]:
    """All anomalies of one batch. Consecutive abnormal readings are merged into one event, reported at its worst reading."""
    a, events, ts, n = cfg.anomaly, [], raw.ts.tolist(), len(raw)
    names = raw.phase.tolist()

    same_phase = np.array([x == y for x, y in zip(names, names[1:])], bool)

    def when(i, j):
        span = f"{ts[i]:%H:%M}" if i == j else f"{ts[i]:%H:%M} to {ts[j]:%H:%M} ({j - i + 1} readings)"
        return f"{names[i] if names[i] == names[j] else names[i] + ' to ' + names[j]}, {span}"

    def add(method, s, i, j, k, sev, score, text, mid=None, low=None, high=None, value=None):
        clean = [None if v is None or not np.isfinite(v) else float(v) for v in (mid, low, high)]
        events.append({"ts": ts[k].to_pydatetime(), "first": ts[i].to_pydatetime(), "last": ts[j].to_pydatetime(), "phase": names[k],
                       "variable": s, "value": float(raw[s].iloc[k] if value is None else value), "baseline": clean[0], "baseline_low": clean[1],
                       "baseline_high": clean[2], "score": float(score), "severity": sev, "method": method, "explanation": text})

    for s, d in cfg.sensors.items():
        if s not in raw:
            continue
        v, unit = raw[s].to_numpy(float), f" {d.unit}".rstrip()
        for i, j in _runs((v < d.min) | (v > d.max)):
            k = i + int(np.argmax(np.maximum(v[i:j + 1] - d.max, d.min - v[i:j + 1])))
            add("range_check", s, i, j, k, "critical", 99, f"{d.label} read {_num(v[k])}{unit}, outside the possible range {_num(d.min)} to {_num(d.max)}{unit}. "
                f"This points to a sensor or wiring fault. {when(i, j)}.", None, d.min, d.max)
        if base is None:
            continue
        z, mid, sig = (p[f"{s}__{c}"].to_numpy(float) for c in ("z", "mid", "sig"))
        zz = np.nan_to_num(z)

        def limits(k):
            return mid[k], mid[k] - a.z_warning * sig[k], mid[k] + a.z_warning * sig[k]

        covered = np.zeros(n, bool)
        for i, j in _runs(np.abs(zz) > a.z_warning):
            k = i + int(np.argmax(np.abs(zz[i:j + 1])))
            covered[max(0, i - 1): j + 2] = True
            add("control_limit", s, i, j, k, _severity(zz[k], cfg), abs(zz[k]),
                f"{d.label} was {_num(v[k])}{unit}, {abs(zz[k]):.1f} sigma {'above' if zz[k] > 0 else 'below'} the usual {_num(mid[k])}{unit} "
                f"at this point of the phase ({base['n_batches']} reference batches). {when(i, j)}.", *limits(k))
        cz, own, csig = (p[f"{s}__{c}"].to_numpy(float) for c in ("cz", "own", "csig"))
        cc = np.nan_to_num(cz)
        for i, j in _merge(_runs(np.abs(cc) > a.change_z), RECENT):  # up and back down again is one event
            same = [e for e in events if e["variable"] == s and e["first"] <= ts[j] and e["last"] >= ts[i]]
            if any(e["severity"] != "warning" for e in same):
                continue
            events = [e for e in events if e not in same]  # the sudden change says more than a mild limit warning
            k = i + int(np.argmax(np.abs(cc[i:j + 1])))
            covered[max(0, i - 1): j + 2] = True
            lim = a.change_z * csig[k]
            add("batch_change", s, i, j, k, "critical" if abs(zz[k]) >= a.z_high else "high", abs(cc[k]),
                f"{d.label} moved to {_num(v[k])}{unit} while this batch was running near {_num(own[k])}{unit}. Moves at this point are usually within "
                f"{_num(3 * csig[k])}{unit}. {when(i, j)}.", own[k], own[k] - lim, own[k] + lim)
        for sign in (1, -1):
            for i, j in _runs((sign * zz > a.shift_z) & (np.abs(zz) <= a.z_warning)):
                if j - i + 1 >= a.shift_points and not covered[i:j + 1].any():
                    k = i + int(np.argmax(np.abs(zz[i:j + 1])))
                    covered[i:j + 1] = True
                    add("sustained_shift", s, i, j, k, "warning", abs(zz[k]),
                        f"{d.label} stayed {'above' if sign > 0 else 'below'} its usual profile for {j - i + 1} readings in a row (peak {abs(zz[k]):.1f} sigma). "
                        f"No single reading crossed a limit, but the shift is persistent. {when(i, j)}.", *limits(k))
            step = np.concatenate([[False], (sign * np.diff(zz) > 0.05) & same_phase])
            for i, j in _runs(step):
                i -= 1
                drift = sign * (zz[j] - zz[i])
                # An early warning: it fires while the value is still inside its control limits.
                if j - i + 1 >= a.trend_points and drift >= a.shift_z and abs(zz[j]) >= 2 and not covered[i:j + 1].any():
                    covered[i:j + 1] = True
                    add("trend", s, i, j, j, "warning", drift, f"{d.label} drifted steadily {'up' if sign > 0 else 'down'} against its usual profile over "
                        f"{j - i + 1} readings, by {drift:.1f} sigma in total. {when(i, j)}.", *limits(j))
    if base is None:
        return events

    sensors = [s for s in cfg.sensors if f"{s}__z" in p]
    Z = np.nan_to_num(np.column_stack([p[f"{s}__z"].to_numpy(float) for s in sensors]))
    taken = {(e["variable"], t) for e in events for t in range(n) if e["first"] <= ts[t] <= e["last"]}
    for i, j in _runs(iso < 0):
        k = i + int(np.argmin(iso[i:j + 1]))
        order = np.argsort(-np.abs(Z[k]))
        s, z = sensors[order[0]], Z[k][order[0]]
        if abs(z) < 2 or any((s, t) in taken for t in range(i, j + 1)):
            continue
        others = ", ".join(f"{cfg.sensors[sensors[o]].label} ({Z[k][o]:+.1f} sigma)" for o in order[1:3] if abs(Z[k][o]) >= 1)
        mid, sig = p[f"{s}__mid"].iloc[k], p[f"{s}__sig"].iloc[k]
        add("isolation_forest", s, i, j, k, _severity(z, cfg), -iso[k], f"Unusual combination of readings. {cfg.sensors[s].label} contributed most ({z:+.1f} sigma)"
            + (f", together with {others}" if others else "") + f". Each value alone may look normal. {when(i, j)}.", mid, mid - a.z_warning * sig, mid + a.z_warning * sig)

    phases = list(dict.fromkeys(names))
    minutes = phase_minutes(raw)
    for ph in phases if finished else phases[:-1]:  # the running phase is not judged before it ends
        m = (raw.phase == ph).to_numpy()
        i, j = int(np.flatnonzero(m)[0]), int(np.flatnonzero(m)[-1])
        for s in [*sensors, "phase_duration"]:
            ref = base["phases"].get((ph, s))
            seen = minutes[m] if s == "phase_duration" else p[s].to_numpy()[m]
            seen = seen[np.isfinite(seen)]
            if ref is None or not seen.size:
                continue
            val = float(seen.max() if s == "phase_duration" else seen.mean())
            z = (val - ref[0]) / ref[1]
            if abs(z) > a.z_warning:
                label, unit = ("Duration", " min") if s == "phase_duration" else (f"Average {cfg.sensors[s].label.lower()}", f" {cfg.sensors[s].unit}".rstrip())
                add("phase_deviation", s, i, j, j, _severity(z, cfg), abs(z), f"{label} of the {ph} phase was {_num(val)}{unit}; it is usually {_num(ref[0])}{unit} "
                    f"({abs(z):.1f} sigma {'above' if z > 0 else 'below'}).", ref[0], ref[0] - a.z_warning * ref[1], ref[0] + a.z_warning * ref[1], value=val)
    return events
