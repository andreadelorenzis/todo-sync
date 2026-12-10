"""`todo plan`, `todo now`, `todo week`: the planner from the terminal (server todo-planner over HTTP only)."""
import sys
import time

from . import remote_http

TIER = {"da_fare": "[!]", "se_tempo": "[ ]", "bonus": "[+]"}
KIND = {"priorita": "priorità", "riscaldamento": "riscaldamento", "svago": "svago"}
WD = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]


def _can(text):
    try:
        text.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


# a console that cannot write them (cp1252 on Windows when redirected) gets ASCII
FULL, EMPTY, MIN, ARROW, ELL, TICK = ("▓", "░", "′", "→", "…", "✓") if _can("▓░′→…✓") else ("#", ".", "'", "->", "...", "ok")


def _call(remote, token, method, path, body=None):
    status, data = remote_http.api(remote, token, method, path, body)
    if status == 0:
        sys.exit(f"{remote} non raggiungibile: il planner funziona solo col server todo-planner acceso")
    if status == 401:
        sys.exit("token non valido: todo token <TODO_TOKEN>")
    if status >= 400:
        sys.exit(f"errore del server: HTTP {status} {(data or {}).get('detail', '')}")
    return data


def _hm(minutes):
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def bar(pct, width=10):
    n = 0 if pct is None else round(width * pct / 100)
    return FULL * n + EMPTY * (width - n)


def _wait_idle(remote, token, job, timeout=300):
    print(f"ci penso{ELL}", file=sys.stderr, flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(3)
        t = _call(remote, token, "GET", "/api/today")
        if job not in t.get("in_corso", []):
            return t
    sys.exit("il piano non è ancora pronto: riprova tra poco")


def show_plan(remote, token, redo=False):
    if redo:
        _call(remote, token, "POST", "/api/plan?replan=true")
        t = _wait_idle(remote, token, "day")
    else:
        t = _call(remote, token, "GET", "/api/today")
    y, m, d = t["data"].split("-")
    import datetime as _dt
    wd = WD[_dt.date(int(y), int(m), int(d)).weekday()]
    print(f"todo · {wd} {d}/{m} · {t['ora']} · {_hm(t['liberi_min'])} liberi fino alle {t['fino_alle']}")
    p = t.get("piano")
    if not p:
        print("nessun piano per oggi: todo plan --rifai")
    else:
        if p.get("nota"):
            print(f"# {p['nota']}")
        for b in p["blocchi"]:
            mark = "x" if b["fatto"] else " "
            print(f"{b['inizio']}  {TIER[b['fascia']]} [{mark}] {b['titolo']} · {b['min']}{MIN}")
            if b.get("minimo") and not b["fatto"]:
                print(f"              minimo: {b['minimo']}")
        if p.get("completato_pct") is not None:
            print(f"completato {bar(p['completato_pct'])} {p['completato_pct']}%")
    _print_bars(t.get("settimana") or [])
    for q in t.get("domande") or []:
        print(f"? {q['testo']}  ({' / '.join(q['opzioni'])})")


def _print_bars(goals):
    if not goals:
        return
    print("› todo week")
    w = max(len(g["chiave"]) for g in goals)
    for g in goals:
        done = f"{g['fatto']:g}/{g['target']:g}" if g["unita"] != "%" else f"{g['pct']}%"
        print(f"  {g['chiave']:<{w}} {bar(g['pct'])}  {done}")


def show_week(remote, token, redo=False):
    if redo:
        _call(remote, token, "POST", "/api/week/plan")
        deadline = time.time() + 300
        print(f"ci penso{ELL}", file=sys.stderr, flush=True)
        while time.time() < deadline:
            time.sleep(3)
            if "week" not in _call(remote, token, "GET", "/api/week").get("in_corso", []):
                break
    w = _call(remote, token, "GET", "/api/week")
    p = w.get("piano")
    if not p:
        print("nessun piano della settimana: todo week --rifai")
        return
    print(f"todo week · {p.get('inizio', '')[8:10]}/{p.get('inizio', '')[5:7]}–"
          f"{p.get('fine', '')[8:10]}/{p.get('fine', '')[5:7]} · {p.get('fase', '')}")
    _print_bars(w.get("obiettivi") or [])
    days = " ".join(f"{WD[i][:2]} {'--' if x['completato_pct'] is None else str(x['completato_pct']) + '%'}"
                    for i, x in enumerate(w["giorni"]))
    print(f"piani completati: {days}")
    for x in p.get("proposta") or []:
        print(f"  {x['giorno'][8:10]}/{x['giorno'][5:7]}  {' · '.join(x['cose'])}")
    if p.get("nota"):
        print(f"# {p['nota']}")
    st = w.get("stime") or {}
    if st.get("fattore") is not None:
        print(f"stime: le attività durano x{st['fattore']:g} rispetto alle stime ({st['campioni']} misure)")


def _get_suggestion(remote, token):
    data = _call(remote, token, "GET", "/api/now?wait=1")
    if data.get("pending"):
        print(f"ci penso{ELL}", file=sys.stderr, flush=True)
        data = _call(remote, token, "GET", "/api/now?wait=150")
    if data.get("pending"):
        sys.exit("nessun suggerimento pronto: riprova tra poco")
    return data["suggestion"]


def show_now(remote, token, interactive=True):
    while True:
        s = _get_suggestion(remote, token)
        print("› todo now")
        print(f"{ARROW} {s['cosa']} ({s['durata_min']}{MIN})")
        print(f"{KIND.get(s['tipo'], s['tipo'])}: {s['perche']}")
        print(f"primo passo: {s['primo_passo']}")
        if not (interactive and sys.stdin.isatty()):
            return
        try:
            choice = input("[f]atto  [a]ltro  [d]opo  (invio per uscire) › ").strip().lower()[:1]
        except EOFError:
            return
        action = {"f": "fatto", "a": "altro", "d": "dopo"}.get(choice)
        if not action:
            return
        _call(remote, token, "POST", f"/api/now/{action}", {"suggestion": s})
        if action == "fatto":
            print(f"fatto {TICK}")
        if action == "dopo":
            print("rimandato")
            return
        if action == "fatto":
            return
