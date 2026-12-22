"""Text input fields on a screenshot, from the SVG elements and the image only (no UI tree).

A field the user has not typed into yet looks like a wide box with one line of left-aligned text and empty
space to its right. Plain left-aligned rows (a settings row, a list row) look the same, so one more sign of a
field is required: the box has a search / microphone icon, or its text is a pale hint starting at the box's
left padding. A coloured fill (an action button) or centred text (a button) rules a box out. Geometry, colour
and the icon names the converter already gives; no app or word lists.
"""
from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np

_TEXT = re.compile(r'<text\b([^>]*)>([^<]*)</text>')
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')
DEBUG: list | None = None
_FIELD_ICONS = ("search", "microphone", "mic ", "magnif", "zoom")


def _attrs(s: str) -> dict[str, str]:
    return dict(_ATTR.findall(s))


def svg_texts(svg: str) -> list[dict[str, Any]]:
    """Every drawn text line: x, baseline y, font size, anchor, content."""
    out = []
    for m in _TEXT.finditer(svg):
        a = _attrs(m.group(1))
        try:
            out.append({"x": float(a.get("x", 0)), "y": float(a.get("y", 0)), "fs": float(a.get("font-size", 0) or 0),
                        "anchor": a.get("text-anchor", "start"), "text": m.group(2)})
        except ValueError:
            continue
    return out


def rect_radius(svg: str, index: int) -> float:
    m = re.search(rf'<rect\b[^>]*\bdata-i="{index}"[^>]*>', svg)
    if not m:
        return 0.0
    try:
        return float(_attrs(m.group(0)).get("rx", 0) or 0)
    except ValueError:
        return 0.0


def _ink_contrast(img: np.ndarray, box: tuple[int, int, int, int]) -> float | None:
    """Luminance gap between the text ink and the background inside ``box`` (0..255); None if unmeasurable or
    the ink is coloured (a placeholder is neutral grey; blue / red text is a link or a label)."""
    x1, y1, x2, y2 = (int(v) for v in box)
    reg = img[max(0, y1):y2, max(0, x1):x2]
    if reg.size == 0:
        return None
    g = reg.mean(axis=2) if reg.ndim == 3 else reg.astype(float)
    bg = float(np.median(g))
    # a hint is pale ink on its box: darker than a light box, lighter than a dark one. Ink on the other side
    # (white text on a light coloured chip) is a label, not a hint.
    dev = (bg - g) if bg >= 128 else (g - bg)
    mask = dev > 12
    ink = dev[mask]
    if ink.size < 15:
        return None
    strong = mask & (dev >= np.percentile(ink, 60))
    if reg.ndim == 3 and strong.any():
        col = np.median(reg[strong].astype(float), axis=0)
        if col.max() - col.min() > 40:
            return None
    return float(np.percentile(ink, 90))


