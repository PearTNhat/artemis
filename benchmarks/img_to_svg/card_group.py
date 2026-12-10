"""Group a thumbnail with the controls on it and the text under it into one card.

Product / dish / video grids put a picture, a button on the picture (add, like, more) and a price + name under it.
The SVG lists those as separate elements sorted by kind, so the model has to match a "+" with a name by x position
alone and often takes the neighbouring card's button (the "+" of one card sits at the left edge of the next one).
Here each numbered thumbnail that sits in a row of similar thumbnails becomes
<g data-kind="card"> image, elements on it, elements stacked under it (top to bottom) </g>.
Only the order and nesting change: data-i, boxes and tap boxes stay the same.

Pure geometry, nothing tied to an app:
- thumbnail: data-kind="image" with data-i, at most half the screen wide and 30% of its height, and at least one
  other thumbnail of similar size on the same row (a grid / carousel, not a lone picture);
- member: a one-line element whose box lies inside the thumbnail, or below it (starting within 0.6 x its height of
  its bottom edge) and inside its column; stops at the next thumbnail below;
- a card needs at least one member besides the image, and every element belongs to at most one card.
"""
from __future__ import annotations

from overlays import element_box


def _one_line(s: str) -> bool:
    if s.startswith("<g"):
        return s.endswith("</g>")
    return s.startswith("<") and not s.startswith("</") and (s.endswith("/>") or s.endswith(">") and "</" in s)


def _thumbs(lines, W, H):
    out = []
    for n, ln in enumerate(lines):
        s = ln.strip()
        if 'data-kind="image"' in s[:60] and ' data-i="' in s and _one_line(s):
            b = element_box(s)
            if b and (b[2] - b[0]) <= 0.5 * W and (b[3] - b[1]) <= 0.3 * H:
                out.append((n, b))
    keep = []
    for n, b in out:
        w, h = b[2] - b[0], b[3] - b[1]
        for m, c in out:
            if m == n:
                continue
            cw, ch = c[2] - c[0], c[3] - c[1]
            same_row = abs((b[1] + b[3]) - (c[1] + c[3])) / 2 < 0.25 * h
            similar = 0.7 * w <= cw <= 1.43 * w and 0.7 * h <= ch <= 1.43 * h
            if same_row and similar:
                keep.append((n, b))
                break
    return keep


def group_cards(svg: str, W: int, H: int) -> tuple[str, list]:
    """Returns (svg, log) where log = [{"image": data-i, "members": [data-i or label, ...]}]."""
    lines = svg.splitlines()
    thumbs = _thumbs(lines, W, H)
    if not thumbs:
        return svg, []
    thumb_rows = {n for n, _ in thumbs}
    boxes = {}
    for n, ln in enumerate(lines):
        s = ln.strip()
        if n in thumb_rows or not _one_line(s) or s.startswith("<svg") or s.startswith("<style"):
            continue
        if 'data-kind="nav-bar"' in s or 'data-kind="scrim"' in s:
            continue
        b = element_box(s)
        if b:
            boxes[n] = b
    taken: set[int] = set()
    cards = []
    for n, ib in sorted(thumbs, key=lambda t: (t[1][1], t[1][0])):
        w, h = ib[2] - ib[0], ib[3] - ib[1]
        tol = 0.04 * w
        below = [c[1] for _, c in thumbs if c[1] >= ib[3] - tol and c[0] < ib[2] and c[2] > ib[0]]
        floor = min([ib[3] + 0.6 * h] + below)
        mem = []
        for m, b in boxes.items():
            if m in taken or b[0] < ib[0] - tol or b[2] > ib[2] + tol:
                continue
            inside = b[1] >= ib[1] - tol and b[3] <= ib[3] + tol
            under = ib[3] - tol <= b[1] < floor
            if inside or under:
                mem.append(m)
        if not mem:
            continue
        taken.update(mem)
        cards.append((n, mem))
    if not cards:
        return svg, []
    moved = {m for _, mem in cards for m in mem}
    # write the cards in reading order (rows top to bottom, left to right inside a row) so "the third item" is the
    # third card: the slots are where the thumbnails were, filled in reading order
    tb = dict(thumbs)
    reading = sorted(cards, key=lambda c: (tb[c[0]][1], tb[c[0]][0]))
    rows: list[list] = []
    for c in reading:
        b = tb[c[0]]
        if rows and abs(tb[rows[-1][0][0]][1] - b[1]) < 0.25 * (b[3] - b[1]):
            rows[-1].append(c)
        else:
            rows.append([c])
    reading = [c for row in rows for c in sorted(row, key=lambda c: tb[c[0]][0])]
    slots = sorted(n for n, _ in cards)
    start = {slot: c for slot, c in zip(slots, reading)}
    out, log = [], []
    for n, ln in enumerate(lines):
        if n in moved or (n in tb and n not in start and n in dict(cards)):
            continue
        if n in start:
            img_n, mem = start[n]
            ln = lines[img_n]
            mem = sorted(mem, key=lambda m: (boxes[m][1], boxes[m][0]))
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(f'{indent}<g data-kind="card">')
            out.append(ln)
            out.extend(lines[m] for m in mem)
            out.append(f"{indent}</g>")
            log.append(dict(image=_idx(ln), members=[_idx(lines[m]) for m in mem]))
        else:
            out.append(ln)
    return "\n".join(out), log


def _idx(line: str) -> str:
    import re
    m = re.search(r' data-i="(\d+)"', line)
    if m:
        return m.group(1)
    return re.sub(r"<[^>]+>", "", line).strip()[:24] or line.strip()[:24]
