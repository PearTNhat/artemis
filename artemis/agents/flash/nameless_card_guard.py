"""Refuse a tap on the picture of a product card whose name is not on screen yet (L-178).

On a store / catalog page the cards' pictures often fill the screen while their names sit below the
fold or under a sticky bar. A tap on the picture (or on a badge printed on it) then opens an item
nobody has read. The guard asks the model to scroll until the card's name shows, so it can tell the
user what it is about to open (and the comparable-items question can fire).

Pure geometry on the SVG element list (AGENTS §2.7, §5): image kind, sizes, positions. No app names,
no word lists.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.svg_choice import (
    _box, _kind, _letters, _text, _title_for, _without_page_header, without_overlay,
)

# Refusals per card picture before the tap goes through anyway (a card that really has no name
# must not trap the model).
MAX_REFUSALS = 2


def _card_pictures(elements: list[dict[str, Any]], w: int, h: int) -> list[tuple[int, int, int, int]]:
    """Pictures that look like card thumbnails (not banners, not icons)."""
    out = []
    for e in elements:
        b = _box(e)
        if not b or _kind(e) != "image":
            continue
        bw, bh = b[2] - b[0], b[3] - b[1]
        if w * 0.18 <= bw <= w * 0.6 and 0.5 <= bh / max(1, bw) <= 1.6:
            out.append(b)
    return out


def nameless_card_picture(
    target: dict[str, Any] | None,
    elements: list[dict[str, Any]] | None,
    width: int | None,
    height: int | None,
) -> tuple[int, int, int, int] | None:
    """The card picture ``target`` lies on when that card's name is not on screen, else ``None``.

    The picture must repeat (another picture of about the same size: a grid or a list of cards), so a
    lone photo on a detail page is never caught.
    """
    els = without_overlay(elements)  # a heads-up's text is not a card's name
    tb = _box(target) if isinstance(target, dict) else None
    if not els or tb is None:
        return None
    boxes = [b for b in (_box(e) for e in els) if b]
    w = int(width or 0) or max(b[2] for b in boxes)
    h = int(height or 0) or max(b[3] for b in boxes)
    pictures = _card_pictures(els, w, h)
    cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
    home = next((p for p in pictures if p[0] <= cx <= p[2] and p[1] <= cy <= p[3]), None)
    if home is None:
        return None
    pw, ph = home[2] - home[0], home[3] - home[1]
    siblings = [p for p in pictures if p != home
                and 0.75 <= (p[2] - p[0]) / max(1, pw) <= 1.33 and 0.5 <= (p[3] - p[1]) / max(1, ph) <= 2.0]
    if not siblings:
        return None
    if _title_for(home, _titled_texts(els), w, h):
        return None
    return home


def _titled_texts(els: list[dict[str, Any]]) -> list[tuple[dict[str, Any], tuple[int, int, int, int]]]:
    return [(e, b) for e in els if _kind(e) in ("text", "block") and _letters(_text(e)) >= 1 for b in [_box(e)] if b]


def only_readable_card(
    target: dict[str, Any] | None, elements: list[dict[str, Any]] | None, width: int | None, height: int | None
) -> str:
    """The name of the card ``target`` belongs to, when it is the only card with a readable name and at least
    two others show a picture but no name yet; empty otherwise (L-179). The page's own header (a shop's logo and
    name, often the size of a card) is not a card; two or more readable names are ``pick_item``'s case (L-182)."""
    els = without_overlay(elements)
    tb = _box(target) if isinstance(target, dict) else None
    if not els or tb is None:
        return ""
    w = int(width or 0) or max(b[2] for b in (_box(e) for e in els) if b)
    h = int(height or 0) or max(b[3] for b in (_box(e) for e in els) if b)
    texts = _titled_texts(els)
    named = {p: _title_for(p, texts, w, h) for p in _card_pictures(els, w, h)}
    readable = _without_page_header(
        sorted(((p, t) for p, t in named.items() if t), key=lambda it: (it[0][1], it[0][0])), texts
    )
    if len({t for _, t in readable}) != 1 or sum(not t for t in named.values()) < 2:
        return ""
    cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
    item = readable[0][1]
    on_name = any(_text(e) == item and b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for e, b in texts)
    on_picture = any(p[0] <= cx <= p[2] and p[1] <= cy <= p[3] for p, _ in readable)
    return item if on_name or on_picture else ""


def _is_point(t: Any) -> bool:
    return (isinstance(t, (list, tuple)) and len(t) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in t))


