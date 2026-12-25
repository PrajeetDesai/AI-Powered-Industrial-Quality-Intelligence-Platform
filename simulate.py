"""Mock sensor feed for testing without a plant. It sends synthetic readings to the real sensor API, the way a gateway would.

    python simulate.py                                       one line, one batch, one reading per second
    python simulate.py --lines 2 --batches 3 --interval 0.5
    python simulate.py --fault overshoot                     with a process fault, to see the anomaly detection at work

The readings carry no batch ID, so the platform has to recognise the batches itself. Everything is stored as demo data and
never mixes with production data."""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pandas as pd

from backend.core.config import API_KEY, BACKEND_PORT
from backend.demo.generator import SENSOR_COLS, make_batch

FAULTS = ("random", "none", "overshoot", "agitator", "spike", "drift", "stuck")


class Refused(Exception):
    """The API answered, but did not accept the request."""


def http(url: str, key: str = "") -> Callable[..., Any]:
    """Returns call(method, path, body). It waits while the backend is away; sending a reading twice is safe."""
    headers = {"Content-Type": "application/json"} | ({"X-API-Key": key} if key else {})

    def call(method: str, path: str, body: Any = None) -> Any:
        away = False
        while True:
            try:
                with urlopen(Request(url + path, method=method, headers=headers, data=None if body is None else json.dumps(body).encode()), timeout=60) as answer:
                    return json.load(answer)
            except HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                raise Refused(f"{method} {path.split('?')[0]} was refused ({exc.code}): {text[:500]}") from None
            except OSError as exc:
                if not away:
                    print(f"{url} does not answer ({exc}). Trying again until it does; stop with Ctrl+C.", flush=True)
                away = True
                time.sleep(3)
    return call


def _describe(b: dict[str, Any]) -> str:
    values = [f"{p['label']} {p['value']:.{p['decimals']}f} ({p['lower']:.{p['decimals']}f} to {p['upper']:.{p['decimals']}f})" for p in b["predictions"]]
    return f"{b['batch_id']}  {b['phase'] or '':<10} {b['progress']:>4.0%}  " + (", ".join(values) or b["prediction_note"] or "")


def simulate(call: Callable[..., Any], lines: int = 1, batches: int = 1, interval: float = 1.0, fault: str = "random", with_ids: bool = False, lab: bool = True,
             seed: int | None = None, say: Callable[[str], object] = lambda text: print(text, flush=True), wait: Callable[[float], object] = time.sleep) -> list[str]:
    """Run the feed and return the IDs of all batches it produced."""
    rng, names = random.Random(seed), [f"SIM-{i + 1}" for i in range(lines)]
    made: list[str] = []
    targets: dict[str, Any] = call("GET", "/api/settings")["config"]["targets"]
    free: dict[str, datetime] = {}
    for line in names:  # carry on after the last simulated batch of this line
        last = call("GET", f"/api/batches?scope=demo&search={line}-&page_size=1")["items"]
        free[line] = datetime.fromisoformat(last[0]["end_time"]) + timedelta(minutes=10) if last and last[0]["end_time"] else datetime.min
    for _ in range(batches):
        feed: dict[str, pd.DataFrame] = {}
        results: dict[str, dict[str, float]] = {}
        ids: dict[str, str] = {}
        seen: dict[str, dict[str, Any]] = {}
        for line in names:
            start = max(datetime.now().replace(microsecond=0) - timedelta(minutes=280 * batches - 10), free[line])  # so that the last batch ends about now
            feed[line], results[line] = make_batch(rng.randrange(10_000, 99_999), start, None if fault == "random" else fault)
            free[line] = feed[line].timestamp.iloc[-1].to_pydatetime() + timedelta(minutes=10)
            if with_ids:
                ids[line] = f"{line}-{start:%Y%m%d-%H%M%S}"
        for step in range(max(len(f) for f in feed.values())):
            readings: list[dict[str, Any]] = []
            for line, f in feed.items():
                if step < len(f):
                    r = f.iloc[step]
                    readings.append({"line": line, "timestamp": r.timestamp.isoformat(), "phase": r.phase, "product": r["product"], "batch_id": ids.get(line) if with_ids else None,
                                     "values": {s: None if r[s] != r[s] else float(r[s]) for s in SENSOR_COLS}})
            answer = call("POST", "/api/sensors/readings?scope=demo", {"readings": readings})
            for b in answer["batches"]:
                ids[b["line"]], seen[b["line"]] = b["batch_id"], b
                say(f"{datetime.now():%H:%M:%S}  {_describe(b)}")
                for a in b["new_anomalies"]:
                    say(f"          {a['severity']}: {a['explanation']}")
            wait(interval)
        for line in names:
            made.append(ids[line])
            if lab:
                values = {k: v for k, v in results[line].items() if k in targets}
                call("POST", f"/api/batches/{quote(ids[line], safe='')}/quality?scope=demo", values)
                predicted = {p["target"]: p["value"] for p in seen[line]["predictions"]}
                say(f"{datetime.now():%H:%M:%S}  {ids[line]}  finished. Simulated lab results: " + ", ".join(
                    f"{targets[k]['label']} {v:.{targets[k]['decimals']}f}" + (f" (last prediction {predicted[k]:.{targets[k]['decimals']}f})" if k in predicted else "") for k, v in values.items()))
    return made


def main() -> None:
    p = argparse.ArgumentParser(description="Mock sensor feed: sends synthetic readings to the sensor API. Stored as demo data.")
    p.add_argument("--url", default=f"http://127.0.0.1:{BACKEND_PORT}", help="address of the backend (default: %(default)s)")
    p.add_argument("--lines", type=int, choices=range(1, 11), default=1, metavar="1-10", help="production lines that run at the same time (default: 1)")
    p.add_argument("--batches", type=int, default=1, help="batches per line, one after the other (default: 1)")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between two readings; each stands for 5 minutes of production (default: 1)")
    p.add_argument("--fault", choices=FAULTS, default="random", help="process fault in every batch; random gives about one faulty batch in six (default: random)")
    p.add_argument("--with-ids", action="store_true", help="send batch IDs instead of letting the platform recognise the batches")
    p.add_argument("--no-lab", action="store_true", help="do not send lab results at the end of a batch")
    p.add_argument("--seed", type=int, help="number that makes the synthetic values repeatable")
    a = p.parse_args()
    print(f"Sending simulated readings to {a.url} as demo data: {a.lines} line(s), {a.batches} batch(es) each. Stop with Ctrl+C.", flush=True)
    try:
        simulate(http(a.url.rstrip("/"), API_KEY), a.lines, max(1, a.batches), max(0, a.interval), a.fault, a.with_ids, not a.no_lab, a.seed)
    except Refused as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
