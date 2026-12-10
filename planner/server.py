"""HTTP API of todo-planner (FastAPI). Every /api route needs `Authorization: Bearer <TODO_TOKEN>`.

Todo file, for the `todo` command:
  GET /api/todo                       {"text", "meta", "etag"} (also in the ETag header)
  PUT /api/todo  If-Match: <etag>     {"text", "meta"} -> {"etag"}; 409 if the file changed after the GET
Single todos, for the PWA and the planner (n as in `todo ls -a`, `text` = the text the client saw):
  GET    /api/todos                   [{"n", "done", "text"}]
  POST   /api/todos                   {"text"}
  PATCH  /api/todos/{n}               {"text", "done"?, "new_text"?}
  DELETE /api/todos/{n}?text=...
Planner:
  GET  /api/today                     plan of today with ticks, free time, week bars, pending questions
  POST /api/plan?replan=1             (re)plans today in the background
  POST /api/plan/block                {"titolo", "fatto"}: ticks a block (its todo, if it has one)
  GET  /api/week | POST /api/week/plan
  GET  /api/now?wait=S                the prepared suggestion, or {"pending": true}
  POST /api/now/{fatto|altro|dopo}    {"suggestion": {...}}
  POST /api/questions/{id}            {"risposta"}
"""
import secrets
import time as _time
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from todo_planner import todos

from . import config, learning, now as nowmod, plan, push, scheduler, store, todofile


@asynccontextmanager
async def lifespan(_app):
    stop = scheduler.start() if config.SCHEDULER else None
    yield
    if stop:
        stop.set()


app = FastAPI(title="todo-planner", docs_url=None, redoc_url=None, lifespan=lifespan)


def require_token(request: Request) -> None:
    if not config.ACCESS_TOKEN:
        raise HTTPException(503, "TODO_TOKEN non configurato sul server")
    auth = request.headers.get("authorization", "")
    if not secrets.compare_digest(auth.encode(), f"Bearer {config.ACCESS_TOKEN}".encode()):
        raise HTTPException(401, "Token non valido", headers={"WWW-Authenticate": "Bearer"})


auth = [Depends(require_token)]


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- the whole file (sync of the `todo` command) ----------

class FileIn(BaseModel):
    text: str = Field(max_length=2_000_000)
    meta: dict


@app.get("/api/todo", dependencies=auth)
def get_file(response: Response):
    text, meta, etag = todofile.read()
    response.headers["ETag"] = f'"{etag}"'
    return {"text": text, "meta": meta, "etag": etag}


@app.put("/api/todo", dependencies=auth)
def put_file(body: FileIn, response: Response, if_match: str | None = Header(None)):
    if not if_match:
        raise HTTPException(428, "Serve l'header If-Match con l'impronta letta dal GET")
    etag = todofile.write_if(body.text, body.meta, if_match.strip().strip('"'))
    if etag is None:
        raise HTTPException(409, "Il file è cambiato dopo la lettura: rifai la sincronizzazione")
    nowmod.prepare_async()
    response.headers["ETag"] = f'"{etag}"'
    return {"etag": etag}


# ---------- single todos (PWA, planner) ----------

class AddIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class EditIn(BaseModel):
    text: str                         # the text the client saw, to find the todo if the list changed
    done: bool | None = None
    new_text: str | None = Field(None, min_length=1, max_length=500)


def _list(lines: list[str] | None = None, changed: bool = True) -> dict:
    if changed:
        nowmod.prepare_async()
    text, meta, _ = todofile.read()
    return {"todos": todofile.items(text.splitlines(), meta, store.estimates(), config.now().date())}


@app.get("/api/todos", dependencies=auth)
def list_todos():
    return _list(todofile.read()[0].splitlines(), changed=False)


@app.post("/api/todos", dependencies=auth)
def add_todo(body: AddIn):
    text = " ".join(body.text.split())
    lines, _ = todofile.change(lambda ls: todos.add(ls, text))
    return _list(lines)


def _apply(n: int, text: str | None, op) -> dict:
    def fn(lines):
        return op(lines, todofile.find(lines, n, text))
    try:
        lines, _ = todofile.change(fn)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return _list(lines)


@app.patch("/api/todos/{n}", dependencies=auth)
def edit_todo(n: int, body: EditIn):
    def op(lines, i):
        if body.new_text is not None:
            lines = todos.edit(lines, i, " ".join(body.new_text.split()))
        if body.done is not None:
            lines = todos.set_done(lines, i, body.done)
        return lines
    return _apply(n, body.text, op)


@app.delete("/api/todos/{n}", dependencies=auth)
def delete_todo(n: int, text: str = Query(...)):
    return _apply(n, text, todos.remove)


# ---------- planner ----------

def _bars(week_plan: dict | None) -> list[dict]:
    out = []
    for g in (week_plan or {}).get("obiettivi", []):
        try:
            target, done = float(g.get("target") or 0), float(g.get("fatto") or 0)
        except (TypeError, ValueError):
            continue
        out.append({"chiave": g["chiave"], "etichetta": g.get("etichetta") or g["chiave"], "target": target,
                    "fatto": done, "unita": g.get("unita", ""), "entro": g.get("entro"),
                    "pct": round(100 * min(1, done / target)) if target else None})
    return out


def _pending_questions(today) -> list[dict]:
    out = []
    for i in range(7):
        d = today - timedelta(days=i)
        out += [{**q, "data": d.isoformat()} for q in store.day(d).get("questions", []) if not q.get("risposta")]
    return out


