# Splits long input into parts small enough for one request each (jobs.py). Parts break at natural
# boundaries: paragraphs (and PDF pages, which extract.py separates with blank lines), then lines,
# and only then mid-line at a space. A table's parts each start with its header row, so every
# part can be read on its own. Each part says where it's from: "[From notes.pdf]" or
# "[From sales.csv, rows 201-400]".
import math

from app.services.extract import Source


def split(sources: list[Source], size: int) -> list[str]:
    parts: list[str] = []
    for source in sources:
        if source.kind == "table":
            parts += _table_parts(source, size)
        else:
            parts += [f"[From {source.name}]\n{p}" for p in _pack(_pieces(source.text, size), _target(source.text, size))]
    return parts


def count(sources: list[Source], size: int) -> int:
    return len(split(sources, size))


def _target(text: str, size: int) -> int:
    """Evens the parts out (a 13K text becomes two ~6.5K parts, not 12K + 1K), never above size."""
    n = max(1, math.ceil(len(text) / size))
    return min(size, math.ceil(len(text) / n * 1.1))


def _pieces(text: str, size: int) -> list[str]:
    """Paragraphs, with any longer than size broken into lines, then into pieces at spaces."""
    out = []
    for para in (p.strip() for p in text.split("\n\n")):
        if not para:
            continue
        if len(para) <= size:
            out.append(para)
            continue
        for line in para.split("\n"):
            while len(line) > size:
                cut = line.rfind(" ", 0, size)
                cut = cut if cut > size // 2 else size
                out.append(line[:cut])
                line = line[cut:].lstrip()
            if line:
                out.append(line)
    return out


def _pack(pieces: list[str], target: int) -> list[str]:
    parts, current, used = [], [], 0
    for piece in pieces:
        if current and used + len(piece) + 2 > target:
            parts.append("\n\n".join(current))
            current, used = [], 0
        current.append(piece)
        used += len(piece) + 2
    if current:
        parts.append("\n\n".join(current))
    return parts


def _table_parts(source: Source, size: int) -> list[str]:
    header, *rows = source.text.split("\n")
    if not rows:
        return [f"[From {source.name}]\n{header}"]
    room = max(size - len(header) - 100, size // 2)
    target = _target("\n".join(rows), room)
    parts, start, current, used = [], 1, [], 0

    def flush(end: int):
        # Row numbers count data rows, so "rows 1-200" is the first 200 under the header
        label = f"[From {source.name}, rows {start}-{end} of {len(rows)}]"
        parts.append(f"{label}\n{header}\n" + "\n".join(current))

    for number, row in enumerate(rows, 1):
        row = row if len(row) <= room else row[:room] + " …[cut]"
        if current and used + len(row) + 1 > target:
            flush(number - 1)
            start, current, used = number, [], 0
        current.append(row)
        used += len(row) + 1
    flush(len(rows))
    return parts
