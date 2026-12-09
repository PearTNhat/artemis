"""Before tapping: is the element the planner chose on SVG A still there, the same, on SVG B (fresh capture)?

Pure code, no model, no XML. Works on wireframe SVGs from img_to_svg.convert (+ svg_enrich shape/role).

Two layers:
  1. element: the element under the tap point on B has the same kind, about the same box, and the same text
     (fuzzy, OCR noise tolerated) or the same icon name / shape;
  2. context: words near it (its row) and in the title bar are mostly still there on B. Numbers are ignored
     (clocks, counters, prices change on a live screen).
Element same + context same -> pass. Element same, context changed -> pass only for global navigation
(data-role top-bar / bottom-nav, e.g. the back arrow: same action on any screen) when nav_ok, else block.

    ok, reason = recheck(svg_a_text, svg_b_text, (x, y))     # (x, y) in SVG pixels
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher

NAV_ROLES = ("top-bar", "bottom-nav")
_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def parse(svg_text: str) -> dict:
    """{'w','h','els':[{i, kind, box, text, icon, shape, role}]} for numbered elements."""
    root = ET.fromstring(re.sub(r'\sxmlns="[^"]+"', "", svg_text, count=1))
    vb = root.get("viewBox")
    w, h = (float(v) for v in vb.split()[2:]) if vb else (float(root.get("width")), float(root.get("height")))
    els = []
    for el in root.iter():
        i = el.get("data-i")
        if i is None:
            continue
        box = _box(el)
        if box is None:
            continue
        els.append(dict(i=int(i), kind=el.get("data-kind", ""), box=box,
                        text=" ".join(t.strip() for t in el.itertext() if t.strip()) or el.get("data-label", ""),
                        icon=el.get("data-icon", ""), shape=el.get("data-shape", ""), role=el.get("data-role", "")))
    return dict(w=w, h=h, els=els)


def _box(el):
    xs, ys = [], []
    for e in el.iter():
        g = e.get
        if e.tag in ("rect", "image") and g("width"):
            x, y = float(g("x", 0)), float(g("y", 0))
            xs += [x, x + float(g("width"))]
            ys += [y, y + float(g("height"))]
        elif e.tag == "circle":
            cx, cy, r = float(g("cx")), float(g("cy")), float(g("r"))
            xs += [cx - r, cx + r]
            ys += [cy - r, cy + r]
        elif e.tag == "line":
            xs += [float(g("x1")), float(g("x2"))]
            ys += [float(g("y1")), float(g("y2"))]
        elif e.tag in ("text", "tspan") and g("y") and g("font-size"):
            fs, y = float(g("font-size")), float(g("y"))
            x = float(g("x")) if g("x") else None
            if x is not None:
                n = len("".join(e.itertext()))
                anchor = g("text-anchor", "start")
                wdt = 0.55 * fs * n
                x0 = x - wdt / 2 if anchor == "middle" else x - wdt if anchor == "end" else x
                xs += [x0, x0 + wdt]
                ys += [y - fs, y + 0.25 * fs]
        elif e.tag == "path" and g("d"):
            pts = _path_points(g("d"))
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        elif e.tag == "polyline" and g("points"):
            v = [float(t) for t in re.findall(r"-?\d+(?:\.\d+)?", g("points"))]
            xs += v[0::2]
            ys += v[1::2]
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _path_points(d: str):
    pts, x, y = [], 0.0, 0.0
    for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
        v = [float(t) for t in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "Mm":
            for k in range(0, len(v) - 1, 2):
                x, y = (v[k], v[k + 1]) if cmd == "M" else (x + v[k], y + v[k + 1])
                pts.append((x, y))
        elif cmd in "Ll":
            for k in range(0, len(v) - 1, 2):
                x, y = (v[k], v[k + 1]) if cmd == "L" else (x + v[k], y + v[k + 1])
                pts.append((x, y))
        elif cmd in "Hh":
            for t in v:
                x = t if cmd == "H" else x + t
                pts.append((x, y))
        elif cmd in "Vv":
            for t in v:
                y = t if cmd == "V" else y + t
                pts.append((x, y))
    return pts


def element_at(s: dict, pt) -> dict | None:
    """Smallest numbered element holding the point; small icons get a 48dp touch target (same idea as hit_element)."""
    x, y = pt
    W, H = s["w"], s["h"]
    t = W / 7.5
    area = lambda e: (e["box"][2] - e["box"][0]) * (e["box"][3] - e["box"][1])
    m = 0.01 * W
    inside = [e for e in s["els"] if e["box"][0] - m <= x <= e["box"][2] + m and e["box"][1] - m <= y <= e["box"][3] + m
              and area(e) < 0.25 * W * H]
    small = [e for e in inside if e["box"][2] - e["box"][0] < t and e["box"][3] - e["box"][1] < t]
    if small:
        return min(small, key=area)
    grown = [e for e in s["els"] if e["kind"] != "text" and e["box"][2] - e["box"][0] < t and e["box"][3] - e["box"][1] < t
             and abs(x - (e["box"][0] + e["box"][2]) / 2) <= t / 2 and abs(y - (e["box"][1] + e["box"][3]) / 2) <= t / 2]
    if grown:
        return min(grown, key=lambda e: math.hypot(x - (e["box"][0] + e["box"][2]) / 2, y - (e["box"][1] + e["box"][3]) / 2))
    return min(inside, key=area) if inside else None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def same_element(a: dict, b: dict, W: float) -> tuple[bool, str]:
    ca = ((a["box"][0] + a["box"][2]) / 2, (a["box"][1] + a["box"][3]) / 2)
    cb = ((b["box"][0] + b["box"][2]) / 2, (b["box"][1] + b["box"][3]) / 2)
    if math.hypot(ca[0] - cb[0], ca[1] - cb[1]) > 0.04 * W:
        return False, "moved"
    for k in (0, 1):
        sa, sb = a["box"][k + 2] - a["box"][k], b["box"][k + 2] - b["box"][k]
        if max(sa, sb) > 1.8 * max(1.0, min(sa, sb)) and max(sa, sb) > 0.03 * W:
            return False, "resized"
    ta, tb = _norm(a["text"]), _norm(b["text"])
    if ta or tb:
        if not (ta and tb) or SequenceMatcher(None, ta, tb).ratio() < 0.75:
            return False, f"text {a['text'][:20]!r} -> {b['text'][:20]!r}"
        return True, "same text"
    na, nb = a["shape"] or a["icon"], b["shape"] or b["icon"]
    if na and nb and na != nb and not (a["icon"] and a["icon"] == b["icon"]) and not (a["shape"] and a["shape"] == b["shape"]):
        return False, f"icon {na} -> {nb}"
    if (a["kind"] == "text") != (b["kind"] == "text"):
        return False, "kind"
    return True, "same icon" if na or nb else "same shape/box"


def _words(s: dict, region) -> set[str]:
    x1, y1, x2, y2 = region
    out = set()
    for e in s["els"]:
        b = e["box"]
        cy = (b[1] + b[3]) / 2
        if y1 <= cy <= y2 and b[2] >= x1 and b[0] <= x2:
            out |= set(_WORD.findall(e["text"].lower()))
    return out


def context_same(sa: dict, sb: dict, a: dict, min_keep: float = 0.6) -> tuple[bool, str]:
    W, H = sa["w"], sa["h"]
    bh = max(a["box"][3] - a["box"][1], 0.05 * H)
    cy = (a["box"][1] + a["box"][3]) / 2
    regions = {"row": (0, cy - bh, W, cy + bh), "title": (0, 0.045 * H, W, 0.13 * H)}
    for name, reg in regions.items():
        wa = _words(sa, reg)
        if len(wa) < 1:
            continue
        keep = len(wa & _words(sb, reg)) / len(wa)
        if keep < min_keep:
            return False, f"{name} changed ({keep:.0%} words kept)"
    return True, "context same"


def recheck(svg_a: str | dict, svg_b: str | dict, pt, nav_ok: bool = True) -> tuple[bool, str]:
    sa = parse(svg_a) if isinstance(svg_a, str) else svg_a
    sb = parse(svg_b) if isinstance(svg_b, str) else svg_b
    a = element_at(sa, pt)
    b = element_at(sb, pt)
    if a is None:  # empty spot on A (padding of a row / card): something must not have appeared, row text must stay
        if b is not None:
            return False, "an element appeared under the tap"
        H = sa["h"]
        probe = dict(box=(pt[0], pt[1] - 0.02 * H, pt[0], pt[1] + 0.02 * H))
        ok2, why2 = context_same(sa, sb, probe)
        return (True, "empty spot, " + why2) if ok2 else (False, "empty spot, " + why2)
    if b is None:
        return False, "element gone"
    ok, why = same_element(a, b, sa["w"])
    if not ok:
        return False, why
    ok2, why2 = context_same(sa, sb, a)
    if ok2:
        return True, why + ", " + why2
    if nav_ok and a["role"] in NAV_ROLES:
        return True, f"{why}, nav ({a['role']}) despite {why2}"
    return False, why2
