"""Planner state in JSON files under STATE_DIR (atomic writes, one lock):

  days/YYYY-MM-DD.json   plan of the day, events (done, rejected, later...), questions, the prepared suggestion
  weeks/YYYY-Www.json    plan of the week: goals and progress, proposal for the next days
  estimates.json         estimated minutes per todo text (from the plans)
  jobs.json              last run of the scheduled jobs
"""
import json
import os
import threading
from datetime import date
from pathlib import Path

from . import config

_lock = threading.RLock()


def _path(*parts: str) -> Path:
    return config.STATE_DIR.joinpath(*parts)


def load(*parts: str, default=None):
    with _lock:
        try:
            return json.loads(_path(*parts).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {} if default is None else default


def save(data, *parts: str) -> None:
    with _lock:
        p = _path(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)


def update(fn, *parts: str, default=None):
    """Read-modify-write of one file under the lock; fn returns the new data."""
    with _lock:
        data = fn(load(*parts, default=default))
        save(data, *parts)
        return data


def week_key(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def day(d: date) -> dict:
    return load("days", f"{d.isoformat()}.json")


def update_day(d: date, fn) -> dict:
    return update(fn, "days", f"{d.isoformat()}.json")


def week(d: date) -> dict:
    return load("weeks", f"{week_key(d)}.json")


def update_week(d: date, fn) -> dict:
    return update(fn, "weeks", f"{week_key(d)}.json")


def add_event(d: date, kind: str, **fields) -> None:
    ev = {"t": config.now().isoformat(timespec="seconds"), "type": kind, **fields}
    update_day(d, lambda s: {**s, "events": [*s.get("events", []), ev]})


def estimates() -> dict:
    return load("estimates.json")


def remember_estimates(est: dict) -> None:
    clean = {k: int(v) for k, v in est.items() if isinstance(v, (int, float)) and 1 <= v <= 600}
    if clean:
        update(lambda s: {**s, **clean}, "estimates.json")
