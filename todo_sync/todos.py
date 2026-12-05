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
