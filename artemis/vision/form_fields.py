"""Form fields seen as a column (L-164): a field that already holds text and a field whose box is not drawn.
Both compare a field with the other fields of the same form, never with fixed colours or words, so the look of
the app does not matter.

* ``column_fields``: a field-shaped box (see ``input_fields.find_input_fields``) holding dark text (a value already
  typed, or a hint darker than the usual grey) is a field when its column already has a sure field, or when it and
  another box of its column both sit under a form label.
* ``column_text_fields``: a line of text lying where a field of the column would be (under a form label, starting
  at the column's text inset) is a field whose box is drawn in the page colour (a disabled field of many kits).

A locked (disabled) field is deliberately not marked: a wrong "locked" makes the AI skip a field it must fill,
while a missed one costs a single tap that changes nothing. Inside a field "low-contrast" is dropped (a hint is
pale on purpose).
"""
from __future__ import annotations

import re
from typing import Any

from artemis.vision.input_fields import _label_above, rect_radius


def _unit(width: int) -> float:
    return max(1.0, width / 360.0)


def _same_column(a: list[int], b: list[int], unit: float) -> bool:
    return abs(a[0] - b[0]) <= 10 * unit and abs(a[2] - b[2]) <= 10 * unit


def _near(a: list[int], b: list[int]) -> bool:
    """Two boxes of one form: the gap between them is at most ~2.5 field heights (a label line + spacing)."""
    h = max(a[3] - a[1], b[3] - b[1])
    gap = max(a[1], b[1]) - min(a[3], b[3])
    return gap <= 2.5 * h


def column_fields(elements: list[dict[str, Any]], sure: set[int], shaped: list[int], width: int,
                  svg: str = "") -> list[int]:
    """Field-shaped boxes that are fields because of their column (see module doc). Both the box and a nearby
    box of its column carry a form label (a search bar over a list row is not a form: n18); a box with no sure
    field in its column must not be a pill (stacked event chips under a date line: emu_s13)."""
    unit = _unit(width)
    by = {int(e["index"]): e for e in elements if e.get("bounds")}
    labelled = {i for i in set(shaped) | set(sure) if i in by and _label_above(tuple(by[i]["bounds"]), elements, unit)}
    out = []
    for i in shaped:
        if i in sure or i not in by:
            continue
        b = by[i]["bounds"]
        peers = [j for j in labelled if j != i and _same_column(b, by[j]["bounds"], unit) and _near(b, by[j]["bounds"])]
        if i not in labelled:
            # its label was not read (OCR missed it): still a field when its column is a form of >= 2 labelled fields
            column = [j for j in labelled if _same_column(b, by[j]["bounds"], unit)]
            if peers and len(column) >= 2:
                out.append(i)
            continue
        if any(j in sure for j in peers):
            out.append(i)
        elif peers and not (svg and rect_radius(svg, i) >= 0.35 * (b[3] - b[1])):
            out.append(i)
    return out


