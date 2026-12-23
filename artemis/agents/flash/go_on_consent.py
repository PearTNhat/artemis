"""What the user's "go on" covers: finishing the step whose button they agreed to, and nothing after it (L-260).

The app may keep the user on that step (a box is missing, the button is greyed out). Once that is settled the system
taps the button again without a second card. Another page is another question, however much it looks like this one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from artemis.agents.flash.form_answer_scope import page_texts
from artemis.agents.flash.form_card_trim import _name, _same_title
from artemis.agents.flash.form_errors import _empty_box, open_required_items, tap_form_errors
from artemis.agents.flash.svg_choice import _box, _flag, _kind, _text
from artemis.mcp.tap_safety_judge import element_label

_MAX_TAPS = 3
_TITLE_BAND = 0.13
#: the share of the step's texts that must stay. An error or typed text took half of them in run 2755d873; without a
#: title to go by it takes more
_KEPT, _KEPT_NO_TITLE = 0.4, 0.6
_CHOICES = ("radio", "checkbox", "switch")


def page_title(elements: list[dict[str, Any]], height: int) -> str:
    """The topmost line of the header band, as drawn; ``""`` when there is none."""
    lines = [(b[1], _text(e)) for e in elements if (b := _box(e)) and b[1] < _TITLE_BAND * height
             and "status-bar" not in str(e.get("data_state") or "") and sum(c.isalpha() for c in _text(e)) >= 3]
    return min(lines)[1] if lines else ""


def _choice_names(elements: list[dict[str, Any]]) -> set[str]:
    return {_name(_text(e)) for e in elements if _kind(e) in _CHOICES and _text(e)}


def _look(elements: list[dict[str, Any]]) -> frozenset[tuple[str, str, bool]]:
    return frozenset((_text(e), str(e.get("data_state") or ""), _flag(e, "unavailable")) for e in elements)


@dataclass
class GoOnConsent:
    label: str
    step: list[dict[str, Any]]  # the page the user agreed on; it never moves on to a later page
    height: int
    taps: int = 0
    held: frozenset | None = None  # the page as it was when the app held the user back

    def same_step(self, now: list[dict[str, Any]]) -> bool:
        """Evidence that this is still the step the user agreed on; ``False`` when there is not enough."""
        if _look(now) == _look(self.step):
            return True
        own = {t for e in (*self.step, *now) if element_label(e) == self.label for t in page_texts([e])}
        before, after = page_texts(self.step) - own, page_texts(now) - own
        choices, choices_now = _choice_names(self.step), _choice_names(now)
        if not before or (choices and choices_now and not choices & choices_now):
            return False
        title, title_now = page_title(self.step, self.height), page_title(now, self.height)
        least = _KEPT_NO_TITLE
        if title and title_now:
            if _same_title(title, title_now):
                least = _KEPT
            elif not page_texts([{"text": title_now}]) & before:  # else the page only scrolled
                return False
        return len(before & after) >= least * len(before)

    def held_back(self, now: list[dict[str, Any]], button: dict[str, Any] | None) -> bool:
        """After a tap: the app kept the user on this step, and shows what it still wants."""
        if not self.same_step(now):
            return False
        here = next((e for e in now if element_label(e) == self.label), None)
        empty = {_text(e) for e in self.step if _empty_box(e, self.step)}
        old = _look(self.step)
        return bool(
            tap_form_errors(self.step, now, same_screen=True, unchanged=_look(now) == old, tapped=button)
            or open_required_items(now)
            or here is None or _flag(here, "unavailable")
            or any("focused" in str(e.get("data_state") or "") and (_text(e), str(e.get("data_state") or ""), False) not in old
                   for e in now)
            or any(_empty_box(e, now) and _text(e) not in empty for e in now))

    def hold(self, now: list[dict[str, Any]]) -> None:
        self.held = _look(now)

    def covers(self, now: list[dict[str, Any]]) -> bool:
        """The system may tap again by itself: what held the step back has changed since."""
        return self.held is not None and self.taps < _MAX_TAPS and _look(now) != self.held and self.same_step(now)
