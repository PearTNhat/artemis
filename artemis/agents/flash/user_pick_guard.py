"""The user's picks held against later taps (L-205).

Run a97e3859: the user picked one item on a pick card, the model opened another item on the next page and
ordered it; on the item's form the user picked 'Phô Mai Cheddar', the model tapped 'Cheese Ball' (described as
'Phô Mai Cheddar', which was off the screen) and the extra topping went into the cart.

- ``_remember_pick_answer``: the latest pick goes into MUST DO, so the final report has to show it.
- (L-207's "wrong item page" guard was removed in L-215: in 3 of 3 runs it blocked the user's form card on
  the right page — an address form, an OCR-garbled title, a store pick — and the model then picked for the user.)
- ``_named_option_mismatch_tap``: a tap described as one form option but aimed at another is not sent.
- ``_unpicked_form_option_tap``: an option of the answered form the user did not pick is not ticked.
"""

from __future__ import annotations

import re
from typing import Any

from artemis.agents.flash.pick_answer import chosen_covers, pick_must_do, untruncated
from artemis.agents.flash.tap_targets import tap_targets
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TAPS = ("click", "long_press", "click_sequence")


def _target_indexes(args: dict) -> list[int]:
    """Every element index a tap call aims at (``target`` or a click_sequence's ``targets``)."""
    out: list[int] = []
    one = _target_index(args)
    if one is not None:
        out.append(one)
    out += [t for t in (args.get("targets") or []) if isinstance(t, int) and not isinstance(t, bool)]
    return out


def user_notes_since(notes: list, start: int, system_texts: set[str]) -> int:
    """Notes the user wrote after index ``start``: the ones the system pinned itself do not count (L-207)."""
    from artemis.agents.flash.user_rules import unpack_note

    return sum(1 for n in list(notes or [])[start:] if unpack_note(n)[1] not in system_texts)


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

    def _aimed_indexes(self, name: str, args: dict, listed: list[dict] | None) -> list[int]:
        """Indexes a tap aims at, by index or by a point over a listed element (shared resolver, L-231)."""
        dev = getattr(getattr(self, "ctx", None), "device", None)
        width = int(getattr(dev, "device_width", 0) or 0)
        height = int(getattr(dev, "device_height", 0) or 0)
        return [t.index for t in tap_targets(name, args, listed, width, height) if t.index is not None]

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
        typed = getattr(self, "_pick_note_text", None)
        if typed and getattr(rules, "notes", None):
            # the words of the earlier pick are pinned too: two picks in the rules contradict each other (L-246)
            from artemis.agents.flash.user_rules import unpack_note

            rules.notes[:] = [n for n in rules.notes if unpack_note(n)[1] != typed]
        self._pick_note_text = None
        labels = [self._plain_name(lb) for lb in labels]
        clean = [untruncated(self._strip_price_suffix(lb)) for lb in labels]
        clean = [c for c in clean if c] or labels
        line = pick_must_do(clean)
        rules.must_do.append(line)
        self._pick_must_do = line
        self._latest_pick = clean[0]
        self._asked_form_labels = set()  # another item, another form (L-248)

    # --- pick label matching (used by pick_applier to find the user's pick on screen) ---------------

    def _pick_match_fold(self, text: Any) -> str:
        """Folded label with punctuation ('-', '–', '•', '/') collapsed to spaces so OCR titles missing a
        hyphen ('Trà sữa MayCha Nguyễn Duy Trinh') still match the picked row ('Trà sữa MayCha - Nguyễn Duy')."""
        return re.sub(r"[^0-9a-z]+", " ", self._label_fold(text)).strip()

    def _pick_matches(self, pick: str, candidate: str) -> bool:
        """True when ``candidate`` matches ``pick`` despite OCR dropping hyphens/spaces or misreading a
        glyph ('COMBO 5 LY BEST' / 'COMBO 5 LY BEST SELLER' read as 'COMBOSLYBEST' or 'COMBO SILYBEST SELLER',
        run adca94c7). Short generic fragments ('COMBO', 'SELLER') and conflicting explicit digits
        ('COMBO 3 LY' vs 'COMBO 5 LY') never match."""
        pf = self._pick_match_fold(pick)
        cf = self._pick_match_fold(candidate)
        if len(pf) < 3 or len(cf) < 3:
            return False
        pc = pf.replace(" ", "")
        cc = cf.replace(" ", "")
        min_cc = max(6, int(len(pc) * 0.55))
        if pf in cf or (len(cc) >= min_cc and cf in pf):
            return True
        if pc in cc or (len(cc) >= min_cc and cc in pc):
            return True
        shorter, longer = (pc, cc) if len(pc) <= len(cc) else (cc, pc)
        if len(shorter) < 6 or (shorter is cc and len(cc) < min_cc):
            return False
        from difflib import SequenceMatcher

        best_ratio, best_win = 0.0, longer
        if len(longer) <= len(shorter) + 2:
            best_ratio, best_win = SequenceMatcher(None, shorter, longer).ratio(), longer
        else:
            win_max = len(shorter) + 1
            for start in range(0, len(longer) - len(shorter) + 1):
                for win_len in (len(shorter), min(win_max, len(longer) - start)):
                    win = longer[start : start + win_len]
                    r = SequenceMatcher(None, shorter, win).ratio()
                    if r > best_ratio:
                        best_ratio, best_win = r, win
        if best_ratio < 0.82:
            return False
        s_digits = re.findall(r"\d+", shorter)
        w_digits = re.findall(r"\d+", best_win)
        if s_digits and w_digits and s_digits != w_digits:
            return False
        return True

    # --- 2b, layer 1: described as one option, aimed at another ---------------------------------------

    def _named_option_mismatch_tap(self, name: str, args: dict, index_elements: list[dict] | None,
                                   state: Any) -> str | None:
        """A tap described as a form option the user picked, sent to an element that is another option.

        The general mis-aim check needs the named option on screen to point at it; a pick further down the
        form is not, and the tap went to the option at the index (run a97e3859 step 54)."""
        if name not in ("click", "long_press") or args.get("phase"):
            return None  # a click_sequence has one description for several taps: it names no single one
        desc = str(args.get("target_description") or "").strip()
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        aimed = self._aimed_indexes(name, args, listed)
        index = aimed[0] if len(aimed) == 1 else None
        if not desc or index is None:
            return None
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
        system_texts = set(getattr(self, "_system_note_texts", None) or ())
        if user_notes_since(notes, int(mem.get("notes_at_answer") or 0), system_texts):
            return None  # the user said something after answering: their words decide
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if self._screen_shows_form(listed) is not True:
            return None
        for index in self._aimed_indexes(name, args, listed):
            note = self._unpicked_option_note(index, listed, mem)
            if note:
                return note
        return None

    def _unpicked_option_note(self, index: int, listed: list[dict] | None, mem: dict) -> str | None:
        target_el = _element(listed, index)
        if target_el is None or _is_ticked(target_el):
            return None
        own = self._label_fold(_own_text(target_el))
        if not own:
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
