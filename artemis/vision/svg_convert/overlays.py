"""Screen areas the app cannot be tapped through, found from the screenshot only (no phone XML):

  nav bar : the system gesture bar at the bottom (the short horizontal handle). The app window ends above it, so an
            element drawn under it is not tappable there: fully under -> no data-i; partly under ->
            data-state="under-nav-bar" and its tap box is cut to the part above the bar. The handle itself is no
            longer drawn as a divider line across the text it overlaps.
  scrim   : the dimmed backdrop of a bottom sheet / dropdown panel. Elements whose centre lies in it are behind the
            sheet: they lose data-i and get data-state="covered" (still drawn, for context).

    svg, tap, log = apply_overlays(svg, tap, img_bgr)

Detection (generic, measured on the 58 screens of report/output):
  handle: rows in the bottom 5% where >= 90% of the middle 16% columns form a thin stripe (differs by > 25 grey
          levels from the rows t above and below, t = 0.6% of H, same sign) of even colour; the stripe is <= 1.2% H
          tall. The bar is symmetric around the handle: top = 2 * handle_cy - H. Found on 54/58 screens (missed on
          photo / wallpaper backgrounds, where nothing is changed).
  scrim : row-dominant colour is a neutral mid grey (L 40-170, channel spread <= 25) at least 60 levels darker than
          the status bar (the scrim dims the app window, not the status bar). A dim run counts only if it is >= 8% H
          tall and touches an edge: starts under the status bar (sheet below it) or, after skipping darkened images,
          reaches the nav bar (dropdown panel above it). A black button or a keyboard key row fails both.
          Without such a run: a page dimmed around a popup, status bar included (see ``_dimmed_page``).
"""

from __future__ import annotations

import re

import cv2
import numpy as np


# --------------------------------------------------------------------------- detection
def nav_bar_top(img: np.ndarray) -> int | None:
    """Top y of the gesture navigation bar, or None when no handle is found."""
    import cv2
    H, W = img.shape[:2]
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    t = max(3, int(0.006 * H))
    c0, c1 = int(0.42 * W), int(0.58 * W)
    rows = []
    for y in range(int(0.95 * H), H - t):
        a, up, dn = g[y, c0:c1], g[y - t, c0:c1], g[y + t, c0:c1]
        dark = ((up - a > 25) & (dn - a > 25)).mean()
        light = ((a - up > 25) & (a - dn > 25)).mean()
        if max(dark, light) >= 0.9 and a.std() < 12:
            rows.append(y)
    if not rows or rows[-1] - rows[0] > 0.012 * H:
        return None
    top = int(round(rows[0] + rows[-1] - H))  # 2 * cy - H
    return top if 0.015 * H <= H - top <= 0.06 * H else None


