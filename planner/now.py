"""«Cosa faccio ora?» / `todo now`: ONE thing to do, never a list.

The kind is decided here, by rules, so it is predictable:
- svago: nothing left for today (plan done) or it is evening, past EVENING_LEISURE: a leisure activity from the
  Consoom and Hobbies notes;
- riscaldamento: nothing done yet today, or a suggestion was just rejected, or the last thing done is old: a small
  task (10 minutes at most) to get going. After it, the next suggestion goes back to the priority;
- priorita: the first open block of today's plan, "da_fare" first.
Claude picks among the candidates and writes why and the first step. The suggestion is prepared in advance after
every plan, tick or rejection, so the button answers at once; a stale one is recomputed («ci penso…»). Without
Claude a rule answers: the priority, or the shortest todo.
"""
import hashlib
import json
import random
import re
from datetime import datetime, timedelta

from todo_planner import todos as todo_lines

from . import claude, config, learning, plan as planmod, sources, store, todofile

WARMUP_MAX_MIN = 10
STALE_AFTER = timedelta(hours=2)
LONG_PAUSE = timedelta(hours=3)

SCHEMA = {"type": "object", "required": ["cosa", "perche", "primo_passo", "durata_min"], "properties": {
    "cosa": {"type": "string", "description": "una sola cosa, breve"},
    "todo": {"type": ["string", "null"], "description": "testo ESATTO del todo candidato scelto, o null"},
    "perche": {"type": "string", "description": "una riga"},
    "primo_passo": {"type": "string", "description": "un'azione concreta per cominciare subito"},
    "durata_min": {"type": "integer"}}}

SYSTEM = planmod.SYSTEM + """

Ora devi suggerire UNA sola cosa da fare adesso, del tipo indicato, scelta tra i candidati. Mai una lista. \
Non riproporre le cose già rifiutate oggi."""


def _today_state(now: datetime) -> dict:
    return store.day(now.date())


def _open_todos(rejected: set[str]) -> list[dict]:
    est = store.estimates()
    lines = todofile.read()[0].splitlines()
    return [{"todo": t, "min": est.get(t)} for _, done, t in todo_lines.parse(lines)
            if not done and t not in rejected]


def _last_done(now: datetime) -> datetime | None:
    done = sources.done_today(now.date())
    times = [datetime.fromisoformat(f"{d['fatto_il']}T{d['ora']}").replace(tzinfo=config.LOCAL_TZ) for d in done]
    return max(times, default=None)


def decide(now: datetime) -> dict:
    """{"tipo", "candidati": [...]}: the kind of suggestion and what Claude can pick from."""
    s = _today_state(now)
    rejected = set(s.get("rejected", [])) | set(s.get("later", []))
    plan = planmod.with_status(s.get("plan") or {})
    open_blocks = [b for b in plan.get("blocchi", []) if not b["fatto"] and b["titolo"] not in rejected
                   and (b.get("todo") or b["titolo"]) not in rejected]
    events = s.get("events", [])
    last_done = _last_done(now)
    evening = now.time() >= planmod._hm(config.EVENING_LEISURE)
    open_todos = _open_todos(rejected)

    if evening or (plan and not open_blocks) or (not plan and not open_todos):
        return {"tipo": "svago", "candidati": []}
    just_rejected = bool(events) and events[-1]["type"] == "altro"
    warmup = last_done is None or just_rejected or now - last_done > LONG_PAUSE
    if warmup:
        small = [t for t in open_todos if t["min"] is not None and t["min"] <= WARMUP_MAX_MIN]
        if not small:
            small = sorted(open_todos, key=lambda t: t["min"] or 30)[:3]
        if small:
            return {"tipo": "riscaldamento", "candidati": small[:5]}
    order = {t: i for i, t in enumerate(planmod.TIERS)}
    blocks = sorted(open_blocks, key=lambda b: (order[b["fascia"]], b["inizio"]))
    if blocks:
        return {"tipo": "priorita", "candidati": [{"todo": b.get("todo"), "titolo": b["titolo"], "min": b["min"],
                                                    "minimo": b.get("minimo")} for b in blocks[:2]]}
    if open_todos:
        return {"tipo": "priorita", "candidati": open_todos[:3]}
    return {"tipo": "svago", "candidati": []}


def _basis(now: datetime, d: dict) -> str:
    s = _today_state(now)
    key = {"d": d, "rejected": s.get("rejected", []), "later": s.get("later", []),
           "plan": (s.get("plan") or {}).get("generato")}
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()


def _leisure_items() -> list[str]:
    items = []
    for path, text in sources.leisure_notes().items():
        if not path.startswith("Consoom"):
            continue
        for line in text.splitlines():
            m = re.match(r"^\s*[-+*]\s+(?:\*\*)?([^*:\n]{2,80})", line)
            if m and not m.group(1).lower().startswith("last watched"):
                items.append(m.group(1).strip(" .\"'"))
    return items


def fallback(d: dict, rejected: set[str]) -> dict:
    tipo, cands = d["tipo"], d["candidati"]
    if tipo == "svago":
        options = [x for x in _leisure_items() if x not in rejected] or ["una passeggiata"]
        cosa = random.choice(options)
        return {"cosa": cosa, "todo": None, "tipo": tipo, "perche": "per oggi hai finito: stacca.",
                "primo_passo": "chiudi il PC", "durata_min": 45}
    c = cands[0]
    title = c.get("titolo") or c["todo"]
    why = ("riscaldamento: una cosa breve per cominciare." if tipo == "riscaldamento"
           else "priorità: la prima cosa ancora aperta di oggi.")
    step = f"minimo: {c['minimo']}" if c.get("minimo") else "fai i primi 5 minuti"
    return {"cosa": title, "todo": c.get("todo"), "tipo": tipo, "perche": why, "primo_passo": step,
            "durata_min": int(c.get("min") or (WARMUP_MAX_MIN if tipo == "riscaldamento" else 30))}


