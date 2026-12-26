"""The panel an app shows over its own darkened page: a sheet or a popup, with or without a grab bar (L-346).

A backdrop leaves nothing bright on the page: from the status bar down to the panel, the brightest point of every row is
a mid grey. A light page has white in its rows, and between the letters of a dark app the rows are near black. A page
darkened further than that is known from the reader's own backdrop (``scrim``), which looks at colours and letters.
"""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any

import cv2
import numpy as np

_SCALE = 4
_DIMMED = (85, 182)  # the brightest point of a row of the darkened page
_LEAST_ABOVE, _LEAST_PANEL, _GAP = 0.1, 0.08, 0.03  # shares of the screen height
_NEXT_PART = 0.1  # a popup drawn in dark colours is read as several parts; its X may stand below it
_CLEAR = 24  # px (of the small picture) of nothing around a spot that is safe to tap
_CROSS = 0.8  # 48 real panels: every X at 0.877 or more, everything else at 0.625 or less
_SCRIM = re.compile(r'<rect data-kind="scrim"[^>]*? y="(\d+)" width="\d+" height="(\d+)"')


def scrims_of(svg: Any) -> list[tuple[int, int]]:
    """(y1, y2) of every backdrop band the reader wrote into the SVG."""
    return [(int(y), int(y) + int(h)) for y, h in _SCRIM.findall(str(svg or ""))]


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def panel_box(img_bytes: Any, scrims: list[tuple[int, int]] | None = None) -> tuple[int, int, int, int] | None:
    """(x1, y1, x2, y2) of the panel over a darkened page, or None."""
    if not isinstance(img_bytes, bytes) or len(img_bytes) < 1000:
        return None
    img = _small(img_bytes)
    if img is None or img.shape[0] < 1.3 * img.shape[1]:
        return None
    light = img.max(axis=2)
    h, w = light.shape
    y0, y1 = int(0.05 * h), int(0.97 * h)
    page = light[y0:y1]
    top = np.partition(page, w - 1 - w // 100, axis=1)[:, w - 1 - w // 100]
    dimmed = (top >= _DIMMED[0]) & (top <= _DIMMED[1])
    for a, b in scrims or []:
        dimmed[max(0, a // _SCALE - y0):max(0, b // _SCALE - y0)] = True
    runs = _joined(_runs(~dimmed), _GAP * h)
    panel = next(((a, b) for a, b in runs if b - a >= _LEAST_PANEL * h), None)
    if panel is None or panel[0] < _LEAST_ABOVE * h or dimmed[:panel[0]].mean() < 0.97:
        return None
    a, b = panel
    for c, d in runs:
        across = np.flatnonzero((page[c:d] > _DIMMED[1]).any(axis=0))
        if b < c <= b + _NEXT_PART * h and across.size and across[-1] - across[0] < 0.9 * w:
            b = d  # full width is the bar at the foot of the page
    columns = np.flatnonzero((page[a:b] > _DIMMED[1]).any(axis=0))
    if not columns.size:
        return None
    return (int(columns[0]) * _SCALE, (y0 + a) * _SCALE, int(columns[-1] + 1) * _SCALE, (y0 + b) * _SCALE)


@lru_cache
def _crosses() -> list[np.ndarray]:
    """Two diagonals, thin and thick, in the sizes a close button is drawn."""
    out = []
    for size in range(22, 76, 5):
        for stroke in (0.07, 0.13):
            m, thick = int(0.22 * size), max(2, round(size * stroke))
            im = np.full((size + 2 * m, size + 2 * m), 255, np.uint8)
            cv2.line(im, (m, m), (m + size, m + size), 0, thick, cv2.LINE_AA)
            cv2.line(im, (m + size, m), (m, m + size), 0, thick, cv2.LINE_AA)
            out.append(im)
    return out


def close_mark(img_bytes: Any, box: tuple[int, int, int, int]) -> tuple[int, int] | None:
    """The middle of the X at a top corner of the panel or under its middle. By its shape: the icon model gives the
    same X another name, or none, from one screenshot to the next (L-348)."""
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_GRAYSCALE) if len(img_bytes or b"") >= 1000 else None
    if img is None:
        return None
    h, w = img.shape
    x1, y1, x2, y2 = box
    mid = (x1 + x2) / 2
    best, at = _CROSS, None
    for a, b, c, d in ((x2 - 0.17 * w, y1 - 0.13 * w, x2 + 0.09 * w, y1 + 0.17 * w),
                       (x1 - 0.09 * w, y1 - 0.13 * w, x1 + 0.17 * w, y1 + 0.17 * w),
                       (mid - 0.09 * w, y2 - 0.14 * w, mid + 0.09 * w, y2 + 0.18 * w)):
        left, top = max(0, int(a)), max(0, int(b))
        part = img[top:max(top, int(d)), left:max(left, int(c))]
        for cross in _crosses():
            side = cross.shape[0]
            if min(part.shape) <= side:
                continue
            fit = np.nan_to_num(np.abs(cv2.matchTemplate(part, cross, cv2.TM_CCOEFF_NORMED)), posinf=0.0)
            y, x = np.unravel_index(int(fit.argmax()), fit.shape)
            if fit[y, x] >= best:
                best, at = float(fit[y, x]), (left + int(x) + side // 2, top + int(y) + side // 2)
    return at


def mark_close(svgs: tuple[str, ...], els: list[dict[str, Any]], img_bytes: bytes) -> tuple[str, ...]:
    """Names the X of a panel over a darkened page in the SVGs, or adds it: the reader often misses it (L-349).
    The panel itself is not drawn here: with its frame in the SVG the model closed sheets it needed, 6 of 6."""
    box = panel_box(img_bytes, scrims_of(svgs[0]))
    at = close_mark(img_bytes, box) if box else None
    if at is None:
        return svgs
    half = round(0.04 * _small(img_bytes).shape[1] * _SCALE)
    known = next((e for e in els if e.get("bounds") and e["bounds"][2] - e["bounds"][0] <= 3 * half
                  and e["bounds"][0] <= at[0] <= e["bounds"][2] and e["bounds"][1] <= at[1] <= e["bounds"][3]), None)
    if known is not None:
        known["icon"] = "close"
        return tuple(_named_close(s, int(known["index"])) for s in svgs)
    index = max((int(e["index"]) for e in els), default=0) + 1
    x, y = at[0] - half, at[1] - half
    els.append({"index": index, "kind": "icon", "label": "", "icon": "close", "bounds": [x, y, x + 2 * half, y + 2 * half]})
    mark = f'<rect data-kind="icon" data-i="{index}" data-icon="close" x="{x}" y="{y}" width="{2 * half}" height="{2 * half}"/>'
    return tuple(s.replace("</svg>", f"{mark}\n</svg>") for s in svgs)


def framed(text: str, box: tuple[int, int, int, int]) -> str:
    """The screen as the model gets it, with the frame of a panel already known to be in the way (L-349)."""
    x1, y1, x2, y2 = box
    if "</svg>" not in text:
        return text
    legend = ('- data-kind="popup" = the frame of a panel lying over the page; what is outside it is the darkened page '
              "behind.\n")
    frame = (f'<rect data-kind="popup" x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" fill="none" '
             'stroke="#000" stroke-width="4"/>\n')
    return text.replace("<svg ", f"{legend}<svg ", 1).replace("</svg>", f"{frame}</svg>", 1)


def _named_close(svg: str, index: int) -> str:
    def sub(m: re.Match) -> str:
        return re.sub(r'\s*data-icon="[^"]*"', "", m.group(0)).replace(
            f'data-i="{index}"', f'data-i="{index}" data-icon="close"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


def empty_spot(img_bytes: Any, box: tuple[int, int, int, int], taken: list[Any]) -> tuple[int, int] | None:
    """The point of the darkened page furthest from everything on it, or None. A popup that is gone by the time of the
    tap must not turn it into a tap on the page (L-348)."""
    img = _small(img_bytes) if len(img_bytes) >= 1000 else None
    if img is None:
        return None
    h, w = img.shape[:2]
    free = cv2.Canny(img, 20, 60) == 0
    free[:int(0.08 * h)] = free[int(0.9 * h):] = False
    free[:, 0] = free[:, -1] = False
    for x1, y1, x2, y2 in [box, *taken]:
        free[max(0, y1 // _SCALE):y2 // _SCALE + 1, max(0, x1 // _SCALE):x2 // _SCALE + 1] = False
    away = cv2.distanceTransform(free.astype(np.uint8), cv2.DIST_L2, 5)
    y, x = np.unravel_index(int(away.argmax()), away.shape)
    return (int(x) * _SCALE, int(y) * _SCALE) if away[y, x] >= _CLEAR else None


def _small(img_bytes: Any) -> np.ndarray | None:
    return cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_REDUCED_COLOR_4)


def _joined(runs: list[tuple[int, int]], gap: float) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in runs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out
