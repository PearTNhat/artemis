"""Reading one text box of a form from the screen: which box a name means and what is typed in it."""

from __future__ import annotations

from difflib import SequenceMatcher
import re
import unicodedata
from typing import Any

from artemis.agents.flash.form_errors import _fold, _kind, _text, box_key
from artemis.utils.screen_diff import flatten_hierarchy

_COUNTER = re.compile(r"\d+\s*/\s*\d+")
_GLYPH = re.compile(r"\((?:letter|number) (\w{1,2})(?: small)? icon\)")

_COUNTED = re.compile(r"\s*\d{1,4}\s*/\s*\d{1,5}\s*$")  # "abc 3/255"


def _is_text_box(el: dict) -> bool:
    """A frame with a letter counter inside is one too: once filled it is read as named by its text (L-277)."""
    return bool(el.get("editable")) or _kind(el) == "input" or (
        _kind(el) == "outline" and _COUNTED.search(_text(el)) is not None)


def written(el: dict) -> str:
    """The text of an element; a letter or number that stands alone is read as an icon of it (L-336)."""
    if _kind(el) == "text":
        return _text(el)
    glyph = _GLYPH.fullmatch(_text(el)) if _kind(el) == "icon" else None
    return glyph[1] if glyph else ""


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
    key = box_key(label)
    boxes = [e for e in flatten_hierarchy(elements) if _is_text_box(e) and box_key(_text(e)) == key]
    return boxes[0] if len(boxes) == 1 else None


def _lines_in_box(elements: list[dict] | None, bounds: Any, name: str = "") -> list[str]:
    """The text lines typed inside the box, top to bottom: no hint, no "3/255" counter, no title drawn inside."""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return []
    x0, y0, x1, y1 = (int(v) for v in bounds)
    found = []
    for el in flatten_hierarchy(elements):
        b, text = el.get("bounds"), written(el)
        if not text or not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        if "empty" in str(el.get("data_state") or "").split() or _COUNTER.fullmatch(text.strip()):
            continue
        if name and box_key(text) == box_key(name):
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
        own = _COUNTED.sub("", _text(el))
        if note_seen(text, [own]) or value_in_box(text, els, el.get("bounds")):
            hits.append(el)
    return hits


def box_holding(text: str, elements: list[dict] | None) -> dict | None:
    """The one text box that shows ``text`` now, wherever the page moved it. Proves typing only when no box showed the
    text before it (L-252)."""
    hits = boxes_holding(text, elements)
    return hits[0] if len(hits) == 1 else None


def _box_named(name: str, elements: list[dict]) -> dict | None:
    """The box called ``name``, or the frame right under the line that reads ``name``."""
    box = find_text_box(elements, name)
    key = box_key(name)
    if box is not None or not key:
        return box
    lines = [e["bounds"] for e in elements if _kind(e) == "text" and box_key(_text(e)) == key and e.get("bounds")]
    if len(lines) != 1:
        return None
    x0, _, x1, y1 = lines[0]
    under = [
        e for e in elements
        if (_is_text_box(e) or _kind(e) == "outline") and (b := e.get("bounds")) and b[1] >= y1 - 4
        and b[0] <= (x0 + x1) / 2 <= b[2] and b[1] - y1 <= 3 * (y1 - lines[0][1])
    ]
    return min(under, key=lambda e: e["bounds"][1], default=None)


def _written_in(box: dict, elements: list[dict], names: tuple[str, ...]) -> list[str]:
    """What is written in the box, without its name, its hint (or a piece of it) and its counter."""
    if "empty" in str(box.get("data_state") or "").split():
        return []
    drop = [_fold(n) for n in names if _fold(n)]
    pale = {_text(e) for e in elements if "low-contrast" in str(e.get("data_state") or "").split()}
    lines = [t for t in _lines_in_box(elements, box.get("bounds")) if t not in pale]
    if _kind(box) != "text":
        lines = [_COUNTED.sub("", _text(box)), *lines]
    return [t for t in lines if _fold(t) and not any(_fold(t) in d for d in drop)]


class TypedBox:
    """One text box before the system types into it, to tell afterwards whether the text went in (L-277)."""

    def __init__(self, box: dict, elements: Any, *names: str) -> None:
        """``names``: the title of the box first, then its hint."""
        self._names = (names[0] if names else "", *names[1:], _text(box))
        els = flatten_hierarchy(elements)
        self.held = _written_in(box, els, self._names)
        if not self.held:
            self._names += tuple(_lines_in_box(els, box.get("bounds")))  # a hint of two lines, read apart
        self.reads = ""  # what the screen shows, when its digits are not those of the text

    def holds(self, text: str, elements: Any) -> bool:
        """The box was empty and has text now: that is the typing, however OCR reads it. A box that held text must
        now hold something else, close to ``text``."""
        from artemis.agents.flash.form_extras import note_seen

        self.reads = ""
        els = flatten_hierarchy(elements)
        box = _box_named(self._names[0], els)
        now = _written_in(box, els, self._names) if box is not None else []
        if not now:
            return False
        if any(note_seen(text, [t]) for t in [*now, "".join(now)]):
            return True
        shown = " ".join(now)
        if self.held and (same_text(self.held, now) or SequenceMatcher(None, _fold(text), _fold(shown)).ratio() < 0.6):
            return False
        if re.findall(r"\d", shown) != re.findall(r"\d", text):
            self.reads = shown
        return True


def same_text(a: str | list[str], b: str | list[str]) -> bool:
    """Equal but for spaces and line wraps: accents, case and punctuation count. For deciding whether text may be
    replaced; ``value_in_box`` forgives OCR and would take "A12" for "A-12"."""

    def flat(t: str | list[str]) -> str:
        return "".join(unicodedata.normalize("NFC", t if isinstance(t, str) else "".join(t)).split())

    return bool(flat(a)) and flat(a) == flat(b)
