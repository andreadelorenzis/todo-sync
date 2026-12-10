"""Estimates against real times.

A real time is measured only when the start is known:
- «cosa faccio ora?» -> [f]atto: from when the suggestion was shown to the tick;
- a block of the plan ticked: from the block's time (or the previous thing done, if later) to the tick.
Measures above 3x the estimate (ticked long after) or under a minute are discarded.
The median ratio real/estimate is the correction factor: it goes to Claude and to the fallback plan.
"""
from datetime import datetime
from statistics import median

from . import config, store

KEEP = 200
WINDOW = 40
MIN_SAMPLES = 5


def record(todo: str, estimate_min, start: datetime | None, end: datetime, source: str) -> dict | None:
    if not estimate_min or start is None or end <= start:
        return None
    real = (end - start).total_seconds() / 60
    if real < 1 or real > 3 * float(estimate_min):
        return None
    s = {"data": end.date().isoformat(), "todo": todo, "stima_min": int(estimate_min),
         "reale_min": round(real), "fonte": source}
    store.update(lambda d: {"samples": (d.get("samples", []) + [s])[-KEEP:]}, "samples.json", default={"samples": []})
    return s


def samples() -> list[dict]:
    return store.load("samples.json", default={"samples": []}).get("samples", [])


def factor() -> float | None:
    """Median real/estimate of the last samples (None with too few), between 0.5 and 3."""
    xs = [s["reale_min"] / s["stima_min"] for s in samples()[-WINDOW:] if s["stima_min"]]
    if len(xs) < MIN_SAMPLES:
        return None
    return round(min(3.0, max(0.5, median(xs))), 2)


def summary() -> dict:
    ss = samples()
    return {"fattore": factor(), "campioni": len(ss[-WINDOW:]), "ultimi": ss[-5:][::-1]}


def last_done_at(d) -> datetime | None:
    ts = [e["t"] for e in store.day(d).get("events", []) if e["type"] == "fatto"]
    return datetime.fromisoformat(max(ts)) if ts else None


def block_start(d, hhmm: str) -> datetime:
    h, m = hhmm.split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m), tzinfo=config.LOCAL_TZ)
