"""What the user allowed on one system dialog, and whether the screen still shows that dialog (L-278).

The answer belongs to the dialog it was given on. Two permissions of one app differ in a word or two, less than OCR
differs between two readings of one dialog, so the question is compared as it is drawn and never by its words.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.probe_shots import load_screenshot
from artemis.agents.flash.svg_choice import _box, _kind, _text
from artemis.agents.flash.system_ask import dialog_buttons
from artemis.agents.flash.user_rules import unpack_note

Box = tuple[int, int, int, int]

_STATUS_BAR = 0.045  # the clock is no part of the dialog
_CELL = 1 / 80  # of the screen width, about one letter
_INK = 40  # grey levels between the writing and its background; a label that turns blue is still writing
_CELL_DIFFERS = 0.15
_OTHER_WORDS = 3  # cells: two pictures of one dialog had 0, one word replaced 11 or more

APP_DIALOG = "app dialog"  # in place of the package: drawn by the app over its own page

#: what the user's answer allows on the dialog
NOTHING, PICKED, WORDS, MANUAL = "", "picked", "words", "manual"


def plain(text: Any) -> str:
    return " ".join(str(text or "").lower().split())


def question_areas(elements: list[dict], height: int) -> list[Box]:
    """Where the question is written: all of it down to its longest line, and the lines under that one by one. Below
    the question there may be choices drawn as pictures (precise / approximate), which change when one is chosen, as
    the buttons do when pressed; the question does not."""
    top = min((_box(b)[1] for b in dialog_buttons(elements)), default=height)
    lines = [(len(_text(e)), b) for e in elements
             if _kind(e) == "text" and _text(e) and (b := _box(e)) and _STATUS_BAR * height <= b[1] and b[3] <= top]
    if not lines:
        return []
    end = max(lines)[1][3]
    head = [b for _, b in lines if b[1] < end]
    whole = (min(b[0] for b in head), min(b[1] for b in head), max(b[2] for b in head), max(b[3] for b in head))
    return [whole, *(b for _, b in lines if b[1] >= end)]


def _writing(picture: Any, area: Box) -> Any:
    import numpy as np

    grey = np.asarray(picture.convert("L").crop(area), dtype=np.int16)
    return np.abs(grey - np.median(grey)) > _INK


def _cells_that_differ(before: Any, now: Any, area: Box) -> int:
    cell = max(4, round(before.width * _CELL))
    differs = _writing(before, area) != _writing(now, area)
    rows, cols = max(1, differs.shape[0] // cell), max(1, differs.shape[1] // cell)
    high, wide = min(cell, differs.shape[0]), min(cell, differs.shape[1])
    share = differs[: rows * high, : cols * wide].reshape(rows, high, cols, wide).mean(axis=(1, 3))
    return int((share > _CELL_DIFFERS).sum())


def same_writing(before: Any, now: Any, areas: list[Box]) -> bool:
    return before.size == now.size and sum(_cells_that_differ(before, now, a) for a in areas) < _OTHER_WORDS


class DialogConsent:
    """One system dialog on the screen and the user's answer to it."""

    def __init__(self, package: str, elements: Any, picture: Any, notes: list[Any]) -> None:
        self.package, self._elements = package, elements
        self._picture = load_screenshot(picture)
        self._areas = [] if self._picture is None else question_areas(
            [e for e in elements or [] if isinstance(e, dict)], self._picture.height)
        self.kind, self.buttons, self._text, self._notes = NOTHING, set(), "", len(notes)

    def shown_by(self, picture: Any) -> bool:
        """The picture shows this dialog. Never without a picture: nobody can tell then."""
        now = load_screenshot(picture)
        return bool(self._areas and now is not None and same_writing(self._picture, now, self._areas))

    def is_on(self, package: str, elements: Any, picture: Any) -> bool:
        return package == self.package and (elements is self._elements or self.shown_by(picture))

    def asked_by(self, options: Any) -> bool:
        offered = {plain(o.get("label")) for o in options or [] if isinstance(o, dict)} - {""}
        return any(plain(e.get("text")) in offered for e in self._elements or [] if isinstance(e, dict))

    def answer(self, answer: dict[str, Any], notes: list[Any]) -> None:
        kind = answer.get("type")
        picked = answer.get("labels") or ([answer["label"]] if answer.get("label") else [])
        self.buttons = {plain(p) for p in picked} - {""} if kind in ("option", "options") else set()
        self._text, self._notes = plain(answer.get("text")), len(notes)
        self.kind = PICKED if self.buttons else {"custom": WORDS, "manual": MANUAL}.get(kind, NOTHING)

    def allowed(self, elements: list[dict], notes: list[Any]) -> list[dict] | None:
        """The buttons that may be tapped; ``None``: the user said it in their own words, which the model reads."""
        # the words typed on the card are pinned as a note after it: they are that answer, not a new one
        if self.kind == WORDS or any(plain(unpack_note(n)[1]) != self._text for n in notes[self._notes:]):
            return None
        return [e for e in elements if self.kind == PICKED and plain(e.get("text")) in self.buttons]
