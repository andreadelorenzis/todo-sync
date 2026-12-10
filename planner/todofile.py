"""The todo file, owned by the server: `todo.txt` + `todo.txt.meta.json` (the line timestamps of the merge).

Read and written under one lock. The fingerprint (etag) is the sha256 of the timestamps and the text: a PUT is
accepted only if the file is still the one the client read (If-Match), the same compare-and-swap as the SSH transport.
The PWA and the planner change it with the same functions as the `todo` command (todos.py), and every change is
stamped in the timestamps, so the devices' three-way merge keeps working.
"""
import hashlib
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from todo_planner import todos
from todo_planner.merge import empty_meta, stamp

from . import config

_lock = threading.RLock()
HEADING_RE = re.compile(r"^\s*#+\s+(.+?)\s*#*\s*$")


def _meta_path(path: Path) -> Path:
    return path.with_name(path.name + ".meta.json")


def _write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(data, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def etag_of(text: str, meta: dict) -> str:
    return hashlib.sha256((json.dumps(meta, sort_keys=True) + "\n" + text).encode("utf-8")).hexdigest()


def read(path: Path | None = None) -> tuple[str, dict, str]:
    """(text, timestamps, etag)."""
    path = path or config.TODO_FILE
    with _lock:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        try:
            meta = json.loads(_meta_path(path).read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                meta = {}
        except (FileNotFoundError, ValueError):
            meta = {}
        return text, meta, etag_of(text, meta)


def write_if(text: str, meta: dict, if_match: str, path: Path | None = None) -> str | None:
    """Writes if the current etag is `if_match`. Returns the new etag, or None if the file changed meanwhile."""
    path = path or config.TODO_FILE
    with _lock:
        if read(path)[2] != if_match:
            return None
        _write(_meta_path(path), json.dumps(meta, sort_keys=True) + "\n")
        _write(path, text)
        return etag_of(text, meta)


def to_text(lines: list[str]) -> str:
    return "\n".join(lines) + "\n" if lines else ""


def change(fn, path: Path | None = None) -> tuple[list[str], str]:
    """Applies `fn(lines) -> lines` to the file and stamps the change. Returns (lines, etag)."""
    path = path or config.TODO_FILE
    with _lock:
        text, meta, etag = read(path)
        before = text.splitlines()
        after = fn(before)
        if after == before:
            return before, etag
        new_meta = stamp(meta or empty_meta(), before, after)
        return after, write_if(to_text(after), new_meta, etag, path)


def items(lines: list[str], meta: dict | None = None, estimates: dict | None = None, today=None) -> list[dict]:
    """The todos for the API: n (1-based, as in `todo ls -a`), done, text; with `meta` also the section (the last
    `#` heading above it in the file), the estimate in minutes and whether it was done today."""
    out = []
    section, parsed = "", {i: (d, t) for i, d, t in todos.parse(lines)}
    n = 0
    for i, line in enumerate(lines):
        h = HEADING_RE.match(line)
        if h:
            section = h.group(1).strip()
        if i not in parsed:
            continue
        n += 1
        done, text = parsed[i]
        item = {"n": n, "done": done, "text": text}
        if meta is not None:
            item["section"] = section
            if estimates and text in estimates:
                item["est_min"] = estimates[text]
            t = (meta.get("lines") or {}).get(line)
            item["done_today"] = bool(done and today and isinstance(t, (int, float))
                                      and datetime.fromtimestamp(t, config.LOCAL_TZ).date() == today)
        out.append(item)
    return out


def find(lines: list[str], n: int, text: str | None) -> int:
    """Number of todo n, checked against the text the client saw: if the list changed meanwhile the todo is looked up
    by its text (like `todo done` after a sync). ValueError if it is not there."""
    parsed = todos.parse(lines)
    if text is None or (1 <= n <= len(parsed) and parsed[n - 1][2] == text):
        if not 1 <= n <= len(parsed):
            raise ValueError(f"nessun todo numero {n}")
        return n
    for i, (_, _, t) in enumerate(parsed, 1):
        if t == text:
            return i
    raise ValueError(f"il todo «{text}» non c'è più")
