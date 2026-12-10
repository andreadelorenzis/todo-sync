"""Estimates against real times: measured from «cosa faccio ora?» and from plan ticks, the correction factor."""
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from planner import config, learning, now as nowmod, plan, server, store, todofile  # noqa: E402

T0 = datetime(2026, 12, 12, 10, 0, tzinfo=config.LOCAL_TZ)      # Saturday


@pytest.fixture()
def clock(monkeypatch):
    t = {"now": T0}
    monkeypatch.setattr(config, "now", lambda: t["now"])
    return t


def test_now_measures_from_shown_to_done(clock):
    todofile.change(lambda _: ["- [ ] Mail al relatore"])
    store.remember_estimates({"Mail al relatore": 10})
    sug = nowmod.compute()
    nowmod.mark_shown(sug)
    clock["now"] = T0 + timedelta(minutes=16)
    nowmod.answer("fatto", sug)
    assert learning.samples() == [{"data": "2026-12-12", "todo": "Mail al relatore", "stima_min": 10,
                                   "reale_min": 16, "fonte": "now"}]


def test_plan_tick_measures_from_block_start_and_drops_absurd_values(clock, monkeypatch):
    monkeypatch.setattr(config, "ACCESS_TOKEN", "t")
    c = TestClient(server.app)
    c.headers["Authorization"] = "Bearer t"
    todofile.change(lambda _: ["- [ ] CV", "- [ ] Corso AWS"])
    store.update_day(T0.date(), lambda s: {**s, "plan": {"nota": "", "blocchi": [
        {"inizio": "10:00", "fascia": "da_fare", "todo": "CV", "titolo": "CV", "min": 45, "minimo": None},
        {"inizio": "11:00", "fascia": "da_fare", "todo": "Corso AWS", "titolo": "Corso AWS", "min": 30, "minimo": None}]}})
    clock["now"] = T0 + timedelta(minutes=60)
    c.post("/api/plan/block", json={"titolo": "CV", "fatto": True})
    clock["now"] = T0 + timedelta(hours=6)                         # ticked hours later: not a measure
    c.post("/api/plan/block", json={"titolo": "Corso AWS", "fatto": True})
    assert [(s["todo"], s["reale_min"], s["fonte"]) for s in learning.samples()] == [("CV", 60, "piano")]
    assert c.get("/api/week").json()["stime"]["ultimi"][0]["todo"] == "CV"


def test_factor_needs_samples_and_corrects_the_fallback_plan(clock):
    assert learning.factor() is None
    for i in range(5):
        learning.record(f"x{i}", 20, T0, T0 + timedelta(minutes=30), "now")      # 1.5x
    assert learning.factor() == 1.5
    todofile.change(lambda _: ["- [ ] Tesi"])
    store.remember_estimates({"Tesi": 40})
    p = plan.fallback_day({"aperti": [{"todo": "Tesi", "stima_min": 40}]}, plan.free_windows(T0.date(), T0))
    assert p["blocchi"][0]["min"] == 60
