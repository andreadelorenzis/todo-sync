"""Server API (todo file with If-Match, single todos) and the `todo` command over real HTTP."""
import io
import os
import socket
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from planner import config, server, todofile  # noqa: E402
from todo_planner import cli, remote_http  # noqa: E402

TOKEN = "secret"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TODO_FILE", tmp_path / "todo.txt")
    monkeypatch.setattr(config, "ACCESS_TOKEN", TOKEN)
    c = TestClient(server.app)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    return c


def test_token_is_required(api):
    assert api.get("/api/todo", headers={"Authorization": "Bearer no"}).status_code == 401
    assert api.get("/api/health").status_code == 200


def test_put_needs_the_current_etag(api):
    g = api.get("/api/todo").json()
    assert g == {"text": "", "meta": {}, "etag": todofile.etag_of("", {})}
    assert api.put("/api/todo", json={"text": "- [ ] a\n", "meta": {}}).status_code == 428
    r = api.put("/api/todo", json={"text": "- [ ] a\n", "meta": {"lines": {}}}, headers={"If-Match": f'"{g["etag"]}"'})
    assert r.status_code == 200
    # a second writer with the old etag is refused
    stale = api.put("/api/todo", json={"text": "- [ ] b\n", "meta": {}}, headers={"If-Match": g["etag"]})
    assert stale.status_code == 409
    assert api.get("/api/todo").json()["text"] == "- [ ] a\n"


def test_single_todo_operations_stamp_the_timestamps(api):
    api.post("/api/todos", json={"text": "  scrivi   CV "})
    api.post("/api/todos", json={"text": "LeetCode 217"})
    r = api.patch("/api/todos/1", json={"text": "scrivi CV", "done": True}).json()
    assert [(t["n"], t["done"], t["text"]) for t in r["todos"]] == [(1, True, "scrivi CV"), (2, False, "LeetCode 217")]
    assert r["todos"][0]["done_today"] is True and r["todos"][1]["done_today"] is False
    meta = api.get("/api/todo").json()["meta"]
    assert "- [x] scrivi CV" in meta["lines"] and "- [ ] scrivi CV" in meta["deleted"]
    # the list changed meanwhile: the todo is found by its text
    r = api.delete("/api/todos/1", params={"text": "LeetCode 217"}).json()
    assert [t["text"] for t in r["todos"]] == ["scrivi CV"]
    assert api.patch("/api/todos/1", json={"text": "non c'è", "done": True}).status_code == 404
    r = api.patch("/api/todos/1", json={"text": "scrivi CV", "new_text": "scrivi il CV"}).json()
    assert (r["todos"][0]["done"], r["todos"][0]["text"]) == (True, "scrivi il CV")


# ---------- the `todo` command against a real server ----------

@pytest.fixture()
def live(tmp_path, monkeypatch):
    uvicorn = pytest.importorskip("uvicorn")
    monkeypatch.setattr(config, "TODO_FILE", tmp_path / "srv" / "todo.txt")
    monkeypatch.setattr(config, "ACCESS_TOKEN", TOKEN)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.02)
    monkeypatch.setattr(cli, "start_background_sync", cli.sync_worker)
    yield f"http://127.0.0.1:{port}", tmp_path
    srv.should_exit = True
    t.join(5)


def run_on(base, device, *argv):
    env = {"TODO_HOME": str(base[1] / device), "TODO_REMOTE": base[0], "TODO_TOKEN": TOKEN}
    out = io.StringIO()
    with mock.patch.dict(os.environ, env), redirect_stdout(out), redirect_stderr(io.StringIO()):
        cli.main(list(argv))
    return out.getvalue()


def test_two_devices_sync_over_http(live):
    run_on(live, "pc", "add", "comprare il latte")
    run_on(live, "phone", "add", "chiamare Marco")
    run_on(live, "pc", "sync")
    out = run_on(live, "phone", "ls")
    assert "comprare il latte" in out and "chiamare Marco" in out
    assert "chiamare Marco" in todofile.read()[0]


def test_concurrent_put_gets_409_and_the_sync_merges_again(live):
    run_on(live, "pc", "--no-sync", "add", "uno")
    real_push = remote_http.Http.push
    calls = []

    def push(self, remote, text, meta, token):
        if not calls:      # another device writes between our GET and our PUT
            calls.append(1)
            todofile.change(lambda ls: ls + ["- [ ] dalla PWA"])
        res = real_push(self, remote, text, meta, token)
        calls.append(res)
        return res

    with mock.patch.object(remote_http.Http, "push", push):
        assert "sincronizzato" in run_on(live, "pc", "sync")
    assert calls[1:] == ["changed", "ok"]
    text = todofile.read()[0]
    assert "- [ ] uno" in text and "- [ ] dalla PWA" in text


def test_wrong_token_is_reported(live):
    env = {"TODO_HOME": str(live[1] / "x"), "TODO_REMOTE": live[0], "TODO_TOKEN": "bad"}
    with mock.patch.dict(os.environ, env):
        ok, msg = cli.do_sync()
    assert not ok and "token non valido" in msg


def test_token_starting_with_a_dash(tmp_path):
    with mock.patch.dict(os.environ, {"TODO_HOME": str(tmp_path)}), redirect_stdout(io.StringIO()):
        cli.main(["token", "-abc123"])
    assert cli.load_json(tmp_path / "config.json")["token"] == "-abc123"


def test_todo_plan_and_now_over_http(live):
    run_on(live, "pc", "add", "Mail al relatore")
    out = run_on(live, "pc", "plan", "--rifai")
    assert "[!] [ ] Mail al relatore" in out
    out = run_on(live, "pc", "now")
    assert "Mail al relatore" in out and "primo passo:" in out


def test_todos_have_sections_and_estimates(api):
    g = api.get("/api/todo").json()
    text = "# Carriera\n- [ ] CV\nnota\n## Casa ##\n- [ ] lavatrice\n"
    api.put("/api/todo", json={"text": text, "meta": {}}, headers={"If-Match": g["etag"]})
    from planner import store
    store.remember_estimates({"CV": 45})
    t = api.get("/api/todos").json()["todos"]
    assert [(x["section"], x["text"], x.get("est_min")) for x in t] == [("Carriera", "CV", 45), ("Casa", "lavatrice", None)]
