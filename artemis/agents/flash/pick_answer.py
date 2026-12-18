"""The user's answer to a pick_item question, held against later taps on the same list (L-204, L-205).

Run c56058f0: the user picked item X on the pick card; the model kept tapping item Y of the same list,
and every tap opened the card again (4 cards, same answer). An answered list is not asked again: the
tap is refused with where X is on the screen; only after several taps against the answer does the
user get the card once more, to change the pick if it was a slip.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable

#: Taps on another item of an answered list before the user is asked again.
CONTRARY_TAPS_BEFORE_REASK = 3


def chosen_covers(item_fold: str, chosen: Iterable[str]) -> bool:
    """``item_fold`` (folded label, price stripped) is an item the user chose.

    A chosen entry matches the whole label, its part before a comma, or is a typed pick whose every
    word is in the label ("khăn len" for "Khăn choàng len").
    """
    chosen = set(chosen or ())
    if not item_fold or not chosen:
        return False
    head = item_fold.split(",")[0].strip()
    if item_fold in chosen or (head and head in chosen):
        return True
    words = set(item_fold.split())
    return any(len(c) >= 3 and set(c.split()) <= words for c in chosen)


def _box(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return int(b[0]), int(b[1]), int(b[2]), int(b[3])
    return None


def _is_unlabeled(el: dict[str, Any]) -> bool:
    own = str(el.get("text") or el.get("content_desc") or "").strip()
    return not own or bool(el.get("ocr_label"))


def _button_of(label_el: dict[str, Any], listed: list[dict[str, Any]]) -> int | None:
    """The smallest unlabeled element of the label's card: on the label's row (a list row), or the
    block just above the label (the picture of a grid card) and anything drawn on that block (a '+'
    at the picture's corner, run c56058f0)."""
    lb = _box(label_el)
    if lb is None:
        return None
    lh = lb[3] - lb[1]
    cands: list[tuple[dict[str, Any], tuple[int, int, int, int]]] = []
    for el in listed:
        if not isinstance(el, dict) or el is label_el or not isinstance(el.get("index"), int):
            continue
        if not _is_unlabeled(el) or el.get("is_keyboard"):
            continue
        eb = _box(el)
        if eb is not None:
            cands.append((el, eb))

    def same_row(eb: tuple[int, int, int, int]) -> bool:
        overlap = min(eb[3], lb[3]) - max(eb[1], lb[1])
        return overlap > 0 and overlap >= 0.4 * min(eb[3] - eb[1], lh)

    def over_label(eb: tuple[int, int, int, int]) -> bool:
        return -10 <= lb[1] - eb[3] <= 120 and eb[0] < lb[2] and eb[2] > lb[0]

    blocks = [eb for _, eb in cands if over_label(eb)]

    def on_block(eb: tuple[int, int, int, int]) -> bool:
        cx, cy = (eb[0] + eb[2]) / 2, (eb[1] + eb[3]) / 2
        return any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in blocks)

    best: tuple[int, int] | None = None
    for el, eb in cands:
        if not (same_row(eb) or over_label(eb) or on_block(eb)):
            continue
        area = (eb[2] - eb[0]) * (eb[3] - eb[1])
        if best is None or area < best[0]:
            best = (area, int(el["index"]))
    return best[1] if best else None


def item_location(
    label: str,
    listed: list[dict[str, Any]] | None,
    fold: Callable[[str], str],
) -> tuple[int | None, int | None]:
    """(index of the item's name, index of its card button) on the current screen; None when absent."""
    want = fold(label)
    if not want:
        return None, None
    for el in listed or []:
        if not isinstance(el, dict) or not isinstance(el.get("index"), int):
            continue
        own = fold(str(el.get("text") or el.get("content_desc") or ""))
        if len(own) < 3:
            continue
        if own == want or want in own or own in want or chosen_covers(own, {want}):
            return int(el["index"]), _button_of(el, listed or [])
    return None, None


def where_note(label: str, listed: list[dict[str, Any]] | None, fold: Callable[[str], str]) -> str:
    """Where the chosen item is, for the model's tool note. By name only: the element numbers are drawn
    again every turn, and a number quoted here pointed at another card on the next screen (run a97e3859
    step 10 sent [35], by then the picture of a different item)."""
    name_i, _ = item_location(label, listed, fold)
    if name_i is None:
        return f"'{label}' is not on this screen: find it by its name (scroll if needed), then tap it."
    return (
        f"'{label}' is on this screen: tap its name, picture or button. Element numbers change every turn, so "
        "read its number from the newest screen, never from this message."
    )


def contrary_tap_note(picked: list[str], aimed: str, listed: list[dict[str, Any]] | None,
                      fold: Callable[[str], str]) -> str:
    """Refusal for a tap on another item of a list the user already answered."""
    names = ", ".join(f"'{p}'" for p in picked)
    return (
        f"Tap not sent: the user already chose {names} from these items, not '{aimed}'. "
        + where_note(picked[0], listed, fold)
        + " Do not ask again."
    )


def untruncated(label: str) -> str:
    """The label as a literal another screen can show: no quote marks (the MUST DO check reads quoted parts
    as literals), and a name cut with an ellipsis loses the ellipsis and the cut word before it, since the
    final screen may cut it elsewhere ("COMBO 3 LY SIGNATURE M..." -> "COMBO 3 LY SIGNATURE") (L-207)."""
    text = " ".join(re.sub(r"[\"'“”‘’]", " ", label or "").split())
    cut = re.search(r"\s*(?:\.{2,}|…)\s*$", text)
    if cut:
        head = text[: cut.start()]
        words = head.split()
        text = " ".join(words[:-1]) if len(words) > 1 else head
    return text


def pick_must_do(labels: list[str]) -> str:
    """The MUST DO line for the user's pick: quoted, so the final report must show it (L-205)."""
    clean = [untruncated(lb) for lb in labels]
    return "User pick: " + ", ".join(f'"{lb}"' for lb in clean if lb)
