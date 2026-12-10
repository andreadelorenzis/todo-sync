"""HTTP API of todo-planner (FastAPI). Every /api route needs `Authorization: Bearer <TODO_TOKEN>`.

Todo file, for the `todo` command:
  GET /api/todo                       {"text", "meta", "etag"} (also in the ETag header)
  PUT /api/todo  If-Match: <etag>     {"text", "meta"} -> {"etag"}; 409 if the file changed after the GET
Single todos, for the PWA and the planner (n as in `todo ls -a`, `text` = the text the client saw):
  GET    /api/todos                   [{"n", "done", "text"}]
  POST   /api/todos                   {"text"}
  PATCH  /api/todos/{n}               {"text", "done"?, "new_text"?}
  DELETE /api/todos/{n}?text=...
"""
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from todo_planner import todos

from . import config, todofile

app = FastAPI(title="todo-planner", docs_url=None, redoc_url=None)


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
    response.headers["ETag"] = f'"{etag}"'
    return {"etag": etag}


# ---------- single todos (PWA, planner) ----------

class AddIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class EditIn(BaseModel):
    text: str                         # the text the client saw, to find the todo if the list changed
    done: bool | None = None
    new_text: str | None = Field(None, min_length=1, max_length=500)


def _list(lines: list[str]) -> dict:
    return {"todos": todofile.items(lines)}


@app.get("/api/todos", dependencies=auth)
def list_todos():
    return _list(todofile.read()[0].splitlines())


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
