"""Plans of the day and of the week, and the evening close.

context (sources.py) -> claude -p with a JSON schema -> validated here -> saved (store.py).
If Claude does not answer, the day plan has a deterministic fallback: todos in file order, estimates, free time.

Three tiers: "da_fare" (at most 3, what keeps the week on track), "se_tempo", "bonus" (only when ahead on the week
or with more free time; they never become debts). What is skipped is not doubled the next day.
"""
import json
import threading
import uuid
from datetime import date, datetime, time, timedelta

from todo_planner import todos as todo_lines

from . import claude, config, learning, sources, store, todofile

TIERS = ("da_fare", "se_tempo", "bonus")
MAX_MUST = 3
DEFAULT_MIN = 30

SYSTEM = """Sei il planner personale dell'utente: una donna che fino a luglio 2027 segue un piano d'azione serrato \
(carriera da sviluppatrice backend, laurea magistrale, binario automazione) oltre al lavoro. Usa il femminile quando \
ti rivolgi a lei. Scrivi in italiano, frasi brevi e concrete, niente enfasi, niente emoji.

Regole fisse:
- Le attività hanno tre fasce: "da_fare" (al massimo 3: quello che serve per restare in linea con la settimana), \
"se_tempo", "bonus" (solo se è in anticipo sulla settimana o ha più tempo libero del solito; i bonus non diventano \
debiti).
- Quello che salta non si raddoppia: si ridistribuisce nei giorni seguenti con un limite.
- Il tempo totale non supera le finestre libere indicate; lascia respiro (pause, cena, spostamenti).
- Ogni attività lunga ha una "versione minima" per le giornate no (es. "un video", "un esercizio").
- Si parte da una cosa facile.
- I dati sul sonno e sugli allenamenti servono SOLO a calibrare quanto carico mettere. Non citarli mai, non \
commentarli, non nominarli in nessun testo.
- Fai domande solo per dati che non puoi dedurre (massimo quelle indicate), con 2-3 risposte brevi possibili. Non ripetere domande già in attesa o già risposte, nemmeno con altre parole.
- Le note sono di 1-2 frasi.
- Se nel contesto c'è "stime_contro_tempi_reali", correggi le durate con il suo fattore (es. 1.4 = le attività \
durano il 40% in più di quanto stimato).
- Quando un'attività corrisponde a un todo aperto, riporta nel campo "todo" il suo testo ESATTO; altrimenti null."""

_Q = {"type": "array", "maxItems": 2, "items": {"type": "object", "required": ["testo", "opzioni"], "properties": {
    "testo": {"type": "string"}, "opzioni": {"type": "array", "minItems": 2, "maxItems": 3, "items": {"type": "string"}}}}}
_PROGRESS = {"type": "array", "items": {"type": "object", "required": ["chiave", "fatto"], "properties": {
    "chiave": {"type": "string"}, "fatto": {"type": "number"}}}}

DAY_SCHEMA = {"type": "object", "required": ["nota", "blocchi", "stime"], "properties": {
    "nota": {"type": "string", "description": "una riga sul senso della giornata"},
    "blocchi": {"type": "array", "items": {"type": "object", "required": ["inizio", "fascia", "titolo", "min"],
                                           "properties": {
        "inizio": {"type": "string", "description": "HH:MM"},
        "fascia": {"type": "string", "enum": list(TIERS)},
        "todo": {"type": ["string", "null"]},
        "titolo": {"type": "string", "description": "breve, come in una todo list"},
        "min": {"type": "integer"},
        "minimo": {"type": ["string", "null"]}}}},
    "stime": {"type": "array", "description": "minuti stimati per ogni todo aperto",
              "items": {"type": "object", "required": ["todo", "min"],
                        "properties": {"todo": {"type": "string"}, "min": {"type": "integer"}}}},
    "avanzamento": _PROGRESS,
    "domande": _Q}}

