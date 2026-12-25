"""Synthetic demo batches. Nothing here is a real measurement: every ID starts with DEMO- and is stored in the demo scope.

make_batch(i) is deterministic, so the live simulator can continue a running demo batch after a restart."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

STEP = 5  # minutes between readings
PHASES = [("Charging", 30), ("Heating", 50), ("Reaction", 90), ("Cooling", 60), ("Finishing", 40)]
PRODUCTS = ["Compound A", "Compound B"]
SENSOR_COLS = {"temperature": "Temperature (°C)", "pressure": "Pressure (bar)", "agitator_speed": "Agitator RPM", "flow_rate": "Flow Rate (L/min)",
               "inline_ph": "Inline pH", "viscosity": "Viscosity (cP)", "humidity": "Humidity (%RH)"}
TARGET_COLS = {"final_ph": "Final pH", "specific_gravity": "SG", "moisture": "Moisture (%)"}


def make_batch(i: int, start: datetime, fault: str | None = None) -> tuple[pd.DataFrame, dict[str, float]]:
    """Return (readings with canonical columns, lab results) for demo batch number i. `fault` overrides the random fault."""
    r = np.random.default_rng(7000 + i)
    raw_material = 0.7 * np.sin(i / 17) + r.normal(0, 0.6)  # slowly drifting raw-material quality, never logged directly
    t_set, rpm = 82 + r.normal(0, 1.7), 180 + r.normal(0, 9)
    feed, rh = 120 + r.normal(0, 7), 55 + 11 * np.sin(i / 40) + r.normal(0, 4)
    vac = 1.0 + r.normal(0, 0.12)
    prod = i % 2
    drawn = r.choice(["none", "overshoot", "agitator", "spike", "drift", "stuck"], p=[0.84, 0.04, 0.03, 0.04, 0.03, 0.02])
    fault = fault or drawn

    phase = np.concatenate([[p] * (m // STEP) for p, m in PHASES])
    n = len(phase)
    k = np.concatenate([np.arange(m // STEP) for _, m in PHASES])  # step inside the phase
    T, P, W, F, H, V = (np.zeros(n) for _ in range(6))
    ph_end = 7.0 + 0.22 * raw_material - 0.045 * (t_set - 82) + 0.05 * prod
    v_end = 3200 + 120 * (t_set - 82) + 230 * raw_material + 6 * (rpm - 180) + 150 * prod
    for j in range(n):
        p, q = phase[j], k[j]
        if p == "Charging":
            T[j], P[j], W[j], F[j], H[j], V[j] = 25 + 0.2 * q, 1.0, 60, feed, 8.4 + 0.12 * raw_material, 400 + 25 * q
        elif p == "Heating":
            T[j] = 26 + (t_set - 26) * (1 - np.exp(-(q + 1) / 3.2))
            P[j], W[j], F[j], H[j], V[j] = 1.0 + 0.12 * q, rpm * 0.8, 20, 8.4 + 0.12 * raw_material - 0.02 * q, 550 + 40 * q
        elif p == "Reaction":
            a = 1 - np.exp(-(q + 1) / 5)
            T[j], P[j], W[j], F[j] = t_set + 0.4 * np.sin(q / 3), 2.3, rpm, 35
            H[j] = (8.2 + 0.12 * raw_material) * (1 - a) + ph_end * a
            V[j] = 950 * (1 - a) + v_end * a
        elif p == "Cooling":
            T[j] = 34 + (t_set - 34) * np.exp(-(q + 1) / 4)
            P[j], W[j], F[j], H[j], V[j] = 1.6, rpm * 0.6, 10, ph_end, v_end * (1 + 0.01 * q)
        else:
            T[j], P[j], W[j], F[j], H[j], V[j] = 32, vac, 70, 5, ph_end, v_end * 1.12
    if fault == "overshoot":
        T[(phase == "Reaction") & (k >= 5) & (k <= 10)] += r.uniform(6, 10)
    elif fault == "agitator":
        W[(phase == "Reaction") & (k >= 8) & (k <= 13)] *= r.uniform(0.35, 0.6)
    elif fault == "spike":
        P[int(r.integers(12, n - 4))] += r.uniform(4, 7)
    elif fault == "drift":
        H[phase == "Cooling"] += np.linspace(0, r.uniform(0.5, 0.9), (phase == "Cooling").sum())
    react = phase == "Reaction"
    t_react, w_react = T[react].mean(), W[react].mean()

    def ar(scale):
        e = r.normal(0, scale, n)
        for j in range(1, n):
            e[j] += 0.5 * e[j - 1]
        return e

    df = pd.DataFrame({"temperature": T + ar(0.35), "pressure": np.maximum(P + ar(0.03), 0), "agitator_speed": W + ar(1.6), "flow_rate": np.maximum(F + ar(1.0), 0),
                       "inline_ph": H + ar(0.02), "viscosity": np.maximum(V + ar(28), 0), "humidity": np.clip(rh + ar(0.5), 5, 95)}).round(3)
    if fault == "stuck":
        c = r.integers(18, 30)
        df.loc[c:c + 7, "temperature"] = 0.0
    df = df.mask(r.random(df.shape) < 0.006)  # occasional missing values
    df.insert(0, "phase", phase)
    df.insert(0, "timestamp", [start + timedelta(minutes=STEP * j) for j in range(n)])
    df.insert(0, "batch_id", f"DEMO-{i:04d}")
    df.insert(3, "product", PRODUCTS[prod])
    lab = {
        "final_ph": ph_end + 0.0012 * (180 - w_react) - 0.01 * (t_react - 82) + r.normal(0, 0.035),
        "specific_gravity": 1.050 + 0.0045 * (v_end - 3200) / 400 + 0.00028 * (feed - 120) - 0.0006 * (t_react - 82) + r.normal(0, 0.0012),
        "moisture": 11.0 - 0.33 * (t_react - 82) + 0.05 * (rh - 55) + 2.2 * (vac - 1.0) + 0.012 * (180 - w_react) + r.normal(0, 0.16),
    }
    return df, {k: round(float(v), 4) for k, v in lab.items()}


def make_files(n: int, end: datetime, first: int = 1) -> tuple[bytes, bytes]:
    """CSV files in the shape a plant export would have, including a few duplicate rows for the validators."""
    frames, labs = [], []
    for j in range(n):
        i = first + j
        df, lab = make_batch(i, end - timedelta(hours=6 * (n - j)))
        frames.append(df)
        labs.append({"Batch ID": f"DEMO-{i:04d}", **{TARGET_COLS[t]: v for t, v in lab.items()}})
    s = pd.concat(frames, ignore_index=True)
    s = pd.concat([s, s.iloc[::1500]], ignore_index=True)
    s = s.rename(columns={"batch_id": "Batch ID", "timestamp": "Timestamp", "phase": "Phase", "product": "Product", **SENSOR_COLS})
    return s.to_csv(index=False).encode("utf-8"), pd.DataFrame(labs).to_csv(index=False).encode("utf-8")
