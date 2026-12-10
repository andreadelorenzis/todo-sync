"""Scheduled jobs inside the container (instead of systemd timers):
day plan at DAY_PLAN_AT, evening close at CLOSE_AT, week plan on Sunday at WEEK_PLAN_AT.
A job whose time has passed runs once that day, also at start-up: if the PC was off at 7:30 the plan is made when
it comes back on, as long as it is still the same day. The last runs are in jobs.json.
"""
import threading
import time as _time
from datetime import datetime

from . import config, plan, push, store

TICK_S = 30


def due(now: datetime, jobs: dict) -> list[str]:
    today = now.date().isoformat()
    out = []
    if now.time() >= plan._hm(config.DAY_PLAN_AT) and now.time() < plan._hm(config.CLOSE_AT) \
            and jobs.get("day") != today:
        out.append("day")
    if now.time() >= plan._hm(config.CLOSE_AT) and jobs.get("close") != today:
        out.append("close")
    if now.weekday() == 6 and now.time() >= plan._hm(config.WEEK_PLAN_AT) and jobs.get("week") != today:
        out.append("week")
    return out


def _day_job():
    p = plan.make_day_plan()
    must = [b["titolo"] for b in p["blocchi"] if b["fascia"] == "da_fare"]
    body = " · ".join(f"[!] {t}" for t in must) or p.get("nota") or "niente da pianificare oggi"
    push.notify("il piano di oggi", body, "/", "day")


def _close_job():
    c = plan.close_day()
    qs = [q for q in store.day(config.now().date()).get("questions", []) if not q.get("risposta")]
    body = c["riepilogo"] + (f" · {len(qs)} {'domanda' if len(qs) == 1 else 'domande'}" if qs else "")
    push.notify("chiusura della giornata", body, "/#/week" if qs else "/", "close")


def _week_job():
    w = plan.make_week_plan()
    push.notify("il piano della settimana", w.get("nota") or w.get("fase") or "pronto", "/#/week", "week")


# scheduled jobs notify the devices; the plans asked from the PWA or `todo` do not
JOBS = {"day": _day_job, "close": _close_job, "week": _week_job}


def tick(now: datetime | None = None) -> list[str]:
    now = now or config.now()
    jobs = store.load("jobs.json")
    started = []
    for name in due(now, jobs):
        if plan.run_async(name, JOBS[name]):
            store.update(lambda j: {**j, name: now.date().isoformat()}, "jobs.json")
            started.append(name)
    return started


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            tick()
        except Exception as e:
            print(f"[scheduler] {e!r}", flush=True)
        stop.wait(TICK_S)


def start() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop,), name="scheduler", daemon=True).start()
    return stop