WEEK_SCHEMA = {"type": "object", "required": ["fase", "obiettivi", "proposta", "nota"], "properties": {
    "fase": {"type": "string", "description": "es. 'fase 0, preparazione'"},
    "scadenza_fase": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
    "obiettivi": {"type": "array", "maxItems": 7, "items": {"type": "object",
                  "required": ["chiave", "etichetta", "target", "fatto", "unita"], "properties": {
        "chiave": {"type": "string", "description": "una parola minuscola, stabile (es. leetcode)"},
        "etichetta": {"type": "string"}, "target": {"type": "number"}, "fatto": {"type": "number"},
        "unita": {"type": "string", "description": "es. esercizi, %, candidature"},
        "entro": {"type": ["string", "null"], "description": "YYYY-MM-DD se ha una scadenza"}}}},
    "proposta": {"type": "array", "items": {"type": "object", "required": ["giorno", "cose"], "properties": {
        "giorno": {"type": "string", "description": "YYYY-MM-DD"}, "cose": {"type": "array", "items": {"type": "string"}}}}},
    "nota": {"type": "string"},
    "domande": _Q}}

CLOSE_SCHEMA = {"type": "object", "required": ["riepilogo"], "properties": {
    "riepilogo": {"type": "string", "description": "1-2 righe"},
    "avanzamento": _PROGRESS,
    "domande": _Q}}

_running: dict[str, threading.Thread] = {}
_run_lock = threading.Lock()


# ---------- time ----------

