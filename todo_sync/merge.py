"""Merge a tre vie per righe (stile diff3 di git) con risoluzione dei conflitti
in base all'ora della modifica ("vince la più recente").

- Le righe sono riconosciute allineando ciascuna versione con la base (difflib),
  quindi conta il contenuto, non il numero di riga.
- Le zone cambiate da una sola parte si applicano così come sono.
- Le zone cambiate da entrambe in modo diverso sono conflitti:
    * solo aggiunte da entrambe le parti      -> si tengono tutte (regola 1)
    * stesse dimensioni: si decide riga per riga, e su una riga cambiata da
      entrambe vince la modifica più recente (regola 2)
    * una parte ha cancellato, l'altra modificato -> vince la più recente
    * casi ambigui -> unione senza perdere niente (come la versione precedente)

I timestamp (regola 3) sono un dizionario per lato:
    {"lines": {testo_riga: secondi}, "deleted": {testo_riga: secondi}}
"lines" = quando quella riga è stata scritta, "deleted" = quando è stata cancellata.
"""
import time
from collections import Counter
from difflib import SequenceMatcher

DELETED_TTL = 60 * 24 * 3600  # le cancellazioni si ricordano per 60 giorni


# --- timestamp -----------------------------------------------------------------

def empty_meta():
    return {"lines": {}, "deleted": {}}


def stamp(meta, old, new, now=None):
    """Registra in `meta` le modifiche locali da `old` a `new` (liste di righe)."""
    now = time.time() if now is None else now
    meta = {"lines": dict(meta.get("lines", {})), "deleted": dict(meta.get("deleted", {}))}
    for line in Counter(new) - Counter(old):
        meta["lines"][line] = now
        meta["deleted"].pop(line, None)
    for line in Counter(old) - Counter(new):
        meta["deleted"][line] = now
    return meta


def combine_meta(a, b, lines, now=None):
    """Unisce i timestamp di due lati (per ogni riga il più recente) e tiene solo
    ciò che serve: le righe presenti in `lines` e le cancellazioni recenti."""
    now = time.time() if now is None else now
    present = set(lines)
    out = empty_meta()
    for key in ("lines", "deleted"):
        for side in (a, b):
            for text, t in side.get(key, {}).items():
                if t > out[key].get(text, 0):
                    out[key][text] = t
    out["lines"] = {k: v for k, v in out["lines"].items() if k in present}
    out["deleted"] = {k: v for k, v in out["deleted"].items()
                      if k not in present and now - v < DELETED_TTL}
    return out


def _t_line(meta, line):
    return meta.get("lines", {}).get(line, 0) if meta else 0


def _t_deleted(meta, lines):
    d = meta.get("deleted", {}) if meta else {}
    return max((d.get(x, 0) for x in lines), default=0)


def _newer(ta, a, tb, b):
    """True se vince il lato A. A parità di ora decide il testo, così il
    risultato non dipende da quale dispositivo fa il merge."""
    return (ta, a) >= (tb, b)


# --- merge ---------------------------------------------------------------------

def merge(base, local, remote, meta_local=None, meta_remote=None):
    """Unisce `local` e `remote` (liste di righe) partendo dalla base comune."""
    base, a, b = list(base), list(local), list(remote)
    if b == base or b == a:
        return a
    if a == base:
        return b
    ma, mb = meta_local or empty_meta(), meta_remote or empty_meta()

    result = []
    i0 = ja = jb = 0  # inizio della prossima zona instabile in base, a, b
    for i1, i2, ka, kb in _sync_regions(base, a, b):
        # zona instabile: base[i0:i1], a[ja:ka], b[jb:kb]
        result += _resolve(base[i0:i1], a[ja:ka], b[jb:kb], ma, mb)
        # zona stabile: uguale in tutte e tre le versioni
        result += base[i1:i2]
        i0, ja, jb = i2, ka + (i2 - i1), kb + (i2 - i1)
    return result


def _matches(base, other):
    """Per ogni riga della base, l'indice della riga corrispondente in `other`
    (o None se in `other` è stata tolta o cambiata)."""
    pos = [None] * len(base)
    sm = SequenceMatcher(None, base, other, autojunk=False)
    for i, j, n in sm.get_matching_blocks():
        for k in range(n):
            pos[i + k] = j + k
    return pos


