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
