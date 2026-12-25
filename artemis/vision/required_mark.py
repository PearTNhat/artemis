"""Required-field mark ("Size *") read from the screenshot (L-158).

OCR reads the small "*" after a heading as whatever lone character it resembles: "Kích cỡ +", "Lượng đá 4",
"Kích cỡ x", "t" (Chrome form, runs 4b86e24c / 1677de7e). The AI was sent those words, and the same group got a
different name on each screen. A text line whose last word is one lone character is checked on the image: when
that last glyph is a small mark standing clear of the word before it, raised off the baseline (or drawn in a
different colour than the text), with no hole (not a degree ring), it is the required mark and is written "*".
Shape only, any app or language; a real lone character ("Chọn Ly 2", "Vitamin C") sits on the baseline and stays.
"""

from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np


def mark_after(img: np.ndarray | None, box: Any) -> bool:
    """True when a small mark, raised and in another colour, stands right after the text ``box``: OCR left it out."""
    return trailing_mark(img, box, outside=True)


def trailing_mark(img: np.ndarray | None, box: Any, outside: bool = False) -> bool:
    """True when the last glyph group inside the text ``box`` is a small raised (or differently coloured) mark.
    ``outside``: the first one after the box, raised and coloured."""
    if img is None or not box:
        return False
    h_img, w_img = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    bh = y2 - y1
    if bh < 8 or x2 - x1 < 2 * bh:
        return False
    # look past the OCR box on the right: a glyph the box cuts in half (an "open link" icon) must be seen whole
    X1, Y1, X2, Y2 = max(0, x1 - 2), max(0, y1 - 2), min(w_img, x2 + int((0.9 if outside else 0.6) * bh)), min(h_img, y2 + 2)
    crop = img[Y1:Y2, X1:X2]
    if crop.ndim == 2:
        crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
    c16 = crop.astype(np.int16)
    border = np.concatenate([c16[0], c16[-1], c16[:, 0], c16[:, -1]])
    bg = np.median(border, axis=0)
    ink = (np.linalg.norm(c16 - bg, axis=2) > 60).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    comps = [(int(st[k][0]), int(st[k][1]), int(st[k][2]), int(st[k][3]), k) for k in range(1, n)
             if st[k][4] >= 3]
    if len(comps) < 3:
        return False
    comps.sort()
    # glyph groups: components overlapping in x (a letter and its diacritics) merge
    groups: list[list[tuple[int, int, int, int, int]]] = []
    for c in comps:
        if groups and c[0] <= max(g[0] + g[2] for g in groups[-1]) + max(1, int(0.04 * bh)):
            groups[-1].append(c)
        else:
            groups.append([c])
    inside = [g for g in groups if min(c[0] for c in g) < x2 - X1]  # groups starting inside the OCR box
    if outside:
        after = [g for g in groups if min(c[0] for c in g) >= x2 - X1 - 0.12 * bh]
        inside = groups[:len(groups) - len(after)] + after[:1]
        if len(after) != 1:
            return False  # nothing, or words
    if len(inside) < 2:
        return False
    mark, rest = inside[-1], [c for g in inside[:-1] for c in g]
    if max(c[0] + c[2] for c in mark) >= crop.shape[1] - 1:
        return False  # runs off the widened crop: not a small mark
    mx1 = min(c[0] for c in mark)
    gap = mx1 - max(c[0] + c[2] for c in rest)
    if gap < 0.15 * bh:  # glued to the word: a letter of it
        return False
    letters = [c for c in rest if c[3] >= 0.3 * max(r[3] for r in rest)]
    base = float(np.median([c[1] + c[3] for c in letters]))
    lh = float(np.median([c[3] for c in letters]))
    my1, my2 = min(c[1] for c in mark), max(c[1] + c[3] for c in mark)
    mh, mw = my2 - my1, max(c[0] + c[2] for c in mark) - mx1
    if mh < 0.35 * lh or mw > 1.6 * mh + 2 or mh > 1.05 * lh:  # a full stop is far smaller than a "*"
        return False
    m = np.isin(lab, [c[4] for c in mark]).astype(np.uint8)
    cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is not None and any(h[3] >= 0 for h in hier[0]):
        return False  # a ring (degree sign, "o"), not a mark
    tall = float(max(c[3] for c in letters))  # a capital / an ascender
    raised = mh <= 0.75 * tall and my2 <= base - 0.3 * lh
    rest_mask = np.isin(lab, [c[4] for c in rest])
    hue, words = c16[m.astype(bool)].mean(axis=0), c16[rest_mask].mean(axis=0)
    if outside:
        return raised and float(np.ptp(hue)) >= 60 and float(np.ptp(words)) <= 30  # a coloured mark after plain words
    return raised or float(np.linalg.norm(hue - words)) > 90


def _one_line(label: str, box: Any) -> bool:
    if not box or label.endswith("*") or sum(ch.isalpha() for ch in label) < 2:
        return False
    return len(label) * 0.35 * (box[3] - box[1]) <= 1.3 * (box[2] - box[0])


def fix_required_marks(svgs: tuple[str, str], els: list[dict[str, Any]], img: np.ndarray | None,
                       relabel) -> tuple[str, str]:
    """Text elements read "<words> <one char>" whose last glyph is a required mark, or with the mark right after
    them (L-311): label "<words> *".
    ``relabel(svg, index, old, new)`` rewrites one element in an SVG; ``els`` is changed in place."""
    trimmed, full = svgs
    if img is None:
        return trimmed, full
    for e in els:
        label = str(e.get("label") or "")
        mt = re.fullmatch(r"(.*\S)\s+(\S)", label)
        if e.get("kind") == "text" and _one_line(label, e.get("bounds")) and mark_after(img, e["bounds"]):
            new = f"{label} *"
            trimmed, full = (relabel(t, int(e["index"]), label, new) for t in (trimmed, full))
            e["label"] = new
            continue
        if e.get("kind") != "text" or not mt or mt.group(2) == "*" or sum(ch.isalpha() for ch in mt.group(1)) < 2:
            continue
        if trailing_mark(img, e.get("bounds")):
            new = f"{mt.group(1)} *"
            trimmed, full = (relabel(t, int(e["index"]), label, new) for t in (trimmed, full))
            e["label"] = new
    return trimmed, full