def _hm(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


def _at(d: date, t: time) -> datetime:
    return datetime.combine(d, t, config.LOCAL_TZ)


def free_windows(d: date, now: datetime | None = None) -> list[tuple[datetime, datetime]]:
    """Free time of day d from `now` on: day start..day end, minus the work hours on work days."""
    start, end = _at(d, _hm(config.DAY_START)), _at(d, _hm(config.DAY_END))
    if now is not None and now.date() == d:
        start = max(start, now.replace(second=0, microsecond=0))
    wins = [(start, end)]
    if d.weekday() in config.WORK_DAYS and "-" in config.WORK_HOURS:
        a, b = (_hm(x) for x in config.WORK_HOURS.split("-"))
        wa, wb = _at(d, a), _at(d, b)
        wins = [(s, min(e, wa)) for s, e in wins] + [(max(s, wb), e) for s, e in wins]
    return [(s, e) for s, e in wins if e - s >= timedelta(minutes=10)]


def free_minutes(wins) -> int:
    return int(sum((e - s).total_seconds() for s, e in wins) // 60)


def _cut(text, limit: int) -> str:
    """At most `limit` characters, cut at the end of a sentence (or of a word)."""
    t = " ".join(str(text or "").split())
    if len(t) <= limit:
        return t
    t = t[:limit]
    end = t.rfind(". ")
    return t[:end + 1] if end > limit // 3 else t[:t.rfind(" ")] + "…"


def _fmt_wins(wins) -> list[str]:
    return [f"{s:%H:%M}-{e:%H:%M}" for s, e in wins]


# ---------- status of a plan ----------

def todo_state() -> tuple[set[str], set[str]]:
    """(open texts, done texts) in the todo file."""
    lines = todofile.read()[0].splitlines()
    open_, done = set(), set()
    for _, is_done, t in todo_lines.parse(lines):
        (done if is_done else open_).add(t)
    return open_, done


def with_status(plan: dict) -> dict:
    """The plan with `fatto` on each block (from the todo file, or the block's own flag) and the completion."""
    if not plan:
        return plan
    _, done = todo_state()
    blocks = []
    for b in plan.get("blocchi", []):
        fatto = (b.get("todo") in done) if b.get("todo") else bool(b.get("fatto"))
        blocks.append({**b, "fatto": fatto})
    counted = [b for b in blocks if b["fascia"] != "bonus"]
    pct = round(100 * sum(b["fatto"] for b in counted) / len(counted)) if counted else None
    return {**plan, "blocchi": blocks, "completato_pct": pct}


# ---------- validation ----------

def validate_day(raw: dict, open_todos: set[str], wins, now: datetime) -> dict:
    """Keeps the rules in code too: at most 3 'da_fare', known todo texts only, times inside the free windows,
    total time within the free time (cut from the bonus, then 'se_tempo')."""
    blocks = []
    for b in raw.get("blocchi") or []:
        tier = b.get("fascia") if b.get("fascia") in TIERS else "se_tempo"
        todo = b.get("todo") if b.get("todo") in open_todos else None
        title = " ".join(str(b.get("titolo") or todo or "").split())[:120]
        if not title:
            continue
        try:
            minutes = max(5, min(240, int(b.get("min") or DEFAULT_MIN)))
        except (TypeError, ValueError):
            minutes = DEFAULT_MIN
        try:
            start = _hm(str(b.get("inizio")))
        except ValueError:
            start = None
        blocks.append({"inizio": start, "fascia": tier, "todo": todo, "titolo": title, "min": minutes,
                       "minimo": (str(b["minimo"])[:120] if b.get("minimo") else None)})
    must = [b for b in blocks if b["fascia"] == "da_fare"]
    for b in must[MAX_MUST:]:
        b["fascia"] = "se_tempo"
    # the same todo once
    seen, unique = set(), []
    for b in blocks:
        key = b["todo"] or b["titolo"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(b)
    blocks = unique
    budget = free_minutes(wins)
    for tier in ("bonus", "se_tempo", "da_fare"):
        while sum(b["min"] for b in blocks) > budget and any(b["fascia"] == tier for b in blocks):
            last = max(i for i, b in enumerate(blocks) if b["fascia"] == tier)
            blocks.pop(last)
    blocks = _schedule(blocks, wins)
    return {"nota": _cut(raw.get("nota"), 250), "blocchi": blocks}


def _schedule(blocks: list[dict], wins) -> list[dict]:
    """Times inside the free windows: the proposed time if it fits, otherwise the first free slot after the last."""
    out, cursor = [], None
    slots = list(wins)
    for b in sorted(blocks, key=lambda b: (b["inizio"] is None, b["inizio"] or time())):
        want = None
        if b["inizio"] is not None and slots:
            want = _at(slots[0][0].date(), b["inizio"])
        placed = None
        for s, e in slots:
            st = max(s, want or s, cursor or s)
            if st + timedelta(minutes=b["min"]) <= e:
                placed = st
                break
        if placed is None:
            for s, e in slots:
                st = max(s, cursor or s)
                if st + timedelta(minutes=b["min"]) <= e:
                    placed = st
                    break
        if placed is None:
            continue
        cursor = placed + timedelta(minutes=b["min"])
        out.append({**b, "inizio": placed.strftime("%H:%M")})
    return out


def fallback_day(snapshot: dict, wins) -> dict:
    """Without Claude: open todos in file order, the estimates (or 30 minutes), as much as the free time allows."""
    est = store.estimates()
    k = learning.factor() or 1.0
    budget, used, blocks = free_minutes(wins) * 0.8, 0, []
    for item in snapshot["aperti"]:
        m = max(5, round(k * int(item.get("stima_min") or est.get(item["todo"]) or DEFAULT_MIN)))
        if used + m > budget:
            continue
        tier = "da_fare" if sum(b["fascia"] == "da_fare" for b in blocks) < MAX_MUST else "se_tempo"
        blocks.append({"inizio": None, "fascia": tier, "todo": item["todo"], "titolo": item["todo"], "min": m,
                       "minimo": None})
        used += m
    return {"nota": "piano semplice: Claude non era raggiungibile", "blocchi": _schedule(blocks, wins)}


# ---------- context ----------

def _recent_days(today: date, n: int = 7) -> list[dict]:
    out = []
    for i in range(1, n + 1):
        d = today - timedelta(days=i)
        s = store.day(d)
        if s.get("plan"):
            p = with_status(s["plan"])
            out.append({"data": d.isoformat(), "completato_pct": p.get("completato_pct"),
                        "saltati": [b["titolo"] for b in p["blocchi"] if not b["fatto"] and b["fascia"] == "da_fare"],
                        "chiusura": (s.get("close") or {}).get("riepilogo")})
    return out


def _answers(today: date, n: int = 7) -> list[dict]:
    out = []
    for i in range(0, n + 1):
        d = today - timedelta(days=i)
        for q in store.day(d).get("questions", []):
            if q.get("risposta"):
                out.append({"data": d.isoformat(), "domanda": q["testo"], "risposta": q["risposta"]})
    return out


def _questions_left(today: date) -> int:
    return max(0, config.MAX_QUESTIONS_PER_DAY - len(store.day(today).get("questions", [])))


def context(today: date, now: datetime, wins, with_goals_note: bool = True) -> dict:
    week_start = today - timedelta(days=today.weekday())
    ctx = {
        "adesso": now.strftime("%A %d/%m/%Y %H:%M"),
        "finestre_libere_oggi": _fmt_wins(wins),
        "minuti_liberi_oggi": free_minutes(wins),
        "todo": sources.todo_snapshot(today),
        "settimana": store.week(today).get("plan"),
        "piano_di_oggi_finora": with_status(store.day(today).get("plan") or {}) or None,
        "ultimi_giorni": _recent_days(today),
        "risposte_recenti": _answers(today),
        "domande_in_attesa": [q["testo"] for i in range(7)
                              for q in store.day(today - timedelta(days=i)).get("questions", [])
                              if not q.get("risposta")],
        "tempo_davanti_agli_schermi": {"oggi": sources.time_day(today),
                                        "settimana": sources.time_range(week_start, today)},
        "solo_per_calibrare_il_carico_non_citare": sources.health_load(),
        "domande_ancora_possibili_oggi": _questions_left(today),
    }
    if learning.factor() is not None:
        ctx["stime_contro_tempi_reali"] = learning.summary()
    if with_goals_note:
        ctx["nota_obiettivi"] = sources.goals_note()
    return ctx


def _prompt(task: str, ctx: dict) -> str:
    return f"{task}\n\nContesto (JSON):\n{json.dumps(ctx, ensure_ascii=False, indent=1, default=str)}"


def _add_questions(today: date, qs) -> None:
    left = _questions_left(today)
    new = []
    for q in (qs or [])[:left]:
        text = " ".join(str(q.get("testo") or "").split())[:200]
        opts = [" ".join(str(o).split())[:40] for o in (q.get("opzioni") or []) if str(o).strip()][:3]
        if text and len(opts) >= 2:
            new.append({"id": uuid.uuid4().hex[:8], "testo": text, "opzioni": opts,
                        "t": config.now().isoformat(timespec="seconds")})
    if new:
        store.update_day(today, lambda s: {**s, "questions": [*s.get("questions", []), *new]})


def _apply_progress(today: date, progress) -> None:
    if not progress:
        return
    vals = {p["chiave"]: p["fatto"] for p in progress if isinstance(p, dict) and "chiave" in p}

    def fn(w):
        plan = w.get("plan")
        if not plan:
            return w
        goals = [{**g, "fatto": vals.get(g["chiave"], g["fatto"])} for g in plan.get("obiettivi", [])]
        return {**w, "plan": {**plan, "obiettivi": goals}}
    store.update_week(today, fn)


# ---------- jobs ----------

def make_day_plan(replan: bool = False) -> dict:
    now = config.now()
    today = now.date()
    if not store.week(today).get("plan"):
        make_week_plan()
    wins = free_windows(today, now)            # a plan made late (PC turned on at 16) starts from now
    snapshot = sources.todo_snapshot(today)
    open_todos = {t["todo"] for t in snapshot["aperti"]}
    task = ("Ripianifica il resto di oggi da adesso, tenendo conto di quello che è già fatto."
            if replan else "Fai il piano di oggi.")
    task += (" Rispondi con: una nota di una riga; i blocchi con orario di inizio dentro le finestre libere; "
             "le stime in minuti per TUTTI i todo aperti; l'avanzamento aggiornato degli obiettivi della settimana "
             "(stesse chiavi); eventuali domande.")
    source, err = "claude", None
    try:
        raw = claude.ask(SYSTEM, _prompt(task, context(today, now, wins)), DAY_SCHEMA)
        store.remember_estimates({s["todo"]: s["min"] for s in raw.get("stime", []) if s.get("todo") in open_todos})
        plan = validate_day(raw, open_todos, wins, now)
        _apply_progress(today, raw.get("avanzamento"))
        _add_questions(today, raw.get("domande"))
    except claude.ClaudeError as e:
        source, err = "riserva", str(e)
        plan = fallback_day(snapshot, wins)
    plan.update({"generato": now.isoformat(timespec="seconds"), "fonte": source, "ripianificato": replan})
    if err:
        plan["errore"] = err
    keep_flags = {b["titolo"]: b.get("fatto") for b in (store.day(today).get("plan") or {}).get("blocchi", [])
                  if not b.get("todo") and b.get("fatto")}
    for b in plan["blocchi"]:
        if not b["todo"] and keep_flags.get(b["titolo"]):
            b["fatto"] = True
    store.update_day(today, lambda s: {**s, "plan": plan})
    store.add_event(today, "piano", fonte=source)
    return plan


def make_week_plan() -> dict:
    now = config.now()
    today = now.date()
    # on Sunday evening the plan is for the week that starts tomorrow
    target = today + timedelta(days=1) if today.weekday() == 6 and now.hour >= 12 else today
    start = target - timedelta(days=target.weekday())
    task = (f"Fai il piano della settimana {start:%d/%m}–{start + timedelta(days=6):%d/%m}. Prendi gli obiettivi della "
            "fase in corso dalla nota obiettivi e trasformali in obiettivi misurabili della settimana (con target), "
            "segna quanto è già fatto, proponi cosa fare nei prossimi giorni senza raddoppiare quello che è rimasto "
            "indietro: per ogni giorno 2-4 voci brevissime, al massimo 40 caratteri l'una, come in una todo list "
            "(es. 'LeetCode ×2', 'CV, esperienza', 'mail al relatore').")
    wins = free_windows(today, now)
    try:
        raw = claude.ask(SYSTEM, _prompt(task, context(today, now, wins)), WEEK_SCHEMA)
        plan = {"fase": str(raw.get("fase") or "")[:80], "scadenza_fase": raw.get("scadenza_fase"),
                "obiettivi": [g for g in raw.get("obiettivi", []) if g.get("chiave")][:7],
                "proposta": [{"giorno": p["giorno"], "cose": [_cut(c, 60) for c in p.get("cose", [])][:5]}
                             for p in raw.get("proposta", []) if str(p.get("giorno")) >= target.isoformat()][:7],
                "nota": _cut(raw.get("nota"), 400), "fonte": "claude"}
        _add_questions(today, raw.get("domande"))
    except claude.ClaudeError as e:
        prev = store.week(start - timedelta(days=7)).get("plan") or {}
        plan = {"fase": prev.get("fase", ""), "scadenza_fase": prev.get("scadenza_fase"),
                "obiettivi": [{**g, "fatto": 0} for g in prev.get("obiettivi", [])], "proposta": [],
                "nota": "obiettivi della settimana scorsa: Claude non era raggiungibile", "fonte": "riserva",
                "errore": str(e)}
    plan.update({"generato": now.isoformat(timespec="seconds"), "inizio": start.isoformat(),
                 "fine": (start + timedelta(days=6)).isoformat()})
    store.update_week(target, lambda w: {**w, "plan": plan})
    return plan


def close_day() -> dict:
    now = config.now()
    today = now.date()
    task = ("È la chiusura della giornata: un riepilogo di 1-2 righe di cosa è stato fatto rispetto al piano, "
            "l'avanzamento aggiornato degli obiettivi della settimana (stesse chiavi) e al massimo 2 domande solo "
            "per quello che non puoi dedurre (es. quanti esercizi LeetCode ha fatto se non risulta).")
    try:
        raw = claude.ask(SYSTEM, _prompt(task, context(today, now, free_windows(today, now), with_goals_note=False)),
                         CLOSE_SCHEMA)
        close = {"riepilogo": _cut(raw.get("riepilogo"), 400), "fonte": "claude"}
        _apply_progress(today, raw.get("avanzamento"))
        _add_questions(today, raw.get("domande"))
    except claude.ClaudeError as e:
        p = with_status(store.day(today).get("plan") or {})
        pct = p.get("completato_pct")
        close = {"riepilogo": f"piano completato al {pct}%" if pct is not None else "nessun piano oggi",
                 "fonte": "riserva", "errore": str(e)}
    close["generato"] = now.isoformat(timespec="seconds")
    store.update_day(today, lambda s: {**s, "close": close})
    return close


def run_async(name: str, fn, *args) -> bool:
    """Runs a job in a background thread, one per name. False if it is already running."""
    with _run_lock:
        t = _running.get(name)
        if t and t.is_alive():
            return False

        def target():
            try:
                fn(*args)
            except Exception as e:      # a bug in a job must not stop the server
                print(f"[planner] {name} non riuscito: {e!r}", flush=True)
            finally:
                if name != "now":       # a new plan or close: the next suggestion is prepared at once
                    from . import now as now_mod
                    now_mod.prepare_async()
        t = threading.Thread(target=target, name=name, daemon=True)
        _running[name] = t
        t.start()
        return True


def busy() -> list[str]:
    return [n for n, t in _running.items() if t.is_alive()]