def _sync_regions(base, a, b):
    """Zone in cui base, a e b coincidono riga per riga, come tuple
    (inizio_base, fine_base, inizio_a, inizio_b). L'ultima è vuota e
    segna la fine dei file."""
    pa, pb = _matches(base, a), _matches(base, b)
    regions = []
    i = 0
    while i < len(base):
        if pa[i] is None or pb[i] is None:
            i += 1
            continue
        start = i
        while (i + 1 < len(base) and pa[i + 1] == pa[i] + 1 and pb[i + 1] == pb[i] + 1):
            i += 1
        regions.append((start, i + 1, pa[start], pb[start]))
        i += 1
    regions.append((len(base), len(base), len(a), len(b)))
    return regions


def _resolve(o, a, b, ma, mb):
    """Risolve una zona instabile: `o` com'era nella base, `a` e `b` com'è ora
    sui due lati."""
    if a == b:
        return a                       # stessa modifica (o nessuna) da entrambi
    if a == o:
        return b                       # ha cambiato solo b
    if b == o:
        return a                       # ha cambiato solo a

    # da qui in poi: conflitto, entrambi hanno cambiato la stessa zona
    ta = max((_t_line(ma, x) for x in a), default=0)
    tb = max((_t_line(mb, x) for x in b), default=0)

    if not o:
        # regola 1: solo aggiunte da entrambe le parti -> si tengono tutte
        return _both_added(a, b, ta, tb)

    # una parte ha solo inserito righe (quelle della base sono ancora tutte lì):
    # le sue aggiunte vanno attorno alla modifica dell'altra parte.
    # Es. base [pane], A [pane integrale], B [latte, pane] -> [latte, pane integrale]
    ins_a, ins_b = _insertions(o, a), _insertions(o, b)
    if ins_a is not None and ins_b is not None:
        out = []
        for g in range(len(o) + 1):
            out += _both_added(ins_a[g], ins_b[g], ta, tb)
            if g < len(o):
                out.append(o[g])
        return out
    if ins_b is not None:
        return _around(ins_b, a, len(o))
    if ins_a is not None:
        return _around(ins_a, b, len(o))

    if len(o) == len(a) == len(b):
        # regola 2: si decide riga per riga
        out = []
        for x, y, z in zip(o, a, b):
            if y == z or z == x:
                out.append(y)
            elif y == x:
                out.append(z)
            else:
                out.append(y if _newer(_t_line(ma, y), y, _t_line(mb, z), z) else z)
        return out

    if not a or not b:
        # una parte ha cancellato la zona, l'altra l'ha modificata:
        # vince l'azione più recente
        if not a:
            return [] if _newer(_t_deleted(ma, o), [], tb, b) else b
        return a if _newer(ta, a, _t_deleted(mb, o), []) else []

    return _union(o, a, b)


def _both_added(a, b, ta, tb):
    """Righe aggiunte da entrambe le parti nello stesso punto: si tengono tutte,
    prima quelle fatte prima, senza ripetere quelle identiche."""
    first, second = (a, b) if _newer(tb, b, ta, a) else (b, a)
    return first + [x for x in second if x not in first]


def _insertions(o, x):
    """Se `x` è `o` con solo delle righe in più, restituisce le righe inserite in
    ogni "fessura" di `o` (una lista di len(o)+1 liste: prima della riga 0, tra
    la 0 e la 1, ..., dopo l'ultima). Altrimenti None."""
    gaps = [[] for _ in range(len(o) + 1)]
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, o, x, autojunk=False).get_opcodes():
        if tag == "insert":
            gaps[i1] += x[j1:j2]
        elif tag != "equal":
            return None
    return gaps


def _around(gaps, changed, n):
    """Mette le righe inserite (`gaps`, vedi _insertions) attorno a `changed`, la
    versione modificata dall'altra parte: prima, in mezzo (in fondo) e dopo."""
    middle = [line for g in gaps[1:n] for line in g]
    return gaps[0] + changed + middle + gaps[n]


def _union(base, local, remote):
    """Merge prudente per i casi ambigui: applica le cancellazioni di entrambi e
    tiene tutte le aggiunte (al massimo crea un doppione, non perde mai niente)."""
    cb, cl, cr = Counter(base), Counter(local), Counter(remote)
    to_remove = (cb - cr) - (cb - cl)
    to_add = (cr - cb) - (cl - cb)
    result = []
    for line in local:
        if to_remove[line] > 0:
            to_remove[line] -= 1
            continue
        result.append(line)
    for line in remote:
        if to_add[line] > 0:
            to_add[line] -= 1
            result.append(line)
    return result
