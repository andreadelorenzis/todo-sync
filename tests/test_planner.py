"""Planner: free time, validation of the plan, fallback, «cosa faccio ora?», scheduler, API."""
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from planner import claude, config, now as nowmod, plan, scheduler, server, store, todofile  # noqa: E402

ROME = config.LOCAL_TZ
THU = datetime(2026, 12, 10, 14, 20, tzinfo=ROME)       # a Thursday


@pytest.fixture()
def clock(monkeypatch):
    t = {"now": THU}
    monkeypatch.setattr(config, "now", lambda: t["now"])
    return t


def write_todos(*items):
    todofile.change(lambda _: [f"- [{'x' if d else ' '}] {t}" for t, d in items])


def test_free_windows_skip_work_hours_on_weekdays(clock):
    wins = plan.free_windows(THU.date())
    assert plan._fmt_wins(wins) == ["08:00-09:00", "18:00-23:00"]
    assert plan._fmt_wins(plan.free_windows(THU.date(), THU)) == ["18:00-23:00"]
    sat = THU.date() + timedelta(days=2)
    assert plan._fmt_wins(plan.free_windows(sat)) == ["08:00-23:00"]


def test_validate_day_keeps_the_rules(clock):
    wins = plan.free_windows(THU.date(), THU)                        # 18:00-23:00 = 300 min
    raw = {"nota": "ok", "blocchi": [
        {"inizio": "18:00", "fascia": "da_fare", "todo": "LeetCode 217", "titolo": "LeetCode 217", "min": 20},
        {"inizio": "18:30", "fascia": "da_fare", "todo": "inventato", "titolo": "Corso AWS", "min": 60},
        {"inizio": "19:40", "fascia": "da_fare", "todo": None, "titolo": "Mail relatore", "min": 10},
        {"inizio": "20:00", "fascia": "da_fare", "todo": None, "titolo": "CV", "min": 45},
        {"inizio": "21:00", "fascia": "bonus", "todo": None, "titolo": "Lista aziende", "min": 200},
        {"inizio": "10:00", "fascia": "se_tempo", "todo": None, "titolo": "Lavatrice", "min": 15},
    ]}
    p = plan.validate_day(raw, {"LeetCode 217"}, wins, THU)
    tiers = {b["titolo"]: b["fascia"] for b in p["blocchi"]}
    assert sum(t == "da_fare" for t in tiers.values()) == 3 and tiers["CV"] == "se_tempo"
    assert "Lista aziende" not in tiers                               # the bonus is cut first: no time
    assert next(b for b in p["blocchi"] if b["titolo"] == "Corso AWS")["todo"] is None
    assert all("18:00" <= b["inizio"] <= "23:00" for b in p["blocchi"])
    assert sum(b["min"] for b in p["blocchi"]) <= 300
    starts = [b["inizio"] for b in p["blocchi"]]
    assert starts == sorted(starts)


def test_day_plan_with_claude_saves_estimates_progress_and_at_most_3_questions(clock, monkeypatch):
    write_todos(("LeetCode 217", False), ("Lavare i vestiti", False))
    store.update_week(THU.date(), lambda w: {"plan": {"obiettivi": [
        {"chiave": "leetcode", "etichetta": "leetcode", "target": 10, "fatto": 4, "unita": "esercizi"}]}})
    answers = {"nota": "giornata corta", "blocchi": [
        {"inizio": "18:15", "fascia": "da_fare", "todo": "LeetCode 217", "titolo": "LeetCode 217", "min": 20,
         "minimo": None}],
        "stime": [{"todo": "LeetCode 217", "min": 20}, {"todo": "Lavare i vestiti", "min": 15}],
        "avanzamento": [{"chiave": "leetcode", "fatto": 6}],
        "domande": [{"testo": f"domanda {i}?", "opzioni": ["sì", "no"]} for i in range(2)]}
    seen = {}

    def fake_ask(system, prompt, schema, timeout=None):
        seen["prompt"] = prompt
        return answers
    monkeypatch.setattr(claude, "ask", fake_ask)
    p = plan.make_day_plan(replan=True)
    assert p["fonte"] == "claude" and p["blocchi"][0]["inizio"] == "18:15"
    assert store.estimates() == {"LeetCode 217": 20, "Lavare i vestiti": 15}
    assert store.week(THU.date())["plan"]["obiettivi"][0]["fatto"] == 6
    plan.make_day_plan(replan=True)                                    # 2 more questions asked: only 1 fits
    assert len(store.day(THU.date())["questions"]) == 3
    assert "solo_per_calibrare_il_carico_non_citare" in seen["prompt"]


def test_day_plan_falls_back_without_claude(clock):
    write_todos(*[(f"cosa {i}", False) for i in range(8)])
    p = plan.make_day_plan(replan=True)
    assert p["fonte"] == "riserva" and "errore" in p
    assert sum(b["fascia"] == "da_fare" for b in p["blocchi"]) == 3
    assert sum(b["min"] for b in p["blocchi"]) <= 300 * 0.8