def _saturated(img: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """The box's own fill (its median colour) is clearly coloured, not white / grey / black."""
    x1, y1, x2, y2 = box
    reg = img[max(0, y1):y2, max(0, x1):x2]
    if reg.ndim != 3 or reg.size == 0:
        return False
    med = np.median(reg.reshape(-1, 3), axis=0)
    return float(med.max() - med.min()) > 40


def _crosses(ob: Any, box: tuple[int, int, int, int]) -> bool:
    """``ob`` partly overlaps ``box`` (neither holds the other) by more than 5% of ``box``."""
    if not ob:
        return False
    a1, b1, a2, b2 = (int(v) for v in ob)
    x1, y1, x2, y2 = box
    iw, ih = min(a2, x2) - max(a1, x1), min(b2, y2) - max(b1, y1)
    if iw <= 0 or ih <= 0:
        return False
    inside = a1 >= x1 - 4 and b1 >= y1 - 4 and a2 <= x2 + 4 and b2 <= y2 + 4
    holds = a1 <= x1 + 4 and b1 <= y1 + 4 and a2 >= x2 - 4 and b2 >= y2 - 4
    return not inside and not holds and iw * ih > 0.05 * (x2 - x1) * (y2 - y1)


def find_input_fields(elements: list[dict[str, Any]], svg: str, img: np.ndarray | None, width: int,
                      shaped: list[int] | None = None,
                      placeholders: list[int] | None = None) -> list[int]:
    """Indexes of block/outline elements that are text input fields (not typed into yet). ``shaped`` collects the
    boxes that have a field's shape but no hint or field icon (a field holding a value: see form_fields, L-164).
    ``placeholders`` collects the subset of returned fields whose inside text was measured as pale neutral-grey
    placeholder ink (``_ink_contrast < 160``)."""
    unit = max(1.0, width / 360.0)
    texts = svg_texts(svg)
    icons = [e for e in elements if e.get("kind") == "icon" and e.get("bounds")]
    out = []
    for e in elements:
        b = e.get("bounds")
        state = str(e.get("state") or "").split()
        if e.get("kind") not in ("block", "outline") or not b or "covered" in state:
            continue
        x1, y1, x2, y2 = (int(v) for v in b)
        w, h = x2 - x1, y2 - y1
        if w < 0.45 * width or not (30 * unit <= h <= 80 * unit):
            continue
        inside = [t for t in texts if x1 <= t["x"] <= x2 and y1 <= t["y"] - 0.35 * t["fs"] <= y2 and t["text"].strip()]
        rows = {round((t["y"]) / max(1.0, 0.6 * t["fs"])) for t in inside}
        if len(rows) > 1 or any(t["anchor"] != "start" for t in inside):
            continue  # two lines (title + summary row) or centred text (a button)
        if inside:
            xs = sorted(t["x"] for t in inside)
            ends = sorted(t["x"] + 0.55 * t["fs"] * len(t["text"]) for t in inside)
            if len(xs) > 1 and xs[-1] - ends[0] > 0.15 * w:
                continue  # a label and a far value on one line (a button with its price), not a field
            left = min(t["x"] for t in inside)
            right = max(t["x"] + 0.55 * t["fs"] * len(t["text"]) for t in inside)
            if left - x1 > 0.35 * w or right > x1 + 0.85 * w:
                continue  # not left-aligned with room to type
            if left - x1 > 0.12 * w and abs((left + right) / 2 - (x1 + x2) / 2) < 0.06 * w:
                continue  # text centred in the box: a button
        if img is not None and _saturated(img, (x1, y1, x2, y2)):
            continue  # a coloured fill is an action button; fields are white / grey / dark
        # a field has its own place on the page; a box lying across other elements floats over them (a toast)
        if any(_crosses(o.get("bounds"), (x1, y1, x2, y2)) for o in elements if o is not e):
            continue
        in_icons = [i for i in icons if x1 <= (i["bounds"][0] + i["bounds"][2]) / 2 <= x2
                    and y1 <= (i["bounds"][1] + i["bounds"][3]) / 2 <= y2]
        names = [f'{i.get("icon") or ""} {i.get("label") or ""}'.lower() for i in in_icons]
        field_icon = any(any(k in n for k in _FIELD_ICONS) for n in names)
        pill = rect_radius(svg, int(e["index"])) >= 0.35 * h  # kept for the debug trace only
        hint = False
        if img is not None and inside:
            fs = max(t["fs"] for t in inside)
            ty = min(t["y"] for t in inside)
            c = _ink_contrast(img, (left, int(ty - fs), int(min(right, x2)), int(ty + 0.25 * fs)))
            hint = c is not None and c < 160  # placeholder grey (#757575 ~ 138); typed / label text is near black (> 190)
        # a hint starts at the field's left padding; a dimmed button's label sits further in. The pill shape is
        # shared with chips and event bars, so it is not enough on its own (emu_s13 event chips, a phone row).
        near_left = bool(inside) and left - x1 <= 0.12 * w
        if DEBUG is not None:
            DEBUG.append((int(e["index"]), hint, field_icon, pill, near_left))  # benchmark trace
        if hint and img is not None:
            reg = img[max(0, y1):y2, max(0, x1):x2]
            # on a dark box a pale line is also a toast / snackbar message; there it needs a form label above
            hint = reg.size > 0 and (float(np.median(reg)) >= 128 or _label_above((x1, y1, x2, y2), elements, unit) is not None)
        if field_icon or (hint and near_left):
            out.append(int(e["index"]))
            if hint and placeholders is not None:
                placeholders.append(int(e["index"]))
        elif shaped is not None and near_left:
            shaped.append(int(e["index"]))
    return out


def mark_input_kind(svg: str, index: int) -> str:
    """Write element ``data-i=index`` as ``data-kind="input"`` (its label stays: the hint or current text)."""

    def sub(m: re.Match) -> str:
        tag = m.group(0)
        if 'data-kind="' in tag:
            return re.sub(r'data-kind="[^"]*"', 'data-kind="input"', tag, count=1)
        return tag.replace(f'data-i="{index}"', f'data-kind="input" data-i="{index}"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


# --- fields with no text of their own: an empty box or an underline under a form label (L-145) -----------------

_RECT = re.compile(r'<rect\b([^>]*)/?>')


def _label_above(box: tuple[int, int, int, int], elements: list[dict[str, Any]], unit: float,
                 max_gap: float | None = None) -> str | None:
    """The form label right above a field: a text line ending just over the box top, starting at its left edge."""
    x1, y1 = box[0], box[1]
    best = None
    for e in elements:
        b = e.get("bounds")
        if e.get("kind") != "text" or not b or not str(e.get("label") or "").strip():
            continue
        th = b[3] - b[1]
        gap = max(14 * unit, 1.2 * th) if max_gap is None else max_gap
        if b[3] <= y1 + 2 and y1 - b[3] <= gap and abs(b[0] - x1) <= 24 * unit:
            if best is None or b[3] > best["bounds"][3]:
                best = e
    return str(best["label"]).strip() if best else None


def _neutral(img: np.ndarray | None, box: tuple[int, int, int, int]) -> bool:
    return img is None or not _saturated(img, box)


def empty_field_boxes(svg: str, elements: list[dict[str, Any]], img: np.ndarray | None, width: int,
                      shapes: list[tuple[int, int, int, int]] = ()) -> list[tuple[tuple[int, int, int, int], str, bool]]:
    """Unnumbered empty boxes (no text, no icon inside) of field size with a form label right above them:
    an empty input field (run 2026-12-14 form page: Email / Password boxes had no element at all). A box with
    no label above (a loading placeholder) is left alone. ``shapes``: outlines the converter drew only as a
    stroke path (an empty dark field, run d4a88643: "Ghi chú" had no rect at all). Returns (box, label,
    True when the box is an unnumbered <rect> of the SVG / False when it is one of ``shapes``)."""
    unit = max(1.0, width / 360.0)
    out = []
    boxes: list[tuple[tuple[int, int, int, int], bool]] = []
    for m in _RECT.finditer(svg):
        a = _attrs(m.group(1))
        if "data-i" in a or a.get("data-kind") not in ("block", "outline") or a.get("data-label"):
            continue
        try:
            x, y, w, h = (int(float(a[k])) for k in ("x", "y", "width", "height"))
        except (KeyError, ValueError):
            continue
        boxes.append(((x, y, x + w, y + h), True))
    for sb in shapes:
        sb = tuple(int(v) for v in sb)
        if not any(_overlap(sb, b) > 0.8 for b, _ in boxes) and not any(
                e.get("bounds") and _overlap(sb, tuple(e["bounds"])) > 0.8 for e in elements):
            boxes.append((sb, False))
    for box, is_rect in boxes:
        x, y, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
        if w < 0.45 * width or not (30 * unit <= h <= 80 * unit) or not _neutral(img, box):
            continue
        if any(e.get("bounds") and not caret_mark(e, box, unit) and x <= (e["bounds"][0] + e["bounds"][2]) / 2 <= x + w
               and y <= (e["bounds"][1] + e["bounds"][3]) / 2 <= y + h for e in elements):
            continue  # something inside: not empty
        label = _label_above(box, elements, unit)
        if label:
            out.append((box, label, is_rect))
    return out


def caret_mark(e: dict[str, Any], box: tuple[int, int, int, int], unit: float) -> bool:
    """The text cursor of an empty focused box, read as an icon: a hairline bar at the box's left padding (L-251)."""
    b = e.get("bounds")
    if e.get("kind") != "icon" or not b:
        return False
    w, h = b[2] - b[0], b[3] - b[1]
    return (w <= 3 * unit and h >= 5 * max(1, w) and 0.25 * (box[3] - box[1]) <= h
            and box[0] <= b[0] <= box[0] + 24 * unit and box[1] <= b[1] and b[3] <= box[3])


_COUNTER = re.compile(r"^\s*\d{1,4}\s*/\s*\d{1,5}\s*$")


def multiline_field_boxes(svg: str, elements: list[dict[str, Any]], img: np.ndarray | None,
                          width: int) -> list[tuple[tuple[int, int, int, int], str, list[int]]]:
    """Unnumbered tall boxes that are multi-line text inputs (L-220, Grab ``4a244be7``: "Thêm hướng dẫn…" box
    holding a two-line pale hint and a "0/255" counter was never a field, so the red error under it was lost).

    A box is one when it is wide, taller than a one-line field, has a neutral fill, and everything inside it is
    a pale hint starting at its top-left padding, plus at most a character counter ("0/255") at its
    bottom-right. A card (dark title text) or a button (centred / coloured) never qualifies. Returns
    (box, name, indexes of the hint elements inside); the name is the form label right above the box, else
    the hint itself."""
    if img is None:
        return []
    unit = max(1.0, width / 360.0)
    h_img = img.shape[0]
    out = []
    for m in _RECT.finditer(svg):
        a = _attrs(m.group(1))
        if "data-i" in a or a.get("data-kind") not in ("block", "outline"):
            continue
        try:
            x, y, w, h = (int(float(a[k])) for k in ("x", "y", "width", "height"))
        except (KeyError, ValueError):
            continue
        box = (x, y, x + w, y + h)
        if w < 0.6 * width or not (80 * unit < h <= 0.3 * h_img) or _saturated(img, box):
            continue
        inside = [e for e in elements if e.get("bounds")
                  and x <= (e["bounds"][0] + e["bounds"][2]) / 2 <= x + w
                  and y <= (e["bounds"][1] + e["bounds"][3]) / 2 <= y + h]
        if not inside or any(e.get("kind") not in ("text", None) for e in inside):
            continue
        counters = [e for e in inside if _COUNTER.match(str(e.get("label") or ""))]
        hints = [e for e in inside if e not in counters]
        if not hints or len(counters) > 1:
            continue
        if any(c["bounds"][0] < x + 0.6 * w or c["bounds"][1] < y + 0.5 * h for c in counters):
            continue  # a counter sits at the bottom-right corner
        top = min(hints, key=lambda e: e["bounds"][1])
        if top["bounds"][0] - x > 0.12 * w or top["bounds"][1] - y > 0.35 * h:
            continue  # a hint starts at the top-left padding
        pale = True
        for e in hints:
            c = _ink_contrast(img, tuple(int(v) for v in e["bounds"]))
            if c is None or c >= 160:
                pale = False
                break
        if not pale:
            continue
        label = _label_above(box, elements, unit, max_gap=20 * unit)
        name = label or " ".join(str(e.get("label") or "") for e in sorted(hints, key=lambda e: e["bounds"][1]))
        out.append((box, name.strip(), [int(e["index"]) for e in hints]))
    return out


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection over union (a field box inside a big section box is not the same box)."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / max(1, union)


def underline_fields(dividers: list[tuple[int, int, int, int]], elements: list[dict[str, Any]],
                     img: np.ndarray | None, width: int) -> list[tuple[tuple[int, int, int, int], str, int | None]]:
    """Fields drawn as an underline only: a horizontal line (not edge to edge, >= 40% of the screen) in a darker
    neutral grey than a list divider, with the field's line of text (a hint or a value) or empty space right
    above it. Returns (field box, label, index of the text element above or None when the field is empty)."""
    unit = max(1.0, width / 360.0)
    out = []
    for x1, y1, x2, y2 in dividers:
        if x2 - x1 < 0.4 * width or y2 - y1 > 5 * unit or x1 <= 0.02 * width or x2 >= 0.98 * width:
            continue  # a field's underline has page margins on both sides; a line running off an edge divides rows
        if img is not None:
            row = img[max(0, (y1 + y2) // 2), max(0, x1):x2].astype(np.int16)
            if row.size == 0:
                continue
            col = np.median(row, axis=0)
            if col.max() - col.min() > 30 or col.mean() > 200:
                continue  # coloured (a tab indicator) or a faint list divider
            above = img[max(0, int(y1 - 6 * unit)):max(1, int(y1 - 2 * unit)), max(0, x1):x2]
            if above.size == 0 or float(np.median(above)) - col.mean() < 25:
                continue  # not darker than the page over it: a light seam between two grey areas, a slider track
        band = (x1, int(y1 - 44 * unit), x2, y1)
        inside = [e for e in elements if e.get("bounds")
                  and band[0] - 4 <= (e["bounds"][0] + e["bounds"][2]) / 2 <= band[2]
                  and band[1] <= (e["bounds"][1] + e["bounds"][3]) / 2 <= band[3]]
        texts = [e for e in inside if e.get("kind") == "text"]
        if len(texts) > 1:
            # the field's own label can sit in the band too (a compact underline field, Materialize): keep the
            # lowest line when every other line ends above it
            low = max(texts, key=lambda e: e["bounds"][3])
            if all(t is low or t["bounds"][3] <= low["bounds"][1] + 2 for t in texts):
                inside = [e for e in inside if e is low or e.get("kind") != "text"]
                texts = [low]
        if len(texts) > 1 or any(e.get("kind") not in ("text", "icon") for e in inside):
            continue
        if texts:
            t = texts[0]
            lead = t["bounds"][0] - x1
            icon_before = any(e.get("kind") == "icon" and x1 - 8 * unit <= e["bounds"][0] < t["bounds"][0]
                              for e in inside)
            if lead < -8 * unit or (lead > 24 * unit and not icon_before):
                continue  # the text must start on the line, at its left edge or after a leading icon
            label = _label_above((x1, t["bounds"][1], x2, y1), elements, unit) or str(t.get("label") or "")
            out.append(((x1, t["bounds"][1] - 4, x2, y2), label, int(t["index"])))
        else:
            # an empty underline's own height is unknown (the band is a guess): allow a wider gap to its label
            label = _label_above(band, elements, unit, max_gap=30 * unit)
            if label:
                out.append(((x1, band[1], x2, y2), label, None))
    return out


def field_under_label(label: dict[str, Any], elements: list[dict[str, Any]], width: int) -> dict[str, Any] | None:
    """The input field a form label names: an editable element starting right under the label, left-aligned with
    it (the same geometry as ``_label_above``, read the other way). None when ``label`` is itself an input, has
    no text, or no field sits right under it. Run 1677de7e: input_text was aimed at the "Mật khẩu" label line
    instead of its box; Chrome kept the old focus, a native app would have typed into nothing."""
    b = label.get("bounds")
    if not b or label.get("editable") or label.get("data_kind") not in (None, "text"):
        return None
    if not str(label.get("text") or label.get("label") or "").strip():
        return None
    unit = max(1.0, width / 360.0)
    th = b[3] - b[1]
    gap = max(30 * unit, 1.2 * th)
    best = None
    for e in elements:
        f = e.get("bounds")
        if e is label or not f or not (e.get("editable") or e.get("data_kind") == "input"):
            continue
        if b[3] <= f[1] + 2 and f[1] - b[3] <= gap and abs(f[0] - b[0]) <= 24 * unit:
            if best is None or f[1] < best["bounds"][1]:
                best = e
    return best


def masked_dots(img: np.ndarray | None, box: Any) -> int:
    """Number of password mask dots (a row of >= 3 filled round dots of one size, evenly spaced) inside a field
    box, 0 when there is none. OCR reads such a row as garbage ("On", "0000", a "keyboard icon" fragment); the
    dot count is the length typed. Shape only: the dots of any app or language."""
    if img is None or not box:
        return 0
    h_img, w_img = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    x1, y1, x2, y2 = max(0, x1 + 4), max(0, y1 + 4), min(w_img, x2 - 4), min(h_img, y2 - 4)
    if x2 - x1 < 20 or y2 - y1 < 10:
        return 0
    crop = img[y1:y2, x1:x2]
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bg = float(np.median(gray))
    ink = (np.abs(gray.astype(np.int16) - bg) > 60).astype(np.uint8)  # dots on a light or a dark field
    n, _lab, stats, cents = cv2.connectedComponentsWithStats(ink, 8)
    dots = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < 3 or h < 3 or w > 40 or h > 40 or not 0.7 <= w / h <= 1.4:
            continue
        if area / float(w * h) < 0.55:
            continue
        dots.append((float(cents[i][0]), float(cents[i][1]), float(max(w, h))))
    if len(dots) < 3:
        return 0
    size = float(np.median([d[2] for d in dots]))
    yc = float(np.median([d[1] for d in dots]))
    row = sorted(d for d in dots if abs(d[2] - size) <= 0.35 * size + 1 and abs(d[1] - yc) <= 0.5 * size + 1)
    if len(row) < 3:
        return 0
    steps = np.diff([d[0] for d in row])
    if steps.min() < size or steps.max() > 3.5 * size or steps.std() > 0.25 * steps.mean() + 1:
        return 0
    return len(row)

