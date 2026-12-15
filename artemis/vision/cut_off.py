"""Elements sliced by a pinned bar (L-165): a row half hidden under a sticky bottom bar (the "Add to basket" bar)
or under a sticky header is not tappable where it is drawn: a tap at its visible part lands on the bar. Such an
element loses its data-i and gets data-state="cut-off", so the AI scrolls it into view before tapping.

Found from the screenshot only, the same way for every app:
  * the bars: a wide element (>= 80% of the width) pinned in the bottom 30% of the screen, whose bar has a
    full-width horizontal edge (a shadow or a border line) above it; and a full-width header block in the top 30%,
    whose bottom is its edge;
  * an element is sliced when its box reaches the edge with ink in the rows right at the edge, and what is left
    is clearly shorter than a whole one (text: < 75% of the screen's usual line height; icon / control: < 75% of
    its width, since those are square).
"""
from __future__ import annotations

from typing import Any

import numpy as np


def _gray(img: np.ndarray) -> np.ndarray:
    return img.mean(axis=2) if img.ndim == 3 else img.astype(float)


def _edge_rows(g: np.ndarray, y_from: int, y_to: int, margins: tuple[int, int] | None = None) -> list[int]:
    """Rows where the page changes the same way across (almost) the whole width: a bar's shadow or border.
    ``margins`` = (left, right) x of the pinned button: the edge must also run through the page margins beside
    it (the button's own top edge does not)."""
    H, W = g.shape
    x1, x2 = int(0.02 * W), int(0.98 * W)
    out = []
    for y in range(max(2, y_from), min(H - 3, y_to)):
        d = g[y + 2] - g[y - 1]
        for sign in (1, -1):
            if np.mean(sign * d[x1:x2] >= 4) < 0.75:
                continue
            if margins:
                side = np.concatenate([d[:max(1, margins[0])], d[min(W - 1, margins[1]):]])
                if side.size and np.mean(sign * side >= 3) < 0.6:
                    continue
            out.append(y)
            break
    return out


def bar_edges(img: np.ndarray, elements: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """(y, side) of the pinned bars' edges; side "bottom" = the bar lies below y, "top" = above."""
    g = _gray(img)
    H, W = g.shape
    out: list[tuple[int, str]] = []
    ctas = [e["bounds"] for e in elements if e.get("bounds") and e["bounds"][1] >= 0.7 * H
            and e["bounds"][2] - e["bounds"][0] >= 0.8 * W and e.get("kind") in ("block", "outline", "image")]
    if ctas:
        cta = min(ctas, key=lambda b: b[1])
        edges = _edge_rows(g, int(0.5 * H), cta[1] - 2, (int(cta[0]), int(cta[2])))
        if edges:
            out.append((max(edges), "bottom"))
    heads = [e["bounds"] for e in elements if e.get("bounds") and e["bounds"][3] <= 0.3 * H
             and e["bounds"][0] <= 0.02 * W and e["bounds"][2] >= 0.98 * W and e.get("kind") in ("block", "outline")]
    if heads:
        out.append((max(b[3] for b in heads), "top"))
    return out


def _ink_at(g: np.ndarray, b: list[int], y: int) -> bool:
    """Ink in the element's columns in the 3 rows on the element's side of the edge row ``y``."""
    H, W = g.shape
    x1, x2 = max(0, int(b[0])), min(W, int(b[2]))
    rows = g[max(0, y - 3):min(H, y + 4), x1:x2]
    if rows.size == 0:
        return False
    bg = np.median(rows)
    return bool(np.mean(np.abs(rows - bg) > 40) > 0.02)


def cut_off_elements(img: np.ndarray | None, elements: list[dict[str, Any]], width: int) -> list[int]:
    """Indexes of numbered elements sliced by a pinned bar (see module doc)."""
    if img is None:
        return []
    g = _gray(img)
    edges = bar_edges(img, elements)
    if not edges:
        return []
    unit = max(1.0, width / 360.0)
    heights = sorted(e["bounds"][3] - e["bounds"][1] for e in elements
                     if e.get("kind") == "text" and e.get("bounds") and str(e.get("label") or "").strip())
    line = heights[len(heights) // 2] if heights else 20 * unit
    out = []
    for e in elements:
        b = e.get("bounds")
        if not b or e.get("index") is None:
            continue
        h, w = b[3] - b[1], b[2] - b[0]
        for y, side in edges:
            if side == "bottom":
                reaches = b[1] < y - 2 and y - 3 * unit <= b[3] <= y + 0.6 * h
            else:
                reaches = b[3] > y + 2 and y - 0.6 * h <= b[1] <= y + 3 * unit
            if not reaches:
                continue
            sliver = e.get("kind") == "icon" and h < 0.35 * w  # a few rows of a sliced icon (read as a bar icon)
            if not sliver and not _ink_at(g, b, y):
                continue
            seen = (min(b[3], y) - b[1]) if side == "bottom" else (b[3] - max(b[1], y))
            kind = e.get("kind")
            if sliver:
                short = True
            elif kind == "text":
                short = seen < 0.75 * line
            elif kind in ("icon", "radio", "checkbox", "switch"):
                short = seen < 0.75 * w if kind != "switch" else seen < 0.3 * w
            else:
                short = False  # a card or a row box: its visible centre is still on the page
            if short:
                out.append(int(e["index"]))
                break
    return out


def hide(svg: str, index: int) -> str:
    """Element ``data-i=index`` loses its number and gets data-state="cut-off" (still drawn, for context)."""
    import re

    def sub(m: re.Match) -> str:
        tag = re.sub(r'\s*data-state="[^"]*"', "", m.group(0), count=1)
        return tag.replace(f' data-i="{index}"', ' data-state="cut-off"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)