def _row_colours(rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per pixel row: its dominant colour (16-level bins) and the share of the row it covers."""
    n, w = rows.shape[:2]
    colours, shares = np.empty((n, 3)), np.empty(n)
    for a in range(0, n, 128):  # blocks keep the histogram in the CPU cache
        part = rows[a:a + 128]
        q = (part >> 4).astype(np.uint16)
        k = (q[..., 0] << 8) | (q[..., 1] << 4) | q[..., 2]
        line = np.arange(len(part))[:, None]
        counts = np.bincount((k + (line << 12).astype(np.int64)).ravel(), minlength=len(part) << 12).reshape(len(part), -1)
        best = counts.argmax(axis=1)
        size = counts[line[:, 0], best]
        same = cv2.bitwise_and(part, part, mask=(k == best[:, None]).astype(np.uint8))
        colours[a:a + 128] = cv2.reduce(same, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S)[:, 0] / size[:, None]
        shares[a:a + 128] = size / w
    return colours, shares


def scrim_bands(img: np.ndarray, bottom: int | None = None) -> list[tuple[int, int]]:
    """[(y1, y2)] of dimmed backdrop bands (full width)."""
    H = img.shape[0]
    bottom = bottom or H
    y = int(0.015 * H)
    ls = float(_row_colours(img[y:y + 1])[0].mean())
    y0 = int(0.045 * H)
    colours, share = _row_colours(img[y0:bottom])
    level, spread = colours.mean(axis=1), colours.max(axis=1) - colours.min(axis=1)
    dim = (share >= 0.25) & (level >= 40) & (level <= 170) & (spread <= 25) & (ls - level >= 60)
    bright = (share >= 0.25) & (level >= 200)
    state = np.where(dim, "dim", np.where(bright, "bright", "other")).tolist()
    runs, start = [], None
    for k, s in enumerate(state + ["bright"]):
        if s == "dim" and start is None:
            start = k
        elif s != "dim" and start is not None:
            runs.append((start, k))
            start = None
    out = []
    for a, b in runs:
        if b - a < 0.08 * H:
            continue
        if a <= 0.01 * H:  # starts right under the status bar: backdrop above a bottom sheet
            out.append((y0, y0 + b))
            continue
        end = b  # backdrop under a dropdown panel: darkened images break the run; no bright row may follow
        while end < len(state) and state[end] != "bright":
            end += 1
        if end >= len(state) - 0.01 * H:
            out.append((y0 + a, bottom))
            break  # later runs lie inside this band
    return out or _dimmed_page(img, y0, bottom, level, share, spread)


def _runs(mask: np.ndarray, least: float) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2]) if b - a >= least]


def _dimmed_page(img: np.ndarray, y0: int, bottom: int, level: np.ndarray, share: np.ndarray,
                 spread: np.ndarray) -> list[tuple[int, int]]:
    """Bands behind a popup in the middle of a page whose status bar is dimmed too (L-261). Dimming makes the page's
    white the brightest thing left: a lot is drawn there and nothing is brighter than its background, while a dark
    app writes bright text on its background."""
    H, W = img.shape[:2]
    if ((share >= 0.25) & (level >= 200)).sum() < 0.08 * H:
        return []  # no popup
    grey = (share >= 0.25) & (level >= 25) & (level <= 170) & (spread <= 25)
    if grey.sum() < 0.3 * H:
        return []
    light = img[y0:bottom].max(axis=2)
    top = np.partition(light, W - 1 - W // 200, axis=1)[:, W - 1 - W // 200].astype(float)  # past stray pixels
    dim = grey & (top <= level + 20)
    if not dim.any():
        return []
    page = float(np.median(level[dim]))
    even = _runs(dim & (abs(level - page) <= 12), 0.08 * H)
    if sum(b - a for a, b in even) < 0.3 * H or sum((share[a:b] < 0.97).sum() for a, b in even) < 0.08 * H:
        return []
    bright = light > page + 60
    strokes = (np.diff(bright.astype(np.int8), axis=1) == 1).sum(axis=1)  # letters, not a round button left undimmed
    text = grey & (share >= 0.5) & (abs(level - page) <= 12) & (strokes >= 5) & (bright.mean(axis=1) < 0.12)
    if text.sum() >= 0.008 * H:
        return []  # bright text on the same background: a dark app
    return [(y0 + a, y0 + b) for a, b in _runs(top <= page + 20, 0.015 * H)]


# --------------------------------------------------------------------------- SVG boxes
def _text_box(line: str):
    xs, ys = [], []
    for m in re.finditer(r'<(?:text|tspan)\b[^>]*>', line):
        t = m.group(0)
        g = {k: float(v) for k, v in re.findall(r' (x|y|font-size|textLength)="(-?[\d.]+)"', t)}
        if "x" not in g or "y" not in g:
            continue
        fs = g.get("font-size", 20)
        body = re.match(r"[^<]*", line[m.end():]).group(0).strip()  # this text / tspan's own characters
        w = g.get("textLength", 0.55 * fs * max(1, len(body)))
        x = g["x"] - (w / 2 if 'text-anchor="middle"' in line else 0)
        xs += [x, x + w]
        ys += [g["y"] - 0.8 * fs, g["y"] + 0.2 * fs]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def element_box(line: str):
    """(x1, y1, x2, y2) of the element on one SVG line."""
    from .wireframe import _line_box
    if line.lstrip().startswith("<text"):
        return _text_box(line)
    b = _line_box(line)
    return (b[0], b[1], b[0] + b[2], b[1] + b[3]) if b else None


def _set_state(line: str, state: str) -> str:
    if ' data-state="' in line:
        return re.sub(r' data-state="([^"]*)"', lambda m: f' data-state="{m.group(1)} {state}"', line, count=1)
    return re.sub(r'(<\w+)', rf'\1 data-state="{state}"', line, count=1)


# --------------------------------------------------------------------------- apply
def apply_overlays(svg: str, tap: dict, img: np.ndarray, hidden=None) -> tuple[str, dict, dict]:
    """``hidden(box)``: the element is known to lie behind a popup (``artemis.vision.popup_backdrop``)."""
    H, W = img.shape[:2]
    top = nav_bar_top(img)
    bands = scrim_bands(img, top)
    log = {"nav_top": top, "scrim": bands, "covered": [], "under_nav": [], "dropped_nav": []}
    tap = dict(tap)
    out = []
    for ln in svg.splitlines():
        s = ln.strip()
        if top is not None and s.startswith("<path") and 'stroke="#d0d0d0"' in s and "data-" not in s:
            # dividers: drop the handle segment (it ran across the text it overlaps)
            d = re.search(r' d="([^"]*)"', s).group(1)
            segs = re.findall(r"M(-?[\d.]+) (-?[\d.]+)H(-?[\d.]+)", d)
            if "".join(f"M{a} {b}H{c}" for a, b, c in segs) != d:
                segs = []  # not a plain list of horizontal segments: leave it alone
            keep = [f"M{a} {b}H{c}" for a, b, c in segs if float(b) < top]
            if len(keep) != len(segs):
                if not keep:
                    continue
                ln = re.sub(r' d="[^"]*"', f' d="{"".join(keep)}"', ln, count=1)
        m = re.search(r' data-i="(\d+)"', s)
        if m and 'data-state="status-bar"' not in s:
            i = m.group(1)
            b = element_box(s)
            if b:
                cy = (b[1] + b[3]) / 2
                if any(y1 <= cy <= y2 for y1, y2 in bands) or (hidden is not None and hidden(b)):
                    ln = _set_state(ln.replace(m.group(0), "", 1), "covered")
                    tap.pop(i, None)
                    log["covered"].append(i)
                elif top is not None and b[3] > top:
                    if b[1] >= top - 2:
                        ln = _set_state(ln.replace(m.group(0), "", 1), "nav-bar")
                        tap.pop(i, None)
                        log["dropped_nav"].append(i)
                    else:
                        ln = _set_state(ln, "under-nav-bar")
                        tb = tap.get(i) or [round(v) for v in b]
                        tap[i] = [tb[0], tb[1], tb[2], min(tb[3], top - 1)]
                        log["under_nav"].append(i)
        out.append(ln)
    extra = []
    if top is not None:
        extra.append(f'<rect data-kind="nav-bar" x="0" y="{top}" width="{W}" height="{H - top}" fill="#9e9e9e" '
                     f'fill-opacity="0.45"/>')
    for y1, y2 in bands:
        extra.append(f'<rect data-kind="scrim" x="0" y="{y1}" width="{W}" height="{y2 - y1}" fill="#000" '
                     f'fill-opacity="0.25"/>')
    if extra:
        k = max(n for n, ln in enumerate(out) if ln.strip() == "</svg>")
        out[k:k] = extra
    return "\n".join(out), tap, log
