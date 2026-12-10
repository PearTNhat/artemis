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
"""

from __future__ import annotations

import re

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


def _row_colour(img: np.ndarray, y: int) -> tuple[np.ndarray, float]:
    """Dominant colour of row y (16-level bins) and the share of the row it covers."""
    q = (img[y] // 16).astype(np.int32)
    k = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    v, c = np.unique(k, return_counts=True)
    j = int(c.argmax())
    return img[y][k == v[j]].mean(axis=0), c[j] / img.shape[1]


def scrim_bands(img: np.ndarray, bottom: int | None = None) -> list[tuple[int, int]]:
    """[(y1, y2)] of dimmed backdrop bands (full width)."""
    H = img.shape[0]
    bottom = bottom or H
    status, _ = _row_colour(img, int(0.015 * H))
    ls = float(status.mean())
    y0 = int(0.045 * H)
    state = []  # per row: "dim", "bright" or "other"
    for y in range(y0, bottom):
        px, f = _row_colour(img, y)
        L, spread = float(px.mean()), float(px.max() - px.min())
        if f >= 0.25 and 40 <= L <= 170 and spread <= 25 and ls - L >= 60:
            state.append("dim")
        elif f >= 0.25 and L >= 200:
            state.append("bright")
        else:
            state.append("other")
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
    return out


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
    from wireframe import _line_box
    if line.lstrip().startswith("<text"):
        return _text_box(line)
    b = _line_box(line)
    return (b[0], b[1], b[0] + b[2], b[1] + b[3]) if b else None


def _set_state(line: str, state: str) -> str:
    if ' data-state="' in line:
        return re.sub(r' data-state="([^"]*)"', lambda m: f' data-state="{m.group(1)} {state}"', line, count=1)
    return re.sub(r'(<\w+)', rf'\1 data-state="{state}"', line, count=1)


# --------------------------------------------------------------------------- apply
def apply_overlays(svg: str, tap: dict, img: np.ndarray) -> tuple[str, dict, dict]:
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
                if any(y1 <= cy <= y2 for y1, y2 in bands):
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