@app.get("/api/today", dependencies=auth)
def today_view():
    now = config.now()
    today = now.date()
    s = store.day(today)
    wins = plan.free_windows(today, now)
    return {"data": today.isoformat(), "ora": now.strftime("%H:%M"),
            "liberi_min": plan.free_minutes(wins), "fino_alle": config.DAY_END,
            "piano": plan.with_status(s.get("plan") or {}) or None,
            "settimana": _bars(store.week(today).get("plan")),
            "domande": _pending_questions(today), "chiusura": s.get("close"),
            "rimandati": s.get("later", []), "in_corso": plan.busy(),
            "suggerimento_pronto": nowmod.current(now) is not None}


@app.post("/api/plan", status_code=202, dependencies=auth)
def replan(replan: bool = True):
    return {"avviato": plan.run_async("day", plan.make_day_plan, replan)}


class BlockIn(BaseModel):
    titolo: str
    fatto: bool


@app.post("/api/plan/block", dependencies=auth)
def tick_block(body: BlockIn):
    today = config.now().date()
    p = store.day(today).get("plan") or {}
    block = next((b for b in p.get("blocchi", []) if b["titolo"] == body.titolo), None)
    if block is None:
        raise HTTPException(404, "blocco non trovato nel piano di oggi")
    if block.get("todo"):
        def fn(lines):
            for i, (_, done, t) in enumerate(todos.parse(lines), 1):
                if t == block["todo"]:
                    return todos.set_done(lines, i, body.fatto)
            raise ValueError(f"il todo «{block['todo']}» non c'è più")
        try:
            todofile.change(fn)
        except ValueError as e:
            raise HTTPException(404, str(e))
    else:
        store.update_day(today, lambda s: {**s, "plan": {**s["plan"], "blocchi": [
            {**b, "fatto": body.fatto} if b["titolo"] == body.titolo else b for b in s["plan"]["blocchi"]]}})
    if body.fatto:
        now = config.now()
        start = learning.block_start(today, block["inizio"])
        prev = learning.last_done_at(today)
        learning.record(block.get("todo") or block["titolo"], block.get("min"),
                        max(start, prev) if prev else start, now, "piano")
        store.add_event(today, "fatto", cosa=block["titolo"], todo=block.get("todo"), stima_min=block.get("min"),
                        da="piano")
    nowmod.prepare_async()
    return today_view()


@app.get("/api/week", dependencies=auth)
def week_view():
    now = config.now()
    today = now.date()
    w = store.week(today).get("plan") or None
    start = today - timedelta(days=today.weekday())
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        p = plan.with_status(store.day(d).get("plan") or {}) if d <= today else {}
        days.append({"data": d.isoformat(), "completato_pct": p.get("completato_pct") if p else None,
                     "oggi": d == today})
    return {"piano": w, "obiettivi": _bars(w), "giorni": days, "domande": _pending_questions(today),
            "stime": learning.summary(), "in_corso": plan.busy()}


@app.post("/api/week/plan", status_code=202, dependencies=auth)
def replan_week():
    return {"avviato": plan.run_async("week", plan.make_week_plan)}


@app.get("/api/now", dependencies=auth)
def get_now(wait: int = Query(0, ge=0, le=180)):
    deadline = _time.monotonic() + wait
    while True:
        sug = nowmod.current()
        if sug:
            nowmod.mark_shown(sug)
            return {"suggestion": sug}
        nowmod.prepare_async()
        if _time.monotonic() >= deadline:
            return {"pending": True}
        _time.sleep(1)


class NowAnswer(BaseModel):
    suggestion: dict


@app.post("/api/now/{action}", dependencies=auth)
def answer_now(action: str, body: NowAnswer):
    if action not in ("fatto", "altro", "dopo") or not body.suggestion.get("cosa"):
        raise HTTPException(400, "azione o suggerimento non valido")
    nowmod.answer(action, body.suggestion)
    nowmod.prepare_async()
    return {"ok": True}


class AnswerIn(BaseModel):
    risposta: str = Field(min_length=1, max_length=200)


@app.post("/api/questions/{qid}", dependencies=auth)
def answer_question(qid: str, body: AnswerIn):
    today = config.now().date()
    for i in range(7):
        d = today - timedelta(days=i)
        qs = store.day(d).get("questions", [])
        if any(q["id"] == qid for q in qs):
            store.update_day(d, lambda s: {**s, "questions": [
                {**q, "risposta": body.risposta} if q["id"] == qid else q for q in s.get("questions", [])]})
            return {"ok": True}
    raise HTTPException(404, "domanda non trovata")


# ---------- Web Push ----------

@app.get("/api/push/key", dependencies=auth)
def push_key():
    return {"key": push.keys()["public"], "devices": len(push.subscriptions())}


class SubIn(BaseModel):
    subscription: dict


@app.post("/api/push/subscribe", dependencies=auth)
def push_subscribe(body: SubIn):
    try:
        return {"devices": push.subscribe(body.subscription)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/push/unsubscribe", dependencies=auth)
def push_unsubscribe(body: SubIn):
    push.unsubscribe(str(body.subscription.get("endpoint", "")))
    return {"ok": True}


@app.post("/api/push/test", dependencies=auth)
def push_test():
    return {"sent": push.notify("todo", "le notifiche funzionano", "/", "test")}


# ---------- PWA (after the API routes) ----------

@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # served from the root so that it controls the whole app
    return FileResponse(config.WEB_DIR / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


if config.WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
