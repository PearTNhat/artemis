"""Text printed on a thumbnail is part of the picture, not a separate thing to tap.

OCR reads the words printed on product / variant / poster thumbnails ("Phone 11-17", "17Pro", "Promax") and every
line got its own data-i, next to the data-i of the image itself: 3-4 numbers for one tile, all of which tap the same
place. Here a <text> line that lies wholly inside a numbered thumbnail loses its data-i (and its tap box); it stays
drawn so the model still reads what the tile shows.

Only thumbnails (at most half the screen wide and 30% of its height): text over a wide banner or a full-screen
picture can be a control of its own. Only plain <text> lines of 3+ characters: labelled buttons are blocks and are
untouched, and a 1-2 character "text" is usually an icon read as a glyph (the + of an add button read as "1") that
has no other number.
Pure geometry on the SVG lines, nothing tied to an app.
"""
from __future__ import annotations

import re

from .overlays import element_box

_I = re.compile(r' data-i="(\d+)"')


def _inside(inner, outer, tol: float) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def unnumber_image_text(svg: str, tap: dict, W: int, H: int) -> tuple[str, dict, list]:
    """Returns (svg, tap, log) where log = [{"text": i, "image": j, "label": ...}]."""
    lines = svg.splitlines()
    thumbs = []
    for ln in lines:
        s = ln.strip()
        m = _I.search(s)
        if m and 'data-kind="image"' in s[:60]:
            b = element_box(s)
            if b and (b[2] - b[0]) <= 0.5 * W and (b[3] - b[1]) <= 0.3 * H:
                thumbs.append((m.group(1), b))
    if not thumbs:
        return svg, tap, []
    tap, log = dict(tap), []
    for n, ln in enumerate(lines):
        s = ln.strip()
        if not s.startswith("<text"):
            continue
        m = _I.search(s)
        b = element_box(s) if m else None
        # 1-2 characters: a glyph read as text (the "+" of an add button read as "1"), often the only element of
        # that control: keep its number
        if not b or len(re.sub(r"<[^>]+>", "", s).strip()) <= 2:
            continue
        for j, ib in thumbs:
            tol = 0.03 * max(ib[2] - ib[0], ib[3] - ib[1])
            if _inside(b, ib, tol):
                lines[n] = ln.replace(m.group(0), "", 1)
                tap.pop(m.group(1), None)
                log.append(dict(text=m.group(1), image=j, label=re.sub(r"<[^>]+>", "", s)[:40]))
                break
    return "\n".join(lines), tap, log
