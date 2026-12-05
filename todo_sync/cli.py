"""Comando `todo`: todo list in un file di testo, sincronizzata via SSH."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, sync, todos
from .merge import merge

DEFAULT_REMOTE = "andre@pi-node"


# --- file locali -------------------------------------------------------------

def home():
    return Path(os.environ.get("TODO_HOME") or Path.home() / ".todo")


def read_lines(path):
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def write_lines(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(to_text(lines), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def to_text(lines):
    return "\n".join(lines) + "\n" if lines else ""


def config_path():
    return home() / "config.json"


def load_config():
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def get_remote():
    return os.environ.get("TODO_REMOTE") or load_config().get("remote") or DEFAULT_REMOTE


# --- sync --------------------------------------------------------------------

def do_sync(verbose=False, push=True):
    """Pull + merge a tre vie + push. Restituisce True se sincronizzato.

    Con push=False scarica e unisce soltanto (base.txt resta quella vecchia,
    così il merge successivo continua a funzionare)."""
    todo_file, base_file = home() / "todo.txt", home() / "base.txt"
    local, base = read_lines(todo_file), read_lines(base_file)
    remote = get_remote()

    remote_text = sync.pull(remote)
    if remote_text is None:
        print(f"offline ({remote} non raggiungibile): salvato in locale, "
              "sincronizzo alla prossima occasione", file=sys.stderr)
        return False

    remote_lines = remote_text.splitlines()
    merged = merge(base, local, remote_lines)
    if merged != local:
        write_lines(todo_file, merged)
    if not push and merged != remote_lines:
        return True
    if merged != remote_lines and not sync.push(remote, to_text(merged)):
        print(f"offline: push verso {remote} fallito, salvato in locale", file=sys.stderr)
        return False
    write_lines(base_file, merged)
    if verbose:
        print(f"sincronizzato con {remote}")
    return True


# --- editor ------------------------------------------------------------------

def editor_command():
    env = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if env:
        return shlex.split(env, posix=os.name != "nt")
    for name in ("nano", "vim", "vi"):
        if shutil.which(name):
            return [name]
    if os.name == "nt":
        return ["notepad"]
    sys.exit("nessun editor trovato: installa nano o imposta $EDITOR")


def open_editor(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    subprocess.call(editor_command() + [str(path)])


# --- comandi -----------------------------------------------------------------

def print_list(lines, show_all):
    items = todos.parse(lines)
    shown = [(n, done, text) for n, (_, done, text) in enumerate(items, 1)
             if show_all or not done]
    if not shown:
        print("niente da fare" if items else "lista vuota: todo add \"...\"")
        return
    width = len(str(len(items)))
    for n, done, text in shown:
        print(f"{n:>{width}}. [{'x' if done else ' '}] {text}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="todo", description="Todo list in un file di testo, sincronizzata via SSH.")
    p.add_argument("--no-sync", action="store_true", help="lavora solo in locale")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("ls", help="elenco dei todo")
    s.add_argument("-a", "--all", action="store_true", help="includi i completati")
    s = sub.add_parser("add", help="aggiungi un todo")
    s.add_argument("text", nargs="+")
    for name, h in (("done", "segna come fatto"), ("undo", "segna come da fare"), ("rm", "elimina")):
        sub.add_parser(name, help=h).add_argument("n", type=int, nargs="+")
    s = sub.add_parser("edit", help="modifica il testo di un todo")
    s.add_argument("n", type=int)
    s.add_argument("text", nargs="+")
    sub.add_parser("clear", help="elimina i completati")
    sub.add_parser("sync", help="sincronizza col Pi")
    sub.add_parser("cat", help="stampa il file")
    sub.add_parser("path", help="percorso del file locale")
    s = sub.add_parser("remote", help="mostra o imposta il remote (user@host)")
    s.add_argument("value", nargs="?")
    args = p.parse_args(argv)

    todo_file = home() / "todo.txt"
    syncing = not args.no_sync

    if args.cmd == "remote":
        if args.value:
            cfg = load_config()
            cfg["remote"] = args.value
            config_path().parent.mkdir(parents=True, exist_ok=True)
            config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print(get_remote())
        return 0
    if args.cmd == "path":
        print(todo_file)
        return 0
    if args.cmd == "sync":
        return 0 if do_sync(verbose=True) else 1

    if args.cmd is None:  # editor
        if syncing:
            do_sync()
        open_editor(todo_file)
        if syncing:
            do_sync()
        return 0

    if args.cmd in ("ls", "cat"):
        if syncing:
            do_sync()
        lines = read_lines(todo_file)
        if args.cmd == "cat":
            sys.stdout.write(to_text(lines))
        else:
            print_list(lines, args.all)
        return 0

    # comandi che modificano: prima scarico la versione aggiornata (così i numeri
    # corrispondono a quelli di `todo ls`), poi modifico e rimando sul Pi.
    online = syncing and do_sync(push=False)
    lines = read_lines(todo_file)
    try:
        if args.cmd == "add":
            lines = todos.add(lines, " ".join(args.text))
        elif args.cmd in ("done", "undo"):
            for n in args.n:
                lines = todos.set_done(lines, n, args.cmd == "done")
        elif args.cmd == "rm":
            # dal numero più alto, così gli altri numeri non si spostano
            for n in sorted(set(args.n), reverse=True):
                lines = todos.remove(lines, n)
        elif args.cmd == "edit":
            lines = todos.edit(lines, args.n, " ".join(args.text))
        elif args.cmd == "clear":
            lines = todos.clear(lines)
    except ValueError as e:
        print(f"errore: {e}", file=sys.stderr)
        return 1
    write_lines(todo_file, lines)
    if online:
        do_sync()
    print_list(read_lines(todo_file), show_all=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
