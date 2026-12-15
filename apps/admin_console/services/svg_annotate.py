"""Display-only icon-name annotations for observation SVGs served to the Showcase UI.

The SVG saved on disk (``<hash>.svg``) and sent to the LLM is never modified.
When the browser requests ``/api/images/<hash>.svg`` for step cards or replay,
this module appends a ``<g data-ui-overlay="icon-labels">`` overlay right before
``</svg>`` so a human reviewer can see what ``data-icon`` name was recognised on
every icon, button, tile, or icon-folded text label.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_MAX_LABEL_CHARS = 22


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _float_attr(el: ET.Element, name: str) -> float | None:
    raw = el.attrib.get(name)
    if raw is None:
        return None
    m = _NUM_RE.search(raw)
    return float(m.group(0)) if m else None


def _canvas_size(root: ET.Element) -> tuple[float, float]:
    vb = root.attrib.get("viewBox")
    if vb:
        nums = [float(x) for x in _NUM_RE.findall(vb)]
        if len(nums) >= 4 and nums[2] > 0 and nums[3] > 0:
            return nums[2], nums[3]
    w = _float_attr(root, "width") or 720.0
    h = _float_attr(root, "height") or 1280.0
    return w, h


def _path_start_box(d: str) -> tuple[float, float, float, float] | None:
    """Fallback box from the initial moveto command of a path (when non-empty)."""
    m = re.search(r"[Mm]\s*(-?\d+(?:\.\d+)?)[,\s]+(-?\d+(?:\.\d+)?)", d or "")
    if not m:
        return None
    x, y = float(m.group(1)), float(m.group(2))
    return (x, y, x + 24.0, y + 24.0)


def _element_box(el: ET.Element) -> tuple[float, float, float, float] | None:
    tag = _local_tag(el.tag)
    if tag == "rect":
        x, y = _float_attr(el, "x"), _float_attr(el, "y")
        w, h = _float_attr(el, "width"), _float_attr(el, "height")
        if None not in (x, y, w, h):
            return (x, y, x + w, y + h)
    elif tag == "circle":
        cx, cy, r = _float_attr(el, "cx"), _float_attr(el, "cy"), _float_attr(el, "r")
        if None not in (cx, cy, r):
            return (cx - r, cy - r, cx + r, cy + r)
    elif tag == "text":
        x, y = _float_attr(el, "x"), _float_attr(el, "y")
        fs = _float_attr(el, "font-size")
        if x is None or y is None:
            for child in el:
                if _local_tag(child.tag) == "tspan":
                    x = x if x is not None else _float_attr(child, "x")
                    y = y if y is not None else _float_attr(child, "y")
                    fs = fs if fs is not None else _float_attr(child, "font-size")
                    break
        if x is not None and y is not None:
            fs = fs or 22.0
            txt = "".join(el.itertext()).strip()
            est_w = max(fs * 1.5, len(txt) * fs * 0.52)
            anchor = el.attrib.get("text-anchor", "")
            if anchor == "middle":
                x1, x2 = x - est_w / 2.0, x + est_w / 2.0
            elif anchor == "end":
                x1, x2 = x - est_w, x
            else:
                x1, x2 = x, x + est_w
            return (x1, max(0.0, y - fs), x2, y + fs * 0.2)
    elif tag == "path":
        return _path_start_box(el.attrib.get("d", ""))
    elif tag == "g":
        boxes = []
        for child in el:
            if _local_tag(child.tag) in ("rect", "circle"):
                b = _element_box(child)
                if b:
                    boxes.append(b)
        if not boxes:
            for child in el:
                b = _element_box(child)
                if b:
                    boxes.append(b)
        if boxes:
            return (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
    return None


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float], gap: float = 2.0) -> bool:
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])


def _place_pill(
    box: tuple[float, float, float, float],
    pw: float,
    ph: float,
    w: float,
    h: float,
    prefer_above: bool,
    placed: list[tuple[float, float, float, float]],
) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2.0
    px = max(4.0, min(w - pw - 4.0, cx - pw / 2.0))
    above_y = y1 - ph - 4.0
    below_y = y2 + 4.0

    candidates: list[float] = []
    primary, secondary = (above_y, below_y) if prefer_above else (below_y, above_y)
    for base in (primary, secondary):
        if 2.0 <= base <= h - ph - 2.0:
            candidates.append(base)
    # Extra nudges upward/downward if neighbouring icons sit on the same row.
    step = ph + 3.0
    for k in (1, 2, 3):
        for y in (below_y + k * step, above_y - k * step):
            if 2.0 <= y <= h - ph - 2.0:
                candidates.append(y)

    if not candidates:
        py = max(2.0, min(h - ph - 2.0, primary))
        placed.append((px, py, px + pw, py + ph))
        return px, py

    for py in candidates:
        cand = (px, py, px + pw, py + ph)
        if not any(_overlaps(cand, p) for p in placed):
            placed.append(cand)
            return px, py

    py = candidates[0]
    placed.append((px, py, px + pw, py + ph))
    return px, py


def annotate_svg_icons(svg: str) -> str:
    """Return a copy of ``svg`` with human-readable pills showing every recognised ``data-icon``.

    Leaves ``svg`` unchanged when it already has the overlay, contains no ``data-icon``
    attributes, or cannot be parsed as XML.
    """
    if not svg or 'data-icon="' not in svg or 'data-ui-overlay="icon-labels"' in svg:
        return svg
    end_idx = svg.rfind("</svg>")
    if end_idx < 0:
        return svg
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return svg

    w, h = _canvas_size(root)
    items: list[tuple[tuple[float, float, float, float], str, str]] = []
    for el in root.iter():
        icon_name = (el.attrib.get("data-icon") or "").strip()
        if not icon_name:
            continue
        box = _element_box(el)
        if not box:
            continue
        items.append((box, icon_name, _local_tag(el.tag)))

    if not items:
        return svg

    # Sort top-to-bottom, left-to-right for deterministic pill placement.
    items.sort(key=lambda it: (round(it[0][1] / 12.0), it[0][0]))

    fs = max(13.0, round(w * 0.019))
    ph = round(fs * 1.48)
    rx = round(fs * 0.35, 1)
    sw = max(1.5, round(w / 480.0, 1))
    placed: list[tuple[float, float, float, float]] = []
    parts: list[str] = ['<g data-ui-overlay="icon-labels" pointer-events="none">']

    for box, icon_name, tag in items:
        x1, y1, x2, y2 = box
        label = icon_name if len(icon_name) <= _MAX_LABEL_CHARS else icon_name[: _MAX_LABEL_CHARS - 1] + "…"
        pw = round(max(fs * 2.2, len(label) * fs * 0.56 + fs * 0.9))
        # Icons near the top bar read better with labels below; icon-folded text (often bottom tab bar) above.
        prefer_above = (tag == "text") or (y1 >= ph + 16.0 and y2 > h * 0.25)
        px, py = _place_pill(box, pw, ph, w, h, prefer_above, placed)

        # Highlight icon box (skip highlighting text elements to keep text crisp).
        if tag != "text":
            parts.append(
                f'<rect x="{x1:.1f}" y="{y1:.1f}" width="{max(1.0, x2 - x1):.1f}" height="{max(1.0, y2 - y1):.1f}" '
                f'rx="4" fill="#2563eb" fill-opacity="0.10" stroke="#2563eb" stroke-opacity="0.75" stroke-width="{sw}"/>'
            )

        # Subtle leader line if the pill was nudged away from the icon.
        cx = (x1 + x2) / 2.0
        pcx = px + pw / 2.0
        if py > y2 + 6.0:
            parts.append(
                f'<line x1="{cx:.1f}" y1="{y2:.1f}" x2="{pcx:.1f}" y2="{py:.1f}" '
                f'stroke="#2563eb" stroke-opacity="0.65" stroke-width="{max(1.0, sw * 0.8):.1f}"/>'
            )
        elif py + ph < y1 - 6.0:
            parts.append(
                f'<line x1="{cx:.1f}" y1="{y1:.1f}" x2="{pcx:.1f}" y2="{py + ph:.1f}" '
                f'stroke="#2563eb" stroke-opacity="0.65" stroke-width="{max(1.0, sw * 0.8):.1f}"/>'
            )

        ty = py + ph - round(fs * 0.32)
        parts.append(
            f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="{rx}" '
            f'fill="#1d4ed8" fill-opacity="0.90"/>'
            f'<text x="{px + pw / 2.0:.1f}" y="{ty:.1f}" text-anchor="middle" '
            f'font-family="system-ui, -apple-system, sans-serif" font-size="{fs:.0f}" '
            f'font-weight="600" fill="#ffffff">{html.escape(label)}</text>'
        )

    parts.append("</g>")
    overlay = "\n" + "\n".join(parts) + "\n"
    return svg[:end_idx] + overlay + svg[end_idx:]

