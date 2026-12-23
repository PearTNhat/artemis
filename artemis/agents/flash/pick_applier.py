"""Apply the user's single pick_item choice directly on the current screen.

Like ``form_applier`` for ``form_options``, when the user picks one concrete item from a ``pick_item`` card
and that item is uniquely visible on the current screen, the system taps the item's title text or thumbnail
photo (never its corner '+' action icon, which on many apps adds straight to cart instead of opening the
detail page).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from artemis.agents.flash.navigation_memory import USER
from artemis.utils.ai_io_logger import log_diagnostic_event

logger = logging.getLogger(__name__)

_PRICE_ONLY = re.compile(r"^[\s\d.,₫đ$€£¥+%★*:/()-]+$")
_ACTION_ICON_HINTS = frozenset({"add", "plus", "heart", "favorite", "like", "more", "share", "close", "delete"})


def _own_text(el: dict[str, Any]) -> str:
    return str(el.get("text") or el.get("content_desc") or el.get("label") or "").strip()


def _el_kind(el: dict[str, Any]) -> str:
    return str(el.get("data_kind") or el.get("kind") or "").lower()


def _valid_bounds(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        x1, y1, x2, y2 = (int(v) for v in b)
        if x2 > x1 and y2 > y1:
            return (x1, y1, x2, y2)
    return None


def _is_action_icon(el: dict[str, Any]) -> bool:
    """True for compact action buttons ('+', heart, share, etc.) that must NOT be tapped to open an item."""
    kind = _el_kind(el)
    if kind == "icon":
        return True
    txt = _own_text(el)
    if txt.startswith("(") and txt.endswith(" icon)"):
        return True
    icon = str(el.get("icon") or el.get("data_icon") or "").strip().lower()
    if icon and (icon in _ACTION_ICON_HINTS or any(tok in _ACTION_ICON_HINTS for tok in icon.split())):
        return True
    return False


def _is_usable_open_target(el: dict[str, Any]) -> bool:
    if not isinstance(el, dict) or el.get("index") is None or _valid_bounds(el) is None:
        return False
    if el.get("is_keyboard") or el.get("editable") or _el_kind(el) == "input":
        return False
    if _is_action_icon(el):
        return False
    return True


def _is_worded_text(text: str) -> bool:
    s = (text or "").strip()
    if not s or _PRICE_ONLY.match(s):
        return False
    letters = sum(ch.isalpha() for ch in s)
    return letters >= max(2, len(s.replace(" ", "")) * 0.45)


def _card_title_text(card_id: int, elements: list[dict[str, Any]]) -> str:
    """Join worded non-price lines inside ``card_id`` in reading order (top-to-bottom, left-to-right)."""
    rows: list[tuple[tuple[int, int, int, int], str]] = []
    for el in elements:
        if not isinstance(el, dict) or el.get("card_id") != card_id:
            continue
        if _is_action_icon(el) or _el_kind(el) == "image":
            continue
        b = _valid_bounds(el)
        txt = _own_text(el)
        if b and _is_worded_text(txt):
            rows.append((b, txt))
    rows.sort(key=lambda r: (r[0][1], r[0][0]))
    return " ".join(txt for _, txt in rows[:3])


def _open_element_in_card(
    card_id: int, elements: list[dict[str, Any]], is_name: Callable[[str], bool]
) -> dict[str, Any] | None:
    """Prefer tapping the item's name, then the card's first text, then its thumbnail; never its '+' icon."""
    texts: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    images: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    for el in elements:
        if not _is_usable_open_target(el) or el.get("card_id") != card_id:
            continue
        b = _valid_bounds(el)
        assert b is not None
        if _el_kind(el) == "image":
            images.append((b, el))
        elif _is_worded_text(_own_text(el)):
            texts.append((b, el))
    if texts:
        # a pinned bar over a card scrolled under it is read as the card's first text (L-266)
        texts.sort(key=lambda r: (not is_name(_own_text(r[1])), r[0][1], r[0][0]))
        return texts[0][1]
    if images:
        images.sort(key=lambda r: (r[0][1], r[0][0]))
        return images[0][1]
    return None


def resolve_pick_tap_target(
    chosen_label: str,
    elements: list[dict[str, Any]] | None,
    *,
    option_index: int | None = None,
    fold_fn: Callable[[Any], str],
    match_fn: Callable[[str, str], bool],
    screen_h: int = 0,
) -> dict[str, Any] | None:
    """Find the unique element on the current screen to tap to open ``chosen_label``.

    Always prefers the item's title text or card photo and refuses corner '+' icons (which can add straight
    to cart without opening the detail page). Returns ``None`` when not visible or ambiguous.
    """
    if not chosen_label or not elements:
        return None
    els = [e for e in elements if isinstance(e, dict)]
    if not els:
        return None
    pick_fold = fold_fn(chosen_label)
    if len(pick_fold) < 3:
        return None

    def is_name(text: str) -> bool:
        return pick_fold in fold_fn(text) or match_fn(chosen_label, text)

    # 1. Explicit option index supplied by the pick card: verify label/card and redirect away from '+' icons.
    if option_index is not None:
        by_idx = next((e for e in els if e.get("index") == option_index), None)
        if by_idx is not None:
            cid = by_idx.get("card_id")
            if cid is not None:
                card_title = _card_title_text(int(cid), els)
                if card_title and match_fn(chosen_label, card_title):
                    target = _open_element_in_card(int(cid), els, is_name)
                    if target is not None:
                        return target
            if _is_usable_open_target(by_idx) and match_fn(chosen_label, _own_text(by_idx)):
                return by_idx

    # 2. Match against SVG <g data-kind="card"> groups using card_id (exact folded first, then fuzzy).
    card_ids = sorted({int(e["card_id"]) for e in els if e.get("card_id") is not None})
    if card_ids:
        exact_cards = [
            cid for cid in card_ids
            if (ct := _card_title_text(cid, els)) and (pick_fold == fold_fn(ct) or pick_fold in fold_fn(ct))
        ]
        if len(exact_cards) == 1:
            target = _open_element_in_card(exact_cards[0], els, is_name)
            if target is not None:
                return target
        if not exact_cards:
            fuzzy_cards = [
                cid for cid in card_ids
                if (ct := _card_title_text(cid, els)) and match_fn(chosen_label, ct)
            ]
            if len(fuzzy_cards) == 1:
                target = _open_element_in_card(fuzzy_cards[0], els, is_name)
                if target is not None:
                    return target

    # 3. Non-card list rows (e.g. store search results): find unique usable text/block element.
    sh = int(screen_h or 0) or max((b[3] for e in els if (b := _valid_bounds(e))), default=0)
    usable = []
    for el in els:
        if not _is_usable_open_target(el) or _el_kind(el) == "image":
            continue
        b = _valid_bounds(el)
        if b and sh and b[1] >= sh * 0.88:
            continue  # skip bottom pinned CTA/nav bar
        txt = _own_text(el)
        if _is_worded_text(txt):
            usable.append((el, b, txt))

    def _dedup_rows(hits: list[tuple[dict[str, Any], tuple[int, int, int, int], str]]) -> list[dict[str, Any]]:
        kept: list[tuple[dict[str, Any], tuple[int, int, int, int]]] = []
        for el, b, _ in sorted(hits, key=lambda h: (h[1][1], h[1][0])):
            cid = el.get("card_id")
            if any(
                (cid is not None and k_el.get("card_id") == cid)
                or abs((b[1] + b[3]) - (kb[1] + kb[3])) <= max(b[3] - b[1], kb[3] - kb[1]) * 0.8
                and abs(b[0] - kb[0]) <= 120
                for k_el, kb in kept
            ):
                continue
            kept.append((el, b))
        return [k_el for k_el, _ in kept]

    exact_hits = [(el, b, txt) for el, b, txt in usable if pick_fold == fold_fn(txt) or pick_fold in fold_fn(txt)]
    dedup_exact = _dedup_rows(exact_hits)
    if len(dedup_exact) == 1:
        return dedup_exact[0]
    if len(dedup_exact) > 1:
        return None  # ambiguous on screen: let AI inspect or disambiguate

    fuzzy_hits = [(el, b, txt) for el, b, txt in usable if match_fn(chosen_label, txt)]
    dedup_fuzzy = _dedup_rows(fuzzy_hits)
    if len(dedup_fuzzy) == 1:
        return dedup_fuzzy[0]
    return None


def same_screen(before: list[dict[str, Any]] | None, after: list[dict[str, Any]] | None) -> bool:
    """True when ``after`` shows (nearly) the same worded texts as ``before``: the tap opened nothing.

    No new element list (``after`` missing) counts as unchanged: the opened page cannot be confirmed."""
    if not isinstance(after, list) or not after:
        return True
    if not isinstance(before, list) or not before:
        return False

    def sig(els: list[dict[str, Any]]) -> set[str]:
        return {" ".join(_own_text(e).lower().split()) for e in els
                if isinstance(e, dict) and _is_worded_text(_own_text(e))}

    a, b = sig(before), sig(after)
    if not a and not b:
        return True
    return len(a & b) / max(1, len(a | b)) >= 0.8


def opened_note(result: dict[str, Any]) -> str:
    """What the model is told once the picked item was opened."""
    if result.get("by_user"):
        return (f"User picked '{result['label']}' and opened it by hand on the phone. Look at the screen and proceed with "
                "the next step.")
    return (f"User picked '{result['label']}', and the system already tapped it ([{result['target']}]) to open it. Look at "
            "the new screen and proceed with the next step.")


class PickApplierMixin:
    """Auto-opens a single user-chosen ``pick_item`` target."""

    def _opened_by_user(self, label: str, state: Any) -> dict[str, Any]:
        self._picked_cards = {}  # the user knows which one it is; the screen did not tell
        self._record_opened_pick(label)
        self._note_opened_item(label)
        self._forget_list()
        return {"applied": True, "by_user": True, "label": label, "target": None, "target_text": "",
                "before": list(getattr(state, "indexed_elements", None) or [])}

    async def _apply_pick_selection(
        self,
        chosen_label: str,
        state: Any,
        tc_id: str,
        *,
        option_index: int | None = None,
        skip_observe: bool = False,
        source: str = USER,
    ) -> dict[str, Any] | None:
        """Tap the single picked item on the current screen via the standard executor.

        ``source``: the guard that opens it when the user did not pick it; such a tap is not sent when the same one
        already led back here (``led_back``). Returns a summary dict when the tap succeeded, or ``None`` when
        unavailable/ambiguous/blocked.
        """
        executor = getattr(self, "executor", None)
        if executor is None:
            return None
        listed = getattr(state, "indexed_elements", None)
        if not isinstance(listed, list) or not listed:
            return None
        found, twin = None, None
        chosen_label = await self._one_of_family(chosen_label, state)
        if hasattr(self, "_scroll_to_item"):
            # the exact name first, then back through the list: the pick may be screens away (L-249)
            found = await self._scroll_to_item(chosen_label, state, tc_id)
            item = self._picked_item(chosen_label)
            if item is not None and self._has_twins(item):
                self._note_picked_cards([chosen_label])
                twin = item["name"]
                if found is None:
                    asked = await self._ask_which_twin(item, state)
                    if asked and asked.get("by_user"):
                        return self._opened_by_user(chosen_label, state)
                    found = asked["index"] if asked else None
                    listed = state.indexed_elements
            if found is None and item is not None:
                return None  # a similar name on this screen is another item
            if found is not None:
                option_index = found
                listed = state.indexed_elements
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0)
        target_el = resolve_pick_tap_target(
            twin or chosen_label,
            listed,
            option_index=option_index,
            fold_fn=self._pick_match_fold,
            match_fn=self._pick_matches,
            screen_h=sh,
        )
        if twin:
            card = next((e for e in listed if isinstance(e, dict) and e.get("index") == found), None)
            target_el = target_el if target_el is not None and target_el.get("index") == found else card
        if target_el is None:
            return None
        if source != USER and self._led_back_before(target_el, listed):
            return {"applied": False, "led_back": True}
        idx = int(target_el["index"])
        target_text = _own_text(target_el)
        click_args = {
            "target": idx,
            "target_description": f"Open user pick '{chosen_label}'",
            "phase": "pick_apply",
        }
        shot_path = getattr(state, "latest_screenshot", None)
        if shot_path and hasattr(executor, "pre_screenshot_bytes"):
            try:
                from pathlib import Path

                p = Path(str(shot_path))
                if p.is_file():
                    executor.pre_screenshot_bytes = p.read_bytes()
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        before = self._screen_now()
        res = await executor.execute(
            "click",
            click_args,
            f"{tc_id}_pick_apply",
            state,
            index_elements=listed,
            skip_observe=skip_observe,
        )
        if hasattr(self, "_raise_if_device_offline"):
            self._raise_if_device_offline(exec_result=res)
        sdir, sid = self._diagnostic_log_target()
        ok = getattr(res, "status", "") == "success"
        log_diagnostic_event(
            "Pick applier tap",
            [
                f"label={chosen_label!r}",
                f"target={idx}",
                f"target_text={target_text!r}",
                f"card_id={target_el.get('card_id')!r}",
                f"status={getattr(res, 'status', '')!r}",
            ],
            session_dir=sdir,
            session_id=sid,
        )
        if not ok:
            return None
        self._note_system_tap(source, target_el, listed, before)
        if hasattr(self, "_record_opened_pick"):
            self._record_opened_pick(chosen_label)
        if hasattr(self, "_forget_list"):
            self._note_opened_item(chosen_label)
            self._forget_list()  # the next list belongs to the page this opened
        return {
            "applied": True,
            "label": chosen_label,
            "target": idx,
            "target_text": target_text,
            # the tapped screen's elements: the caller compares them with the new screen
            "before": list(listed),
            "pre_screenshot_bytes": getattr(executor, "pre_screenshot_bytes", None),
            "screenshot_bytes": getattr(res, "screenshot_bytes", None),
            "screenshot_path": getattr(res, "screenshot_path", None),
            "ui_elements_text": getattr(res, "ui_elements_text", None),
        }
