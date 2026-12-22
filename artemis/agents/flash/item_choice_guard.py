# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""What goes into a cart is the user's choice (L-247).

Three taps decide for the user without asking, whatever the prompt says (runs a082a63b, ea1d0137):

- the "+" of an item card, when the user never picked that item (``_unasked_add_tap``);
- the bottom button of a form whose options were never shown to the user (``_unasked_form_tap``);
- a bar that already holds an amount on a list page, before this run added anything (``_old_cart_tap``).

All three read the screen's shape (thumbnail, title, plus sign, pinned bar), never the words of an app.
"""

from __future__ import annotations

import re
from typing import Any

from artemis.agents.flash.required_field_guard import is_bottom_cta
from artemis.agents.flash.svg_choice import _below_title, _box, _flag, _kind, _letters, _right_title, _text, without_overlay
from artemis.agents.flash.system_ask import system_card
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

# names the icon classifier gives a plus sign
_PLUS_ICONS = frozenset({"add", "plus", "latin cross"})
_MINUS_ICONS = frozenset({"remove", "minus", "subtract"})
NOTHING_LABEL = "Không thêm gì"


def _center(b: tuple[int, int, int, int]) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _inside(p: tuple[float, float], b: tuple[int, int, int, int]) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _is_plus(el: dict[str, Any], w: int) -> bool:
    b = _box(el)
    icon = str(el.get("data_icon") or "").lower()
    return bool(b) and b[2] - b[0] <= 0.15 * w and (icon in _PLUS_ICONS or str(el.get("text") or "").strip() == "+")


def _is_stepper(plus: tuple[int, int, int, int], els: list[dict[str, Any]], w: int) -> bool:
    """A lone small number or a minus sign just left of the plus: it changes a quantity, it adds no new item."""
    cy = _center(plus)[1]
    for e in els:
        b = _box(e)
        if not b or not (b[1] <= cy <= b[3]) or not (0 <= plus[0] - b[2] <= 0.15 * w):
            continue
        if re.fullmatch(r"\d{1,2}|[-−–]", str(e.get("text") or "").strip()):
            return True
        if str(e.get("data_icon") or "").lower() in _MINUS_ICONS:
            return True
    return False


def add_control_item(target: dict[str, Any] | None, elements: Any, w: int, h: int) -> str | None:
    """The name of the item whose card holds this plus button; ``None`` for any other control, and for a card
    whose name is not readable."""
    els = without_overlay(elements)
    pb = _box(target) if isinstance(target, dict) else None
    if not pb or not w or not h or not _is_plus(target, w) or _is_stepper(pb, els, w):
        return None
    center = _center(pb)
    texts = [(e, b) for e in els if _kind(e) in ("text", "block") and _letters(_text(e)) >= 1
             and not _flag(e, "pinned_bar") for b in [_box(e)] if b]
    if any(_kind(e) == "block" and _inside(center, b) for e, b in texts):
        return None  # the sign is part of a labelled button
    tags = tuple(b for e in els if _kind(e) == "icon" and (b := _box(e)) and b[2] - b[0] <= w * 0.05)
    for e in els:
        t = _box(e)
        if _kind(e) != "image" or not t:
            continue
        tw, th = t[2] - t[0], t[3] - t[1]
        if not 0.18 * w <= tw <= 0.6 * w or not 0.6 <= th / max(1, tw) <= 1.6:
            continue
        beside = t[1] <= center[1] <= t[3] + 0.02 * h and center[0] > t[2]
        if beside and (title := _right_title(t, texts, w, h, tags)):
            return title
        below = t[0] <= center[0] <= t[2] + 0.03 * w and t[1] <= center[1] <= t[3] + 0.15 * h
        if below and (title := _below_title(t, texts, w, h, card_id=e.get("card_id"))):
            return title
    return None


def addable_items(elements: Any, w: int, h: int) -> list[str]:
    """Names of the item cards on this screen that have their own plus button."""
    out: list[str] = []
    for e in without_overlay(elements):
        name = add_control_item(e, elements, w, h)
        if name and name not in out:
            out.append(name)
    return out


def goal_names(goal_fold: str, item_fold: str) -> bool:
    """The goal spells out most of the item's name, from its start."""
    words = item_fold.split()
    need = max(2, -(-len(words) * 7 // 10))
    return len(words) >= need and f" {' '.join(words[:need])} " in f" {' '.join(goal_fold.split())} "


def amount_bar(target: dict[str, Any] | None, elements: Any) -> str | None:
    """The text of the pinned bottom bar the target belongs to, when the bar shows an amount."""
    if not isinstance(target, dict) or not _flag(target, "pinned_bar"):
        return None
    tb = _box(target)
    if not tb:
        return None
    cy = _center(tb)[1]
    row = sorted((b[0], _text(e)) for e in elements or [] if isinstance(e, dict) and _flag(e, "pinned_bar")
                 and (b := _box(e)) and (b[1] <= cy <= b[3]) and _text(e))
    text = " · ".join(t for _, t in row)
    return text if re.search(r"\d", text) else None


def bar_digits(elements: Any) -> str:
    """The digits of the pinned bar (count and amount), "" without one. Its words are read differently each time."""
    parts = [(_box(e), _text(e)) for e in elements or [] if isinstance(e, dict) and _flag(e, "pinned_bar") and _box(e)]
    return re.sub(r"\D", "", " ".join(t for _, t in sorted(parts)))


def control_groups(groups: list[dict[str, Any]], elements: Any) -> list[dict[str, Any]]:
    """Groups made of real checkboxes / radio buttons (not chips or tabs), at least two of them on screen."""
    controls = {_text(e) for e in elements or [] if isinstance(e, dict) and _kind(e) in ("checkbox", "radio")}
    return [g for g in groups if sum(str(o.get("label") or "") in controls for o in g.get("options") or []) >= 2]


def with_nothing_option(norm_args: dict[str, Any]) -> tuple[list[dict[str, Any]], Any, str | None]:
    """``(options, groups, id)`` for the card: a form with checkboxes also offers "add nothing", since the card
    cannot be sent empty. ``norm_args`` itself is not changed: the extra row is no option of the app."""
    options, groups = list(norm_args.get("options") or []), norm_args.get("groups")
    several = any(g.get("multi_select") for g in groups if isinstance(g, dict)) if groups else norm_args.get("multi_select")
    if norm_args.get("kind") != "form_options" or not several or not options:
        return options, groups, None
    ids = {str(o.get("id")) for o in options}
    nid = next(str(n) for n in range(len(options) + 1, len(options) * 2 + 3) if str(n) not in ids)
    row: dict[str, Any] = {"id": nid, "label": NOTHING_LABEL}
    if groups:
        row["group"] = "Bỏ qua"
        groups = [*groups, {"id": "g_nothing", "title": "Bỏ qua", "rule": "", "multi_select": False,
                            "max_select": 1, "option_ids": [nid]}]
    return [*options, row], groups, nid


def without_nothing_option(answer: dict[str, Any], nid: str | None) -> dict[str, Any]:
    """The answer in terms of the app's own options. "Nothing" next to a real pick is ignored."""
    if nid is None or answer.get("type") not in ("option", "options"):
        return answer
    out = dict(answer)
    groups = [g for g in out.get("group_selections") or [] if isinstance(g, dict) and g.get("id") != "g_nothing"]
    if "group_selections" in out:
        out["group_selections"] = groups
    ids = [str(i) for i in out.get("option_ids") or ([out["option_id"]] if out.get("option_id") else [])]
    if nid not in ids:
        return out
    keep = [k for k, i in enumerate(ids) if i != nid]
    labels = list(out.get("labels") or [out.get("label") or ""])
    details = list(out.get("details") or [out.get("detail") or ""])
    for key in ("option_id", "label", "detail"):
        out.pop(key, None)
    out.update(type="options", option_ids=[ids[k] for k in keep],
               labels=[labels[k] for k in keep if k < len(labels)],
               details=[details[k] for k in keep if k < len(details)])
    if not keep:
        out["nothing"] = True
        if not groups:
            out["group_selections"] = [{"id": "g1", "title": "Options", "rule": "", "option_ids": [], "labels": [],
                                        "details": []}]
    return out


class ItemChoiceGuardMixin:
    """Stops the taps that would choose an item, its options or an old cart for the user."""

    def _choice_tap_target(self, name: str, args: Any, listed: Any) -> dict[str, Any] | None:
        """The one element a tap aims at, when asking the user is on."""
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return None
        if not self._current_user_choice_mode()[0] or not isinstance(listed, list):
            return None
        aimed = self._aimed_indexes(name, args, listed)
        els = [e for e in listed if isinstance(e, dict) and e.get("index") in aimed]
        w, h = self._screen_size(listed)
        return next((e for e in els if _is_plus(e, w) or _flag(e, "pinned_bar") or is_bottom_cta(e, w, h)), None)

    def _screen_size(self, listed: Any) -> tuple[int, int]:
        dev = getattr(getattr(self, "ctx", None), "device", None)
        boxes = [b for e in listed or [] if isinstance(e, dict) and (b := _box(e))]
        w = int(getattr(dev, "device_width", 0) or 0) or max((b[2] for b in boxes), default=0)
        h = int(getattr(dev, "device_height", 0) or 0) or max((b[3] for b in boxes), default=0)
        return w, h

    def _item_is_users(self, item: str) -> bool:
        """The user picked this item, let the AI choose from its list, or named it in the goal."""
        from artemis.agents.flash.pick_answer import chosen_covers

        fold = self._label_fold(item)
        chosen = getattr(self, "_chosen_pick_items", None) or set()
        if chosen_covers(fold, chosen) or any(self._pick_matches(c, item) for c in chosen):
            return True
        if any(fold in key for key in getattr(self, "_pick_escape_screens", None) or ()):
            return True
        return goal_names(self._label_fold(getattr(self, "goal", "") or ""), fold)

    async def _unasked_add_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> str | None:
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target = self._choice_tap_target(name, args, listed)
        if target is None:
            return None
        w, h = self._screen_size(listed)
        item = add_control_item(target, listed, w, h)
        if not item or self._item_is_users(item):
            return None
        self._last_guard_event = {"guard": "unasked_add_tap", "target": target.get("index"), "matched_item": item}
        if not getattr(self, "_add_tap_refused", False):
            self._add_tap_refused = True
            return (
                f"Tap not sent: this '+' adds '{item}', and the user has not chosen it. Scroll the page to see more "
                "items, then call ask_user_choice(kind='pick_item') with every item you saw. If the goal gives a rule "
                "that decides the item, offer the item that fits first."
            )
        self._add_tap_refused = False
        items = await self._probe_list(state, "unasked_add") or addable_items(listed, w, h)
        self._pick_escape_request = {
            "items": items, "matched": item, "list_key": frozenset(self._label_fold(i) for i in items),
            "reason": f"AI định thêm '{item[:60]}' mà chưa hỏi bạn. Muốn xem thêm thì ghi vào 'Yêu cầu khác'.",
        }
        return await self._open_pick_escape_card(state)

    def _note_form_asked(self, options: Any) -> None:
        """The user saw these form options, whatever they answered."""
        asked = getattr(self, "_asked_form_labels", None)
        if not isinstance(asked, set):
            asked = self._asked_form_labels = set()
        asked.update(self._label_fold(o.get("label")) for o in options or [] if isinstance(o, dict) and o.get("label"))

    def _unasked_form_groups(self, name: str, args: Any, listed: Any) -> list[dict[str, Any]]:
        """Option groups on screen the user has not seen, when the tap is the form's bottom button."""
        target = self._choice_tap_target(name, args, listed)
        if target is None:
            return []
        w, h = self._screen_size(listed)
        if not is_bottom_cta(target, w, h):
            return []
        from artemis.agents.flash.user_choice import extract_form_groups

        asked = getattr(self, "_asked_form_labels", None) or set()
        goal = f" {self._label_fold(getattr(self, 'goal', '') or '')} "
        out = []
        for g in control_groups(extract_form_groups(listed, width=w, height=h), listed):
            folds = {self._label_fold(o.get("label")) for o in g.get("options") or []}
            # a label or two may be read differently on the card; a card with a few of the options is not the group
            seen = len(folds & asked) >= max(2, 0.7 * len(folds))
            if not seen and not any(len(f) >= 4 and f" {f} " in goal for f in folds):
                out.append(g)
        return out

    def _unasked_form_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> str | None:
        """The tap is never let through before the user saw the options. Normally the system has already turned it
        into the card (``SystemAskMixin``); this holds it when that was not possible."""
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        open_groups = self._unasked_form_groups(name, args, listed)
        if not open_groups:
            return None
        titles = "; ".join(
            f"{g.get('title') or 'options'}: " + ", ".join(f"'{o.get('label')}'" for o in (g.get("options") or [])[:4])
            for g in open_groups[:4]
        )
        self._last_guard_event = {"guard": "unasked_form_tap", "groups": len(open_groups)}
        return (
            f"Tap not sent: this form has choices the user has not seen ({titles}). Optional ones are the user's to "
            "skip, not yours. Call ask_user_choice(kind='form_options') with every group and option, apply the "
            "answer, then tap this button."
        )

    async def _old_cart_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> str | None:
        """Ask before going on with a cart that was filled before this run."""
        if getattr(self, "_old_cart_settled", False):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        self._track_cart_bar(listed)
        if getattr(self, "_item_added", False):
            return None
        target = self._choice_tap_target(name, args, listed)
        bar = amount_bar(target, listed)
        if not bar or not addable_items(listed, *self._screen_size(listed)):
            return None
        answer = await system_card(
            self, f"'{bar[:80]}' có sẵn từ trước, lần này AI chưa thêm món nào. Bạn muốn làm gì?",
            ["Chọn món mới", "Dùng những món có sẵn"], "Món có sẵn có thể không phải món bạn muốn đặt lần này.", state)
        self._last_guard_event = {"guard": "old_cart_tap", "target": target.get("index"), "answer": answer.get("type")}
        if answer.get("type") == "auto" or str(answer.get("option_id")) == "2":
            self._old_cart_settled = True
            advice = getattr(self, "_guard_advice", None)
            if isinstance(advice, dict):
                advice["old_cart_tap"] = (
                    "These items were in the cart before this run and the user keeps them: read each one and compare "
                    "it with the goal before you report.")
            return None
        if answer.get("type") == "manual":
            return "Tap not sent: the user is operating the phone; look at the new screen before acting."
        if answer.get("type") == "custom":
            text = str(answer.get("text") or "").strip()
            self._old_cart_settled = True
            ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
            await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
            return f"Tap not sent: the bar holds items from before this run. The user said: \"{text}\". Do that."
        return (
            "Tap not sent: the bar holds items from before this run, and the user wants to choose a new one. Scroll "
            "this page to see its items, then call ask_user_choice(kind='pick_item') with every item you saw. The "
            "older items stay in the cart: say so in your final report."
        )

    def _note_item_added(self, name: str, args: Any, elements: Any) -> None:
        """A tap that may add an item was sent. Only the bar tells whether it did: a "+" can open an options form
        that the user then leaves (``_track_cart_bar``)."""
        if name not in ("click", "long_press", "click_sequence") or not isinstance(elements, list):
            return
        w, h = self._screen_size(elements)
        aimed = self._aimed_indexes(name, args, elements)
        if any(isinstance(e, dict) and e.get("index") in aimed
               and (is_bottom_cta(e, w, h) or add_control_item(e, elements, w, h)) for e in elements):
            self._bar_before_add = getattr(self, "_last_bar", "") or ""

    def _track_cart_bar(self, elements: Any) -> None:
        """Read the amount bar of a list page; a new amount after an add tap means this run added something."""
        if not isinstance(elements, list) or not addable_items(elements, *self._screen_size(elements)):
            return
        now = bar_digits(elements)
        before = getattr(self, "_bar_before_add", None)
        if before is not None and now and now != before:
            self._item_added = True
            self._bar_before_add = None
            self._asked_form_labels = set()  # the next form belongs to another item
        self._last_bar = now
