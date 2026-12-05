"""Pull/push del file todo sul Raspberry via il comando `ssh` di sistema."""
import os
import subprocess

REMOTE_FILE = os.environ.get("TODO_REMOTE_FILE") or "~/todo.txt"
SSH_OPTS = ["-o", "ConnectTimeout=5", "-o", "BatchMode=yes"]
TIMEOUT = 30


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


def pull(remote):
    """Testo del file remoto ('' se non esiste), oppure None se il Pi non è raggiungibile."""
    res = _ssh(remote, f"cat {REMOTE_FILE} 2>/dev/null; true")
    if res is None or res.returncode != 0:
        return None
    return res.stdout.decode("utf-8", errors="replace")


def push(remote, text):
    """Scrive il file sul Pi in modo atomico. True se riuscito."""
    cmd = f"cat > {REMOTE_FILE}.tmp && mv {REMOTE_FILE}.tmp {REMOTE_FILE}"
    res = _ssh(remote, cmd, data=text.encode("utf-8"))
    return res is not None and res.returncode == 0
