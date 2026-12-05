"""Merge a tre vie per righe: non perde mai righe aggiunte da una delle due parti."""
from collections import Counter


def merge(base, local, remote):
    """Unisce `local` e `remote` (liste di righe) partendo dall'antenato comune `base`."""
    base, local, remote = list(base), list(local), list(remote)
    if remote == base or remote == local:
        return local
    if local == base:
        return remote

    cb, cl, cr = Counter(base), Counter(local), Counter(remote)
    # righe che il remote ha tolto e che il locale ha ancora
    to_remove = (cb - cr) - (cb - cl)
    # righe che il remote ha aggiunto e che il locale non ha già aggiunto
    to_add = (cr - cb) - (cl - cb)

    result = []
    for line in local:
        if to_remove[line] > 0:
            to_remove[line] -= 1
            continue
        result.append(line)

    local_added = set(cl - cb)
    prev = None
    for line in remote:
        if to_add[line] > 0:
            to_add[line] -= 1
            if prev is None:
                pos = 0
            else:
                idx = _last_index(result, prev)
                if idx is None:
                    pos = len(result)
                else:
                    # dopo la riga che la precede, ma dopo le aggiunte locali che la seguono
                    pos = idx + 1
                    while pos < len(result) and result[pos] in local_added:
                        pos += 1
            result.insert(pos, line)
        prev = line
    return result


def _last_index(lines, value):
    for i in range(len(lines) - 1, -1, -1):
        if lines[i] == value:
            return i
    return None
