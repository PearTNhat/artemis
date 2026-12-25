"""Which form the text of an answered card belongs to, and when that form was left (L-243).

Names alone cannot tell two items that use one form template apart, so what the user typed is dropped once the form
is left. The cost of a wrong drop is one more question; the cost of a wrong keep is item A's note on item B.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_box_text import _is_text_box, find_text_box, matches_note, value_in_box
from artemis.agents.flash.form_errors import _empty_box, _text, box_key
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
    for group in card.get("answered_groups") or []:
        titles.append(group.get("title"))
        names += group.get("options") or []
    names += [f.get("label") for f in (card.get("extras") or {}).get("fields") or [] if isinstance(f, dict)]

    def folded(raw: list) -> list[str]:
        return sorted({k for n in raw if len(k := box_key(str(n or ""))) >= 3})

    return {"titles": folded(titles), "names": folded(names)}


def same_form(after: list[dict] | None, context: dict[str, list[str]] | None, label: str = "") -> bool:
    """The screen shows a group title of the answered card, or two of its other names on two different lines. The
    box's own name (``label``) proves nothing, and one name alone may be on any form ("Other")."""
    own = box_key(label)
    shown = {box_key(_text(e)) for e in flatten_hierarchy(after) if _text(e)}

    def lines(name: str) -> set[str]:
        if own and (name == own or (len(name) >= 8 and (name in own or own in name))):
            return set()
        return {s for s in shown if s == name or (len(name) >= 8 and name in s)}

    ctx = context or {}
    if any(lines(t) for t in ctx.get("titles") or []):
        return True
    hits = [found for n in ctx.get("names") or [] if (found := lines(n))]
    return len(hits) >= 2 and len(set().union(*hits)) >= 2


def page_texts(elements: list[dict] | None) -> set[str]:
    return {box_key(_text(e)) for e in flatten_hierarchy(elements) if _text(e) and not e.get("is_keyboard")} - {""}


def same_page(page: set[str], now: list[dict] | None, context: dict[str, list[str]] | None, label: str) -> bool:
    """The page the user was asked on is still open. The box's own name proves nothing: it is what is looked for."""
    page = page - {box_key(label)}
    kept = len(page & page_texts(now)) / len(page) if page else 0.0
    return kept >= _SAME_PAGE or same_form(now, context, label)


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
        self._see_card_texts(before)
        if not success or not fresh or before is None or after is None:
            return
        if name not in (*_TAPS, "press_key", "manage_app") or not self._has_card_answers():
            return
        pre, post = page_texts(before), page_texts(after)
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

    def _see_card_texts(self, elements: list[dict] | None) -> None:
        """Notes which answers are in their box on this screen: such a text has done its job (L-244)."""
        if not elements or not self._has_card_answers():
            return
        els = flatten_hierarchy(elements)

        def filled(box: dict | None, text: str) -> bool:
            return box is not None and not _empty_box(box, els) and value_in_box(text, els, box.get("bounds"))

        note = getattr(self, "_card_note_offer", None)
        if isinstance(note, dict) and note.get("given") and not note.get("seen"):
            note["seen"] = any(filled(e, note["given"]) for e in els if _is_text_box(e) and matches_note(_text(e), note))
        for label, text in (getattr(self, "_card_field_values", None) or {}).items():
            if filled(find_text_box(els, label), text):
                self._mark_card_text_seen(label, None)

    def _mark_card_text_seen(self, label: str, note: dict | None) -> None:
        if note is not None:
            note["seen"] = True
            return
        seen = getattr(self, "_card_fields_seen", None)
        if not isinstance(seen, set):
            seen = self._card_fields_seen = set()
        seen.add(box_key(label))

    def _card_text_was_seen(self, label: str, note: dict | None) -> bool:
        if note is not None:
            return bool(note.get("seen"))
        return box_key(label) in (getattr(self, "_card_fields_seen", None) or set())

    def _replace_card_text(self, label: str, note: dict | None) -> None:
        """The user gives this box a new text: the old one is no longer their word."""
        if note is not None:
            old, note["seen"] = str(note.get("given") or ""), False
        else:
            values = getattr(self, "_card_field_values", None) or {}
            key = next((k for k in values if box_key(k) == box_key(label)), None)
            old = str(values.pop(key)) if key is not None else ""
            (getattr(self, "_card_fields_seen", None) or set()).discard(box_key(label))
        self._drop_user_text(old)

    def _drop_user_text(self, text: str) -> None:
        given = getattr(self, "_user_given_texts", None)
        if text and isinstance(given, list) and text in given:
            given.remove(text)

    def _retire_card_texts(self) -> None:
        """The form is left. A text seen in its box is used up; one not typed yet may be for a box of a later page
        (a phone number asked early), so it stays valid for boxes of that name only."""
        note = getattr(self, "_card_note_offer", None)
        texts = []
        if isinstance(note, dict) and note.get("given"):
            names = [str(note[k]) for k in ("title", "hint") if note.get(k)]
            texts.append((names, str(note["given"]), bool(note.get("seen"))))
        for label, text in (getattr(self, "_card_field_values", None) or {}).items():
            texts.append(([label], str(text), self._card_text_was_seen(label, None)))
        waiting = getattr(self, "_waiting_card_texts", None)
        if not isinstance(waiting, list):
            waiting = self._waiting_card_texts = []
        for names, text, seen in texts:
            self._drop_user_text(text)
            if not seen:
                waiting.append((names, text))
        if texts:
            self._typed_source_verdicts = {}

    def _has_card_answers(self) -> bool:
        return any(getattr(self, a, None) for a in (
            "_card_note_offer", "_card_field_values", "_card_form_context", "_form_error_asked", "_asked_box_labels",
            "_fields_left_empty"))

    def _forget_card_answers(self) -> None:
        self._retire_card_texts()
        if getattr(self, "_fields_left_empty", None):
            self._set_left_empty([])
        self._form_options_left = set()
        self._card_fields_seen = set()
        self._card_note_offer = None
        self._card_field_values = {}
        self._card_form_context = {}
        self._form_error_asked = set()
        self._asked_box_labels = set()
        self._card_form_away = False
        policy = getattr(self, "_guard_policy", None)
        if policy is not None:
            policy.typing_refusals.clear()
