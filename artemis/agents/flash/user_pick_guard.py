"""The user's picks held against later taps (L-205).

Run a97e3859: the user picked one item on a pick card, the model opened another item on the next page and
ordered it; on the item's form the user picked 'Phô Mai Cheddar', the model tapped 'Cheese Ball' (described as
'Phô Mai Cheddar', which was off the screen) and the extra topping went into the cart.

- ``_remember_pick_answer``: the latest pick goes into MUST DO, so the final report has to show it.
- ``_wrong_item_page_note``: on an item page that does not show the user's pick, its options are not asked
  and its main button is not tapped (L-207; a list-level block stopped the store / branch steps on the way).
- ``_named_option_mismatch_tap``: a tap described as one form option but aimed at another is not sent.
- ``_unpicked_form_option_tap``: an option of the answered form the user did not pick is not ticked.
"""

from __future__ import annotations

import re
from typing import Any

from artemis.agents.flash.pick_answer import chosen_covers, pick_must_do, untruncated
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


def _el_kind(el: dict) -> str:
    return str(el.get("data_kind") or el.get("kind") or "").lower()


def _looks_like_data_form(listed: list[dict] | None, screen_h: int | None = None) -> bool:
    """True when the screen is a general data-entry / settings form (e.g. delivery address, checkout,
    account details) rather than a product item option sheet (L-209, run 2cc0de39).

    Purely structural (no words): a form with a switch toggle, >= 2 form inputs (login/register/shipping),
    or an input box positioned above radio/checkbox options is not a product item page. A single input box
    with no switch and no options below it is NOT treated as a data form, because a product item sheet
    scrolled to its bottom shows a single optional note box ('Lưu ý cho quán') above 'Thêm vào giỏ'."""
    els = [e for e in (listed or []) if isinstance(e, dict) and not e.get("is_keyboard")]
    if not els:
        return False
    bottoms = [int(e["bounds"][3]) for e in els if isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
    sh = int(screen_h or 0) or (max(bottoms) if bottoms else 0)
    if any(_el_kind(e) == "switch" for e in els):
        return True
    form_inputs = []
    option_tops = []
    for e in els:
        b = e.get("bounds")
        if not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        k = _el_kind(e)
        if k == "input" or e.get("editable"):
            if not sh or b[1] >= sh * 0.12:  # ignore top-bar search boxes
                form_inputs.append(b)
        elif k in ("radio", "checkbox"):
            option_tops.append(int(b[1]))
    if not form_inputs:
        return False
    if len(form_inputs) >= 2:
        return True
    # single input: only a data form when option controls sit below it (item note boxes sit below options)
    return bool(option_tops) and any(int(ib[1]) < ot for ib in form_inputs for ot in option_tops)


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
        clean = [untruncated(self._strip_price_suffix(lb)) for lb in labels]
        clean = [c for c in clean if c] or labels
        line = pick_must_do(clean)
        rules.must_do.append(line)
        self._pick_must_do = line
        self._latest_pick = clean[0]
        self._pick_is_container = False
        self._system_opened_pick = None

    # --- 1c: an item page that is not the user's pick ---------------------------------------------------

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

    def _pick_shown(self, listed: list[dict] | None) -> bool:
        pick = getattr(self, "_latest_pick", None) or ""
        if len(self._pick_match_fold(pick)) < 3:
            return True
        for el in listed or []:
            if isinstance(el, dict) and self._pick_matches(pick, _own_text(el)):
                return True
        return False

    def _wrong_item_page_note(self, listed: list[dict] | None, doing: str) -> str | None:
        """The text refusing ``doing`` on an item page that does not show the user's pick, else ``None``.

        Run a97e3859: the user picked 'COMBO 3 LY'; the model opened 'Trà Sữa Trân Châu Phô Mai', asked its
        options and added it. The store page, its branch list and its menu stay open to the model; only the
        item page is checked. A pick whose name was the title of a later page (a store picked from a mixed
        list) is a place, not an item: then nothing is checked. Data-entry forms (address, checkout, settings)
        are not item pages either (L-209, run 2cc0de39). Refused once per page, the MUST DO line still guards
        the end."""
        pick = getattr(self, "_latest_pick", None)
        if not pick or getattr(self, "_pick_is_container", False) or not listed:
            return None
        # Causal identity from pick_applier: the system itself tapped the user's pick to open this page,
        # so trust it even when OCR garbles the title (e.g. 'COMBO 5 LY BEST SELLER' -> 'COMBOSLYBEST').
        opened = getattr(self, "_system_opened_pick", None)
        if opened and self._label_fold(opened) == self._label_fold(pick):
            return None
        if self._pick_shown(listed):
            return None
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0) or None
        if _looks_like_data_form(listed, screen_h=sh):
            return None
        from artemis.agents.flash.completion_evidence import title_band_texts

        titles = title_band_texts(listed, screen_h=sh)
        refused = getattr(self, "_wrong_page_refused", None)
        if not isinstance(refused, set):
            refused = self._wrong_page_refused = set()
        key = (self._label_fold(pick), frozenset(self._label_fold(t) for t in titles))
        if key in refused:
            return None
        refused.add(key)
        self._last_guard_event = {"guard": "wrong_item_page", "user_pick": pick, "titles": titles[:3]}
        return (
            f"Not done: the user picked '{pick}', and this page does not show it, so it is another item. Do not "
            f"{doing} here: go back and open '{pick}'. If it is not sold, call ask_user_choice(kind='pick_item') "
            "with the items that are there."
        )

    def _note_pick_container(self, listed: list[dict] | None) -> None:
        """The pick stands as the title of a non-option page (store landing page, menu, cart): it named a
        place / already-entered container, not an item waiting to be opened. The pick's own item page has its
        name as title too, but carries radio/checkbox options (and no comparable item list)."""
        pick_fold = self._pick_match_fold(getattr(self, "_latest_pick", None) or "")
        if len(pick_fold) < 3 or getattr(self, "_pick_is_container", False) or not listed:
            return
        items = getattr(self, "_pending_comparable_pick", None) or []
        if any(pick_fold in self._pick_match_fold(it) for it in items):
            return  # still on the pick list itself (search results / shop list)
        has_options = any(_el_kind(e) in ("radio", "checkbox") for e in listed if isinstance(e, dict))
        if has_options and len(items) < 2:
            return  # the pick's own item option page (no comparable list)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0) or None
        non_inputs = [
            e for e in listed
            if isinstance(e, dict) and not e.get("is_keyboard") and _el_kind(e) != "input" and not e.get("editable")
        ]
        # Store pages with a hero banner place the store name just below the banner (~20-28% of screen height);
        # cart/menu pages place it in the top toolbar (<18%). Search inputs are excluded above.
        bottoms = [int(e["bounds"][3]) for e in non_inputs if isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        h = sh or (max(bottoms) if bottoms else 0)
        if h <= 0:
            return
        band = 0.18 if has_options else 0.30
        for e in non_inputs:
            b = e.get("bounds")
            if not isinstance(b, (list, tuple)) or len(b) != 4 or int(b[1]) > h * band:
                continue
            if pick_fold in self._pick_match_fold(_own_text(e)):
                self._pick_is_container = True
                return

    def _wrong_item_cta_tap(self, name: str, args: dict, index_elements: list[dict] | None,
                            state: Any) -> str | None:
        """The main bottom button of an answered item form, on a page that does not show the user's pick."""
        if name not in ("click", "click_sequence") or args.get("phase"):
            return None
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not mem.get("groups"):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0) or 1000
        sh = int(getattr(dev, "device_height", 0) or 0) or 1000
        hits = False
        for idx in _target_indexes(args):
            b = (_element(listed, idx) or {}).get("bounds")
            if isinstance(b, (list, tuple)) and len(b) == 4 and b[1] >= sh * 0.85 and b[2] - b[0] >= sw * 0.25:
                hits = True
        if not hits:
            return None
        self._note_pick_container(listed)
        return self._wrong_item_page_note(listed, "tap this page's main button")

    # --- 2b, layer 1: described as one option, aimed at another ---------------------------------------

    def _named_option_mismatch_tap(self, name: str, args: dict, index_elements: list[dict] | None,
                                   state: Any) -> str | None:
        """A tap described as a form option the user picked, sent to an element that is another option.

        The general mis-aim check needs the named option on screen to point at it; a pick further down the
        form is not, and the tap went to the option at the index (run a97e3859 step 54)."""
        if name not in ("click", "long_press") or args.get("phase"):
            return None  # a click_sequence has one description for several taps: it names no single one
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
        system_texts = set(getattr(self, "_system_note_texts", None) or ())
        if user_notes_since(notes, int(mem.get("notes_at_answer") or 0), system_texts):
            return None  # the user said something after answering: their words decide
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if self._screen_shows_form(listed) is not True:
            return None
        for index in _target_indexes(args):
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
