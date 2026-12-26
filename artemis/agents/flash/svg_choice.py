"""Choice lists from the SVG element list (no phone XML): option groups and comparable items.

Pure functions (AGENTS §5). Input: the runtime SVG elements (``data_kind``, ``data_state``, ``text``,
``bounds``; flags ``checked`` / ``selected`` / ``unavailable`` set by ``svg_observation._element``).

* An option is a control with a selection state: radio, checkbox, or a chip (a filled / outlined box
  with a short label). Plain text is never an option, so ordinary lines cannot form junk groups.
* A group is the run of options under one heading (bold text above, in the same column); a group may
  have one chip and span several rows. A group whose chips all look the same has nothing selected.
* Comparable items are thumbnails of the same size repeated in a column or grid, each with its title.

No app names, no word lists (AGENTS §2.7): kinds, states and geometry only.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from artemis.agents.flash.list_cards import CardsRead, NameStyle, TextCard, text_cards

_CHOICE_CONTROLS = ("radio", "checkbox")
_CHIP_KINDS = ("block", "outline")


def _box(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return int(b[0]), int(b[1]), int(b[2]), int(b[3])
        except (TypeError, ValueError):
            return None
    return None


def _kind(el: dict[str, Any]) -> str:
    return str(el.get("data_kind") or el.get("kind") or "")


_ICON_NAME = re.compile(r"^\([^)]*\)$")  # "(Iced) Milk tea (M)" is a name (L-310)


def _text(el: dict[str, Any]) -> str:
    t = str(el.get("text") or "").strip()
    if _ICON_NAME.match(t):
        return ""
    return re.sub(r"\s+", " ", t)


def without_overlay(elements: Any) -> list[dict[str, Any]]:
    """The page's own elements: drop those of a banner drawn over the app (a heads-up notification,
    flagged ``overlay`` by ``observation._mark_overlay_banner``). Its text is not a heading or an option
    of the page (run 4399a689: "Reply / Mark as read" became a group title, L-178)."""
    return [e for e in (elements or []) if isinstance(e, dict) and not _flag(e, "overlay")]


def _letters(t: str) -> int:
    return sum(ch.isalpha() for ch in t)


def _flag(el: dict[str, Any], key: str) -> bool:
    return el.get(key) is True or str(el.get(key) or "").strip().lower() == "true"


def _same_row(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    mid = (a[1] + a[3]) / 2
    if b[1] <= mid <= b[3]:
        return True
    ov = min(a[3], b[3]) - max(a[1], b[1])
    return ov >= 0.4 * max(1, min(a[3] - a[1], b[3] - b[1]))


def _inside(inner: tuple[int, int, int, int], outer: tuple[int, int, int, int], pad: int = 4) -> bool:
    return (inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad
            and inner[2] <= outer[2] + pad and inner[3] <= outer[3] + pad)


# --------------------------------------------------------------------------- options


def _chip_candidate(el: dict[str, Any], b: tuple[int, int, int, int], w: int, h: int) -> bool:
    label = _text(el).replace(" ", "")
    if _kind(el) not in _CHIP_KINDS or not label or (len(label) < 2 and not label.isalpha()):
        return False  # a lone digit / sign is a keypad key; a lone letter can be a size (S / M / L)
    bw, bh = b[2] - b[0], b[3] - b[1]
    if not (h * 0.02 <= bh <= h * 0.075) or bw > w * 0.6 or bw < h * 0.02:
        return False
    state = set(str(el.get("data_state") or "").split())
    return "error" not in state and "focused" not in state  # a text field, not a chip


def _badge_on_picture(b: tuple[int, int, int, int], pictures: list[tuple[int, int, int, int]]) -> bool:
    """A pill drawn inside a much larger picture is a label printed on it (a "best seller" badge on a
    product photo), not a chip the user can pick (Grab store page, run 4399a689, L-178)."""
    area = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return any(_inside(b, p) and (p[2] - p[0]) * (p[3] - p[1]) >= 4 * area for p in pictures)


_SHAPE_ICON = re.compile(r"^\((?:square|circle)\b[^)]*icon\)$")


def _dimmed_boxes(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A plain square / circle icon the size of the radios / checkboxes on the same screen: a tick box drawn
    faintly or in an unusual style and read as an icon. Recovering it keeps the group intact; whether it is
    actually dimmed / unavailable is decided by element state (``unavailable``, set from the real text pixels by
    ``choice_controls.mark_disabled``), not assumed from the icon kind alone (device_pages promo_form, run 37481589, L-167)."""
    sizes = sorted(
        (b[2] - b[0]) for e in elements if _kind(e) in ("radio", "checkbox") and (b := _box(e))
    )
    if len(sizes) < 2:
        return []
    med = sizes[len(sizes) // 2]
    out = []
    for e in elements:
        b = _box(e)
        if not b or _kind(e) != "icon" or not _SHAPE_ICON.match(str(e.get("text") or "").strip()):
            continue
        bw, bh = b[2] - b[0], b[3] - b[1]
        if abs(bw - med) <= 0.3 * med and abs(bh - bw) <= 0.25 * bw:
            out.append(e)
    return out


def _controls(elements: list[dict[str, Any]], w: int, h: int) -> list[dict[str, Any]]:
    """Every option-like control: ``{"el", "box", "type": radio|checkbox|chip, "label", "detail"}``."""
    texts = [(e, _box(e)) for e in elements if _kind(e) == "text" and _text(e) and _box(e)]
    out: list[dict[str, Any]] = []
    used_text: set[int] = set()
    dimmed_ids = {id(e) for e in _dimmed_boxes(elements)}
    pictures = [b for e in elements if _kind(e) == "image" and (b := _box(e))]
    for e in elements:
        b = _box(e)
        if not b:
            continue
        k = _kind(e)
        if id(e) in dimmed_ids:
            k = "checkbox" if "square" in str(e.get("text") or e.get("data_icon") or "") else "radio"
        if k in _CHOICE_CONTROLS:
            label, detail, label_el = _text(e), [], None
            row = [t for t in texts if _same_row(b, t[1]) and id(t[0]) not in used_text and not _text(t[0]).startswith("+")]
            if not label and row:
                # the row's name: a worded line first (a price nearer the control is not the name),
                # then a short code ("A1", "37"); nearest the control wins a tie
                def rank(t):
                    txt = _text(t[0])
                    return (0 if _letters(txt) >= 2 else 1 if _letters(txt) >= 1 else 2, abs(t[1][0] - b[2]))
                label_el, _lb = min(row, key=rank)
                label = _text(label_el)
            for t, tb in [(e2, b2) for e2, b2 in texts if _same_row(b, b2) and e2 is not label_el]:
                txt = _text(t)
                if tb[0] >= w * 0.5 and txt != label:
                    detail.append(txt)
            if not label:
                continue
            if label_el is not None:
                used_text.add(id(label_el))
            lb = _box(label_el) if label_el is not None else b
            out.append({"el": e, "box": b, "type": k, "label": label, "detail": ", ".join(detail),
                        "label_left": min(b[0], lb[0]), "label_el": label_el})
        elif _chip_candidate(e, b, w, h) and not _badge_on_picture(b, pictures):
            out.append({"el": e, "box": b, "type": "chip", "label": _text(e), "detail": ""})
    out.sort(key=lambda c: (c["box"][1], c["box"][0]))
    return out


def _row_left(c: dict[str, Any], controls: list[dict[str, Any]]) -> int:
    """Left edge of the control's row: its own box or its label's, whichever is further left."""
    return min(min(o["box"][0], o.get("label_left", o["box"][0])) for o in controls if _same_row(c["box"], o["box"]))


# --------------------------------------------------------------------------- headings


_LINE = 0.028  # of the screen height: one line of a heading
_PRICE = re.compile(r"^[+\-−]?\s*\d{1,3}(?:[.,]\d{3})+\s*[đ₫d]?$")


def _wraps_onto(a: tuple[int, int, int, int], b: tuple[int, int, int, int], b_text: str, right: float) -> bool:
    """``b`` goes on with the line ``a``: right under it, as large, and its first word had no room left beside ``a``."""
    ha, hb = a[3] - a[1], b[3] - b[1]
    if not 0 <= b[1] - a[3] <= 0.9 * min(ha, hb) or max(ha, hb) > 1.45 * min(ha, hb) or abs(a[0] - b[0]) > 0.35 * ha:
        return False
    first_word = (b[2] - b[0]) * len(b_text.split()[0]) / len(b_text)
    return a[2] + first_word + 0.3 * ha > right


def _goes_on_beside(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    """``b`` is the next words of the line ``a``: no more than a space apart and as large."""
    ha, hb = a[3] - a[1], b[3] - b[1]
    return 0 <= b[0] - a[2] <= 0.7 * min(ha, hb) and max(ha, hb) <= 1.3 * min(ha, hb) \
        and abs(a[1] + a[3] - b[1] - b[3]) <= 0.5 * min(ha, hb)


def whole_headings(elements: Any, width: int | None = None) -> list[dict[str, Any]]:
    """The elements with each bold text that wraps, or is read in pieces, as one block, as the converter reads most of
    them: the last line alone is no name (L-301, L-341)."""
    els = [e for e in elements or [] if isinstance(e, dict)]
    boxes = {id(e): b for e in els if (b := _box(e))}
    w = width or max((b[2] for b in boxes.values()), default=0)
    lines = sorted((e for e in els if e.get("bold") and _kind(e) == "text" and _text(e) and id(e) in boxes),
                   key=lambda e: boxes[id(e)][1])
    whole: dict[int, dict[str, Any]] = {}
    joined: set[int] = set()
    for n, first in enumerate(lines):
        if id(first) in joined:
            continue
        box = last = boxes[id(first)]
        text = _text(first)
        for e in sorted(lines, key=lambda e: boxes[id(e)][0]):
            if id(e) not in joined and e is not first and _goes_on_beside(last, boxes[id(e)]):
                b = boxes[id(e)]
                text, last = f"{text} {_text(e)}", (last[0], min(last[1], b[1]), b[2], max(last[3], b[3]))
                box = last
                joined.add(id(e))
        for e in lines[n + 1:]:
            b = boxes[id(e)]
            right = min((o[0] for o in boxes.values() if o[0] > last[2] and _same_row(last, o)), default=0.97 * w)
            if id(e) not in joined and _wraps_onto(last, b, _text(e), right - 0.03 * w):
                text, last = f"{text} {_text(e)}", b
                box = (min(box[0], b[0]), box[1], max(box[2], b[2]), b[3])
                joined.add(id(e))
        if last is not boxes[id(first)]:
            whole[id(first)] = {**first, "text": text, "bounds": list(box)}
    return [whole.get(id(e), e) for e in els if id(e) not in joined]


def _headings(elements: list[dict[str, Any]], controls: list[dict[str, Any]], h: int) -> list[tuple[dict[str, Any], tuple[int, int, int, int]]]:
    ctrl_boxes = [c["box"] for c in controls]
    ticks = [c["box"] for c in controls if c["type"] in ("radio", "checkbox")]
    column_icons: list[tuple[int, int, int, int]] = []
    if len(ticks) >= 2:
        med_w = sorted(t[2] - t[0] for t in ticks)[len(ticks) // 2]
        col_l, col_r = min(t[0] for t in ticks), max(t[2] for t in ticks)
        for e in elements:
            ib = _box(e)
            if ib and _kind(e) == "icon" and abs((ib[2] - ib[0]) - med_w) <= 0.3 * med_w \
                    and ib[0] < col_r and col_l < ib[2]:
                column_icons.append(ib)
    label_ids = {id(c["el"]) for c in controls} | {id(c["label_el"]) for c in controls if c.get("label_el") is not None}
    out = []
    for e in elements:
        b = _box(e)
        if not b or _kind(e) != "text" or id(e) in label_ids:
            continue
        txt = _text(e)
        if _letters(txt) < 2 or _letters(txt) < 0.6 * len(txt.replace(" ", "")) or (b[3] - b[1]) > h * 0.09:
            continue
        if any(_inside(b, cb) or (_same_row(b, cb) and abs(b[0] - cb[2]) < h * 0.03) for cb in ctrl_boxes):
            continue  # a control's own label
        if any(
            _same_row(b, ob) and ob[0] > b[2] and _PRICE.match(_text(o))
            for o in elements
            if (ob := _box(o)) and _kind(o) == "text"
        ):
            # a price on the row ("+10.000"): an option row whose tick box was not recognised (a dimmed
            # sold-out box read as an icon), not a heading; group rules carry no prices (L-167)
            continue
        if any(_same_row(b, ib) or (ib[1] < b[3] and b[1] < ib[3]) for ib in column_icons):
            # an icon in the tick-box column, as wide as the tick boxes, on this row: a tick box clipped by a
            # pinned bar (only its lower part shows, so it is not recognised) - an option row, not a heading
            # (run 89c26acd: "Tran Chau Pho Mai" over a 29 px high half box became a group, L-172)
            continue
        if any(c["type"] != "chip" and _same_row(b, c["box"]) for c in controls):
            # on a radio / checkbox row: a badge of that option ("Đã hết" before a sold-out name), never a
            # group heading (device_pages promo_form, run a7a60f37: "Đã hết" became a group, L-167)
            continue
        out.append((e, b))
    return out


def _heading_for(ctrl: dict[str, Any], row_left: int, heads, w: int, h: int):
    """Nearest heading above the control, left-aligned with the control's row (a side navigation
    column or a label further right is not the heading)."""
    cb = ctrl["box"]
    best, best_d = None, None
    for e, b in heads:
        if b[3] > cb[1] + h * 0.01:
            continue
        # chips: the heading starts at the chips' column (a side navigation column further left is
        # not it); a radio / checkbox drawn at the right edge carries its label in its own text, so
        # its heading is anywhere left of it
        low = row_left - w * 0.08 if ctrl["type"] == "chip" else 0
        high = row_left + (w * 0.06 if ctrl["type"] == "chip" else w * 0.2)
        if not (low <= b[0] <= high):
            continue
        d = cb[1] - b[3]
        if best_d is None or d < best_d:
            best, best_d = (e, b), d
    return best


def _rule_text(head_box: tuple[int, int, int, int], elements: list[dict[str, Any]], h: int) -> str:
    """Text right of a heading on its row ("Pick 1", "Optional, max 6"): the rule of the group."""
    parts = []
    for e in elements:
        b = _box(e)
        if not b or b[0] <= head_box[2] or not _same_row(head_box, b):
            continue
        txt = _text(e)
        if txt and (b[3] - b[1]) <= h * 0.08:
            parts.append((b[0], txt))
    if not parts and head_box[3] - head_box[1] > 1.5 * _LINE * h:  # a name of several lines: the rule is by the first
        return _rule_text((*head_box[:3], round(head_box[1] + _LINE * h)), elements, h)
    return " ".join(t for _, t in sorted(parts))


def _group(kind, items, head, els, heads, controls, h: int) -> dict[str, Any] | None:
    opts, seen = [], set()
    for c in items:
        if c["label"] in seen:
            continue
        seen.add(c["label"])
        o: dict[str, Any] = {"label": c["label"]}
        sel = _flag(c["el"], "checked") or _flag(c["el"], "selected")
        if sel:
            o["selected"] = True
        detail = [d for d in (c["detail"], "already selected" if sel else "") if d]
        if detail:
            o["detail"] = ", ".join(detail)
        label_el = c.get("label_el")
        if _flag(c["el"], "unavailable") or (isinstance(label_el, dict) and _flag(label_el, "unavailable")):
            o["unavailable"] = True
        opts.append(o)
    if not opts:
        return None
    title = _text(head[0]) if head else ""
    rule = _rule_text(head[1], els, h) if head else ""
    if head and not rule and _required(head, heads, controls, h):
        rule = "required"
    starred = title.rstrip().endswith("*")
    title = _split_mark(title)[0]
    multi, max_sel = _multi(kind, opts, rule)
    y = head[1][1] if head else items[0]["box"][1]
    return {"title": title, "rule": rule, "multi_select": multi, "max_select": max_sel,
            "options": opts, "required": starred, "y": y, "_n": len(opts), "_kind": kind}


def _split_mark(text: str) -> tuple[str, bool]:
    """Heading text without its trailing required mark, and whether it had one. OCR reads the small "*" after a
    heading as a lone character ("Lượng đá +", "Kích cỡ x", "Lượng đá 4" on the same page, Chrome form run
    4b86e24c): a single lowercase letter or sign standing alone after a word is that mark, not part of the
    name. A digit or a capital is kept (a group number "Chọn Ly 2", "Vitamin C"). Without this
    the same group got a different title on each screen and the scroll probe listed it twice."""
    t = text.strip()
    if t.endswith("*"):
        return t.rstrip(" *").strip() or t, True
    parts = t.rsplit(" ", 1)
    # a lone digit is kept: it may be the group's number ("Chọn Ly 2"); a "*" read as a digit is matched up
    # when the scroll probe merges groups (form_probe: same stem, same options)
    if (len(parts) == 2 and len(parts[1]) == 1 and not parts[1].isdigit() and not parts[1].isupper()
            and sum(ch.isalpha() for ch in parts[0]) >= 2):
        return parts[0].strip(), True
    return t, False


def _required(head, heads, controls, h: int) -> bool:
    """A heading marked required ("Size *"), or a sub-heading right under a required parent heading
    with no option between them ("Delivery instructions *" / "Hand it to me")."""
    if _split_mark(_text(head[0]))[1]:
        return True
    hb = head[1]
    for e, b in heads:
        if b[3] > hb[1] or hb[1] - b[3] > h * 0.06 or not _split_mark(_text(e))[1]:
            continue
        if not any(b[3] <= c["box"][1] <= hb[1] for c in controls):
            return True
    return False


def _multi(kind: str, opts: list[dict[str, Any]], rule: str) -> tuple[bool | None, int | None]:
    nums = [int(n) for n in re.findall(r"\d+", rule or "")]
    if len(nums) == 1 and nums[0] == 1:
        # Optional max-1 checkbox group (e.g. "Không bắt buộc, tối đa 1", run de0134c1) keeps checkbox
        # uncheckable to 0 (multi_select=True) while enforcing max_select=1 on the choice card.
        return (True, 1) if kind == "checkbox" else (False, 1)
    if any(n > 1 for n in nums):
        return True, max(nums)
    if kind == "checkbox":
        return True, None
    if kind == "radio":
        return False, None
    if sum(1 for o in opts if o.get("selected")) >= 2:
        return True, None
    return None, None  # chips: unknown until a tap shows it (KE_HOACH_DANH_SACH_LUA_CHON_SVG §Bước 2)


def svg_form_groups(
    elements: list[dict[str, Any]] | None,
    *,
    width: int | None = None,
    height: int | None = None,
    min_items: int = 2,
) -> list[dict[str, Any]]:
    """Option groups on screen, top to bottom: ``{"title", "rule", "multi_select", "max_select",
    "options": [{"label", "detail"?, "selected"?, "unavailable"?}]}`` (same shape as before)."""
    els = whole_headings(without_overlay(elements), width)
    if not els:
        return []
    boxes = [b for b in (_box(e) for e in els) if b]
    w = int(width or 0) or max(b[2] for b in boxes)
    h = int(height or 0) or max(b[3] for b in boxes)
    controls = _controls(els, w, h)
    if not controls:
        return []
    heads = _headings(els, controls, h)
    assigned = {}
    for c in controls:
        hd = _heading_for(c, c["row_left"] if "row_left" in c else _row_left(c, controls), heads, w, h)
        if hd:
            assigned[id(hd[0])] = hd[1]

    def on_heading_row(c: dict[str, Any]) -> bool:
        cb = c["box"]
        return any(abs((cb[1] + cb[3]) / 2 - (hb[1] + hb[3]) / 2) <= 0.35 * max(cb[3] - cb[1], hb[3] - hb[1])
                   and cb[0] > hb[2] for hb in assigned.values())

    # a chip on a group heading's row is the group's rule badge ("Optional, max 6") or a reset
    # button, not an option
    controls = [c for c in controls if not (c["type"] == "chip" and on_heading_row(c))]
    buckets: dict[int, dict[str, Any]] = {}
    order: list[int] = []
    for c in controls:
        hd = _heading_for(c, _row_left(c, controls), heads, w, h)
        key = id(hd[0]) if hd else -1 - len(order)  # unheaded controls: one bucket per control run
        if hd is None and order and buckets[order[-1]]["head"] is None and buckets[order[-1]]["type"] == c["type"]:
            key = order[-1]
        if key not in buckets:
            buckets[key] = {"head": hd, "items": [], "type": c["type"]}
            order.append(key)
        buckets[key]["items"].append(c)

    groups: list[dict[str, Any]] = []
    for key in order:
        g = buckets[key]
        items = g["items"]
        types = {c["type"] for c in items}
        kind = "checkbox" if "checkbox" in types else ("radio" if "radio" in types else "chip")
        items = [c for c in items if c["type"] == kind] if kind != "chip" else items
        if kind == "chip":  # one size of chip per group: a taller button under the chips is not one
            hs = sorted(c["box"][3] - c["box"][1] for c in items)
            med = hs[len(hs) // 2]
            items = [c for c in items if abs((c["box"][3] - c["box"][1]) - med) <= 0.25 * med]
        if g["head"] is None and (kind == "chip" or len(items) < 2):
            continue  # chips without a heading are tags / tabs, not a form group
        runs = _contiguous_runs(items, g["head"][1] if g["head"] else None, h, chips=kind == "chip")
        head_for_runs = g["head"]
        if not runs and kind != "chip" and g["head"] is not None and len(items) >= 2:
            # Radio/checkbox controls wrapped inside a tall container border (e.g. an error card with top
            # padding or an icon above the options) can sit > 0.12*h below the section heading; keep the group
            # only when an outline bridges the heading to the options (never create unheaded groups on carts).
            hb = g["head"][1]
            top_item = min(items, key=lambda c: c["box"][1])["box"]
            bridged = any(
                _kind(e) == "outline" and (ob := _box(e)) is not None
                and -h * 0.01 <= ob[1] - hb[3] <= h * 0.08
                and ob[1] < top_item[1] and ob[3] >= top_item[3]
                for e in els
            )
            if bridged:
                runs = _contiguous_runs(items, None, h, chips=False)
        for n, run in enumerate(runs):
            if n and kind == "chip":
                break  # chips further down under no heading of their own: not this group
            # a later run without its own heading: the tail of a group cut at the fold, or a second
            # list; kept as a headerless group (the form probe merges tails across screens)
            head = head_for_runs if n == 0 else None
            grp = _group(kind, run, head, els, heads, controls, h)
            if grp:
                groups.append(grp)
    # a lone option counts only on a form that has a real group as well ("0% TRẢ GÓP" in a filter sheet)
    if not any(g["_n"] >= min_items for g in groups):
        return []
    # a lone option needs a sibling group of its kind: a single checkbox under "Topping" on a form
    # with radio groups, a single chip in a chip filter sheet; a lone box beside a radio sheet is a
    # promo of the page behind it
    full_kinds = {g["_kind"] for g in groups if g["_n"] >= min_items}
    groups = [g for g in groups if g["_n"] >= min_items or (g["title"] and (g["_kind"] != "chip" or "chip" in full_kinds))]
    groups.sort(key=lambda g: g["y"])
    return [{k: v for k, v in g.items() if k not in ("y", "_n", "_kind")} for g in groups]


def _contiguous_runs(items: list[dict[str, Any]], head_box, h: int, *, chips: bool) -> list[list[dict[str, Any]]]:
    """The options of one group sit right under the heading in rows packed together; a box further
    down (a badge of a list row, a promo) is not part of the group."""
    items = sorted(items, key=lambda c: (c["box"][1], c["box"][0]))
    unit = sorted(c["box"][3] - c["box"][1] for c in items)[len(items) // 2]
    # chips pack tight; a radio / checkbox is small inside a taller row
    gap_max = max(unit * 0.9, h * 0.02) if chips else max(unit * 2.5, h * 0.06)
    head_max = max(unit * 1.5, h * 0.06) if chips else h * 0.12
    if head_box is not None and items[0]["box"][1] - head_box[3] > head_max:
        return []
    runs, bottom = [[items[0]]], items[0]["box"][3]
    for c in items[1:]:
        if c["box"][1] - bottom > gap_max:
            runs.append([])
        runs[-1].append(c)
        bottom = max(bottom, c["box"][3])
    return runs


# --------------------------------------------------------------------------- comparable items


def svg_comparable_items(
    elements: list[dict[str, Any]] | None,
    width: int | None = None,
    height: int | None = None,
) -> list[str]:
    """Titles of >= 2 comparable items. Empty when there is no such list."""
    return list(dict.fromkeys(r.title for r in list_rows(elements, width, height)))


class Look(NamedTuple):
    ink: str
    size: float
    bold: bool


def _look(e: dict[str, Any]) -> Look | None:
    return Look(str(e["ink"]), float(e["line_h"]), _flag(e, "bold")) if e.get("ink") and e.get("line_h") else None


def alike_looks(a: Look | None, b: Look | None) -> bool:
    if a is None or b is None:
        return False
    far = sum((int(a.ink[k:k + 2], 16) - int(b.ink[k:k + 2], 16)) ** 2 for k in (1, 3, 5)) ** 0.5
    return a.bold == b.bold and far <= 60 and 0.8 <= a.size / b.size <= 1.25


class ListRow(NamedTuple):
    """One card of a list. ``lines``: its other lines, top to bottom. ``doubtful``: the type does not show that
    ``title`` is the name (L-255). ``same``: how many cards on screen read exactly like it."""

    title: str
    lines: tuple[str, ...] = ()
    doubtful: bool = False
    index: int | None = None
    box: tuple[int, int, int, int] | None = None
    same: int = 1
    spot: tuple[int, int, int] | None = None  # left, top and bottom of the name on screen
    looks: dict[str, Look] = {}  # how each line is set
    struck: frozenset[str] = frozenset()  # crossed out: the old price
    tag: str = ""  # a word the app put before the name ("Ad")


def _lines_of_cards(cards, elements, width: int | None, height: int | None):
    """The text lines in each card, top to bottom, as ``(bounds, text, element)``."""
    texts = [(b, _text(e), e) for e in without_overlay(elements) if _kind(e) in ("text", "block")
             and (_letters(_text(e)) >= 2 or any(ch.isdigit() for ch in _text(e))) and (b := _box(e))]
    w = int(width or 0) or max((b[2] for b, _, _ in texts), default=0)
    h = int(height or 0) or max((b[3] for b, _, _ in texts), default=0)
    own: list[list[tuple[tuple[int, int, int, int], str, dict[str, Any]]]] = [[] for _ in cards]
    for line in sorted(texts, key=lambda x: (x[0][1], x[0][0])):
        b = line[0]
        n = _card_at(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), cards, w, h)
        if n is not None:
            own[n].append(line)
    return own


def _other_lines(title: str, own) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s for _, s, e in own if s not in title and _kind(e) == "text"))


def _looks(own) -> dict[str, Look]:
    return {s: look for _, s, e in own if (look := _look(e))}


def _struck(own) -> frozenset[str]:
    return frozenset(s for _, s, e in own if "strikethrough" in str(e.get("data_state") or "").split())


def rows_with_lines(cards: list[tuple[tuple[int, int, int, int], str]], elements: Any, w: int, h: int) -> list[ListRow]:
    """Cards read by their picture alone: nothing on screen proves that the title is the name (L-310)."""
    return [ListRow(title, _other_lines(title, own), True, box=box, looks=_looks(own), struck=_struck(own))
            for (box, title), own in zip(cards, _lines_of_cards(cards, elements, w, h))]


def _is_choice(items, elements, w: int, h: int) -> bool:
    """Two names, or cards of one name that show different things (branches of a shop, one shirt in two colours)."""
    if len({title for _, title in items}) >= 2:
        return True
    lines = [_other_lines(title, own) for (_, title), own in zip(items, _lines_of_cards(items, elements, w, h))]
    return len({x for x in lines if x}) >= 2


def read_text_cards(elements: Any, width: int | None, height: int | None, style: NameStyle | None = None) -> CardsRead:
    """The priced cards of the screen by their text (L-303). A page without prices or ratings is read by its pictures."""
    els = without_overlay(elements)
    boxes = [b for b in map(_box, els) if b]
    if not boxes:
        return CardsRead([], style)
    return text_cards(els, int(width or 0) or max(b[2] for b in boxes), int(height or 0) or max(b[3] for b in boxes), style)


def rows_of_cards(cards: list[TextCard]) -> list[ListRow]:
    out: list[ListRow] = []
    for c in cards:
        k = next((k for k, r in enumerate(out) if r.title == c.title and r.lines == c.lines), None)
        if k is None:
            out.append(ListRow(c.title, c.lines, False, c.index, c.box, 1, (c.name_box[0], c.name_box[1], c.name_box[3]),
                               struck=c.struck, tag=c.tag))
        else:
            out[k] = out[k]._replace(same=out[k].same + bool(c.lines))
    return out


def list_rows(
    elements: list[dict[str, Any]] | None, width: int | None = None, height: int | None = None
) -> list[ListRow]:
    """The cards of the list on screen, one row each: two cards may read the same title (a badge above the name, two
    branches of a shop), so a title does not stand for a card (L-256). Empty when there is no such list."""
    read = read_text_cards(elements, width, height)
    if read.cards or read.priced:
        rows = rows_of_cards(read.cards)
        return rows if len(rows) >= 2 else []
    cards = svg_comparable_cards(elements, width, height)
    signs = _unlike_the_names(cards, elements)
    if len({title for _, title in cards}) == 1:
        signs = [_DOUBTFUL] * len(cards)  # one title on every card may be a badge
    own = _lines_of_cards(cards, elements, width, height)
    out: list[ListRow] = []
    kept: list[tuple[int, int, int, int]] = []
    for n, (t, title) in enumerate(cards):
        if signs[n] == _NO_NAME:
            continue
        lines = _other_lines(title, own[n])
        index = next((e.get("index") for _, s, e in own[n] if s == title or (len(s) >= 3 and s in title)), None)
        twins = [(k, r) for k, r in enumerate(out) if r.title == title]
        if any(_holds(kept[k], t) or _holds(t, kept[k]) for k, _ in twins):
            continue  # the same card read twice
        alike = next((k for k, r in twins if r.lines == lines), None)
        if alike is not None:
            out[alike] = out[alike]._replace(same=out[alike].same + bool(lines))
            continue
        out.append(ListRow(title, lines, signs[n] == _DOUBTFUL, index, t, looks=_looks(own[n]), struck=_struck(own[n])))
        kept.append(t)
    return out if len(out) >= 2 else []


_DOUBTFUL, _NO_NAME = 1, 2


def _unlike_the_names(cards: list[tuple[tuple[int, int, int, int], str]], elements: Any) -> list[int]:
    """How far each title is from the type the other names of the list are set in (0: like them). A row scrolled
    halfway under the page's header has lost its name, and the next line of the row takes its place: the names are
    bold, that line is plain and smaller. Only both signs against two or more bold names remove a row. In a list
    with no bold name the type proves nothing, so every row is doubtful."""
    lines = []
    for t, title in cards:
        own = [e for e in elements or [] if isinstance(e, dict) and _text(e) == title and (b := _box(e))
               and b[1] >= t[1] - 5 and b[0] >= t[0] - 5]
        lines.append(min(own, key=lambda e: _box(e)[1] - t[1]) if own else None)
    signs = []
    for n, line in enumerate(lines):
        others = [o for k, o in enumerate(lines) if k != n and o is not None]
        bold = [o for o in others if _flag(o, "bold")]
        if line is None or _flag(line, "bold"):
            signs.append(0)
            continue
        if len(bold) * 3 < len(others) * 2 or not bold:
            signs.append(_DOUBTFUL)
            continue
        tall = sorted(_box(o)[3] - _box(o)[1] for o in bold)[len(bold) // 2]
        smaller = _box(line)[3] - _box(line)[1] < 0.85 * tall
        signs.append(_NO_NAME if smaller and len(bold) >= 2 else _DOUBTFUL)
    return signs


def svg_comparable_cards(
    elements: list[dict[str, Any]] | None,
    width: int | None = None,
    height: int | None = None,
) -> list[tuple[tuple[int, int, int, int], str]]:
    """``(thumbnail, title)`` of comparable items: thumbnails of about the same size repeated in a column or a
    grid, each with a text title beside or below it."""
    read = read_text_cards(elements, width, height)
    if read.cards or read.priced:
        return [(c.box, c.title) for c in read.cards]
    els = without_overlay(elements)
    boxes = [b for b in (_box(e) for e in els) if b]
    if not boxes:
        return []
    w = int(width or 0) or max(b[2] for b in boxes)
    h = int(height or 0) or max(b[3] for b in boxes)
    thumbs = []
    own: dict[tuple[int, int, int, int], str] = {}  # a card read as one box: its name is in its own label
    thumb_card: dict[tuple[int, int, int, int], int] = {}
    for e in els:
        b = _box(e)
        if not b:
            continue
        bw, bh = b[2] - b[0], b[3] - b[1]
        if bw < w * 0.18 or bw > w * 0.6:
            continue  # a banner or a full-width picture is not a thumbnail
        if _kind(e) == "image" and 0.6 <= bh / max(1, bw) <= 1.6:
            thumbs.append(b)
            if e.get("card_id") is not None:
                thumb_card[b] = int(e["card_id"])
        elif _kind(e) in ("outline", "block") and bh <= h * 0.4 and bh >= bw * 0.6:
            # a whole product card (picture + name + price) can come out as one framed box whose label is its
            # text (light picture on a light card): it stands for its thumbnail
            name = _card_name(_text(e))
            if name:
                thumbs.append(b)
                own[b] = name
                if e.get("card_id") is not None:
                    thumb_card[b] = int(e["card_id"])
    texts = [(e, b) for e in els if _kind(e) in ("text", "block") and _letters(_text(e)) >= 1
             and not _flag(e, "pinned_bar")  # the basket bar pinned over the page names no item (run 37370bba)
             for b in [_box(e)] if b]  # short tags too ("Ad"): the name may stand right after one
    tags = tuple(b for e in els if _kind(e) == "icon" and (b := _box(e)) and b[2] - b[0] <= w * 0.05)
    best: list[tuple[tuple[int, int, int, int], str]] = []
    for t in thumbs:
        tw = t[2] - t[0]
        # same column width; heights may differ (a framed card holds its text, a bare picture does not)
        same = [o for o in thumbs if 0.75 <= (o[2] - o[0]) / tw <= 1.33 and 0.5 <= (o[3] - o[1]) / max(1, t[3] - t[1]) <= 2.0]
        if len(same) < 2:
            continue
        # one list has one layout: names beside the pictures (rows) or under them (cards). A page may show both
        # (shops, each with a strip of dishes): they are not choices of the same kind.
        rows, cards = [], []
        for o in sorted(same, key=lambda b: (b[1], b[0])):
            # a list row whose picture was read as a framed box: the words in the box are printed on the
            # picture (a logo), the item's name is the line beside it (run bb54c25d, L-179). In a grid of
            # framed cards the line beside belongs to the next card: the box's own label is the name.
            beside = texts if o not in own else [(e, b) for e, b in texts if not any(_holds(x, b) for x in thumbs)]
            title = _right_title(o, beside, w, h, tags)
            if title:
                rows.append((o, title))
            elif title := own.get(o) or _below_title(o, texts, w, h, card_id=thumb_card.get(o)):
                cards.append((o, title))
        # A horizontal strip of preview cards sitting right under a row item (with no section heading between
        # them) belongs to that row item (e.g. a shop's preview dish photos, run a97e3859 step 10, L-208):
        # drop those preview cards so 1 shop + preview strip is not a pick list, and 2+ shops list only shops.
        cards = _drop_preview_strips(rows, cards, texts, w, h)
        if min(len({t for _, t in part}) for part in (rows, cards)) >= 2:
            lists = [rows, cards]
        else:  # a lone odd one is a misread neighbour, not a second layout
            lists = [sorted(rows + cards, key=lambda it: (it[0][1], it[0][0]))]
        for items in (_without_page_header(part, texts) for part in lists):
            if len(items) > len(best) and _is_choice(items, elements, w, h):
                best = items
    return best


def card_item_at(
    point: tuple[float, float], cards: list[tuple[tuple[int, int, int, int], str]], w: int, h: int
) -> str | None:
    """The item whose card holds the point: apps open an item from its price or its description as well as from its
    name. A card is the picture plus what is beside it, or below it when another card stands beside it."""
    n = _card_at(point, cards, w, h)
    return cards[n][1] if n is not None else None


def _card_at(
    point: tuple[float, float], cards: list[tuple[tuple[int, int, int, int], str]], w: int, h: int
) -> int | None:
    x, y = point
    for n, (t, _) in enumerate(cards):
        if t[0] <= x <= t[2] and t[1] <= y <= t[3]:
            return n
    for n, (t, _) in enumerate(cards):
        mates = [o for o, _ in cards if o != t and min(o[3], t[3]) - max(o[1], t[1]) > 0.5 * (t[3] - t[1])]
        if mates:
            inside = t[0] <= x <= t[2] and t[3] <= y <= t[3] + 0.11 * h
        else:
            inside = t[2] <= x <= w and t[1] <= y <= t[3]
        if inside:
            return n
    return None


def _card_name(label: str) -> str:
    """A card's name from its whole label ("Áo thun trắng 129.000đ"): the words before the first token that is
    mostly digits (a price, a count, a rating). Empty when no worded name is left."""
    words = []
    for tok in (label or "").split():
        if sum(ch.isdigit() for ch in tok) >= max(1, len(tok) * 0.5):
            break
        words.append(tok)
    name = " ".join(words).strip()
    return name if _letters(name) >= max(3, len(name) * 0.5) and not name.startswith("(") else ""


def _drop_preview_strips(
    rows: list[tuple[tuple[int, int, int, int], str]],
    cards: list[tuple[tuple[int, int, int, int], str]],
    texts: list[tuple[dict[str, Any], tuple[int, int, int, int]]],
    w: int,
    h: int,
) -> list[tuple[tuple[int, int, int, int], str]]:
    """Drop horizontal card strips that sit immediately below a row item as its preview thumbnails (L-208).

    A strip of >= 2 cards on one horizontal row, within ``0.14 * h`` below a row item's bottom edge with no
    left-aligned bold section heading between them, belongs to that row item rather than being standalone
    choices (run a97e3859 step 10: 1 shop row over a strip of preview dishes was turned into a pick list).
    """
    if not rows or len(cards) < 2:
        return cards
    # Cluster cards into horizontal rows (strips sharing vertical overlap).
    strips: list[list[tuple[tuple[int, int, int, int], str]]] = []
    for item in sorted(cards, key=lambda it: (it[0][1], it[0][0])):
        b = item[0]
        for s in strips:
            sb = s[0][0]
            if min(b[3], sb[3]) > max(b[1], sb[1]):
                s.append(item)
                break
        else:
            strips.append([item])

    dropped: set[tuple[int, int, int, int]] = set()
    row_boxes = sorted((rb for rb, _ in rows), key=lambda b: b[1])
    for s in strips:
        if len(s) < 2:
            continue
        strip_top = min(b[1] for b, _ in s)
        strip_left = min(b[0] for b, _ in s)
        above = [rb for rb in row_boxes if rb[3] <= strip_top + h * 0.01]
        if not above:
            continue
        parent = above[-1]
        gap = strip_top - parent[3]
        if gap > h * 0.14 or strip_left < parent[0] - w * 0.08:
            continue
        has_heading = any(
            _flag(e, "bold")
            and parent[3] - h * 0.005 <= tb[1]
            and tb[3] <= strip_top + h * 0.005
            and tb[0] <= strip_left + w * 0.15
            for e, tb in texts
        )
        if not has_heading:
            dropped.update(b for b, _ in s)
    return [it for it in cards if it[0] not in dropped]


def _without_page_header(items, texts):
    """Drop the first item when it is the page's own header (a shop's logo and name above its dishes), not one
    of the list: a section heading stands between it and the next item, and its name is bold while theirs is
    not (run bb54c25d: the logo has the size of the dish pictures)."""
    if len(items) < 2:
        return items
    (a, name_a), (b, name_b) = items[0], items[1]
    bold = {_text(e): _flag(e, "bold") for e, _ in texts}
    if b[1] < a[3] or not bold.get(name_a) or bold.get(name_b):
        return items
    heading = any(_flag(e, "bold") and a[3] <= tb[1] and tb[3] <= b[1] and tb[0] <= b[0] for e, tb in texts)
    return items[1:] if heading else items


def _holds(outer: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return outer[0] <= (b[0] + b[2]) / 2 <= outer[2] and outer[1] <= (b[1] + b[3]) / 2 <= outer[3]


def _beside(
    t: tuple[int, int, int, int], texts, w: int, h: int, tags: tuple[tuple[int, int, int, int], ...] = ()
) -> list[tuple[tuple[int, int, int, int], str, bool]]:
    """Lines (box, text, bold) in the top half of the row right of the thumbnail. A short tag may stand before the name on its
    line ("Ad  Name of the shop"): the name then starts further right, just after the tag. The tag may be read
    as a small icon rather than as text (``tags``; run f8fa4fee turn 6: an ad tag read as a letter icon left
    the shop with no name, and the "see all" line under its picture took its place, L-240)."""
    near, far = t[2] - w * 0.01, t[2] + w * 0.08
    top, mid = t[1] - h * 0.01, t[1] + (t[3] - t[1]) * 0.5
    rows = [(b, _text(e), _flag(e, "bold")) for e, b in texts if b[0] >= near and top <= b[1] <= mid]
    heads = [b for b, *_ in rows if b[0] <= far] + [b for b in tags if near <= b[0] <= far and top <= b[1] <= mid]
    return [(b, s, bold) for b, s, bold in rows
            if b[0] <= far or any(_same_row(b, a) and -w * 0.02 <= b[0] - a[2] <= w * 0.04 and a[2] - a[0] <= w * 0.15
                                  for a in heads)]


def _type_size(b: tuple[int, int, int, int], s: str) -> float:
    """Height of one line of a text block: a letter is about half as wide as its line is high, so the length and
    the box tell how many lines were joined; the space between two lines is about a quarter of a line."""
    w, h = max(1, b[2] - b[0]), b[3] - b[1]
    lines = max(1, round((0.5 * len(s) * h / w) ** 0.5))
    return h / (1.25 * lines - 0.25)


def _named_line(cands: list[tuple[tuple[int, int, int, int], str, bool]]) -> str:
    named = [c for c in cands if _letters(c[1]) >= max(3, len(c[1]) * 0.4)]
    if not named:
        return ""
    # the name is the largest type of the first lines; a tag or a rating line above or below it is set smaller.
    # A description of two lines is a taller block, not larger type (L-280). Ties: the bold one, then the top one.
    first = sorted(named, key=lambda c: c[0][1])[:3]
    largest = max(_type_size(b, s) for b, s, _ in first)
    big = [c for c in first if _type_size(c[0], c[1]) >= largest * 0.85]
    return next((s for _, s, bold in big if bold), big[0][1])


def _right_title(t: tuple[int, int, int, int], texts, w: int, h: int,
                 tags: tuple[tuple[int, int, int, int], ...] = ()) -> str:
    return _named_line(_beside(t, texts, w, h, tags))


def _below_title(
    t: tuple[int, int, int, int],
    texts,
    w: int,
    h: int,
    card_id: int | None = None,
) -> str:
    """The name under the thumbnail (grid card): when ``card_id`` is present from SVG ``<g data-kind="card">``,
    prefer text members of that exact card; otherwise fall back to geometry under the thumbnail. Joins up to
    3 consecutive wrapped title lines, stopping before prices, ratings, or differently styled lines
    (run adca94c7: 'COMBO 5 LY BEST' + 'SELLER', 'Milo Dầm Trân Châu Hồ' + 'Phách XL')."""
    cands = []
    if card_id is not None:
        cands = [
            (e, b, _text(e))
            for e, b in texts
            if e.get("card_id") == card_id and b[1] >= t[3] - h * 0.005
        ]
    if not cands:
        cands = [
            (e, b, _text(e))
            for e, b in texts
            if t[3] - h * 0.005 <= b[1] <= t[3] + h * 0.11
            and t[0] - w * 0.04 <= b[0] <= t[0] + (t[2] - t[0]) * 0.5
            # a name stays in its card; a line running past it is a bar pinned over the page
            and b[2] <= t[2] + w * 0.05
        ]
    named = [
        (e, b, s)
        for e, b, s in cands
        if not _PRICE.match(s) and _letters(s) >= max(2, len(s.replace(" ", "")) * 0.45)
    ]
    if not named:
        return ""
    named.sort(key=lambda it: (it[1][1], it[1][0]))
    first_pool = named[:3]
    tallest = max(b[3] - b[1] for _, b, _ in first_pool)
    # Pick the top-most line unless it is a tiny tag/badge (< 0.65 of a taller title line right below it)
    start_idx = next(
        (i for i, (_, b, _) in enumerate(first_pool) if (b[3] - b[1]) >= tallest * 0.65),
        0,
    )
    first_e, first_b, first_s = named[start_idx]
    first_h = max(1, first_b[3] - first_b[1])
    first_bold = _flag(first_e, "bold")
    lines = [first_s]
    prev_b = first_b
    for e, b, s in named[start_idx + 1 :]:
        if len(lines) >= 3:
            break
        lh = max(1, b[3] - b[1])
        gap = b[1] - prev_b[3]
        if gap < -4 or gap > max(prev_b[3] - prev_b[1], lh) * 0.85:
            break
        if abs(b[0] - first_b[0]) > w * 0.04:
            break
        if _flag(e, "bold") != first_bold:
            break
        if not (0.68 * first_h <= lh <= 1.45 * first_h):
            break
        if _letters(s) < max(2, len(s.replace(" ", "")) * 0.55):
            break
        lines.append(s)
        prev_b = b
    return " ".join(lines)


def _title_for(t: tuple[int, int, int, int], texts, w: int, h: int) -> str:
    """The item's name: the first text line right of the thumbnail (list row) or below it (grid
    card), the one with most letters among the nearest lines; prices and counts lose."""
    return _right_title(t, texts, w, h) or _below_title(t, texts, w, h)
