"""Comando `todo`: todo list in un file di testo, sincronizzata via SSH.

Ogni comando lavora solo sul file locale e risponde subito; la sincronizzazione
col server parte in un processo separato in background.
"""
import argparse
import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, sync, todos
from .merge import combine_meta, empty_meta, merge, stamp

DEFAULT_REMOTE = "andre@pi-node"
# secondi dopo i quali un lock è considerato abbandonato (una sync dura al massimo
# ~60s: pull + push con timeout di 30s ciascuno)
STALE_LOCK = 90


# --- file locali -------------------------------------------------------------

def home():
    return Path(os.environ.get("TODO_HOME") or Path.home() / ".todo")


def todo_path():
    return home() / "todo.txt"


def read_lines(path):
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def write_lines(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(to_text(lines), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def to_text(lines):
    return "\n".join(lines) + "\n" if lines else ""


def config_path():
    return home() / "config.json"


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def get_remote():
    return os.environ.get("TODO_REMOTE") or load_json(config_path()).get("remote") or DEFAULT_REMOTE


def meta_path():
    """Timestamp delle righe (quando è stata scritta / cancellata ciascuna)."""
    return home() / "meta.json"


def load_meta():
    meta = load_json(meta_path())
    return meta if meta else empty_meta()


def save_meta(meta):
    path = meta_path()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(meta, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


# --- lock (senza dipendenze, funziona ovunque) --------------------------------

def try_lock(path):
    """Crea il file di lock in modo esclusivo. True se ottenuto."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > STALE_LOCK:
                    path.unlink()
                    continue
            except FileNotFoundError:
                continue
            return False
    return False


def unlock(path):
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


@contextlib.contextmanager
def local_lock():
    """Lock breve attorno a ogni lettura-modifica-scrittura del file locale."""
    path = home() / "local.lock"
    deadline = time.time() + 5
    while not try_lock(path):
        if time.time() > deadline:
            unlock(path)  # lock rimasto da un processo morto
        time.sleep(0.02)
    try:
        yield
    finally:
        unlock(path)


# --- sync --------------------------------------------------------------------

def write_status(ok, message):
    path = home() / "status.json"
    data = {"ok": ok, "message": message, "time": time.time()}
    with contextlib.suppress(OSError):
        path.write_text(json.dumps(data), encoding="utf-8")


SYNC_ATTEMPTS = 3


def do_sync():
    """Pull + merge a tre vie + push condizionato. Restituisce (ok, messaggio).
    Se un altro dispositivo ha cambiato il server tra il pull e il push, il push
    viene rifiutato e si ricomincia (fino a SYNC_ATTEMPTS volte)."""
    todo_file, base_file = todo_path(), home() / "base.txt"
    remote = get_remote()

    for _ in range(SYNC_ATTEMPTS):
        pulled = sync.pull(remote)  # lento: fuori dal lock
        if pulled is None:
            return False, f"{remote} non raggiungibile"
        remote_text, remote_meta, token = pulled
        remote_lines = remote_text.splitlines()

        with local_lock():
            local_meta = load_meta()
            merged = merge(read_lines(base_file), read_lines(todo_file), remote_lines,
                           local_meta, remote_meta)
            meta = combine_meta(local_meta, remote_meta, merged)
            write_lines(todo_file, merged)
            save_meta(meta)

        if merged == remote_lines and meta == remote_meta:
            result = "ok"  # il server ha già esattamente questo
        else:
            result = sync.push(remote, to_text(merged), meta, token)
        if result == "ok":
            # `merged` ora è ciò che c'è sul server: è il nuovo antenato comune
            write_lines(base_file, merged)
            return True, f"sincronizzato con {remote}"
        if result == "error":
            return False, f"invio a {remote} non riuscito"
        # "changed": qualcun altro ha appena sincronizzato, riprovo col suo contenuto
    return False, f"{remote} cambiava di continuo, riprovo più tardi"


def sync_worker():
    """Eseguito in background. Un solo worker alla volta; le richieste arrivate
    nel frattempo vengono raccolte in `pending` e soddisfatte con un altro giro."""
    lock, pending = home() / "sync.lock", home() / "sync.pending"
    while True:
        if not try_lock(lock):
            return  # c'è già un worker: vedrà il flag pending
        try:
            while True:
                unlock(pending)
                ok, msg = do_sync()
                write_status(ok, msg)
                if not ok or not pending.exists():
                    break
        finally:
            unlock(lock)
        if not pending.exists():
            return


def start_background_sync():
    """Avvia la sincronizzazione in un processo separato e ritorna subito."""
    home().mkdir(parents=True, exist_ok=True)
    (home() / "sync.pending").touch()
    cmd = [sys.executable, "-m", "todo_planner.cli", "_sync-worker"]
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, close_fds=True)
    if os.name != "nt":
        kwargs["start_new_session"] = True
        with contextlib.suppress(OSError):
            subprocess.Popen(cmd, **kwargs)
        return
    base_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    # CREATE_BREAKAWAY_FROM_JOB: il worker non muore se il terminale che ha lanciato
    # `todo` chiude il suo job; se il job non lo consente, riprovo senza.
    for flags in (base_flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, base_flags):
        try:
            subprocess.Popen(cmd, creationflags=flags, **kwargs)
            return
        except OSError:
            continue


def status_warning():
    st = load_json(home() / "status.json")
    if st and not st.get("ok"):
        return f"(non sincronizzato: {st.get('message')}; riprovo in automatico)"
    return None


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


def edit_in_editor():
    """Modifica una copia del file; all'uscita la unisce al file locale, che nel
    frattempo potrebbe essere stato aggiornato dalla sync in background."""
    with local_lock():
        snapshot = read_lines(todo_path())
    copy = home() / "todo.edit.txt"
    write_lines(copy, snapshot)
    subprocess.call(editor_command() + [str(copy)])
    edited = read_lines(copy)
    copy.unlink(missing_ok=True)
    if edited == snapshot:
        return False
    with local_lock():
        meta = stamp(load_meta(), snapshot, edited)
        current = read_lines(todo_path())
        write_lines(todo_path(), merge(snapshot, edited, current, meta, meta))
        save_meta(meta)
    return True


# --- comandi -----------------------------------------------------------------

def view_path():
    """Copia della lista com'era l'ultima volta che è stata mostrata: i numeri
    passati a done/undo/edit/rm si riferiscono a questa."""
    return home() / "view.txt"


def print_list(lines, show_all):
    with contextlib.suppress(OSError):
        write_lines(view_path(), lines)
    items = todos.parse(lines)
    shown = [(n, done, text) for n, (_, done, text) in enumerate(items, 1)
             if show_all or not done]
    if not shown:
        print("niente da fare" if items else "lista vuota: todo add \"...\"")
    else:
        width = len(str(len(items)))
        for n, done, text in shown:
            print(f"{n:>{width}}. [{'x' if done else ' '}] {text}")
    warning = status_warning()
    if warning:
        print(warning, file=sys.stderr)


def build_parser():
    p = argparse.ArgumentParser(prog="todo", description="Todo list in un file di testo, sincronizzata via SSH.")
    p.add_argument("--no-sync", action="store_true", help="non sincronizzare")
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
    sub.add_parser("sync", help="sincronizza ora col server e mostra l'esito")
    sub.add_parser("cat", help="stampa il file")
    sub.add_parser("path", help="percorso del file locale")
    s = sub.add_parser("remote", help="mostra o imposta il remote (user@host)")
    s.add_argument("value", nargs="?")
    sub.add_parser("_sync-worker")  # interno: sync in background
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    syncing = not args.no_sync

    if args.cmd == "_sync-worker":
        sync_worker()
        return 0
    if args.cmd == "remote":
        if args.value:
            cfg = load_json(config_path())
            cfg["remote"] = args.value
            config_path().parent.mkdir(parents=True, exist_ok=True)
            config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print(get_remote())
        return 0
    if args.cmd == "path":
        print(todo_path())
        return 0
    if args.cmd == "sync":  # unico comando che aspetta il server
        ok, msg = do_sync()
        write_status(ok, msg)
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if syncing and not (home() / "base.txt").exists() and not (home() / "status.json").exists():
        # primo utilizzo su questo dispositivo: aspetto il server una sola volta,
        # così non si parte da una lista vuota (se è offline non ci riprovo)
        ok, msg = do_sync()
        write_status(ok, msg)

    if args.cmd is None:
        edit_in_editor()
        if syncing:
            start_background_sync()
        return 0

    if args.cmd in ("ls", "cat"):
        lines = read_lines(todo_path())
        if args.cmd == "cat":
            sys.stdout.write(to_text(lines))
        else:
            print_list(lines, args.all)
        if syncing:
            start_background_sync()  # la prossima volta la lista sarà aggiornata
        return 0

    # comandi che modificano: subito sul file locale, che è quello mostrato da `todo ls`
    with local_lock():
        lines = read_lines(todo_path())
        before = lines
        view = read_lines(view_path()) if view_path().exists() else lines

        def cur(n):
            return todos.resolve(view, lines, n)

        try:
            if args.cmd == "add":
                lines = todos.add(lines, " ".join(args.text))
            elif args.cmd in ("done", "undo"):
                for n in args.n:
                    lines = todos.set_done(lines, cur(n), args.cmd == "done")
            elif args.cmd == "rm":
                # risolvo tutti i numeri prima, poi elimino dal più alto
                for n in sorted({cur(n) for n in args.n}, reverse=True):
                    lines = todos.remove(lines, n)
            elif args.cmd == "edit":
                lines = todos.edit(lines, cur(args.n), " ".join(args.text))
            elif args.cmd == "clear":
                lines = todos.clear(lines)
        except ValueError as e:
            print(f"errore: {e}", file=sys.stderr)
            return 1
        write_lines(todo_path(), lines)
        save_meta(stamp(load_meta(), before, lines))
    print_list(lines, show_all=False)
    if syncing:
        start_background_sync()
    return 0


if __name__ == "__main__":
    sys.exit(main())