def compute(now: datetime | None = None) -> dict:
    """Computes (Claude, or the rule) and stores the suggestion for the current state."""
    now = now or config.now()
    d = decide(now)
    s = _today_state(now)
    rejected = set(s.get("rejected", [])) | set(s.get("later", []))
    ctx = {"adesso": now.strftime("%A %d/%m %H:%M"), "tipo_richiesto": d["tipo"], "candidati": d["candidati"],
           "rifiutati_oggi": sorted(rejected), "fatti_oggi": sources.done_today(now.date()),
           "nota_del_piano": (s.get("plan") or {}).get("nota")}
    if d["tipo"] == "svago":
        ctx["note_svago"] = sources.leisure_notes()
    task = {"priorita": "Suggerisci la priorità: di norma il primo candidato.",
            "riscaldamento": "Suggerisci un riscaldamento: il candidato più piccolo e facile, al massimo 10 minuti.",
            "svago": "Per oggi il lavoro è finito: suggerisci un'attività di svago presa dalle note (libri, film e "
                     "serie, giochi, chitarra, fotografia, home lab, viaggi, Yu-Gi-Oh). Per una serie indica da "
                     "dove riprendere se le note lo dicono."}[d["tipo"]]
    try:
        raw = claude.ask(SYSTEM, f"{task}\n\nContesto (JSON):\n{json.dumps(ctx, ensure_ascii=False, indent=1)}",
                         SCHEMA, timeout=120)
        cand_todos = {c.get("todo") for c in d["candidati"] if c.get("todo")}
        sug = {"cosa": " ".join(str(raw.get("cosa") or "").split())[:120],
               "todo": raw.get("todo") if raw.get("todo") in cand_todos else None,
               "tipo": d["tipo"], "perche": str(raw.get("perche") or "")[:200],
               "primo_passo": str(raw.get("primo_passo") or "")[:200],
               "durata_min": max(5, min(240, int(raw.get("durata_min") or 20)))}
        if not sug["cosa"] or sug["cosa"] in rejected or (sug["todo"] and sug["todo"] in rejected):
            sug = fallback(d, rejected)
        if d["tipo"] != "svago" and not sug["todo"] and len(cand_todos) == 1:
            sug["todo"] = next(iter(cand_todos))
        sug["fonte"] = "claude"
    except (claude.ClaudeError, TypeError, ValueError):
        sug = {**fallback(d, rejected), "fonte": "riserva"}
    sug["pronto"] = now.isoformat(timespec="seconds")
    basis = _basis(now, d)
    store.update_day(now.date(), lambda st: {**st, "now": {"suggestion": sug, "basis": basis}})
    return sug


def current(now: datetime | None = None) -> dict | None:
    """The prepared suggestion if it still fits the state and is recent, else None."""
    now = now or config.now()
    prepared = _today_state(now).get("now") or {}
    sug = prepared.get("suggestion")
    if not sug or prepared.get("basis") != _basis(now, decide(now)):
        return None
    if now - datetime.fromisoformat(sug["pronto"]) > STALE_AFTER:
        return None
    return sug


def mark_shown(sug: dict, now: datetime | None = None) -> None:
    """The first time a suggestion is shown: the start of its real time."""
    now = now or config.now()

    def fn(s):
        n = s.get("now") or {}
        if (n.get("suggestion") or {}).get("pronto") == sug.get("pronto") and not n.get("shown_at"):
            return {**s, "now": {**n, "shown_at": now.isoformat(timespec="seconds")}}
        return s
    store.update_day(now.date(), fn)


def prepare_async() -> bool:
    return planmod.run_async("now", compute)


# ---------- answers to the suggestion ----------

def _mark_block_done(now: datetime, title: str) -> None:
    def fn(s):
        p = s.get("plan")
        if not p:
            return s
        return {**s, "plan": {**p, "blocchi": [{**b, "fatto": True} if b["titolo"] == title and not b.get("todo")
                                                 else b for b in p["blocchi"]]}}
    store.update_day(now.date(), fn)


def answer(action: str, sug: dict, now: datetime | None = None) -> None:
    """fatto: ticks the todo (or the plan block); altro: rejected for today; dopo: put off and noted."""
    now = now or config.now()
    d = now.date()
    if action == "fatto":
        shown = (_today_state(now).get("now") or {}).get("shown_at")
        if sug.get("tipo") != "svago":
            learning.record(sug.get("todo") or sug["cosa"], sug.get("durata_min"),
                            datetime.fromisoformat(shown) if shown else None, now, "now")
        if sug.get("todo"):
            def tick(lines):
                for i, (_, done, t) in enumerate(todo_lines.parse(lines), 1):
                    if t == sug["todo"] and not done:
                        return todo_lines.set_done(lines, i, True)
                return lines
            todofile.change(tick)
        elif sug.get("tipo") != "svago":
            _mark_block_done(now, sug["cosa"])
        store.add_event(d, "fatto", cosa=sug["cosa"], todo=sug.get("todo"), tipo=sug.get("tipo"),
                        stima_min=sug.get("durata_min"), proposto=sug.get("pronto"))
    elif action in ("altro", "dopo"):
        key = "rejected" if action == "altro" else "later"
        what = sug.get("todo") or sug["cosa"]
        store.update_day(d, lambda s: {**s, key: [*s.get(key, []), what]})
        store.add_event(d, action, cosa=sug["cosa"], todo=sug.get("todo"), tipo=sug.get("tipo"))
    else:
        raise ValueError(f"azione sconosciuta: {action}")