def column_text_fields(elements: list[dict[str, Any]], fields: set[int], width: int) -> list[tuple[int, list[int]]]:
    """(index, field box) of text lines that are fields drawn without a visible box (see module doc)."""
    unit = _unit(width)
    boxes = [e for e in elements if int(e["index"]) in fields and e.get("bounds")
             and _label_above(tuple(e["bounds"]), elements, unit)]
    out = []
    # top to bottom, so a field found here is a reference for the next one (two locked fields in a row)
    for e in sorted(elements, key=lambda x: (x.get("bounds") or [0, 0])[1]):
        b = e.get("bounds")
        if e.get("kind") != "text" or not b or int(e["index"]) in fields or not str(e.get("label") or "").strip():
            continue
        for f in boxes:
            fb = f["bounds"]
            h = fb[3] - fb[1]
            inset = None
            texts_in = [t for t in elements if t is not f and t.get("kind") == "text" and t.get("bounds")
                        and fb[0] <= t["bounds"][0] <= fb[2] and fb[1] <= t["bounds"][1] <= fb[3]]
            # the text of a field box starts at the box's padding; a field without a box starts at the same x
            inset = (texts_in[0]["bounds"][0] - fb[0]) if texts_in else None
            if inset is None:
                inset = max(8 * unit, 0.04 * (fb[2] - fb[0]))  # the box holds its own label (no separate text)
            if abs(b[0] - (fb[0] + inset)) > 10 * unit or b[2] > fb[2]:
                continue
            cy = (b[1] + b[3]) // 2
            box = [fb[0], cy - h // 2, fb[2], cy + (h - h // 2)]
            if not _near(box, fb):
                continue
            if any(o is not e and o.get("bounds") and o["bounds"][1] < box[3] and o["bounds"][3] > box[1]
                   and o["bounds"][0] < box[2] and o["bounds"][2] > box[0] and o.get("kind") != "text"
                   for o in elements):
                continue  # something else drawn in that box: not an undrawn field
            if not _label_above(tuple(box), elements, unit, max_gap=max(20 * unit, 0.6 * h)):
                continue
            out.append((int(e["index"]), box))
            boxes.append({"index": e["index"], "kind": "block", "bounds": box})
            break
    return out


def set_state(svg: str, index: int, state: str) -> str:
    """Write ``data-state`` of element ``data-i=index`` (removed when ``state`` is empty)."""

    def sub(m: re.Match) -> str:
        tag = re.sub(r'\s*data-state="[^"]*"', "", m.group(0), count=1)
        if not state:
            return tag
        return tag.replace(f'data-i="{index}"', f'data-i="{index}" data-state="{state}"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


def _add_error_token(state: str) -> str:
    tokens = str(state or "").split()
    if "error" not in tokens:
        tokens.append("error")
    return " ".join(tokens)


def is_error_hex(hex_color: str) -> bool:
    """Material-style saturated red (same HSV bounds as ``img_to_svg._is_error_color``), pure Python."""
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return False
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return False
    mx, mn = max(r, g, b), min(r, g, b)
    if mx < 100:  # V >= 100 in OpenCV 0..255
        return False
    sat = 0.0 if mx == 0 else (mx - mn) * 255.0 / mx
    if sat < 110.0:
        return False
    diff = mx - mn
    if diff == 0:
        return False
    if mx == r:
        hue_deg = (60.0 * ((g - b) / diff)) % 360.0
    elif mx == g:
        hue_deg = 60.0 * ((b - r) / diff) + 120.0
    else:
        hue_deg = 60.0 * ((r - g) / diff) + 240.0
    # OpenCV Hue is 0..179 (half-degrees): <= 8 or >= 172 <=> <= 16 deg or >= 344 deg
    hue_cv = hue_deg / 2.0
    return hue_cv <= 8.0 or hue_cv >= 172.0


def _alpha_words(text: str) -> list[str]:
    """Tokens containing at least one letter (and no digits)."""
    return [w for w in re.findall(r"[^\s]+", str(text or "")) if any(ch.isalpha() for ch in w) and not any(ch.isdigit() for ch in w)]


def _looks_like_non_numeric_error(text: str) -> bool:
    """Reject prices, percentages, counts, and timestamps ('478.040d', '-36%', 'Giảm 20K', '57.220 10.12 ...').
    Purely character-class based, never hardcoded words."""
    s = str(text or "").strip()
    if len(s) < 2 or "%" in s or "₫" in s:
        return False
    letters = sum(ch.isalpha() for ch in s)
    digits = sum(ch.isdigit() for ch in s)
    if letters < 2:
        return False
    if digits > 0 and (letters < digits * 3 or letters < 8):
        return False
    return True


def propagate_error_states(
    elements: list[dict[str, Any]],
    fields: set[int],
    width: int,
    red_text_indexes: set[int] | None = None,
) -> dict[int, str]:
    """Mark red validation-error text lines and propagate ``error`` to the input field or option group
    immediately above them (L-209, run 2cc0de39).

    Purely visual/geometric (no hardcoded words): a red text line is only promoted to ``data-state="error"``
    when it is non-numeric (excludes red prices/discounts/timestamps) AND sits directly beneath a form
    input, an option group / form outline, or a previously marked error line (wrapped continuation).
    Red prices, tabs, or brand logos outside form context are never marked."""
    unit = _unit(width)
    max_gap = 35 * unit
    cand_ids = set(red_text_indexes or ())
    err_cands = [
        e for e in elements
        if e.get("kind") == "text"
        and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
        and not ({"low-contrast", "strikethrough", "status-bar"} & set(str(e.get("state") or "").split()))
        and (int(e["index"]) in cand_ids or "error" in str(e.get("state") or "").split())
    ]
    if not err_cands:
        return {}
    err_cands.sort(key=lambda e: (int(e["bounds"][1]), int(e["bounds"][0])))

    def _clear_between(top_y: int, bot_y: int, x1: int, x2: int) -> bool:
        if bot_y <= top_y + 4:
            return True
        for o in elements:
            ob = o.get("bounds")
            if not isinstance(ob, (list, tuple)) or len(ob) != 4:
                continue
            oid = int(o["index"])
            if oid in cand_ids or "error" in str(o.get("state") or "").split():
                continue
            if ob[1] >= top_y + 2 and ob[3] <= bot_y - 2 and min(ob[2], x2) > max(ob[0], x1):
                return False
        return True

    def _horizontally_aligned(a: list[int], b: list[int]) -> bool:
        return min(a[2], b[2]) > max(a[0], b[0])

    updates: dict[int, str] = {}
    marked_err_texts: list[list[int]] = []

    def _mark(el: dict[str, Any]) -> None:
        idx = int(el["index"])
        cur = updates.get(idx, str(el.get("state") or ""))
        nxt = _add_error_token(cur)
        if nxt != str(el.get("state") or ""):
            updates[idx] = nxt

    controls = [
        e for e in elements
        if e.get("kind") in ("radio", "checkbox")
        and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
    ]
    all_outlines = [
        e for e in elements
        if e.get("kind") == "outline"
        and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
    ]
    active_outlines = [
        o for o in all_outlines
        if not ({"low-contrast", "disabled"} & set(str(o.get("state") or "").split()))
    ]

    for err in err_cands:
        label = str(err.get("label") or "")
        if not _looks_like_non_numeric_error(label):
            continue
        eb = [int(v) for v in err["bounds"]]

        # 1. Directly below an input field: any non-numeric red text counts (including short "Required" / "Bắt buộc")
        inp_cands = []
        for e in elements:
            if int(e["index"]) not in fields or not isinstance(e.get("bounds"), (list, tuple)) or len(e["bounds"]) != 4:
                continue
            fb = [int(v) for v in e["bounds"]]
            gap = eb[1] - fb[3]
            if -4 * unit <= gap <= max_gap and _horizontally_aligned(fb, eb) \
                    and _clear_between(fb[3], eb[1], min(fb[0], eb[0]), max(fb[2], eb[2])):
                inp_cands.append((gap, e))
        if inp_cands:
            _mark(err)
            _mark(min(inp_cands, key=lambda x: x[0])[1])
            marked_err_texts.append(eb)
            continue

        # 2. Wrapped continuation line right under an already-marked error text (same left margin, e.g. 'này"')
        if any(-4 * unit <= eb[1] - pb[3] <= 20 * unit and abs(eb[0] - pb[0]) <= 20 * unit for pb in marked_err_texts):
            _mark(err)
            marked_err_texts.append(eb)
            continue

        # Below an option group or form outline: require sentence-like length (>= 4 letter-words) so red
        # badges / tags / short labels ("Hết hàng", "Xem Shop", "Nhập kích cỡ") are never flagged as errors.
        if len(_alpha_words(label)) < 4:
            continue

        # 3. Directly below an option-group outline (or form section outline)
        out_cands = []
        for o in active_outlines:
            ob = [int(v) for v in o["bounds"]]
            gap = eb[1] - ob[3]
            if -4 * unit <= gap <= max_gap and _horizontally_aligned(ob, eb) \
                    and _clear_between(ob[3], eb[1], min(ob[0], eb[0]), max(ob[2], eb[2])):
                if any(ob[0] <= (c["bounds"][0] + c["bounds"][2]) / 2 <= ob[2]
                       and ob[1] <= (c["bounds"][1] + c["bounds"][3]) / 2 <= ob[3] for c in controls):
                    out_cands.append((gap, o))
        if out_cands:
            _mark(err)
            _mark(min(out_cands, key=lambda x: x[0])[1])
            marked_err_texts.append(eb)
            continue

        # 4. Directly below radio/checkbox controls (when the group has no enclosing outline)
        ctrl_cands = []
        for c in controls:
            cb = [int(v) for v in c["bounds"]]
            gap = eb[1] - cb[3]
            if -4 * unit <= gap <= max_gap and _clear_between(cb[3], eb[1], eb[0], max(cb[2], eb[2])):
                ctrl_cands.append((gap, c))
        if ctrl_cands:
            _mark(err)
            marked_err_texts.append(eb)
            anchor = min(ctrl_cands, key=lambda x: x[0])[1]
            kind = anchor["kind"]
            same_kind = sorted(
                (c for c in controls if c["kind"] == kind and int(c["bounds"][1]) <= int(anchor["bounds"][1]) + 4),
                key=lambda c: int(c["bounds"][1]),
                reverse=True,
            )
            prev_top = int(anchor["bounds"][1])
            for c in same_kind:
                cb = [int(v) for v in c["bounds"]]
                if c is not anchor and prev_top - cb[3] > 60 * unit:
                    break
                _mark(c)
                prev_top = cb[1]
            continue

        # 5. Directly below a secondary/dimmed outline card inside an errored section (e.g. Grab "Giao gián tiếp"
        # sitting between the errored "Hướng dẫn giao đơn" box and its red error sentence): mark the text only.
        if any(
            -4 * unit <= eb[1] - int(o["bounds"][3]) <= max_gap
            and _horizontally_aligned([int(v) for v in o["bounds"]], eb)
            and _clear_between(int(o["bounds"][3]), eb[1], min(int(o["bounds"][0]), eb[0]), max(int(o["bounds"][2]), eb[2]))
            for o in all_outlines
        ):
            _mark(err)
            marked_err_texts.append(eb)
    return updates
