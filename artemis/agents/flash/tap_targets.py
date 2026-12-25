"""Every point a tap action aims at, in one shape for every guard (L-229).

Guards used to read ``target`` / ``targets`` / ``sequence`` each in their own way, and each missed a form:
one read only indexes, another only the last coordinate. ``tap_targets`` turns any click, long_press or
click_sequence into an ordered list of points, with the element under each point when one is known.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from artemis.utils.screen_diff import flatten_hierarchy

TAP_TOOLS = ("click", "long_press", "click_sequence")


@dataclass(frozen=True)
class TapTarget:
    index: int | None  # index of the element, given or found under the point
    point: tuple[float, float] | None  # 0-1000 normalized point when the action gave coordinates
    element: dict | None


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_point(v: Any) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == 2 and all(_is_num(x) for x in v)


def _raw_points(args: dict) -> list[Any]:
    out: list[Any] = []
    for key in ("target", "targets", "sequence", "coordinates", "target_coordinates"):
        val = (args or {}).get(key)
        if val is None:
            continue
        if _is_point(val) and key != "targets" and key != "sequence":
            out.append(tuple(val))  # one [x, y] point
        elif isinstance(val, (list, tuple)):
            out += [tuple(v) if _is_point(v) else v for v in val]
        else:
            out.append(val)
    return out


#: words for what an element is, as the model writes them after its name; the kinds of the SVG list
_ROLE_WORDS = frozenset({"icon", "button", "checkbox", "radio", "switch", "image", "text"})


def names_exactly(description: str, label: str) -> bool:
    """The (folded) description is the label itself, at most followed by the kind of element."""
    words = description.split()
    while words and words[-1] in _ROLE_WORDS and words != label.split():
        words.pop()
    return bool(words) and words == label.split()


def element_at(point: tuple[float, float], elements: list[dict], width: int, height: int) -> dict | None:
    """The smallest listed element whose bounds hold the 0-1000 normalized point."""
    x, y = point[0] * width / 1000.0, point[1] * height / 1000.0
    best, area = None, None
    for el in elements:
        b = el.get("bounds") if isinstance(el, dict) else None
        if not (isinstance(b, (list, tuple)) and len(b) == 4 and isinstance(el.get("index"), int)):
            continue
        if b[0] <= x <= b[2] and b[1] <= y <= b[3]:
            a = (b[2] - b[0]) * (b[3] - b[1])
            if area is None or a < area:
                best, area = el, a
    return best


def tap_targets(name: str, args: dict, elements: list[dict] | None, width: int, height: int) -> list[TapTarget]:
    """Ordered points of a tap action; an empty list for any other tool."""
    if name not in TAP_TOOLS:
        return []
    flat = [e for e in flatten_hierarchy(elements or []) if isinstance(e, dict)]
    by_index = {e["index"]: e for e in flat if isinstance(e.get("index"), int)}
    out: list[TapTarget] = []
    for raw in _raw_points(args):
        if isinstance(raw, int) and not isinstance(raw, bool):
            out.append(TapTarget(raw, None, by_index.get(raw)))
        elif _is_point(raw):
            point = (float(raw[0]), float(raw[1]))
            el = element_at(point, flat, width, height) if width and height else None
            out.append(TapTarget(el.get("index") if el else None, point, el))
    return out


def _named_near(description: Any, x: float, y: float, elements: list[dict]) -> bool:
    """An element with exactly this name holds the pixel, or is less than its own size away from it."""
    from artemis.mcp.action_executor import _fold

    for e in elements:
        b = e.get("bounds")
        if not (isinstance(b, (list, tuple)) and len(b) == 4 and names_exactly(_fold(str(description or "")), _fold(str(e.get("text") or "")))):
            continue
        pad = min(b[2] - b[0], b[3] - b[1]) / 2
        if b[0] - pad <= x <= b[2] + pad and b[1] - pad <= y <= b[3] + pad:
            return True
    return False


def from_pixels(name: str, args: dict, elements: list[dict] | None, width: int, height: int) -> dict:
    """``args`` with its points in the 0-1000 scale when the model copied pixels of the SVG (L-312). Only when every
    point, read as a pixel, is on the element its own description names, and read as 0-1000 at least one is not."""
    key = {"click_sequence": "sequence", "click": "target", "long_press": "target"}.get(name)
    value = (args or {}).get(key) if key else None
    if not value or not elements or not width or not height:
        return args
    single = _is_point(value)
    points = [value] if single else value
    names = [args.get("target_description")] if single else args.get("target_descriptions")
    if not isinstance(points, list) or not isinstance(names, list) or len(names) != len(points) or not all(map(_is_point, points)):
        return args
    flat = [e for e in flatten_hierarchy(elements) if isinstance(e, dict)]
    if not all(_named_near(n, x, y, flat) for n, (x, y) in zip(names, points)):
        return args
    if all(_named_near(n, x * width / 1000, y * height / 1000, flat) for n, (x, y) in zip(names, points)):
        return args
    fixed = [[round(x * 1000 / width), round(y * 1000 / height)] for x, y in points]
    return {**args, key: fixed[0] if single else fixed}


def _words(folded: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", folded))


def _numbers(folded: str) -> set[str]:
    """The numbers of a name, without sums of money: a price is no part of it, and OCR may misread one."""
    return {n.lstrip("0") or "0" for n in re.findall(r"\d+", re.sub(r"\d{1,3}(?:[.,]\d{3})+", " ", folded))}


def _names_of(target_el: dict, elements: list[dict]) -> list[str]:
    """The folded labels that name the target: its own, or those right beside or under a picture without one."""
    from artemis.mcp.action_executor import _fold

    if own := _fold(str(target_el.get("text") or "")):
        return [own]
    t = target_el.get("bounds")
    if not (isinstance(t, (list, tuple)) and len(t) == 4):
        return []
    reach, out = (t[3] - t[1]) / 2, []
    for e in elements:
        b = e.get("bounds") if isinstance(e, dict) and e is not target_el else None
        if not (isinstance(b, (list, tuple)) and len(b) == 4):
            continue
        dx, dy = max(t[0] - b[2], b[0] - t[2], 0), max(t[1] - b[3], b[1] - t[3], 0)
        if (dx == 0 or dy == 0) and max(dx, dy) <= reach and (label := _fold(str(e.get("text") or ""))):
            out.append(label)
    return out


def named_beside(words: str, target_el: dict, elements: list[dict]) -> bool:
    """Most of the (folded) description is one label right beside or under the target: the name of a card whose
    picture is the target (L-313). A word for what the thing is ("item") need not be on the screen."""
    want = _words(words)
    return any(len(s := want & _words(name)) >= 2 and 3 * len(s) >= 2 * len(want) for name in _names_of(target_el, elements))


def other_name(words: str, target_el: dict, elements: list[dict]) -> str:
    """The target's name when the (folded) description is the name of another item (L-317): each has a number the other
    lacks ("combo 5 ly" on "COMBO 7 LY"), or another card on the screen has more of its words. Empty when it fits."""
    from artemis.mcp.action_executor import _fold

    names, want = _names_of(target_el, elements), _words(words)
    name = max(names, key=lambda n: len(want & _words(n)), default="")
    shared = want & _words(name)
    if not shared or 2 * len(shared) < len(want):
        return ""
    beside = set().union(*map(_numbers, names))
    differs = bool(_numbers(words) - beside) and bool(_numbers(name) - _numbers(words))
    if not differs and not target_el.get("text") and len(shared) >= 2 and not name.endswith((".", "…")):
        labels = (_fold(str(e.get("text") or "")) for e in elements if isinstance(e, dict))
        differs = any(shared < want & _words(label) for label in labels if label not in names)
    return next((str(e.get("text")) for e in elements if differs and _fold(str(e.get("text") or "")) == name), "")
