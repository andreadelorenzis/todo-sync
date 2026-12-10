"""Pull/push del file todo sul Raspberry via il comando `ssh` di sistema.

Sul server ci sono due file: la lista (`~/todo.txt`) e i timestamp delle righe
(`~/todo.txt.meta.json`). Viaggiano sempre insieme, in un unico flusso:
la prima riga è il JSON dei timestamp, il resto è la lista.

Il push è condizionato ("compare-and-swap"): il server accetta i nuovi file solo
se il suo contenuto è ancora quello scaricato dal pull (stessa impronta sha256).
Così due dispositivi che sincronizzano nello stesso istante non si sovrascrivono.
"""
import hashlib
import json
import os
import subprocess

REMOTE_FILE = os.environ.get("TODO_REMOTE_FILE") or "~/todo.txt"
META_FILE = REMOTE_FILE + ".meta.json"
LOCK_FILE = REMOTE_FILE + ".lock"
SSH_OPTS = ["-o", "ConnectTimeout=5", "-o", "BatchMode=yes"]
TIMEOUT = 30
CHANGED_EXIT = 3  # codice d'uscita del push se il server è cambiato nel frattempo

# Comando shell (eseguito sul server) che stampa: riga 1 = JSON dei timestamp
# ('{}' se non esiste), poi il contenuto della lista ('' se non esiste).
_DUMP = (f"m=$(cat {META_FILE} 2>/dev/null); [ -n \"$m\" ] || m='{{}}'; "
         f"printf '%s\\n' \"$m\"; cat {REMOTE_FILE} 2>/dev/null; true")


def _ssh(remote, command, data=None):
    try:
        return subprocess.run(
            ["ssh", *SSH_OPTS, remote, command],
            input=data,
            capture_output=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def parse_dump(raw):
    """Divide l'output di _DUMP in (testo della lista, dizionario dei timestamp)."""
    first, _, rest = raw.partition(b"\n")
    try:
        meta = json.loads(first.decode("utf-8"))
        if not isinstance(meta, dict):
            meta = {}
    except ValueError:
        meta = {}
    return rest.decode("utf-8", errors="replace"), meta


def pull(remote):
    """(testo, timestamp, impronta) dal server, oppure None se non raggiungibile.
    L'impronta va ripassata a push() per il controllo di concorrenza."""
    res = _ssh(remote, _DUMP)
    if res is None or res.returncode != 0:
        return None
    text, meta = parse_dump(res.stdout)
    return text, meta, hashlib.sha256(res.stdout).hexdigest()


def push(remote, text, meta, token):
    """Carica lista e timestamp. Restituisce "ok", "changed" (il server è cambiato
    dopo il pull: rifare la sync) oppure "error" (server non raggiungibile)."""
    cmd = (
        f"exec 9>>{LOCK_FILE}; command -v flock >/dev/null && flock 9; "
        f"cur=$( {{ {_DUMP}; }} | sha256sum | cut -d' ' -f1); "
        f"[ \"$cur\" = \"{token}\" ] || exit {CHANGED_EXIT}; "
        f"IFS= read -r meta; cat > {REMOTE_FILE}.tmp && "
        f"printf '%s\\n' \"$meta\" > {META_FILE}.tmp && "
        f"mv {META_FILE}.tmp {META_FILE} && mv {REMOTE_FILE}.tmp {REMOTE_FILE}"
    )
    # json.dumps senza indent produce una sola riga, solo caratteri ASCII
    data = (json.dumps(meta, sort_keys=True) + "\n" + text).encode("utf-8")
    res = _ssh(remote, cmd, data=data)
    if res is None:
        return "error"
    if res.returncode == 0:
        return "ok"
    return "changed" if res.returncode == CHANGED_EXIT else "error"
