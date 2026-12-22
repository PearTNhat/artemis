"""Reading one text box of a form from the screen: which box a name means and what is typed in it."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from artemis.agents.flash.form_errors import _fold, _kind, _text
from artemis.utils.screen_diff import flatten_hierarchy

_COUNTER = re.compile(r"\d+\s*/\s*\d+")


def _is_text_box(el: dict) -> bool:
    return bool(el.get("editable")) or _kind(el) == "input"


def matches_note(label: str, note: dict[str, Any] | None) -> bool:
    """The box's name is the card note's title or hint (the SVG reader names a box by the line above it)."""
    key = _fold(label)
    if not key or not isinstance(note, dict):
        return False
    for raw in (note.get("title"), note.get("hint")):
        other = _fold(str(raw or ""))
        if other and (other == key or (min(len(other), len(key)) >= 8 and (other in key or key in other))):
            return True
    return False


def find_text_box(elements: list[dict] | None, label: str) -> dict | None:
    """The one text box on the screen named ``label`` (indices change when the keyboard opens)."""
    key = _fold(label)
    boxes = [e for e in flatten_hierarchy(elements) if _is_text_box(e) and _fold(_text(e)) == key]
    return boxes[0] if len(boxes) == 1 else None


def _lines_in_box(elements: list[dict] | None, bounds: Any, name: str = "") -> list[str]:
    """The text lines typed inside the box, top to bottom: no hint, no "3/255" counter, no title drawn inside."""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return []
    x0, y0, x1, y1 = (int(v) for v in bounds)
    found = []
    for el in flatten_hierarchy(elements):
        b, text = el.get("bounds"), _text(el)
        if _kind(el) != "text" or not text or not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        if "empty" in str(el.get("data_state") or "").split() or _COUNTER.fullmatch(text.strip()):
            continue
        if name and _fold(text) == _fold(name):
            continue
        if x0 <= (b[0] + b[2]) / 2 <= x1 and y0 <= (b[1] + b[3]) / 2 <= y1:
            found.append((b[1], b[0], text))
    return [t for _, _, t in sorted(found)]


def value_in_box(text: str, elements: list[dict] | None, bounds: Any) -> bool:
    """The box shows ``text``, on one line or wrapped over several."""
    from artemis.agents.flash.form_extras import note_seen

    lines = _lines_in_box(elements, bounds)
    return any(note_seen(text, [t]) for t in [*lines, "".join(lines)])


def boxes_holding(text: str, elements: list[dict] | None) -> list[dict]:
    """The text boxes that show ``text``. A box that holds text can be read as
    named by that text, with its counter ("abc 3/255"), instead of by its title (L-251)."""
    from artemis.agents.flash.form_extras import note_seen

    els = flatten_hierarchy(elements)
    hits = []
    for el in els:
        focused = "focused" in str(el.get("data_state") or "").split()
        if not (_is_text_box(el) or focused) or "empty" in str(el.get("data_state") or "").split():
            continue
        own = re.sub(r"\s*\d{1,4}\s*/\s*\d{1,5}\s*$", "", _text(el))
        if note_seen(text, [own]) or value_in_box(text, els, el.get("bounds")):
            hits.append(el)
    return hits


def box_holding(text: str, elements: list[dict] | None) -> dict | None:
    """The one text box that shows ``text`` now, wherever the page moved it. Proves typing only when no box showed the
    text before it (L-252)."""
    hits = boxes_holding(text, elements)
    return hits[0] if len(hits) == 1 else None


def same_text(a: str | list[str], b: str | list[str]) -> bool:
    """Equal but for spaces and line wraps: accents, case and punctuation count. For deciding whether text may be
    replaced; ``value_in_box`` forgives OCR and would take "A12" for "A-12"."""

    def flat(t: str | list[str]) -> str:
        return "".join(unicodedata.normalize("NFC", t if isinstance(t, str) else "".join(t)).split())

    return bool(flat(a)) and flat(a) == flat(b)