def _plan(*blocks):
    p = {"nota": "", "generato": THU.isoformat(), "blocchi": [
        {"inizio": i, "fascia": f, "todo": t, "titolo": t, "min": m, "minimo": None} for i, f, t, m in blocks]}
    store.update_day(THU.date(), lambda s: {**s, "plan": p})


def test_now_warm_up_then_priority_then_leisure(clock, tmp_path):
    (tmp_path / "vault" / "Consoom" / "Giochi").mkdir(parents=True)
    (tmp_path / "vault" / "Consoom" / "Giochi" / "Games.md").write_text("- **Balatro:** roguelike\n", encoding="utf-8")
    write_todos(("Corso AWS, modulo 6", False), ("Mail al relatore", False), ("Lavare i vestiti", False))
    store.remember_estimates({"Corso AWS, modulo 6": 60, "Mail al relatore": 10, "Lavare i vestiti": 15})
    _plan(("18:00", "da_fare", "Corso AWS, modulo 6", 60), ("19:10", "da_fare", "Mail al relatore", 10))

    s = nowmod.compute()                                    # nothing done today: a short warm-up
    assert s["tipo"] == "riscaldamento" and s["todo"] == "Mail al relatore" and s["fonte"] == "riserva"
    assert nowmod.current() == s                            # prepared: answers at once
    nowmod.answer("fatto", s)
    assert "- [x] Mail al relatore" in todofile.read()[0]
    assert nowmod.current() is None                         # the state changed: recomputed

    s = nowmod.compute()                                    # after a tick: the priority
    assert s["tipo"] == "priorita" and s["todo"] == "Corso AWS, modulo 6"
    nowmod.answer("fatto", s)

    s = nowmod.compute()                                    # plan done: leisure from the notes
    assert s["tipo"] == "svago" and s["cosa"] == "Balatro"


def test_now_rejected_is_not_proposed_again_and_evening_is_leisure(clock):
    write_todos(("Pulire la stanza", False), ("Lavare i vestiti", False), ("Corso AWS", False))
    store.remember_estimates({"Pulire la stanza": 8, "Lavare i vestiti": 9, "Corso AWS": 60})
    _plan(("18:00", "da_fare", "Corso AWS", 60))
    first = nowmod.compute()
    nowmod.answer("altro", first)
    second = nowmod.compute()
    assert second["tipo"] == "riscaldamento" and second["todo"] != first["todo"]
    nowmod.answer("dopo", second)
    assert set(store.day(THU.date())["later"]) == {second["todo"]}
    clock["now"] = THU.replace(hour=22)
    assert nowmod.decide(clock["now"])["tipo"] == "svago"


def test_scheduler_catches_up_the_same_day_only(clock):
    at = lambda h, m=0, day=THU: day.replace(hour=h, minute=m)   # noqa: E731
    assert scheduler.due(at(7, 0), {}) == []
    assert scheduler.due(at(10, 0), {}) == ["day"]                 # PC turned on at 10: the plan is made now
    assert scheduler.due(at(10, 0), {"day": "2026-12-10"}) == []
    assert scheduler.due(at(22, 0), {"day": "2026-12-10"}) == ["close"]
    sunday = THU + timedelta(days=3)
    assert scheduler.due(at(18, 30, sunday), {"day": "2026-12-13"}) == ["week"]


def test_api_today_now_and_questions(clock, monkeypatch):
    monkeypatch.setattr(config, "ACCESS_TOKEN", "t")
    c = TestClient(server.app)
    c.headers["Authorization"] = "Bearer t"
    write_todos(("Mail al relatore", False))
    store.remember_estimates({"Mail al relatore": 10})
    store.update_day(THU.date(), lambda s: {**s, "questions": [{"id": "q1", "testo": "Hai studiato?",
                                                                "opzioni": ["sì", "no"]}]})
    r = c.post("/api/plan").json()
    assert r["avviato"] is True
    for _ in range(100):
        if not plan.busy():
            break
        __import__("time").sleep(0.05)
    t = c.get("/api/today").json()
    assert t["piano"]["fonte"] == "riserva" and t["liberi_min"] == 300
    assert t["domande"][0]["id"] == "q1"
    assert "sonno" not in str(t) and "allenament" not in str(t)
    sug = c.get("/api/now", params={"wait": 10}).json()["suggestion"]
    assert sug["cosa"] == "Mail al relatore"
    assert c.post("/api/now/fatto", json={"suggestion": sug}).json() == {"ok": True}
    assert c.post("/api/questions/q1", json={"risposta": "sì"}).json() == {"ok": True}
    assert c.get("/api/week").json()["domande"] == []
    blk = c.post("/api/plan/block", json={"titolo": "Mail al relatore", "fatto": False}).json()
    assert blk["piano"]["blocchi"][0]["fatto"] is False