def tap_targets(name: str, args: dict) -> list[Any]:
    """Each tap of the action: an element index (int) or a normalized ``[x, y]`` point (0-1000)."""
    if name == "click_sequence":
        raw = args.get("targets")
        return list(raw) if isinstance(raw, list) else []
    raw = args.get("target")
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    return [raw]


def tapped_element(t: Any, listed: list[dict[str, Any]], w: int | None, h: int | None) -> dict[str, Any] | None:
    """The listed element of an index target, or a point-sized one for a normalized ``[x, y]``."""
    if _is_point(t):
        if not (w and h):
            return None
        px, py = round(float(t[0]) * w / 1000), round(float(t[1]) * h / 1000)
        return {"bounds": [px, py, px, py]}
    if isinstance(t, int) and not isinstance(t, bool):
        return next((e for e in listed if isinstance(e, dict) and e.get("index") == t), None)
    return None


def screen_signature(elements: list[dict[str, Any]]) -> int:
    """The screen the refusal was made on: its visible texts (a scroll or a new page changes them)."""
    return hash(frozenset(_text(e) for e in without_overlay(elements) if _text(e)))


class NamelessCardGuardMixin:
    """``FlashRunner`` state for :func:`nameless_card_picture`."""

    def _nameless_card_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        device = getattr(getattr(self, "ctx", None), "device", None)
        w, h = getattr(device, "device_width", None), getattr(device, "device_height", None)
        refused = getattr(self, "_nameless_card_refusals", None)
        if not isinstance(refused, dict):
            refused = self._nameless_card_refusals = {}
        screen = screen_signature(listed)
        if getattr(getattr(self, "executor", None), "last_swipe_stalled", False):
            # the page did not scroll on the last swipe, so "scroll until the name shows" cannot be followed: let
            # the tap open the card, whose own page names the item (Grab run 17c78cf3 stalled on this advice)
            return None
        for t in tap_targets(name, args):
            el = tapped_element(t, listed, w, h)
            if el is None:
                continue
            pic = nameless_card_picture(el, listed, w, h)
            if pic is None:
                continue
            key = (tuple(v // 24 for v in pic), screen)
            if refused.get(key, 0) >= MAX_REFUSALS:
                continue
            refused[key] = refused.get(key, 0) + 1
            self._last_guard_event = {
                "guard": "nameless_card_tap",
                "target": t,
                "target_desc": args.get("target_description"),
                "picture": list(pic),
                "refusal": refused[key],
            }
            where = f"[{t}]" if isinstance(t, int) else f"the point {list(t)}"
            return (
                f"Tap not sent: {where} is on the picture of a card whose name is not on screen yet "
                "(it is below the edge or under a bar). A label printed on the picture does not say "
                "which item it is. Scroll toward the bottom of the page a little (swipe direction='down') "
                "until the card's name shows, read what the item is, then choose."
            )
        return None

    def _only_readable_card_tap(
        self, name: str, args: dict, index_elements: list[dict] | None, state: Any
    ) -> str | None:
        """Refuse once per screen when the model opens the one item it can read while the other cards have not
        shown their names: the user is then asked over a real list (run bb54c25d step 17, L-179)."""
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return None
        if not self._current_user_choice_mode()[0]:
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        device = getattr(getattr(self, "ctx", None), "device", None)
        w, h = getattr(device, "device_width", None), getattr(device, "device_height", None)
        target, item = next(
            ((t, found) for t in tap_targets(name, args)
             if (found := only_readable_card(tapped_element(t, listed, w, h), listed, w, h))),
            (None, ""),
        )
        if not item:
            return None
        from artemis.mcp.action_executor import _fold

        words = set(_fold(item).split())
        if words <= set(_fold(str(getattr(self, "goal", "") or "")).split()):
            return None  # the user named this item
        if any(len(c) >= 3 and set(c.split()) <= words for c in (getattr(self, "_chosen_pick_items", None) or ())):
            return None  # the user picked it on a card
        seen = getattr(self, "_only_card_refusals", None)
        if not isinstance(seen, set):
            seen = self._only_card_refusals = set()
        screen = screen_signature(listed)
        if screen in seen:
            return None
        seen.add(screen)
        self._last_guard_event = {"guard": "only_readable_card", "target": target, "matched_item": item}
        return (
            f"Tap not sent: '{item[:60]}' is the only item on this screen whose name can be read; the other cards "
            "show a picture but no name yet. If the goal names this item or gives a rule that decides it, send the "
            "tap again. Otherwise scroll a little (swipe direction='down') until the names show, then let the user "
            "choose with ask_user_choice(kind='pick_item')."
        )
