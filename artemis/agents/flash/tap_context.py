"""What names a tapped element besides its own text: its card, the title over it, the icon in it (L-331)."""

from __future__ import annotations

import re
from typing import Any

from artemis.agents.flash.form_extras import is_text_box

Box = tuple[float, float, float, float]
_ICON_LABEL = re.compile(r"^\(.* icon\)$")


def _fold(text: Any) -> str:
    from artemis.mcp.action_executor import _fold as fold

    return " ".join(fold(str(text or "")).split())


def _box(el: Any) -> Box | None:
    b = el.get("bounds") if isinstance(el, dict) else None
    return tuple(b) if isinstance(b, (list, tuple)) and len(b) == 4 else None


def _kind(el: dict) -> str:
    return str(el.get("data_kind") or "").lower()


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", text))


def _named_in(label: str, description: str) -> bool:
    return bool(label) and re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", description) is not None


def names_another(description: str, target_el: dict, elements: list[dict]) -> bool:
    """The (folded) description holds the whole name of another element, and the target's own name covers less of it:
    "size m" on "Size L", "add button for oreo mint" on an icon that only reads "add"."""
    own, said = _fold(target_el.get("text")), _tokens(description)
    is_icon = _ICON_LABEL.match(own) is not None
    covered = said & _tokens(own)
    for el in elements:
        label = _fold(el.get("text")) if isinstance(el, dict) and el is not target_el else ""
        if not _named_in(label, description) or not (is_icon or _kind(el) == _kind(target_el)):
            continue
        words = _tokens(label)
        if len(words) < 2:
            continue
        if len(words - covered) >= 2 if is_icon else covered < words:
            return True
        # an option's text is its whole name: "pearls with cheese" is not "pearls with matcha cheese"
        if _kind(el) in ("radio", "checkbox") and covered == words and _tokens(own) - said:
            return True
    return False


def _card_picture(el: dict, elements: list[dict], width: int) -> Box | None:
    """The picture at the left of the card that ``el`` stands in."""
    b = _box(el)
    if not b or not width:
        return None
    middle, found = (b[1] + b[3]) / 2, []
    for e in elements:
        p = _box(e)
        if not p or e is el or _kind(e) not in ("image", "outline", "block", "tile"):
            continue
        w, h = p[2] - p[0], p[3] - p[1]
        if 0.15 * width <= w <= 0.45 * width and 0.7 * w <= h <= 1.4 * w and p[2] <= b[0] + 0.02 * width and p[1] <= middle <= p[3]:
            found.append(p)
    return max(found, key=lambda p: p[2], default=None)


def _card_top(target_el: dict, elements: list[dict], width: int) -> float | None:
    """Where the card of a button starts when its own picture was not read: under the same button of the card before.
    Only in a list whose other cards show that the picture stands beside the name."""
    b = _box(target_el)
    if not b or not width:
        return None
    peers = [e for e in elements if (p := _box(e)) and e is not target_el and abs(p[0] - b[0]) <= 0.02 * width
             and abs(p[2] - b[2]) <= 0.02 * width and abs((p[3] - p[1]) - (b[3] - b[1])) <= 0.02 * width]
    if not any(_card_picture(e, elements, width) for e in peers):
        return None
    return max((_box(e)[3] for e in peers if _box(e)[3] <= b[1]), default=None)


def named_card_label(description: str, target_el: dict, elements: list[dict], width: int) -> str:
    """The label in the (folded) description that stands in the same card as the target: beside the same picture."""
    picture = _card_picture(target_el, elements, width)
    top = _card_top(target_el, elements, width) if picture is None else None
    if picture is None and top is None:
        return ""

    def same_card(e: dict) -> bool:
        if picture is not None:
            return _card_picture(e, elements, width) == picture
        t, b = _box(e), _box(target_el)
        return t is not None and top <= t[1] and t[3] <= b[3] and t[0] < b[0]

    return next((str(e.get("text")) for e in elements if isinstance(e, dict) and e is not target_el and _kind(e) == "text"
                 and len(_tokens(label := _fold(e.get("text")))) >= 2 and _named_in(label, description) and same_card(e)), "")


def is_title_of(title_el: dict, box_el: dict) -> bool:
    """A line of text right over a wider frame, at the same left edge."""
    t, b = _box(title_el), _box(box_el)
    if not t or not b or _kind(title_el) != "text":
        return False
    line = t[3] - t[1]
    return -0.2 * line <= b[1] - t[3] <= 1.5 * line and abs(t[0] - b[0]) <= line and b[2] - b[0] >= t[2] - t[0]


def icon_names_box(description: str, target_el: dict, elements: list[dict]) -> bool:
    """A text box described by the icon drawn in it: "search input field" on a box that only shows its hint."""
    b = _box(target_el)
    if not b or not is_text_box(target_el):
        return False
    said = _tokens(description) - {"icon"}
    return any((i := _box(e)) and _ICON_LABEL.match(_fold(e.get("text"))) and said & _tokens(_fold(e.get("text")))
               and b[0] <= i[0] and i[2] <= b[2] and b[1] <= i[1] and i[3] <= b[3] for e in elements if isinstance(e, dict))


def is_typed_box(target_el: dict, elements: list[dict], typed: list[str] | None, width: int) -> bool:
    """A filled search box read as a plain frame: it shows just what was typed and nothing above it does. A suggestion
    that reads the same stands under the box."""
    b, shown = _box(target_el), _fold(target_el.get("text"))
    if not b or not shown or _kind(target_el) not in ("block", "outline") or b[2] - b[0] < 0.6 * (width or 1e9):
        return False
    if shown not in {_fold(t) for t in typed or []}:
        return False
    return not any((o := _box(e)) and e is not target_el and _fold(e.get("text")) == shown and o[3] <= b[1] for e in elements
                   if isinstance(e, dict))
