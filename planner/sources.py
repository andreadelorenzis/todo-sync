"""What the planner knows, gathered into a compact context:

- the todos (from the todo file) with when they were added or done (line timestamps of the merge);
- goals: the Obsidian note of the action plan; leisure: the Consoom and Hobbies notes (vault mounted read only);
- Time Tracker (MCP time): hours per device and category, minutes away from home;
- Health Tracker (MCP health): last night's sleep and training load, ONLY to calibrate the load of the plan.
  They are never shown and never quoted.
A source that does not answer is left out: the plan is made anyway.
"""
import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

from todo_planner import todos

from . import config, todofile

USEFUL = {"lavoro", "studio"}
LEISURE = {"social", "video", "giochi", "musica", "navigazione"}


# ---------- MCP (Streamable HTTP, stateless JSON) ----------

def mcp_call(url: str, token: str, tool: str, args: dict | None = None, timeout: int = 30):
    """Result of a tool (the JSON in its text), or None if the server does not answer or the tool fails."""
    if not url or not token:
        return None
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": args or {}}}).encode()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    for _ in range(3):                       # /mcp -> /mcp/ redirect (307 keeps the POST)
        req = urllib.request.Request(url, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8")
            break
        except urllib.error.HTTPError as e:
            if e.code in (307, 308) and e.headers.get("Location"):
                url = urllib.request.urljoin(url, e.headers["Location"])
                continue
            return None
        except (OSError, ValueError):
            return None
    else:
        return None
    try:
        if raw.lstrip().startswith("event:") or raw.lstrip().startswith("data:"):
            raw = next(l[5:] for l in raw.splitlines() if l.startswith("data:"))
        res = json.loads(raw).get("result") or {}
        if res.get("isError") or res.get("is_error"):
            return None
        text = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        return json.loads(text)
    except (ValueError, StopIteration, AttributeError):
        return None


def _h(seconds) -> float:
    return round((seconds or 0) / 3600, 1)


def time_day(d: date) -> dict | None:
    r = mcp_call(config.MCP_TIME_URL, config.MCP_TIME_TOKEN, "day_summary", {"date": d.isoformat()})
    if not isinstance(r, dict):
        return None
    cats = {c["category"]: c["seconds"] for c in r.get("categories", [])}
    return {
        "data": r.get("date"),
        "ore_per_dispositivo": {x["name"]: _h(x.get("total_s")) for x in r.get("devices", [])},
        "ore_utili": _h(sum(v for k, v in cats.items() if k in USEFUL)),
        "ore_svago": _h(sum(v for k, v in cats.items() if k in LEISURE)),
        "minuti_fuori_casa": r.get("away_min", 0),
        "prima_attivita": min((x["first"] for x in r.get("devices", []) if x.get("first")), default=None),
        "app_principali": [a["label"] for x in r.get("devices", []) for a in x.get("apps", [])[:4]],
    }


def time_range(start: date, end: date) -> list[dict] | None:
    r = mcp_call(config.MCP_TIME_URL, config.MCP_TIME_TOKEN, "range_summary",
                 {"start": start.isoformat(), "end": end.isoformat()})
    if not isinstance(r, dict):
        return None
    out = []
    for d in r.get("days", []):
        cats = {c["category"]: c["seconds"] for c in d.get("categories", [])}
        out.append({"data": d["date"], "ore_utili": _h(sum(v for k, v in cats.items() if k in USEFUL)),
                    "ore_svago": _h(sum(v for k, v in cats.items() if k in LEISURE)),
                    "ore_per_dispositivo": {x["name"]: _h(x.get("total_s")) for x in d.get("devices", [])},
                    "minuti_fuori_casa": d.get("away_min", 0)})
    return out


def health_load() -> dict | None:
    """Internal only: how much the plan can ask today. Never shown."""
    sleep = mcp_call(config.MCP_HEALTH_URL, config.MCP_HEALTH_TOKEN, "sleep_summary", {})
    load = mcp_call(config.MCP_HEALTH_URL, config.MCP_HEALTH_TOKEN, "training_load", {})
    if sleep is None and load is None:
        return None

    def trim(x, n=1200):
        s = json.dumps(x, ensure_ascii=False)
        return s if len(s) <= n else s[:n] + "…"
    return {"sonno": trim(sleep) if sleep is not None else None,
            "carico_allenamento": trim(load) if load is not None else None}


# ---------- vault ----------

def _read(path, limit: int) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    return text if len(text) <= limit else text[:limit] + "\n…"


def goals_note() -> str:
    return _read(config.VAULT_DIR / config.GOALS_NOTE, 20000)


def leisure_notes(limit_each: int = 1500, total: int = 12000) -> dict:
    out, used = {}, 0
    for top in config.LEISURE_DIRS:
        base = config.VAULT_DIR / top
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            text = _read(p, limit_each).strip()
            if not text or used >= total:
                continue
            out[str(p.relative_to(config.VAULT_DIR))] = text
            used += len(text)
    return out


# ---------- todos ----------

def _when(meta: dict, line: str):
    t = (meta.get("lines") or {}).get(line)
    return datetime.fromtimestamp(t, config.LOCAL_TZ) if isinstance(t, (int, float)) else None


def todo_snapshot(today: date) -> dict:
    """Open todos (text, days on the list, estimate), and the ones done this week with the day."""
    from . import store
    text, meta, _ = todofile.read()
    lines = text.splitlines()
    est = store.estimates()
    week_start = today - timedelta(days=today.weekday())
    open_, done = [], []
    for i, is_done, t in todos.parse(lines):
        when = _when(meta, lines[i])
        if is_done:
            if when and when.date() >= week_start:
                done.append({"todo": t, "fatto_il": when.date().isoformat(), "ora": when.strftime("%H:%M")})
        else:
            item = {"todo": t}
            if when:
                item["in_lista_da_giorni"] = (today - when.date()).days
            if t in est:
                item["stima_min"] = est[t]
            open_.append(item)
    return {"aperti": open_, "fatti_questa_settimana": done}


def done_today(today: date) -> list[dict]:
    return [d for d in todo_snapshot(today)["fatti_questa_settimana"] if d["fatto_il"] == today.isoformat()]
