"""Icon that is a small outlined square with a number inside (browser tab counter "15", calendar "today" icon with the
day "4", counters), found from the screenshot only. The converter either reads it as text ("15" in a square -> "1",
no data-i) or names the whole square as some unrelated icon (calendar day -> "power outlet"). Here it becomes one
element the model can match:

    <g data-kind="icon" data-i="7" data-label="15"><rect .. rx fill="none"/><text ..>15</text></g>

The number is drawn as text inside the square, so both the model and a person looking at the rendered SVG see it.

    svg, log = mark_number_boxes(svg, img_bgr)

Per candidate (an SVG element of icon size, 3-12% of the screen width, roughly square: a named / unnamed icon, or a
text of <= 3 characters with no letters):
  1. the outline: in the candidate box grown by 30%, a connected ink component whose box is square (ratio 0.8-1.25,
     3-10% W), touches its four sides along >= 55% of each side, and fills <= 45% of its box (hollow);
  2. the number: the inner 60% (then 76%) of that square, upscaled x3, read by the RapidOCR recogniser (no detection step);
     kept only when it reads 1-3 digits (optionally "+") with score >= 0.8.
A checkbox, an app icon or a glyph without a number fails step 2 and is left as it was.
"""

from __future__ import annotations

import re

import numpy as np

from .overlays import element_box

_engine = None


def _ocr():
    global _engine
    if _engine is None:
        from artemis.utils import local_ocr
        _engine = local_ocr._get_engine(local_ocr.local_ocr_settings()) or False
    return _engine or None


def find_square(img: np.ndarray, box) -> tuple[int, int, int, int] | None:
    """Box of a hollow square outline around / inside `box`, or None."""
    import cv2
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    g = 0.3 * max(x2 - x1, y2 - y1)
    X1, Y1, X2, Y2 = max(0, int(x1 - g)), max(0, int(y1 - g)), min(W, int(x2 + g)), min(H, int(y2 + g))
    crop = img[Y1:Y2, X1:X2].astype(np.int16)
    if crop.size == 0:
        return None
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    ink = (np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    best = None
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in st[k])
        if not (0.03 * W <= max(w, h) <= 0.1 * W and 0.8 <= w / max(h, 1) <= 1.25):
            continue
        if area > 0.45 * w * h:
            continue  # filled shape (app icon, avatar), not an outline
        m = lab[y:y + h, x:x + w] == k
        band = max(2, int(0.12 * min(w, h)))
        inner = slice(int(0.2 * h), int(0.8 * h)), slice(int(0.2 * w), int(0.8 * w))
        sides = [m[:band, inner[1]].any(axis=0).mean(), m[-band:, inner[1]].any(axis=0).mean(),
                 m[inner[0], :band].any(axis=1).mean(), m[inner[0], -band:].any(axis=1).mean()]
        if min(sides) < 0.55:
            continue
        if best is None or w * h > best[2] * best[3]:
            best = (x, y, w, h)
    if best is None:
        return None
    x, y, w, h = best
    return X1 + x, Y1 + y, X1 + x + w, Y1 + y + h


def read_number(img: np.ndarray, sq) -> str:
    import cv2
    eng = _ocr()
    if eng is None:
        return ""
    x1, y1, x2, y2 = sq
    for f in (0.2, 0.12):  # inner 60%, then 76%: a cut through the outline itself lowers the score (0.69 vs 0.9999)
        dx, dy = int(f * (x2 - x1)), int(f * (y2 - y1))
        c = img[y1 + dy:y2 - dy, x1 + dx:x2 - dx]
        if c.size == 0:
            continue
        c = cv2.copyMakeBorder(cv2.resize(c, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), 12, 12, 12, 12,
                               cv2.BORDER_REPLICATE)
        res = eng(c, use_det=False, use_cls=False, use_rec=True)[0] or []
        if res:
            text, score = str(res[0][0]).strip(), float(res[0][1])
            if score >= 0.8 and re.fullmatch(r"\d{1,3}\+?", text):
                return text
    return ""


def mark_number_boxes(svg: str, img: np.ndarray) -> tuple[str, list[dict]]:
    W = img.shape[1]
    lines = svg.splitlines()
    used = [int(v) for v in re.findall(r' data-i="(\d+)"', svg)]
    next_i = max(used, default=-1) + 1
    log, taken = [], []
    for n, ln in enumerate(lines):
        s = ln.strip()
        if "status-bar" in s or not s.startswith(("<rect", "<g", "<path", "<text")):
            continue
        is_text = s.startswith("<text")
        if is_text:
            label = re.sub(r"<[^>]+>", "", s).strip()
            if not label or len(label) > 3 or re.search(r"[^\W\d_]", label):
                continue
        elif 'data-kind="icon"' not in s and 'data-kind="tile"' not in s:
            continue
        b = element_box(s)
        if not b:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if not (0.03 * W <= max(w, h) <= 0.12 * W) or not (0.5 <= w / max(h, 1) <= 2.0):
            continue
        sq = find_square(img, [round(v) for v in b])
        if not sq or any(abs(sq[0] - t[0]) < 4 and abs(sq[1] - t[1]) < 4 for t in taken):
            continue
        num = read_number(img, sq)
        if not num:
            continue
        m = re.search(r' data-i="(\d+)"', s)
        i = m.group(1) if m else str(next_i)
        if not m:
            next_i += 1
        state = re.search(r' data-state="([^"]*)"', s)
        pos = re.search(r' data-pos="([^"]*)"', s)
        x1, y1, x2, y2 = sq
        indent = ln[: len(ln) - len(ln.lstrip())]
        fs = round(0.5 * (y2 - y1))
        lines[n] = (indent + f'<g data-kind="icon" data-i="{i}"' + (f' data-pos="{pos.group(1)}"' if pos else "")
                    # no data-icon: a name ("square with number", "number box") made the 35B pick other icons;
                    # the number alone (data-label + drawn inside) is what the instruction refers to
                    + f' data-label="{num}"' + (f' data-state="{state.group(1)}"' if state else "") + ">"
                    + f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" rx="{round(0.2 * (x2 - x1))}" '
                    + 'fill="none" stroke="#000" stroke-width="2"/>'
                    + f'<text x="{(x1 + x2) // 2}" y="{round((y1 + y2) / 2 + 0.36 * fs)}" font-size="{fs}" '
                    + f'text-anchor="middle" fill="#000">{num}</text></g>')
        taken.append(sq)
        before = re.search(r'data-icon="([^"]*)"', s)
        log.append(dict(i=i, number=num, box=list(sq), was=(before.group(1) if before else s[:60])))
    return "\n".join(lines), log
