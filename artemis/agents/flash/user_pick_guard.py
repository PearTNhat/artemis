"""The user's picks held against later taps (L-205).

Run a97e3859: the user picked one item on a pick card, the model opened another item on the next page and
ordered it; on the item's form the user picked 'Phô Mai Cheddar', the model tapped 'Cheese Ball' (described as
'Phô Mai Cheddar', which was off the screen) and the extra topping went into the cart.

- ``_remember_pick_answer``: the latest pick goes into MUST DO, so the final report has to show it.
- ``_off_list_pick_tap``: an item of a list that does not hold the user's pick is not opened.
- ``_named_option_mismatch_tap``: a tap described as one form option but aimed at another is not sent.
- ``_unpicked_form_option_tap``: an option of the answered form the user did not pick is not ticked.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.pick_answer import CONTRARY_TAPS_BEFORE_REASK, chosen_covers, off_list_note, pick_must_do
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TAPS = ("click", "long_press")


def _target_index(args: dict) -> int | None:
    target = args.get("target")
    if isinstance(target, list) and len(target) == 1:
        target = target[0]
    return target if isinstance(target, int) and not isinstance(target, bool) else None


def _element(listed: list[dict] | None, index: int) -> dict | None:
    return next((e for e in listed or [] if isinstance(e, dict) and e.get("index") == index), None)


def _own_text(el: dict) -> str:
    return " ".join(str(el.get("text") or el.get("content_desc") or "").split())


def _is_ticked(el: dict) -> bool:
    state = f"{el.get('data_state') or ''} {el.get('state') or ''}".split()
    return bool(el.get("checked") or el.get("selected")) or "checked" in state or "selected" in state


class UserPickGuardMixin:
    """Keeps taps in line with what the user picked on the pick and form cards."""

    def _remember_pick_answer(self, labels: list[str]) -> None:
        """The user's newest pick_item answer: it replaces the earlier pick line of MUST DO."""
        labels = [str(lb).strip() for lb in labels if str(lb or "").strip()]
        if not labels:
            return
        rules = getattr(self, "user_rules", None)
        if rules is None:
            from artemis.agents.flash.user_rules import UserRules

            rules = self.user_rules = UserRules()
        old = getattr(self, "_pick_must_do", None)
        if old and old in rules.must_do:
            rules.must_do.remove(old)
        clean = [self._strip_price_suffix(lb) for lb in labels]
        line = pick_must_do(clean)
        rules.must_do.append(line)
        self._pick_must_do = line
        self._latest_pick = clean[0]

    # --- 1c: an item of another list -------------------------------------------------------------------

    def _off_list_pick_tap(self, matched_item: str, items: list[str], listed: list[dict] | None,
                           list_key: frozenset, target: Any) -> str | None:
        """Called by the comparable-item guard when the tapped item ``matched_item`` is not the user's pick and
        the visible list ``items`` holds none of the user's picks. ``None`` lets the usual checks go on."""
        pick = getattr(self, "_latest_pick", None)
        if not pick:
            return None
        pick_fold = self._label_fold(pick)
        # the pick named a place this page belongs to (a store picked from a mixed list): its name stands on the
        # page outside the item list, so the items here are what the user is choosing among, not a detour
        item_folds = {self._label_fold(it) for it in items}
        for el in listed or []:
            if not isinstance(el, dict):
                continue
            own = self._label_fold(_own_text(el))
            if own and own not in item_folds and len(pick_fold) >= 3 and pick_fold in own:
                return None
        counts = getattr(self, "_off_list_taps", None)
        if not isinstance(counts, dict):
            counts = self._off_list_taps = {}
        counts[list_key] = counts.get(list_key, 0) + 1
        self._last_guard_event = {
            "guard": "unasked_comparable_item",
            "reason": "off_list_of_user_pick",
            "target": target,
            "matched_item": matched_item,
            "user_pick": pick,
            "taps": counts[list_key],
        }
        if counts[list_key] >= CONTRARY_TAPS_BEFORE_REASK:
            counts[list_key] = 0
            self._pick_escape_request = {
                "items": list(items),
                "matched": matched_item,
                "list_key": list_key,
                "reason": f"Bạn đã chọn '{pick[:60]}' nhưng ở đây AI định bấm '{matched_item[:60]}' "
                          "(chưa thấy món bạn chọn). Bạn muốn món nào?",
            }
            return "Tap not sent: the user is choosing from these items."
        return off_list_note(pick, self._strip_price_suffix(matched_item))

    # --- 2b, layer 1: described as one option, aimed at another ---------------------------------------

    def _named_option_mismatch_tap(self, name: str, args: dict, index_elements: list[dict] | None,
                                   state: Any) -> str | None:
        """A tap described as a form option the user picked, sent to an element that is another option.

        The general mis-aim check needs the named option on screen to point at it; a pick further down the
        form is not, and the tap went to the option at the index (run a97e3859 step 54)."""
        if name not in _TAPS or args.get("phase"):
            return None
        desc = str(args.get("target_description") or "").strip()
        index = _target_index(args)
        if not desc or index is None:
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = _element(listed, index)
        if target_el is None:
            return None
        from artemis.mcp.action_executor import _fold

        own = self._label_fold(_own_text(target_el))
        named = self._named_option(_fold(desc))
        if not own or not named or named in own or own in named:
            return None
        options = set(getattr(self, "_card_option_labels", None) or ())
        options |= {self._label_fold(sel.get("label")) for sel in getattr(self, "_pending_form_selections", None) or []
                    if isinstance(sel, dict)}
        if own not in options:
            return None  # the target is not a form option (a button, a heading): the general checks decide
        refused = getattr(self, "_named_option_refused", None)
        if not isinstance(refused, set):
            refused = self._named_option_refused = set()
        key = (own, named)
        if key in refused:
            return None  # said once: the model insists, never trap it
        refused.add(key)
        self._last_guard_event = {
            "guard": "mis_aimed_tap", "reason": "named_form_option_differs", "target": index,
            "target_desc": desc, "matched_text": named,
        }
        shown = next((e for e in listed or [] if isinstance(e, dict) and self._label_fold(_own_text(e)) == named),
                     None)
        where = ("it is on this screen under another number: read it from the newest screen" if shown is not None
                 else "it is not on this screen: scroll the form to it first")
        return (
            f"Tap not sent: you described the target as '{desc}', but [{index}] is the option "
            f"'{_own_text(target_el)}'. The option you named: {where}."
        )

    # --- 2b, layer 2: an option the user did not pick ---------------------------------------------------

    def _unpicked_form_option_tap(self, name: str, args: dict, index_elements: list[dict] | None,
                                  state: Any) -> str | None:
        """A tap that would tick an option of the answered form the user did not pick (an extra topping the
        user never asked for). Unticking one that shows ticked stays allowed, and so does anything after the
        user gave a new instruction."""
        if name not in _TAPS or args.get("phase"):
            return None
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not mem.get("groups"):
            return None
        notes = getattr(getattr(self, "user_rules", None), "notes", None) or []
        if len(notes) > int(mem.get("notes_at_answer") or 0):
            return None  # the user said something after answering: their words decide
        index = _target_index(args)
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = _element(listed, index) if index is not None else None
        if target_el is None or _is_ticked(target_el):
            return None
        own = self._label_fold(_own_text(target_el))
        if not own or self._screen_shows_form(listed) is not True:
            return None
        # the same name can stand in several groups (one topping group per cup): picked in any of them passes
        holding = [g for g in mem["groups"] if own in {self._label_fold(o) for o in g.get("options") or []}]
        if not holding or any(
            chosen_covers(own, {self._label_fold(c) for c in g.get("chosen") or []}) for g in holding
        ):
            return None
        g = holding[0]
        label = next(str(o) for o in g.get("options") or [] if self._label_fold(o) == own)
        chosen = [str(c) for c in g.get("chosen") or []]
        self._last_guard_event = {
            "guard": "unpicked_form_option", "target": index, "option": label, "group": g.get("title"),
        }
        picks = ", ".join(f"'{c}'" for c in chosen) or "none"
        return (
            f"Tap not sent: on the form card the user did not pick '{label}' "
            f"(group '{g.get('title') or ''}'; their picks there: {picks}). Never add an option the user did "
            "not choose. If a pick of the user is missing, find that one by name (scroll the form)."
        )
