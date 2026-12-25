"""Chooses a Keras backend that really runs on this CPU.

Some TensorFlow builds abort the whole process on older CPUs. So the backend is probed once in a throw-away
subprocess: TensorFlow first, then Torch if someone installed it. The outcome is cached until the packages change.
A probe that ran out of time is not: it only shows that the computer was busy, so the next training probes again."""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import warnings
from functools import lru_cache
from importlib import metadata

from backend.core.config import DATA_DIR

CACHE = DATA_DIR / "keras_runtime.json"
TIMED_OUT = "probe timed out"
PROBE = """
import os, sys
os.environ["KERAS_BACKEND"] = sys.argv[1]
import numpy as np, keras
m = keras.Sequential([keras.Input((4, 2)), keras.layers.Masking(-9.0), keras.layers.LSTM(2), keras.layers.Dense(1)])
m.compile("adam", "mse")
m.fit(np.zeros((4, 4, 2), "float32"), np.zeros((4, 1), "float32"), verbose=0)
print("PROBE_OK")
"""


def _version(pkg: str) -> str | None:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def _key() -> str:
    return "|".join([platform.processor(), platform.python_version(), *(f"{p}={_version(p)}" for p in ("keras", "tensorflow", "torch"))])


def cached() -> dict | None:
    try:
        data = json.loads(CACHE.read_text())
        return data if data.get("key") == _key() and TIMED_OUT not in data.get("attempts", {}).values() else None
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=1)  # one process waits for a busy computer only once
def detect() -> dict:
    if hit := cached():
        return hit
    out = {"key": _key(), "backend": None, "keras": _version("keras"), "attempts": {}}
    forced = os.getenv("INDUSTRIAL_AI_KERAS_BACKEND")
    for backend in ([forced] if forced else ["tensorflow", "torch"]):
        if not _version(backend) or not out["keras"]:
            out["attempts"][backend] = "not installed"
            continue
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        try:
            r = subprocess.run([sys.executable, "-c", PROBE, backend], capture_output=True, text=True, timeout=600, **flags)
            ok = "PROBE_OK" in r.stdout
            lines = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
            detail = "ok" if ok else next((ln for ln in reversed(lines) if "AVX" in ln), lines[-1] if lines else f"exit code {r.returncode}")
            out["attempts"][backend] = detail[:300]
        except subprocess.TimeoutExpired:
            ok, out["attempts"][backend] = False, TIMED_OUT
        if ok:
            out["backend"] = backend
            break
    CACHE.write_text(json.dumps(out, indent=1))
    return out


def load_keras():
    """Import Keras on the probed backend; raises RuntimeError with the reason when none works."""
    if "keras" not in sys.modules:
        rt = detect()
        if not rt["backend"]:
            raise RuntimeError(f"No working Keras backend on this machine: {rt['attempts']}")
        os.environ["KERAS_BACKEND"] = rt["backend"]
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        # Refers to layers after the LSTM. The LSTM itself applies the mask (see tests/test_ml.py).
        warnings.filterwarnings("ignore", message=".*does not support masking.*")
    import keras
    return keras
