"""Choice-control candidates found from the labels (L-166 step 2).

Options come as a column of short text lines, each with a small box / circle / switch beside it. The shape rules
of ``img_to_svg`` look for that box over the whole screen with a contrast threshold safe for every screen, so a
hairline grey frame (Bootstrap, Pico, a greyed-out option) is taken for background and the classifier never sees
it. Here the search is narrowed to where an option's box must be: right beside each line of a column of labels
(left of the line, or at the row's right end for iOS-style lists), and there a much fainter ink counts. A spot
becomes a candidate only when the same kind of spot sits beside at least two lines of the column, at the same x
and of the same size; the classifier (``choice_cnn``) still decides what it is.
Geometry and contrast only: no text, no app (AGENTS 2.7).
"""
from __future__ import annotations

import cv2
import numpy as np

FAINT = 9          # grey-level step from the row's own background that counts as ink here (the global rules: ~25+)
MIN_LINES = 2      # a column of labels holds at least this many lines with a spot beside them


def _spot(gray: np.ndarray, x1: int, y1: int, x2: int, y2: int, h: float):
    """Box (in image coords) of the ink spot in the window, if it is the size of an option's box; else None."""
    H, W = gray.shape
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    win = gray[y1:y2, x1:x2].astype(np.int16)
    bg = int(np.median(np.concatenate([win[0], win[-1], win[:, 0], win[:, -1]])))
    ink = (np.abs(win - bg) >= FAINT).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    best = None
    for k in range(1, n):
        x, y, w, hh, area = stats[k]
        if area < 6 or x == 0 or y == 0 or x + w >= ink.shape[1] or y + hh >= ink.shape[0]:
            continue  # touches the window edge: a neighbour (text, divider), not a box sitting in the window
        square = 0.55 * h <= w <= 1.9 * h and 0.55 * h <= hh <= 1.9 * h and 0.75 <= w / hh <= 1.33
        switch = 0.45 * h <= hh <= 1.5 * h and 1.4 <= w / hh <= 3.5
        if (square or switch) and (best is None or w * hh > best[2] * best[3]):
            best = (x, y, w, hh)
    if best is None:
        return None
    x, y, w, hh = best
    return (x1 + x, y1 + y, x1 + x + w, y1 + y + hh)


def _columns(lines: list, unit: float) -> list[list]:
    """Short text lines stacked with the same left edge (a list of options' labels)."""
    groups: list[list] = []
    for t in sorted(lines, key=lambda t: t.box[1]):
        for g in groups:
            if abs(t.box[0] - g[-1].box[0]) <= max(4 * unit, 0.5 * t.h) and 0 < t.box[1] - g[-1].box[3] <= 6 * t.h:
                g.append(t)
                break
        else:
            groups.append([t])
    return [g for g in groups if len(g) >= MIN_LINES]


def _aligned(spots: list, anchors: list = ()) -> list:
    """Keep the spots that share x and size with at least one other spot of the column, or with an option box
    already found there (``anchors``: the other options of the list were clear enough for the rules, only the
    greyed-out one was not)."""
    keep = []
    for i, (t, b) in enumerate(spots):
        cx, w = (b[0] + b[2]) / 2, b[2] - b[0]
        others = [c for j, (_, c) in enumerate(spots) if j != i] + list(anchors)
        if any(abs((c[0] + c[2]) / 2 - cx) <= 0.35 * w and 0.75 <= (c[2] - c[0]) / max(1, w) <= 1.33
               and 0.75 <= (c[3] - c[1]) / max(1, b[3] - b[1]) <= 1.33 for c in others):
            keep.append((t, b))
    return keep


def label_anchored_candidates(img: np.ndarray, texts: list, taken: list, unit: float,
                              controls: list = ()) -> list[tuple]:
    """Boxes of faint option boxes beside a column of labels, not overlapping anything already found
    (``taken``: boxes of every outline / icon / control; ``controls``: boxes of the radios / checkboxes / switches
    the rules found, used as column anchors). Returns [(x1, y1, x2, y2)]."""
    from .choice_controls import _line_parts  # late import: loaded from img_to_svg

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    W = gray.shape[1]
    lines = [t for t in _line_parts(texts)
             if sum(ch.isalpha() for ch in str(t.label or "")) >= 2 and 6 * unit <= t.h <= 22 * unit]
    out = []
    for col in _columns(lines, unit):
        for side in ("left", "right"):
            spots = []
            for t in col:
                h = t.h
                if side == "left":
                    x1, x2 = int(t.box[0] - 2.6 * h), int(t.box[0] - 0.15 * h)
                else:  # iOS-style: the box at the row's right end, past the label
                    x1, x2 = int(max(t.box[2] + 1.5 * h, W - 5.5 * h)), int(W - 2 * unit)
                y1, y2 = int(t.cy - 1.1 * h), int(t.cy + 1.1 * h)
                b = _spot(gray, x1, y1, x2, y2, h)
                area = (b[2] - b[0]) * (b[3] - b[1]) if b else 0
                # only a thing of about its size takes the spot: the frame of the whole row (a card) does not
                if b and not any(_overlap(b, k) > 0.3 and (k[2] - k[0]) * (k[3] - k[1]) <= 6 * area for k in taken):
                    spots.append((t, b))
            ys = [t.cy for t in col]
            anchors = [c for c in controls if min(ys) - 3 * col[0].h <= (c[1] + c[3]) / 2 <= max(ys) + 3 * col[0].h]
            out += [b for _, b in _aligned(spots, anchors)]
    return out


def _overlap(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    return ix * iy / area
