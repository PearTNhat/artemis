"""Screen observation from the screenshot only: image -> SVG wireframe (no accessibility XML tree).

Always on: the accessibility XML tree is not read at runtime. The driver captures only the screenshot, and :func:`build_svg_observation` turns it into

* the SVG sent to the model (``artemis.vision.svg_convert``: icon names from the real crop,
  icon folded into its text, nav bar / sheet backdrop, ``data-pos``, number boxes, cards), and
* an element list in the usual ``indexed_elements`` shape (``index`` = ``data-i``, ``bounds`` = where to
  tap) so index-based actions keep working.

Guards that read the XML tree are off in this mode (see KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md,
sections 9-11).
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import OrderedDict
from typing import Any

from artemis.utils.step_clock import timed
from artemis.vision.text_look import add_text_look

SVG_LEGEND = (
    "The screen is given as an SVG wireframe built from the screenshot (viewBox = screen pixels); there is no"
    " screenshot image.\n"
    '- Elements you can act on carry data-i="N": use N as the element index. If a label or icon sits inside a'
    " numbered button/card, use that parent's data-i.\n"
    "- Black stroke = interactive control; faint gray stroke = passive container/card.\n"
    '- Fill #e6e6e6 or data-state="selected" = currently selected option/chip; dashed stroke or #9e9e9e'
    " (low-contrast) = looks dimmed, maybe disabled (a hint, not a rule): a dimmed main button often means a"
    " required field is still empty, so check the form first; if a tap changes nothing, it is disabled."
    " Strikethrough = crossed-out text.\n"
    '- Controls: data-kind="switch" (on/off), "radio", "checkbox", "slider", "image".\n'
    '- data-icon="name" = what the icon looks like, recognised from the screenshot; a named icon may be given'
    ' only as its box (<rect data-kind="icon" ...>), or on the text it labels.'
)

_EXTRA_LEGEND = (
    ('disabled"', '- data-state="... disabled" on a radio/checkbox = greyed out (sold out, unavailable): it cannot be'
                  ' chosen; tapping it does nothing. Tell the user instead of tapping it.'),
    ('data-kind="card"', '- <g data-kind="card"> = one item of a grid/list: its picture, the buttons on the picture'
                         " and the price/name under it; a button inside a card acts on that card's item."),
    ('data-pos="', '- data-pos="k/n" = k-th of n items on a navigation bar / tab row, counted left to right.'),
    ('data-state="covered', '- data-state="covered" = behind an open sheet or dialog (dimmed backdrop,'
                            ' data-kind="scrim"); it cannot be tapped and has no data-i.'),
    ('data-state="cut-off"', '- data-state="cut-off" = partly hidden under a pinned bar (sticky header / bottom'
                             ' action bar); it has no data-i: scroll it fully into view first, then tap it.'),
    ('data-kind="drag-handle"', '- data-kind="drag-handle" = the grab bar on top of a bottom sheet (a panel slid up'
                                ' over the page, often a promo/ad with no close button). To close the sheet:'
                                ' swipe with target = the bar\'s data-i (it drags the bar down to the bottom edge),'
                                ' or press_key("back"). Scrolling the list inside the sheet does not close it. While the sheet is'
                                ' open, its content is not the page: the page the task is about is under it.'),
    ('data-kind="nav-bar"', '- data-kind="nav-bar" = the system gesture bar, not part of the app;'
                            ' data-state="under-nav-bar" = element partly hidden under it.'),
    ('error"', '- data-state="error" (or "... error") = highlighted in red as a validation error (missing or invalid'
               ' field / group): fill or fix it (or ask the user if the value is not in the goal) before confirming.'),
    ('data-state="focused"', '- data-state="focused" = the text cursor is in this field: typing goes here. The'
                             ' cursor blinks, so a field without the mark may still be focused.'),
    ('data-kind="input"', '- data-kind="input" = a text field (a search box, a form field): type into it with input_text'
                          ' (target = its data-i). data-label is its hint or current text; data-state="empty" means'
                          ' the field is empty and data-label is only grey placeholder example text (not entered data;'
                          ' never copy it as input); while the keyboard types into it, data-value is the text typed so'
                          ' far. It is not a result, an item or a button: what the typing found is shown elsewhere on'
                          ' the page (often under the keyboard: press_key("back") hides it).'),
    ('data-kind="keyboard"', '- data-kind="keyboard" = the on-screen keyboard is open over that area; its keys are'
                             " not listed. Type with input_text (the field's data-i, or no target to type into the"
                             ' focused field), delete characters with press_key("delete"), confirm / go to the next'
                             ' field with press_key("enter"). Never tap inside the keyboard; press_key("back") hides it.'),
)

_KIND_CLASS = {
    "radio": "android.widget.RadioButton",
    "checkbox": "android.widget.CheckBox",
    "switch": "android.widget.Switch",
    "image": "android.widget.ImageView",
    "icon": "android.widget.ImageView",
    "text": "android.widget.TextView",
    "slider": "android.widget.SeekBar",
}

_lock = threading.Lock()
_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
_CACHE_SIZE = 16


def svg_mode() -> bool:
    """Always True: observations are built from the screenshot only (no XML tree is read at runtime)."""
    return True


def _converter():
    import cv2  # noqa: F401  (fail early with a clear import error)
    from artemis.vision.svg_convert.bar_pos import add_bar_positions
    from artemis.vision.svg_convert.card_group import group_cards
    from artemis.vision.svg_convert.image_text import unnumber_image_text
    from artemis.vision.svg_convert.img_to_svg import convert
    from artemis.vision.svg_convert.number_box import mark_number_boxes
    from artemis.vision.svg_convert.overlays import apply_overlays
    from artemis.vision.svg_convert.wire_svg import parse_wire_svg, trim_wire_svg
    from artemis.vision.svg_convert.wireframe import compact_named_icons

    return dict(convert=convert, add_bar_positions=add_bar_positions, group_cards=group_cards,
                unnumber_image_text=unnumber_image_text, mark_number_boxes=mark_number_boxes,
                apply_overlays=apply_overlays,
                compact_named_icons=compact_named_icons, parse_wire_svg=parse_wire_svg,
                trim_wire_svg=trim_wire_svg)


def legend_for(svg: str, *, include_base: bool = True) -> str:
    extra = [line for key, line in _EXTRA_LEGEND if key in svg]
    if include_base:
        return "\n".join([SVG_LEGEND, *extra])
    return "\n".join(extra)


def strip_base_svg_legend(text: str) -> str:
    """Strips the leading static ``SVG_LEGEND`` when already carried in the
    system prompt, keeping conditional ``_EXTRA_LEGEND`` lines and the SVG."""
    if not text:
        return text
    prefix = f"{SVG_LEGEND}\n"
    if text.startswith(prefix):
        return text[len(prefix) :]
    if text == SVG_LEGEND:
        return ""
    return text


def _element(e: dict[str, Any]) -> dict[str, Any]:
    kind = str(e.get("kind") or "")
    state = str(e.get("state") or "")
    b = [int(v) for v in e["bounds"]]
    el: dict[str, Any] = {
        "index": int(e["index"]),
        "center": [(b[0] + b[2]) // 2, (b[1] + b[3]) // 2],
        "text": str(e.get("label") or ""),
        "bounds": b,
        "class": _KIND_CLASS.get(kind, "android.view.View"),
        "resource_id": None,
        "is_ocr": False,
        "is_svg": True,
        "data_kind": kind,
    }
    if e.get("icon"):
        el["data_icon"] = e["icon"]
    if e.get("pos"):
        el["data_pos"] = str(e["pos"])
    if e.get("bold"):
        el["bold"] = True
    if e.get("ink"):
        el.update(ink=e["ink"], paper=e["paper"], line_h=e["line_h"])
    if state:
        el["data_state"] = state
    # Whole tokens, not substrings: "unchecked" / "unselected" contain "checked" / "selected" (L-134).
    tokens = set(state.split())
    if "checked" in tokens or "on" in tokens:
        el["checked"] = True
    if "selected" in tokens:
        el["selected"] = True
    if "focused" in tokens:
        el["focused"] = True
    if "low-contrast" in tokens or "disabled" in tokens:
        el["unavailable"] = True
    if kind in ("radio", "checkbox", "switch"):
        el["checkable"] = "true"
    if not el["text"] and el.get("data_icon"):
        el["text"] = f'({el["data_icon"]} icon)'  # unlabeled icon: its recognised shape, for guards and logs
    if not e.get("label"):
        el["is_hint"] = True
    return el


def _card_membership(svg: str) -> dict[int, int]:
    """Map each ``data-i`` inside a ``<g data-kind="card">...</g>`` block to its 1-based card id."""
    mapping: dict[int, int] = {}
    card_id = 0
    in_card = False
    depth = 0
    for line in (svg or "").splitlines():
        s = line.strip()
        if not in_card:
            if s.startswith('<g data-kind="card"') and not s.endswith("</g>"):
                card_id += 1
                in_card = True
                depth = 1
            continue
        for m in re.finditer(r'data-i="(\d+)"', s):
            mapping[int(m.group(1))] = card_id
        # Nested <g ...>...</g> on a single line (e.g. <g data-kind="image">...</g>) keep depth unchanged;
        # only track unmatched open/close <g> tags.
        depth += len(re.findall(r"<g\b", s)) - len(re.findall(r"</g>", s))
        if depth <= 0:
            in_card = False
            depth = 0
    return mapping


_RECT_RE = re.compile(r'<rect\b[^>]*\bdata-kind="(?:block|outline)"[^>]*>')
_NUM_ATTR = {k: re.compile(rf'\b{k}="(-?\d+(?:\.\d+)?)"') for k in ("x", "y", "width", "height")}


def pinned_bottom_bars(svg: str, w: int, h: int) -> list[tuple[int, int, int, int]]:
    """Boxes of sticky bottom action bars drawn in the SVG (numbered or not): a block / outline >= 80% of the
    width whose top is in the bottom 30% of the screen ("Basket · 2 items  464.000" bar, run 37370bba). What is
    printed on such a bar belongs to the bar, not to the page content scrolling under it."""
    out = []
    for m in _RECT_RE.finditer(svg or ""):
        tag = m.group(0)
        vals = {k: rx.search(tag) for k, rx in _NUM_ATTR.items()}
        if not all(vals.values()):
            continue
        x, y, bw, bh = (float(vals[k].group(1)) for k in ("x", "y", "width", "height"))
        # it reaches the bottom of the screen (above the nav bar): a list row higher up is page content
        if bw >= 0.8 * w and y >= 0.7 * h and bh <= 0.2 * h and y + bh >= 0.88 * h:
            out.append((int(x), int(y), int(x + bw), int(y + bh)))
    return out


def _renumber_data_i(svg: str, renum: dict[str, str]) -> str:
    """Rewrite every data-i="old" as data-i="new"; a data-i without an element entry is dropped."""

    def sub(m: re.Match) -> str:
        new = renum.get(m.group(1))
        return f' data-i="{new}"' if new else ""

    return re.sub(r' data-i="(\d+)"', sub, svg)


_Y_ATTR = re.compile(r'\s(?:y|cy|y1)="(-?\d+(?:\.\d+)?)"')
_PATH_Y = re.compile(r'\sd="M\s*-?\d+(?:\.\d+)?[ ,](-?\d+(?:\.\d+)?)')
_LEAF = re.compile(r"^\s*<(rect|text|path|circle|ellipse|line|polygon|polyline)\b.*(/>|</\1>)\s*$")


def _relabel(svg: str, index: int, old: str, new: str) -> str:
    """Replace the label text of element ``data-i=index`` (attribute or the text node right after it)."""
    from html import escape

    o, n = escape(old, quote=True), escape(new, quote=True)

    def sub(m: re.Match) -> str:
        return (m.group(0).replace(f'data-label="{o}"', f'data-label="{n}"')
                .replace(f'data-value="{o}"', f'data-value="{n}"').replace(f">{o}<", f">{n}<"))

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>(?:[^<]*<)?', sub, svg, count=1)


_CHOICE_CONTROL_KINDS = frozenset({"radio", "checkbox", "switch", "chip"})


def _whole_word_span(text: str, start: int, end: int) -> bool:
    """True when ``text[start:end]`` contains at least one alphanumeric character and sits on word boundaries."""
    span = text[start:end]
    if not any(ch.isalnum() for ch in span):
        return False
    left_ok = start == 0 or text[start - 1].isspace() or span[0].isspace()
    right_ok = end == len(text) or text[end].isspace() or span[-1].isspace()
    return left_ok and right_ok


def typed_read_matches(read: str, typed: str) -> bool:
    """An OCR read of the field is the typed text, read with a few glyphs wrong ("@" -> " d").

    Rejects whole-word insertions/deletions (e.g. a size suffix "Phô Mai M" vs typed "Phô Mai",
    or a toast "Đã mở: X" vs typed "X") and digit mismatches (e.g. "Phòng 302" vs "Phòng 301").
    """
    from difflib import SequenceMatcher
    from artemis.agents.flash.user_rules import _no_mismatched_ocr_digits

    a, b = (re.sub(r"\s+", "", x).casefold() for x in (read, typed))
    # a misread keeps about the typed length; a longer line only containing it ("Đã mở: Khăn choàng len"
    # after typing "Khăn choàng len", run 72fa4211) is other text, not a misread
    if not a or len(b) < 3 or abs(len(a) - len(b)) > max(2, 0.15 * len(b)):
        return False
    if SequenceMatcher(None, a, b).ratio() < 0.8:
        return False
    if not _no_mismatched_ocr_digits(b, a):
        return False
    sa, sb = (" ".join(x.split()).casefold() for x in (read, typed))
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, sa, sb).get_opcodes():
        if tag == "delete" and _whole_word_span(sa, i1, i2):
            return False
        if tag == "insert" and _whole_word_span(sb, j1, j2):
            return False
    return True


def _relabel_any(svg: str, index: int, old: str, new: str) -> str:
    """``_relabel`` plus the first unnumbered text node holding ``old`` (the field's text drawn inside it)."""
    from html import escape

    svg = _relabel(svg, index, old, new)
    return svg.replace(f">{escape(old, quote=True)}</text>", f">{escape(new, quote=True)}</text>", 1)


def _add_textless_fields(r: dict, els: list[dict], img: Any, width: int, svgs: tuple[str, str]) -> dict:
    """Empty boxes and underlines under a form label become numbered input fields (L-145): the converter
    draws them but numbers only boxes with text, so an empty Email / Password box could not be tapped."""
    from html import escape

    from artemis.vision.input_fields import caret_mark, empty_field_boxes, multiline_field_boxes, underline_fields

    trimmed, full = svgs
    indexes: list[int] = []
    nxt = max((int(e["index"]) for e in els), default=0) + 1
    shapes = [tuple(int(v) for v in e["box"]) for e in r.get("elements") or []
              if e.get("kind") == "shape" and e.get("box")]
    for box, label, is_rect in empty_field_boxes(trimmed, els, img, width, shapes):
        x1, y1, x2, y2 = box
        if is_rect:
            pat = re.compile(rf'<rect\b(?![^>]*data-i=)([^>]*\bx="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}"[^>]*)>')
            if not pat.search(trimmed):
                continue
            tag = f' data-i="{nxt}" data-label="{escape(label, quote=True)}"'
            trimmed, full = (pat.sub(lambda m: "<rect" + tag + m.group(1) + ">", t, count=1) for t in (trimmed, full))
        else:  # drawn only as a stroke path: add a numbered box over it
            rect = (f'<rect data-kind="block" data-i="{nxt}" data-label="{escape(label, quote=True)}" x="{x1}"'
                    f' y="{y1}" width="{x2 - x1}" height="{y2 - y1}" fill="none"/>')
            trimmed, full = (t.replace("</svg>", rect + "</svg>", 1) for t in (trimmed, full))
        for caret in [e for e in els if caret_mark(e, box, max(1.0, width / 360.0))]:
            drawn = re.compile(rf'<[^>]*\bdata-i="{int(caret["index"])}"[^>]*/>')
            trimmed, full = (drawn.sub("", t, count=1) for t in (trimmed, full))
            els.remove(caret)
        els.append({"index": nxt, "kind": "block", "label": label, "bounds": list(box), "state": ""})
        indexes.append(nxt)
        nxt += 1
    hinted: list[int] = []
    # a tall box holding only a pale hint (+ a "0/255" counter): a multi-line text field (L-220)
    for box, label, _hints in multiline_field_boxes(trimmed, els, img, width):
        x1, y1, x2, y2 = box
        pat = re.compile(rf'<rect\b(?![^>]*data-i=)([^>]*\bx="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}"[^>]*)>')
        if not pat.search(trimmed):
            continue
        tag = f' data-i="{nxt}" data-label="{escape(label, quote=True)}"'
        trimmed, full = (pat.sub(lambda m: "<rect" + tag + m.group(1) + ">", t, count=1) for t in (trimmed, full))
        els.append({"index": nxt, "kind": "block", "label": label, "bounds": list(box), "state": ""})
        indexes.append(nxt)
        hinted.append(nxt)
        nxt += 1
    dividers = []
    for e in r.get("elements") or []:
        if e.get("kind") == "divider" and e.get("box"):
            b = [int(v) for v in e["box"]]
            if b[2] - b[0] > b[3] - b[1]:
                dividers.append(tuple(b))
    for box, label, existing in underline_fields(dividers, els, img, width):
        if existing is not None:
            indexes.append(existing)
            continue
        x1, y1, x2, y2 = box
        rect = (f'<rect data-kind="block" data-i="{nxt}" data-label="{escape(label, quote=True)}" x="{x1}" y="{y1}"'
                f' width="{x2 - x1}" height="{y2 - y1}" fill="none"/>')
        trimmed, full = (t.replace("</svg>", rect + "</svg>", 1) for t in (trimmed, full))
        els.append({"index": nxt, "kind": "block", "label": label, "bounds": list(box), "state": ""})
        indexes.append(nxt)
        nxt += 1
    return {"svgs": (trimmed, full), "indexes": indexes, "hinted": hinted}


def _mark_input(svg: str, index: int) -> str:
    """The keyboard types into element ``data-i=index``: write it as ``data-kind="input"`` with its text as
    ``data-value``, so the typed text does not read as the name of a button or of a found item (run 3fead57a:
    the search box holding "Khăn choàng len" was tapped as the product)."""

    def sub(m: re.Match) -> str:
        tag = m.group(0).replace(' data-label="', ' data-value="', 1)
        if 'data-kind="' in tag:
            return re.sub(r'data-kind="[^"]*"', 'data-kind="input"', tag, count=1)
        return tag.replace(f'data-i="{index}"', f'data-kind="input" data-i="{index}"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


def _set_value(svg: str, index: int, value: str, name: str | None = None) -> str:
    """Element ``data-i=index`` holds ``value``; its data-label becomes ``name`` (the form label above it) or
    goes (an OCR reading of the value)."""
    from html import escape

    def sub(m: re.Match) -> str:
        tag = re.sub(r' data-(?:value|label|icon)="[^"]*"', "", m.group(0))
        extra = f' data-label="{escape(name, quote=True)}"' if name else ""
        return tag.replace(f'data-i="{index}"',
                           f'data-i="{index}"{extra} data-value="{escape(value, quote=True)}"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


def _drop_label(svg: str, index: int) -> str:
    """Remove ``data-label`` from element ``data-i=index``."""
    return re.sub(
        rf'<[^>]*\bdata-i="{index}"[^>]*>',
        lambda m: re.sub(r' data-label="[^"]*"', "", m.group(0), count=1),
        svg,
        count=1,
    )


def _typed_field_owners(els: list[dict], focus: int) -> list[int]:
    """Elements around the field being typed into that took the field's text as their own name (a page block
    holding the search box): the name is the typed text, not theirs."""
    f = next((e for e in els if e["index"] == focus), None)
    if f is None or not f.get("bounds") or not str(f.get("label") or "").strip():
        return []
    fx1, fy1, fx2, fy2 = f["bounds"]
    want = str(f["label"]).strip()
    out = []
    for e in els:
        b = e.get("bounds")
        if e["index"] == focus or not b or str(e.get("label") or "").strip() != want:
            continue
        if b[0] <= fx1 + 2 and b[1] <= fy1 + 2 and b[2] >= fx2 - 2 and b[3] >= fy2 - 2:
            out.append(e["index"])
    return out


def _mark_focused(svg: str, index: int) -> str:
    """Add data-state="focused" (or append it to an existing data-state) on the element ``data-i=index``."""

    def sub(m: re.Match) -> str:
        tag = m.group(0)
        if 'data-state="' in tag:
            return re.sub(r'data-state="([^"]*)"', lambda s: f'data-state="{s.group(1)} focused"', tag, count=1)
        return tag.replace(f'data-i="{index}"', f'data-i="{index}" data-state="focused"', 1)

    return re.sub(rf'<[^>]*\bdata-i="{index}"[^>]*>', sub, svg, count=1)


def _fold_keyboard(svg: str, kb_top: int, width: int, height: int) -> str:
    """Drop every drawn key below the keyboard's top edge and put one ``data-kind="keyboard"`` box there.

    The system keyboard's keys came out as ~40 numbered boxes with wrong or missing names (backspace
    unnamed, the action key read as an arrow, "Phone" on the suggestion strip read as a slider), so the
    model tapped keys instead of typing (runs 8429154b, bcd41901, 091abac1). Leaf shapes whose top is in
    the keyboard area are removed; a group spanning it loses its data-i (see the element filter).
    """
    out = []
    for line in svg.splitlines():
        if _LEAF.match(line):
            m = _Y_ATTR.search(line) or _PATH_Y.search(line)
            if m is not None:
                y = float(m.group(1))
                # a <text> y is its baseline: a line of text sits in the keyboard when its baseline is below it
                if y >= kb_top - (0 if line.lstrip().startswith("<text") else 2):
                    continue
        if line.strip() == "</svg>":
            out.append(f'<rect data-kind="keyboard" x="0" y="{kb_top}" width="{width}" height="{height - kb_top}"'
                       ' fill="#d0d0d0" fill-opacity="0.5"/>')
        out.append(line)
    return "\n".join(out)


@timed("read")
def build_svg_observation(img_bytes: bytes, kb_top: int | None = None, backdrop: Any = None) -> dict[str, Any]:
    """Screenshot bytes -> {'svg' (sent to the model), 'svg_full', 'text' (legend + svg), 'elements', 'w', 'h',
    'timings'}. ``kb_top``: top edge of the open system keyboard (``svg_swipe.keyboard_top``, from dumpsys);
    its keys are folded into one keyboard box. ``backdrop``: a ``popup_backdrop.Backdrop``, what lies behind a popup
    gets no index. Cached by image hash + ``kb_top`` (the executor and the runner often observe the same frame)."""
    key = f"{hashlib.sha1(img_bytes).hexdigest()}:{kb_top}:{backdrop.key if backdrop else ''}"
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    import cv2
    import numpy as np

    f = _converter()
    t0 = time.perf_counter()
    r = f["convert"](img_bytes, output="wire", icon_names=True)
    full = r["svg_wire"]
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    # icons stay their own elements: folding an icon into the text next to it (wireframe.attach_icons_to_text)
    # scored the same on the 110-case A/B (106/107 both ways, 2026-12-11) and can join an icon to the wrong row
    att, tap = full, {}
    att, tap, ov = f["apply_overlays"](att, tap, img, backdrop.hides if backdrop else None)
    att, _ = f["mark_number_boxes"](att, img)
    att, tap, _ = f["unnumber_image_text"](att, tap, w, h)
    att = f["add_bar_positions"](att, w, h, ov["nav_top"])
    full_drawing = f["group_cards"](re.sub(r' data-fill="[^"]*"', "", att), w, h)[0]
    sent, _ = f["group_cards"](f["compact_named_icons"](att), w, h)
    _, els = f["parse_wire_svg"](sent)
    for e in els:
        b = tap.get(str(e["index"]))
        if b:
            e["bounds"] = [int(v) for v in b]
    bold_boxes = [
        tuple(int(v) for v in (raw.get("box") or raw.get("bounds")))
        for raw in (r.get("elements") or [])
        if isinstance(raw, dict)
        and raw.get("bold")
        and isinstance(raw.get("box") or raw.get("bounds"), (list, tuple))
        and len(raw.get("box") or raw.get("bounds")) == 4
    ]
    if bold_boxes:
        for e in els:
            eb = e.get("bounds")
            if e.get("kind") != "text" or not isinstance(eb, (list, tuple)) or len(eb) != 4:
                continue
            cx, cy = (eb[0] + eb[2]) / 2.0, (eb[1] + eb[3]) / 2.0
            if any(bx1 - 4 <= cx <= bx2 + 4 and by1 - 4 <= cy <= by2 + 4 for bx1, by1, bx2, by2 in bold_boxes):
                e["bold"] = True
    add_text_look(els, r.get("elements") or [])
    trimmed = f["trim_wire_svg"](sent)
    icons = {m.group(1): m.group(2) for m in re.finditer(r'<[^>]*\bdata-i="(\d+)"[^>]*\bdata-icon="([^"]*)"', sent)}
    icons.update({m.group(2): m.group(1) for m in re.finditer(r'<[^>]*\bdata-icon="([^"]*)"[^>]*\bdata-i="(\d+)"', sent)})
    for e in els:
        if str(e["index"]) in icons:
            e["icon"] = icons[str(e["index"])]
    # The floating label of an outlined field sits on its top border, outside the box: a tap on the label
    # lands on the border and leaves focus where it was (run a9510ec9: "Phone (Mobile)" tapped, the number
    # was typed over the focused Name). A label element of a field taps the field itself.
    fields = [e for e in els if e.get("kind") == "outline" and e.get("label") and e.get("bounds")]
    for e in els:
        if e.get("kind") != "text" or not e.get("label") or not e.get("bounds"):
            continue
        tb = e["bounds"]
        for fld in fields:
            fb = fld["bounds"]
            if (str(fld["label"]).strip() == str(e["label"]).strip() and fb[0] <= tb[0] and tb[2] <= fb[2]
                    and tb[1] < fb[1] + 4 and tb[3] > fb[1] - 4):
                e["bounds"] = list(fb)
                break
    # Executors and guards resolve an index as ``elements[index - 1]`` (the XML list is 1-based and dense);
    # the converter numbers data-i from 0. Renumber densely 1..n in the element list and both SVGs, so
    # data-i N is always elements[N - 1] (a 0-based data-i tapped the element before the one meant).
    if kb_top and 0 < kb_top < h:
        # system keyboard open: its keys are not elements (one keyboard box replaces them, _fold_keyboard)
        els = [e for e in els if not e.get("bounds") or (e["bounds"][1] + e["bounds"][3]) / 2 < kb_top]
        trimmed = _fold_keyboard(trimmed, kb_top, w, h)
        full_drawing = _fold_keyboard(full_drawing, kb_top, w, h)
    from artemis.vision import caret

    tc = time.perf_counter()
    hit = caret.focused_caret(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), els)
    focus = caret.sticky.update(els, hit[0] if hit else None, bool(kb_top and 0 < kb_top < h), kb_top, w, h)
    if focus is not None:
        for e in els:
            if e["index"] == focus:
                e["state"] = " ".join(x for x in (str(e.get("state") or ""), "focused") if x)
                old = str(e.get("label") or "")
                # re-read only when the caret is in this frame and the label holds a caret-like glyph
                if hit is not None and caret.has_caret_glyph(old):
                    new = caret.reread_without_caret(img, tuple(e["bounds"]), hit[1])
                    if new and caret.accept_reread(old, new):  # "|00" read as "loo" -> "00"
                        e["label"] = new
                        trimmed, full_drawing = (_relabel(t, focus, old, new) for t in (trimmed, full_drawing))
                # OCR misreads typed text ("test@example.com" read "test dexample.com", run d2075d46: the model
                # retyped it 6 times). The text input_text just typed here is known: a close read is that text.
                typed = caret.sticky.typed_text_in(e.get("bounds"))
                old = str(e.get("label") or "")
                if typed and old and old != typed and typed_read_matches(old, typed):
                    e["label"] = typed
                    trimmed, full_drawing = (_relabel_any(t, focus, old, typed) for t in (trimmed, full_drawing))
        trimmed, full_drawing = (_mark_focused(t, focus) for t in (trimmed, full_drawing))
        if kb_top and 0 < kb_top < h:
            # the keyboard types into this field: its text is typed text, not a name (L-143)
            for owner in _typed_field_owners(els, focus):
                trimmed, full_drawing = (_drop_label(t, owner) for t in (trimmed, full_drawing))
                for e in els:
                    if e["index"] == owner:
                        e["label"] = ""
            trimmed, full_drawing = (_mark_input(t, focus) for t in (trimmed, full_drawing))
    caret_s = round(time.perf_counter() - tc, 3)
    new_fields = _add_textless_fields(r, els, img, w, (trimmed, full_drawing))
    trimmed, full_drawing = new_fields.pop("svgs")
    from artemis.vision.stepper import apply_steppers

    trimmed, full_drawing = apply_steppers((trimmed, full_drawing), els, img, w)  # "− 1 +" (L-157)
    from artemis.vision.required_mark import fix_required_marks

    trimmed, full_drawing = fix_required_marks((trimmed, full_drawing), els, img, _relabel_any)  # "Size *" (L-158)
    els.sort(key=lambda e: int(e["index"]))
    renum = {str(e["index"]): str(pos) for pos, e in enumerate(els, start=1)}
    for e in els:
        e["index"] = int(renum[str(e["index"])])
    trimmed = _renumber_data_i(trimmed, renum)
    full_drawing = _renumber_data_i(full_drawing, renum)
    # text input fields not typed into yet (a search bar, a form field with a hint): written as input (L-145)
    from artemis.vision.input_fields import find_input_fields, mark_input_kind

    shaped: list[int] = []
    placeholder_list: list[int] = []
    fields = set(find_input_fields(els, trimmed, img, w, shaped, placeholders=placeholder_list)) | {
        renum_new for renum_new in (int(renum[str(i)]) for i in new_fields["indexes"])
    }
    placeholders = set(placeholder_list) | {int(renum[str(i)]) for i in new_fields.get("hinted", [])}
    # a form read as a column: fields holding a value, fields drawn without a box (L-164)
    from artemis.vision.form_fields import (
        column_fields,
        column_text_fields,
        is_error_hex,
        propagate_error_states,
        set_state,
    )

    fields |= set(column_fields(els, fields, shaped, w, trimmed))
    for i, box in column_text_fields(els, fields, w):
        e = next(x for x in els if int(x["index"]) == i)
        e["bounds"] = box
        fields.add(i)
    for i in fields:
        trimmed, full_drawing = (mark_input_kind(t, i) for t in (trimmed, full_drawing))
    # a locked field is not marked (L-164): a wrong "locked" would make the AI skip a field it must fill, a
    # missed one costs one tap that changes nothing
    for e in els:
        i = int(e["index"])
        if i not in fields:
            continue
        # a hint is pale on purpose: inside a field "low-contrast" is not a disabled mark; the column decides
        tokens = [t for t in str(e.get("state") or "").split() if t not in ("low-contrast", "disabled")]
        if i in placeholders and "focused" not in tokens and str(e.get("label") or "").strip():
            if "empty" not in tokens:
                tokens.append("empty")
        else:
            placeholders.discard(i)
        state = " ".join(tokens)
        if state != str(e.get("state") or ""):
            e["state"] = state
            trimmed, full_drawing = (set_state(t, i, state) for t in (trimmed, full_drawing))
    # red validation-error text below an input field / option group marks both the text and the control (L-209)
    red_boxes = [
        tuple(int(v) for v in (raw.get("box") or raw.get("bounds")))
        for raw in (r.get("elements") or [])
        if isinstance(raw, dict)
        and raw.get("kind") == "text"
        and is_error_hex(str(raw.get("color") or ""))
        and not ({"low-contrast", "strikethrough", "status-bar"} & set(str(raw.get("state") or "").split()))
        and isinstance(raw.get("box") or raw.get("bounds"), (list, tuple))
        and len(raw.get("box") or raw.get("bounds")) == 4
    ]
    red_text_indexes: set[int] = set()
    if red_boxes:
        for e in els:
            eb = e.get("bounds")
            if e.get("kind") != "text" or not isinstance(eb, (list, tuple)) or len(eb) != 4:
                continue
            cx, cy = (eb[0] + eb[2]) / 2.0, (eb[1] + eb[3]) / 2.0
            if any(bx1 - 4 <= cx <= bx2 + 4 and by1 - 4 <= cy <= by2 + 4 for bx1, by1, bx2, by2 in red_boxes):
                red_text_indexes.add(int(e["index"]))
    err_updates = propagate_error_states(els, fields, w, red_text_indexes=red_text_indexes)
    if err_updates:
        for e in els:
            i = int(e["index"])
            if i in err_updates:
                e["state"] = err_updates[i]
                trimmed, full_drawing = (set_state(t, i, err_updates[i]) for t in (trimmed, full_drawing))
    # text typed earlier in the task, misread by OCR in a field the focus has left: write what was typed
    history = list(getattr(caret.sticky, "typed_history", []) or [])
    if history:
        for e in els:
            if e.get("kind") in _CHOICE_CONTROL_KINDS:
                continue
            old = str(e.get("label") or "")
            if not old or old in history:
                continue
            typed = next((t for t in reversed(history) if typed_read_matches(old, t)), None)
            if typed:
                i_e = int(e["index"])
                e["label"] = typed
                trimmed, full_drawing = (_relabel_any(t, i_e, old, typed) for t in (trimmed, full_drawing))
                if i_e in placeholders:
                    placeholders.discard(i_e)
                    tokens = [t for t in str(e.get("state") or "").split() if t != "empty"]
                    state = " ".join(tokens)
                    e["state"] = state
                    trimmed, full_drawing = (set_state(t, i_e, state) for t in (trimmed, full_drawing))
    # a password field shows mask dots that OCR reads as garbage: write the dots instead (count = length typed).
    # An element that is not an input yet (the dot row read as a "keyboard" icon, run 4ffb4be2) counts when a
    # form label sits right above it (that keeps a banner's page dots out).
    from artemis.vision.input_fields import _label_above, masked_dots

    masked: dict[int, int] = {}
    unit = max(1.0, w / 360.0)
    for e in els:
        is_input = int(e["index"]) in fields or "focused" in str(e.get("state") or "")
        if not is_input and e.get("kind") in ("icon", "block", "outline", "text") and e.get("bounds") \
                and _label_above(tuple(e["bounds"]), els, unit, max_gap=60 * unit):
            b = [int(v) for v in e["bounds"]]
            if b[3] - b[1] >= 8 * unit or b[2] - b[0] < 3 * (b[3] - b[1]):
                continue  # only an element that is the dot row itself (81x6 px), not a card holding dots
            pad = int(14 * unit)
            b = [max(0, b[0] - pad), max(0, b[1] - pad), min(w, b[2] + pad), min(h, b[3] + pad)]
            if masked_dots(img, b) * 2 * 3 * unit < (e["bounds"][2] - e["bounds"][0]) * 0.8:
                continue  # the dots found must fill the row (each dot + gap ~ 6 px per unit at most)
            e["bounds"] = b
            e["kind"] = "input"
            e.pop("icon", None)
            is_input = True
            fields.add(int(e["index"]))
            trimmed, full_drawing = (mark_input_kind(t, int(e["index"])) for t in (trimmed, full_drawing))
        if is_input and e.get("bounds") and (n := masked_dots(img, e["bounds"])):
            i_m = int(e["index"])
            masked[i_m] = n
            if i_m in placeholders:
                placeholders.discard(i_m)
                tokens = [t for t in str(e.get("state") or "").split() if t != "empty"]
                state = " ".join(tokens)
                e["state"] = state
                trimmed, full_drawing = (set_state(t, i_m, state) for t in (trimmed, full_drawing))
            name = _label_above(tuple(e["bounds"]), els, max(1.0, w / 360.0))
            trimmed, full_drawing = (_set_value(t, i_m, "•" * n, name) for t in (trimmed, full_drawing))
            e["label"] = name or ""
    # half hidden under a pinned bar: a tap there hits the bar, so no number; the AI scrolls it into view (L-165)
    from artemis.vision.cut_off import cut_off_elements, hide

    cut = set(cut_off_elements(img, els, w))
    for i in cut:
        trimmed, full_drawing = (hide(t, i) for t in (trimmed, full_drawing))
    els = [e for e in els if int(e["index"]) not in cut]
    if cut:  # keep data-i dense 1..n (elements[N - 1] is data-i N, L-114)
        renum = {str(e["index"]): str(pos) for pos, e in enumerate(els, start=1)}
        for e in els:
            e["index"] = int(renum[str(e["index"])])
        trimmed, full_drawing = (_renumber_data_i(t, renum) for t in (trimmed, full_drawing))
        fields = {int(renum[str(i)]) for i in fields if str(i) in renum}
        placeholders = {int(renum[str(i)]) for i in placeholders if str(i) in renum}
        masked = {int(renum[str(i)]): n for i, n in masked.items() if str(i) in renum}
    # the grab bar of a bottom sheet: numbered, so the AI can drag the sheet closed (L-168)
    from artemis.vision.drag_handle import mark_drag_handles

    trimmed, full_drawing = mark_drag_handles((trimmed, full_drawing), els, w, h)
    if not any(e.get("kind") == "drag-handle" for e in els) and not kb_top:
        from artemis.vision.popup_panel import mark_close

        trimmed, full_drawing = mark_close((trimmed, full_drawing), els, img_bytes)
    card_map = _card_membership(trimmed)
    elements = [_element(e) for e in els]
    bars = pinned_bottom_bars(full_drawing, w, h)
    for el in elements:
        b = el.get("bounds")
        if bars and isinstance(b, (list, tuple)) and len(b) == 4:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            # A block may own its label, leaving no numbered text node to carry the weight.
            if tuple(b) in bars and any(
                x1 <= cx <= x2 and y1 <= cy <= y2 for x1, y1, x2, y2 in bold_boxes
            ):
                el["bold"] = True
                el["pinned_bar"] = True
            # a text or icon on the bar (not the bar itself): part of the pinned action bar
            if any(x1 <= cx <= x2 and y1 <= cy <= y2 and (b[2] - b[0]) < 0.8 * (x2 - x1) for x1, y1, x2, y2 in bars):
                el["pinned_bar"] = True
        idx = el.get("index")
        if idx in card_map:
            el["card_id"] = card_map[idx]
        if idx in fields:
            el["editable"] = True
        if idx in placeholders and el.get("text"):
            el["hint"] = el["text"]
        if idx in masked:
            el["editable"] = True
            el["value"] = "•" * masked[idx]
    timings = dict(r.get("timing_s") or {})
    timings["caret"] = caret_s
    timings["svg_total"] = round(time.perf_counter() - t0, 3)
    out = dict(svg=trimmed, svg_full=full_drawing, text=f"{legend_for(trimmed)}\n{trimmed}",
               elements=elements, w=w, h=h, timings=timings)
    with _lock:
        _cache[key] = out
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return out
