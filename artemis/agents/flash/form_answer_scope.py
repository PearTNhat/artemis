"""Which form the text of an answered card belongs to, and when that form was left (L-243).

Names alone cannot tell two items that use one form template apart, so what the user typed is dropped once the form
is left. The cost of a wrong drop is one more question; the cost of a wrong keep is item A's note on item B.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_errors import _fold, _text
from artemis.agents.flash.tap_targets import tap_targets
from artemis.utils.screen_diff import flatten_hierarchy

_SAME_PAGE = 0.3  # the share of texts kept, as in ``_update_form_selection_evidence``
_TOP_BAND, _BOTTOM_BAND = 0.12, 0.85
_TAPS = ("click", "long_press", "click_sequence")


def card_context(card: dict[str, Any] | None) -> dict[str, list[str]]:
    """Folded names a form card showed besides its note box: ``titles`` of its groups, ``names`` of its options and
    text fields. What the user typed on that card belongs to the form that shows them."""
    if not isinstance(card, dict):
        return {}
    titles, names = [], []
    for opt in card.get("options") or []:
        if isinstance(opt, dict) and "kind" not in opt:
            names.append(opt.get("label"))
            titles.append(opt.get("group"))
    names += [f.get("label") for f in (card.get("extras") or {}).get("fields") or [] if isinstance(f, dict)]

    def folded(raw: list) -> list[str]:
        return sorted({k for n in raw if len(k := _fold(str(n or ""))) >= 3})

    return {"titles": folded(titles), "names": folded(names)}


def same_form(after: list[dict] | None, context: dict[str, list[str]] | None, label: str = "") -> bool:
    """The screen shows a group title of the answered card, or two of its other names on two different lines. The
    box's own name (``label``) proves nothing, and one name alone may be on any form ("Other")."""
    own = _fold(label)
    shown = {_fold(_text(e)) for e in flatten_hierarchy(after) if _text(e)}

    def lines(name: str) -> set[str]:
        if own and (name == own or (len(name) >= 8 and (name in own or own in name))):
            return set()
        return {s for s in shown if s == name or (len(name) >= 8 and name in s)}

    ctx = context or {}
    if any(lines(t) for t in ctx.get("titles") or []):
        return True
    hits = [found for n in ctx.get("names") or [] if (found := lines(n))]
    return len(hits) >= 2 and len(set().union(*hits)) >= 2


def _texts(elements: list[dict] | None) -> set[str]:
    return {_fold(_text(e)) for e in flatten_hierarchy(elements) if _text(e) and not e.get("is_keyboard")} - {""}


def _leaves_by_design(name: str, args: dict, before: list[dict], size: tuple[int, int]) -> bool:
    """Back, an app switch, or a tap in the header or the bottom bar: the ways out of a form. A tap in the middle
    may only open a picker of the form."""
    if name in ("press_key", "manage_app"):
        return True
    boxes = [b for e in before if isinstance(b := e.get("bounds"), (list, tuple)) and len(b) == 4]
    width = size[0] or max((b[2] for b in boxes), default=1000)
    height = size[1] or max((b[3] for b in boxes), default=1000)
    for t in tap_targets(name, args, before, width, height):
        box = (t.element or {}).get("bounds")
        if t.point is not None:
            y = t.point[1] / 1000
        elif isinstance(box, (list, tuple)) and len(box) == 4:
            y = (box[1] + box[3]) / 2 / height
        else:
            continue
        if not _TOP_BAND < y < _BOTTOM_BAND:
            return True
    return False


class FormAnswerScopeMixin:
    """Forgets what the user typed on a card once its form is left."""

    def _track_card_form(
        self, name: str, args: dict, before: list[dict] | None, after: list[dict] | None,
        size: tuple[int, int], *, success: bool, fresh: bool,
    ) -> None:
        if not success or not fresh or before is None or after is None:
            return
        if name not in (*_TAPS, "press_key", "manage_app") or not self._has_card_answers():
            return
        pre, post = _texts(before), _texts(after)
        if pre and len(pre & post) / len(pre) >= _SAME_PAGE:
            return
        context = getattr(self, "_card_form_context", None)
        away = getattr(self, "_card_form_away", False)
        leaves = _leaves_by_design(name, args, flatten_hierarchy(before), size)
        if same_form(after, context):
            # opened from a page that is not the form, by a tap in its middle: another item of the same template
            if not away and not leaves and not same_form(before, context):
                self._forget_card_answers()
            self._card_form_away = False
        elif leaves or away:
            self._forget_card_answers()
        else:
            self._card_form_away = True

    def _has_card_answers(self) -> bool:
        return any(getattr(self, a, None) for a in (
            "_card_note_offer", "_card_field_values", "_card_form_context", "_form_error_asked", "_asked_box_labels"))

    def _forget_card_answers(self) -> None:
        self._card_note_offer = None
        self._card_field_values = {}
        self._card_form_context = {}
        self._form_error_asked = set()
        self._asked_box_labels = set()
        self._card_form_away = False
        policy = getattr(self, "_guard_policy", None)
        if policy is not None:
            policy.typing_refusals.clear()
