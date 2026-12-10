"""Parsing e modifica delle righe todo nel formato `- [ ] testo` / `- [x] testo`."""
import re

TODO_RE = re.compile(r"^(\s*[-*] )\[( |x|X)\] ?(.*)$")


def parse(lines):
    """Lista di (indice_riga, done, testo) per le sole righe todo, in ordine di file."""
    items = []
    for i, line in enumerate(lines):
        m = TODO_RE.match(line)
        if m:
            items.append((i, m.group(2) != " ", m.group(3)))
    return items


def resolve(view, lines, n):
    """Converte il numero N della lista mostrata (`view`) nel numero dello stesso
    todo nel file attuale (`lines`), che nel frattempo può essere cambiato per una
    sincronizzazione. Il todo è riconosciuto dal testo (stato [ ]/[x] ignorato)."""
    shown = parse(view)
    if not 1 <= n <= len(shown):
        raise ValueError(f"nessun todo numero {n} (ce ne sono {len(shown)})")
    text = shown[n - 1][2]
    rank = sum(1 for _, _, t in shown[:n - 1] if t == text)  # gestisce i doppioni
    matches = [i for i, (_, _, t) in enumerate(parse(lines), 1) if t == text]
    if not matches:
        raise ValueError(f"il todo {n} ({text!r}) non c'è più: rilancia `todo ls`")
    return matches[min(rank, len(matches) - 1)]


def _line_index(lines, n):
    items = parse(lines)
    if not 1 <= n <= len(items):
        raise ValueError(f"nessun todo numero {n} (ce ne sono {len(items)})")
    return items[n - 1]


def _set(lines, i, done, text):
    m = TODO_RE.match(lines[i])
    prefix = m.group(1) if m else "- "
    lines = list(lines)
    lines[i] = f"{prefix}[{'x' if done else ' '}] {text}"
    return lines


def add(lines, text):
    return list(lines) + [f"- [ ] {text}"]


def set_done(lines, n, done=True):
    i, _, text = _line_index(lines, n)
    return _set(lines, i, done, text)


def edit(lines, n, text):
    i, done, _ = _line_index(lines, n)
    return _set(lines, i, done, text)


def remove(lines, n):
    i, _, _ = _line_index(lines, n)
    return lines[:i] + lines[i + 1:]


def clear(lines):
    done_idx = {i for i, done, _ in parse(lines) if done}
    return [line for i, line in enumerate(lines) if i not in done_idx]
