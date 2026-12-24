"""--input svg for bench_verify: the verifier sees the screen as a wireframe SVG (text only, no image).

The SVG is the one benchmarks/img_to_svg produces from the screenshot alone (OCR + OpenCV, no XML):
every tappable element carries data-i="N". The model is told what the agent wants to tap and only
answers which data-i that is (or null when it is not on this screen). The code then decides, like
the image grounding prompts: the tap is confirmed when the tap point lies inside the picked element,
or the picked element's centre passes bench_verify.judge_q.

SVGs are read from img_to_svg/report/output/<NN>_<screen>/screen_wire.svg; screens missing there are
converted once with img_to_svg.convert and cached in click_verify/svg/<screen>/screen_wire.svg.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG2SVG = HERE.parent / "img_to_svg"
CACHE = HERE / "svg"
NAMED = Path(__file__).resolve().parent / "svg_named"
sys.path.insert(0, str(IMG2SVG))

from artemis.vision.svg_convert.wire_svg import _element_bbox, parse_wire_svg, trim_wire_svg  # noqa: E402
import test_wire_llm as wire  # noqa: E402  (SYSTEM_PROMPT, WIRE_LEGEND, parse/trim helpers, OpenAI caller)
import svg_enrich  # noqa: E402  (group / shape / role, image-only)

PROMPT = (
    "{legend}\n\nScreen SVG wireframe:\n```svg\n{svg}\n```\n\n"
    "An automation agent is about to tap this element: {desc}\n"
    "Which element (data-i=\"N\") is it? If that element is not on this screen, reply {{\"index\": null}}.\n"
    "Reply ONLY JSON: {{\"index\": N}}"
)

YESNO_PROMPT = (
    "{legend}\n\nScreen SVG wireframe:\n```svg\n{svg}\n```\n\n"
    "An automation agent wants to tap: {desc}\n"
    "Its tap lands on: {hit}\n"
    "Is that the element the agent wants (the same control, or a part of it)? "
    "If the wanted element is not on this screen, answer false.\n"
    'Reply ONLY JSON: {{"match": true}} or {{"match": false}}'
)

_store: dict[tuple, dict] = {}


def load_svg(sid: str, jpg_path: str, enrich: tuple = ()) -> dict:
    """Wireframe SVG of one screen: {'full', 'trim', 'els', 'w', 'h', 'source', 'path', 'enrich'}.
    enrich: svg_enrich steps applied on top of screen_wire.svg (group / shape / role)."""
    key = (sid, tuple(enrich))
    if key in _store:
        return _store[key]
    d = wire._find_screen_dir(wire.DEFAULT_SVG_DIR, sid)
    path = d / "screen_wire.svg" if d else None
    source = "img_to_svg/report/output"
    if "named" in enrich:  # current img_to_svg.convert(), icons named from the real pixels (data-icon)
        path, source = NAMED / f"{sid}.svg", "click_verify/svg_named (convert + icon_names)"
        if not path.exists():
            from artemis.vision.svg_convert.img_to_svg import convert
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(convert(Path(jpg_path).read_bytes(), output="wire")["svg_wire"], encoding="utf-8")
    elif not (path and path.exists()):
        path = CACHE / sid / "screen_wire.svg"
        source = "click_verify/svg (generated)"
        if not path.exists():
            from artemis.vision.svg_convert.img_to_svg import convert  # heavy: OCR + OpenCV, only for screens not converted yet
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(convert(Path(jpg_path).read_bytes())["svg_wire"], encoding="utf-8")  # same call as img_to_svg/make_report.py
    full = path.read_text(encoding="utf-8")
    steps = tuple(x for x in enrich if not x.startswith("icon") and x != "named")
    if steps:
        full = svg_enrich.enrich(full, steps)
    (w, h), els = parse_wire_svg(full)
    _store[key] = dict(full=full, trim=trim_wire_svg(full), els=els, w=w, h=h, source=source, path=str(path),
                       enrich=tuple(enrich))
    if "named" in enrich:  # names already written by the converter
        _store[key]["icon_names"] = {int(i): n for i, n in re.findall(r'data-i="(\d+)"[^>]*?data-icon="([^"]*)"', full)}
        return _store[key]
    if "icon" in enrich:
        _store[key]["icon_names"] = name_icons(_store[key], jpg_path)
    elif "icondekho" in enrich:  # Dekho on the screenshot crop (score >= 0.95), else the tiny CNN on the SVG path
        _store[key]["icon_names"] = name_icons_dekho(_store[key], jpg_path)
    elif "iconcnn" in enrich or "iconcnnsvg" in enrich:  # tiny CNN: from the screenshot crop, or from the SVG path only
        _store[key]["icon_names"] = name_icons_cnn(_store[key], jpg_path, "svg" if "iconcnnsvg" in enrich else "img")
    if _store[key].get("icon_names"):  # write the names into the SVG itself: <path data-i="7" data-icon="mic" .../>
        for m in ("full", "trim"):
            _store[key][m] = tag_icons(_store[key][m], _store[key]["icon_names"])
    return _store[key]


def name_icons(svg: dict, jpg_path: str, min_score: float = 0.95) -> dict:
    """{data-i: Material glyph name} for unlabeled icons that the shape rules did not name (image only)."""
    import icon_match
    from PIL import Image
    im = Image.open(jpg_path).convert("RGB")
    kx, ky = im.width / svg["w"], im.height / svg["h"]
    matcher = icon_match.IconMatcher(min_score=min_score)
    out = {}
    for e in svg["els"]:
        a = _attrs(element_line(svg["full"], e["index"]))
        if a["label"] or a["text"] or e.get("label") or a["shape"] or a["kind"] not in ("icon", "button"):
            continue
        b = e["bounds"]
        w, h = b[2] - b[0], b[3] - b[1]
        if min(w, h) < 6 or max(w, h) > 0.2 * svg["w"]:
            continue
        p = 0.2 * max(w, h)
        name, _, _ = matcher.match(im.crop(((b[0] - p) * kx, (b[1] - p) * ky, (b[2] + p) * kx, (b[3] + p) * ky)))
        if name:
            out[e["index"]] = icon_match.words(name)
    return out


def tag_icons(svg_text: str, names: dict) -> str:
    """Add data-icon="<name>" to the opening tag of each numbered element named by the icon recogniser."""
    for i, name in names.items():
        svg_text = re.sub(rf'(<\w+[^>]*?\bdata-i="{i}")', lambda m: f'{m.group(1)} data-icon="{name}"', svg_text, count=1)
    return svg_text


def name_icons_dekho(svg: dict, jpg_path: str, min_score: float = 0.95) -> dict:
    """{data-i: icon name} for unlabeled icons the shape rules did not name: Dekho UI Classify Small on the icon cut
    from the screenshot when it is sure (sigmoid >= min_score), otherwise the tiny CNN on the SVG path (>= 0.5)."""
    from artemis.vision.svg_convert import icon_dekho
    from PIL import Image
    im = Image.open(jpg_path).convert("RGB")
    kx, ky = im.width / svg["w"], im.height / svg["h"]
    clf = icon_dekho.IconDekho(min_score=min_score)
    cnn = name_icons_cnn(svg, jpg_path, "svg")
    out = {}
    for e in svg["els"]:
        a = _attrs(element_line(svg["full"], e["index"]))
        if a["label"] or a["text"] or e.get("label") or a["shape"] or a["kind"] not in ("icon", "button"):
            continue
        b = e["bounds"]
        w, h = b[2] - b[0], b[3] - b[1]
        if min(w, h) < 6 or max(w, h) > 0.2 * svg["w"]:
            continue
        p = 0.25 * max(w, h)
        name, _, _ = clf.predict(im.crop((int((b[0] - p) * kx), int((b[1] - p) * ky), int((b[2] + p) * kx), int((b[3] + p) * ky))))
        if name or cnn.get(e["index"]):
            out[e["index"]] = name or cnn[e["index"]]
    return out


def name_icons_cnn(svg: dict, jpg_path: str, source: str = "img", min_prob: float = 0.5) -> dict:
    """{data-i: icon name} from the tiny Material-Icons CNN (img_to_svg/icon_cnn.py) for unlabeled icons that the
    shape rules did not name. source='img': mask from the screenshot crop; 'svg': mask redrawn from the SVG path."""
    import icon_cnn
    import xml.etree.ElementTree as ET
    clf = icon_cnn.IconCNN(min_prob=min_prob)
    if source == "img":
        from PIL import Image
        im = Image.open(jpg_path).convert("RGB")
        kx, ky = im.width / svg["w"], im.height / svg["h"]
    else:
        root = ET.fromstring(re.sub(r'\sxmlns="[^"]+"', "", svg["full"], count=1))
        byi = {el.get("data-i"): el for el in root.iter() if el.get("data-i") is not None}
    out = {}
    for e in svg["els"]:
        a = _attrs(element_line(svg["full"], e["index"]))
        if a["label"] or a["text"] or e.get("label") or a["shape"] or a["kind"] not in ("icon", "button"):
            continue
        b = e["bounds"]
        w, h = b[2] - b[0], b[3] - b[1]
        if min(w, h) < 6 or max(w, h) > 0.2 * svg["w"]:
            continue
        if source == "img":
            p = 0.15 * max(w, h)
            mask = icon_cnn.from_crop(im.crop(((b[0] - p) * kx, (b[1] - p) * ky, (b[2] + p) * kx, (b[3] + p) * ky)))
        else:
            el = byi.get(str(e["index"]))
            mask = icon_cnn.from_svg(el) if el is not None else None
        name, _, _ = clf.predict(mask)
        if name:
            out[e["index"]] = icon_cnn.words(name)
    return out


def legend(enrich=()) -> str:
    extra = svg_enrich.legend(enrich)
    return wire.WIRE_LEGEND + ("\n" + extra if extra else "")


def build_prompt(svg: str, desc: str, enrich=()) -> str:
    return PROMPT.format(legend=legend(enrich), svg=svg, desc=desc)


def hit_element(svg: dict, S: dict, pt) -> dict | None:
    """The numbered SVG element the tap would hit (h3).

    The wireframe box of an icon or a short label is only its glyph; Android gives every control a touch target of at
    least 48dp, so a tap a few pixels off the glyph still fires it. Small elements are therefore grown to a 48dp square
    around their centre. A small element whose (grown) target holds the tap wins over a big container holding it
    (the tap goes to the child, as on Android); otherwise the smallest container; otherwise the nearest element on the
    same row (a list row whose title sits at the left edge)."""
    kx, ky = svg["w"] / S["w"], svg["h"] / S["h"]
    x, y = pt[0] * kx, pt[1] * ky
    W, H = svg["w"], svg["h"]
    m = 0.01 * W
    t = W / 7.5  # 48dp on a ~360dp-wide screen
    area = lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1])
    direct = [e for e in svg["els"] if e["bounds"][0] - m <= x <= e["bounds"][2] + m and e["bounds"][1] - m <= y <= e["bounds"][3] + m
              and area(e) < 0.25 * W * H]
    small = lambda e: (e["bounds"][2] - e["bounds"][0]) < t and (e["bounds"][3] - e["bounds"][1]) < t
    direct_small = [e for e in direct if small(e)]
    if direct_small:
        return min(direct_small, key=area)
    def gap(e):  # distance from the tap to the element's box (0 inside)
        b = e["bounds"]
        return math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - y, 0, y - b[3]))

    # only icons get a grown target (text has its own row / button), and only if no other element is nearer:
    # touch targets on Android do not overlap the neighbouring control
    grown = [e for e in svg["els"] if small(e) and e.get("kind") != "text"
             and abs(x - e["center"][0]) <= max(t, e["bounds"][2] - e["bounds"][0]) / 2
             and abs(y - e["center"][1]) <= max(t, e["bounds"][3] - e["bounds"][1]) / 2]
    if grown:
        g = min(grown, key=gap)
        rivals = [e for e in svg["els"] if e is not g and area(e) < 0.25 * W * H and not (
            e["bounds"][0] <= g["bounds"][0] and e["bounds"][1] <= g["bounds"][1]
            and e["bounds"][2] >= g["bounds"][2] and e["bounds"][3] >= g["bounds"][3])]  # containers of g don't count
        if all(gap(e) > gap(g) for e in rivals):
            return dict(g, grown=True)
    if direct:
        return min(direct, key=area)
    row = [e for e in svg["els"] if e["bounds"][1] - m <= y <= e["bounds"][3] + m]
    near = min(row, key=lambda e: min(abs(x - e["bounds"][0]), abs(x - e["bounds"][2])), default=None)
    if near and min(abs(x - near["bounds"][0]), abs(x - near["bounds"][2])) <= 0.45 * W:
        return dict(near, same_row=True)
    return None


def element_line(svg_text: str, idx: int) -> str:
    """The top-level SVG line carrying data-i=idx, with long path data shortened."""
    for ln in svg_text.splitlines():
        if re.search(rf'data-i="{idx}"', ln):
            return re.sub(r' d="([^"]{40})[^"]*"', r' d="\1…"', ln.strip())[:400]
    return ""


def build_yesno_prompt(svg: dict, mode: str, S: dict, pt, desc: str) -> tuple[str, dict | None]:
    e = hit_element(svg, S, pt)
    if e:
        where = " (the nearest element on the same row; the tap itself is beside it)" if e.get("same_row") else ""
        hit = f'data-i="{e["index"]}"{where}: {element_line(svg[mode], e["index"])}'
    else:
        hit = "no numbered element (an empty area of the screen)"
    return YESNO_PROMPT.format(legend=legend(svg["enrich"]), svg=svg[mode], desc=desc, hit=hit), e


CARD_FEWSHOT = (
    "Decide if a tap hits the element an automation agent wants. Examples:\n"
    "Wanted element: Go back\nTapped element: icon, with no text, drawn as a left arrow: back, in the top bar, top-left of the screen\nAnswer: yes\n"
    "Wanted element: New message\nTapped element: button, with no text, drawn as a plus sign (+): add / create / new, a floating button, bottom-right of the screen\nAnswer: yes\n"
    "Wanted element: Bluetooth\nTapped element: text, with text \"Wi-Fi\", middle-left of the screen\nAnswer: no\n"
    "Wanted element: Open the menu\nTapped element: icon, with no text, drawn as a magnifier: search, in the top bar, top-right of the screen\nAnswer: no\n"
    "Wanted element: the element labeled \"Sort by price\"\nTapped element: radio button, with text \"Sort by price\", state unchecked, middle-left of the screen\nAnswer: yes\n\n"
)

CARD_PROMPT = (
    "Wanted element: {desc}\n"
    "Tapped element: {card}\n"
    "Is the tapped element the wanted element? Answer yes or no."
)

SHAPE_WORDS = {
    "plus": "a plus sign (+): add / create / new",
    "close": "an X: close / clear / delete / cancel",
    "search": "a magnifier: search",
    "more-vert": "three vertical dots: more options / overflow menu",
    "more-horiz": "three horizontal dots: more options",
    "menu": "three horizontal lines: menu / navigation drawer",
    "play": "a play triangle",
    "arrow-left": "a left arrow: back",
    "arrow-right": "a right arrow: next / forward",
    "arrow-up": "an up arrow",
    "chevron-left": "a < chevron: back",
    "chevron-right": "a > chevron: next / open",
    "chevron-down": "a down chevron: expand / dropdown",
    "chevron-up": "an up chevron: collapse",
}
ROLE_WORDS = {"top-bar": "in the top bar", "bottom-nav": "in the bottom navigation bar", "floating-button": "a floating button"}
KIND_WORDS = {"text": "text", "icon": "icon", "button": "button", "tab": "tab (icon with a label)", "block": "box",
              "outline": "outlined box / card / input field", "switch": "toggle switch", "radio": "radio button",
              "checkbox": "checkbox", "image": "picture", "input": "input field"}


def _attrs(line: str) -> dict:
    head = re.match(r"<\w+[^>]*>", line)
    a = dict(re.findall(r'(data-[\w-]+)="([^"]*)"', head.group(0) if head else line))
    texts = [t for t in re.findall(r">([^<>]+)</text>", line) if t.strip() and t.strip() != "IMG"]
    return dict(kind=a.get("data-kind", ""), shape=a.get("data-shape", ""), role=a.get("data-role", ""),
                label=a.get("data-label", ""), state=a.get("data-state", ""), text=" ".join(texts))


def _where(e: dict, svg: dict) -> str:
    cx, cy = e["center"]
    v = "top" if cy < svg["h"] / 3 else "bottom" if cy > 2 * svg["h"] / 3 else "middle"
    h = "left" if cx < svg["w"] / 3 else "right" if cx > 2 * svg["w"] / 3 else "center"
    return f"{v}-{h} of the screen"


def describe(e: dict, svg: dict, mode: str) -> str:
    """One plain-English line for a numbered SVG element: kind, its text, the icon shape, role, state, position."""
    a = _attrs(element_line(svg[mode], e["index"]))
    kind = KIND_WORDS.get(a["kind"] or e.get("kind", ""), a["kind"] or e.get("kind", "") or "element")
    parts = [kind]
    txt = a["label"] or a["text"] or e.get("label", "")
    parts.append(f'with text "{txt}"' if txt else "with no text")
    if a["shape"]:
        parts.append(f"drawn as {SHAPE_WORDS.get(a['shape'], a['shape'])}")
    elif svg.get("icon_names", {}).get(e["index"]):
        parts.append(f"drawn as a \"{svg['icon_names'][e['index']]}\" icon")
    elif a["kind"] in ("icon", "button", "tab") or e.get("kind") == "icon":
        parts.append("icon shape unknown")
    if a["state"]:
        parts.append(f"state {a['state']}")
    if a["role"]:
        parts.append(ROLE_WORDS.get(a["role"], a["role"]))
    parts.append(_where(e, svg))
    return ", ".join(parts)


def _words(t: str) -> set:
    return {w for w in re.findall(r"\w+", t.lower()) if len(w) > 1}


def context_of(e: dict, svg: dict, mode: str) -> str:
    """Where the element sits: the texts of the card / list row around it (which alarm a switch belongs to, which
    option group a radio is in), and its position in the bottom navigation bar."""
    W, H = svg["w"], svg["h"]
    area = lambda o: (o["bounds"][2] - o["bounds"][0]) * (o["bounds"][3] - o["bounds"][1])
    inside = lambda p, b: b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]
    kind = lambda o: _attrs(element_line(svg[mode], o["index"]))["kind"] or o.get("kind", "")
    parts = []
    boxes = [o for o in svg["els"] if o["index"] != e["index"] and kind(o) in ("block", "outline")
             and inside(e["center"], o["bounds"]) and area(e) < area(o) < 0.3 * W * H]
    if boxes:
        box = min(boxes, key=area)
        near = [o for o in svg["els"] if o["index"] not in (e["index"], box["index"]) and o.get("label")
                and inside(o["center"], box["bounds"]) and o.get("label") != e.get("label")]
        near = sorted(near, key=lambda o: o["bounds"][1])[:2]
        if near:
            parts.append("in the same card as " + ", ".join(f'"{o["label"][:40]}"' for o in near))
    if not parts:
        cy, h = e["center"][1], e["bounds"][3] - e["bounds"][1]
        band = max(h, 0.04 * H) / 2 + 0.01 * H
        row = [o for o in svg["els"] if o["index"] != e["index"] and o.get("label") and abs(o["center"][1] - cy) <= band
               and (o["bounds"][3] - o["bounds"][1]) < 0.15 * H and o.get("label") != e.get("label")]
        row = sorted(row, key=lambda o: abs(o["center"][0] - e["center"][0]))[:2]
        if row:
            parts.append("same row as " + ", ".join(f'"{o["label"][:40]}"' for o in row))
    if _attrs(element_line(svg[mode], e["index"]))["role"] == "bottom-nav":
        nav = [o for o in svg["els"] if kind(o) != "text"
               and _attrs(element_line(svg[mode], o["index"]))["role"] == "bottom-nav"]
        nav = sorted(nav, key=lambda o: o["center"][0])
        dedup = []
        for o in nav:  # an icon and its tab group at the same x are one item
            if dedup and abs(o["center"][0] - dedup[-1]["center"][0]) < 0.05 * W:
                if o["index"] == e["index"]:
                    dedup[-1] = o
                continue
            dedup.append(o)
        idx = [o["index"] for o in dedup]
        if e["index"] in idx and len(idx) > 1:
            parts.append(f"item {idx.index(e['index']) + 1} of {len(idx)} in the bottom navigation bar")
    return "; ".join(parts)


def build_card_prompt(svg: dict, mode: str, S: dict, pt, desc: str, fewshot: bool = False,
                      context: bool = False) -> tuple[str, dict | None]:
    """Yes/no on one plain-English line for the element under the tap, no raw SVG and no system prompt (2B models
    answer 'false' to almost everything when given the SVG system prompt plus a JSON reply format)."""
    e = hit_element(svg, S, pt)
    if e is None:
        card = "nothing (an empty area of the screen)"
    else:
        card = ("nothing directly; nearest on the same row: " if e.get("same_row") else "") + describe(e, svg, mode)
        ctx = context_of(e, svg, mode) if context else ""
        if ctx:
            card += f" ({ctx})"
    return (CARD_FEWSHOT if fewshot else "") + CARD_PROMPT.format(desc=desc, card=card), e


# icon meaning words per drawn shape (Android-wide conventions, not tied to any app)
SHAPE_SYNONYMS = {
    "plus": {"add", "create", "new", "plus", "compose"},
    "close": {"close", "clear", "delete", "cancel", "remove", "dismiss", "x"},
    "search": {"search", "find", "magnifier", "magnifying"},
    "more-vert": {"more", "options", "overflow", "dots"},
    "more-horiz": {"more", "options", "overflow", "dots"},
    "menu": {"menu", "drawer", "hamburger"},
    "play": {"play", "start", "resume"},
    "arrow-left": {"back", "previous", "up", "navigate", "return"},
    "chevron-left": {"back", "previous", "navigate", "return"},
    "arrow-right": {"next", "forward", "continue"},
    "chevron-right": {"next", "forward", "open", "details"},
    "chevron-down": {"expand", "dropdown", "collapse", "details", "show"},
    "chevron-up": {"collapse", "expand", "hide"},
}


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", (t or "").replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if not unicodedata.combining(c)).lower()).strip()


def wanted_text(desc: str) -> str:
    """The quoted text of the wanted element ('labeled "X"' or 'next to "X"'), else ''."""
    m = re.search(r'"([^"]+)"', desc) or re.search(r"[\u2018\u201c']([^'\u2019\u201d]{2,})[\u2019\u201d']", desc)
    return m.group(1) if m else ""


def text_same(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    # a label inside a slightly longer label ("Search" / "Search settings"), not a word inside a paragraph
    return len(short) >= 4 and f" {short} " in f" {long_} " and len(long_.split()) <= len(short.split()) + 3


def precheck(svg: dict, mode: str, e: dict | None, desc: str):
    """Code-only verdict before asking the model. Returns (True/False, reason) or (None, '') to ask the model.
    - the tapped element shows the wanted text -> True
    - the tapped element shows another text and the wanted text is shown on another element -> False
    - the tapped icon's shape means something else than every icon word in the description -> False"""
    if e is None:
        return None, ""
    a = _attrs(element_line(svg[mode], e["index"]))
    tapped = a["label"] or a["text"] or e.get("label", "")
    want = wanted_text(desc)
    if want and tapped and not e.get("same_row"):
        if text_same(want, tapped):
            return True, "text-match"
        same = [o for o in svg["els"] if o["index"] != e["index"] and text_same(want, o.get("label", ""))]
        b = e["bounds"]
        inside = [o for o in same if b[0] <= o["center"][0] <= b[2] and b[1] <= o["center"][1] <= b[3]]
        if same and not inside:  # wanted text sits inside the tapped box: leave it to the model
            return False, "text-elsewhere"
    if a["shape"] in SHAPE_SYNONYMS and not tapped:
        words = set(_norm(desc).split())
        own = SHAPE_SYNONYMS[a["shape"]]
        other = set().union(*(v for k, v in SHAPE_SYNONYMS.items() if not (v & own)))

        def hits(ws, syn):  # "creation" ~ "create", "options" ~ "option"
            return any(w == x or (len(x) >= 4 and len(w) >= 4 and w[:4] == x[:4]) for w in ws for x in syn)
        if hits(words, other - own) and not hits(words, own):
            return False, "shape-conflict"
    return None, ""


SNIPPET_PROMPT = (
    "Part of an Android screen as an SVG wireframe. Coordinates are screen pixels; only the elements near the tap "
    "are included.{note}\n```svg\n{svg}\n```\n"
    "The agent will tap at x={x}, y={y}.\n"
    "It wants to tap: {desc}\n"
    "Does the tap at ({x}, {y}) land on the wanted element? Answer yes or no."
)
SNIPPET_NOTE = ("\ndata-label = text of a button / tab, data-shape = name of the icon drawing (plus, close, search, "
                "more-vert...), data-role = top-bar / bottom-nav / floating-button.")


def svg_snippet(svg: dict, S: dict, pt, win: float = 0.4) -> tuple[str, int, int]:
    """The top-level SVG elements whose box meets a square window (win x screen width) around the tap, as an SVG
    fragment with its own viewBox. Long path data is cut to 160 characters. Returns (svg, x, y) in SVG pixels."""
    import xml.etree.ElementTree as ET
    x, y = round(pt[0] * svg["w"] / S["w"]), round(pt[1] * svg["h"] / S["h"])
    half = win * svg["w"] / 2
    x0, y0 = max(0, x - half), max(0, y - half)
    x1, y1 = min(svg["w"], x + half), min(svg["h"], y + half)
    root = ET.fromstring(re.sub(r'\sxmlns="[^"]+"', "", svg["full"], count=1))
    keep = []
    for ch in root:
        if ch.tag == "style" or (ch.tag == "rect" and not ch.get("class") and ch.get("fill") == "#fff" and not ch.get("x")):
            continue  # stylesheet, page background
        b = _element_bbox(ch)
        if not b or b[2] < x0 or b[0] > x1 or b[3] < y0 or b[1] > y1:
            continue
        if (b[2] - b[0]) * (b[3] - b[1]) > 0.5 * svg["w"] * svg["h"]:
            continue  # page-size containers carry no information here
        for el in ch.iter():
            d = el.get("d")
            if d and len(d) > 160:
                el.set("d", d[:160] + "…")
        keep.append(ET.tostring(ch, encoding="unicode").strip())
    style = re.search(r"<style>.*?</style>", svg["full"], re.S)
    body = "\n".join(([style.group(0)] if style else []) + keep)
    frag = f'<svg viewBox="{int(x0)} {int(y0)} {int(x1 - x0)} {int(y1 - y0)}">\n{body}\n</svg>'
    return frag, x, y


def build_snippet_prompt(svg: dict, mode: str, S: dict, pt, desc: str) -> tuple[str, dict | None]:
    """Yes/no on the cut-out SVG around the tap plus the tap coordinates; the model decides what the tap hits."""
    frag, x, y = svg_snippet(svg, S, pt)
    note = SNIPPET_NOTE if svg.get("enrich") else ""
    return SNIPPET_PROMPT.format(note=note, svg=frag, x=x, y=y, desc=desc), hit_element(svg, S, pt)


ELEMENT_PROMPT = (
    "Wanted element: {desc}\n"
    "The tap lands on this element of the screen's SVG wireframe{where}:\n```svg\n{el}\n```\n"
    "Is the tapped element the wanted element? Answer yes or no."
)


def build_element_prompt(svg: dict, mode: str, S: dict, pt, desc: str) -> tuple[str, dict | None]:
    """Yes/no on the raw SVG of the one element under the tap (found by code), no English description."""
    e = hit_element(svg, S, pt)
    if e is None:
        return ELEMENT_PROMPT.format(desc=desc, where="", el="(nothing: an empty area of the screen)"), None
    line = element_line(svg["full"], e["index"])
    where = " (nothing directly under the tap; this is the nearest element on the same row)" if e.get("same_row") else ""
    return ELEMENT_PROMPT.format(desc=desc, where=where, el=line), e


BOX_PROMPT = (
    "Wanted element: {desc}\n"
    "Here is the part of the screen's SVG wireframe around the tap (the card / row / bar that contains it). "
    "The tapped element is the one marked data-tapped=\"yes\".{where}\n```svg\n{svg}\n```\n"
    "Is the tapped element the wanted element? Answer yes or no."
)


def tap_box(svg: dict, e: dict) -> tuple:
    """The box around the tapped element: the smallest numbered element that contains it and is clearly bigger
    (a card, row, sheet, bar; at most 35% of the screen), else the full-width row band of the element."""
    b = e["bounds"]
    area = (b[2] - b[0]) * (b[3] - b[1])
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    best = None
    for c in svg["els"]:
        cb = c["bounds"]
        ca = (cb[2] - cb[0]) * (cb[3] - cb[1])
        if c["index"] == e["index"] or not (cb[0] <= cx <= cb[2] and cb[1] <= cy <= cb[3]):
            continue
        if ca < 2 * area or ca > 0.35 * svg["w"] * svg["h"]:
            continue
        if best is None or ca < best[1]:
            best = (cb, ca)
    if best:
        return tuple(best[0])
    m = 0.04 * svg["h"]
    return (0, max(0, b[1] - m), svg["w"], min(svg["h"], b[3] + m))


def build_box_prompt(svg: dict, mode: str, S: dict, pt, desc: str, max_els: int = 14) -> tuple[str, dict | None]:
    """Yes/no on the SVG of the card / row around the tap, with the tapped element (found by code) marked."""
    e = hit_element(svg, S, pt)
    if e is None:
        return BOX_PROMPT.format(desc=desc, where="", svg="(nothing: the tap lands on an empty area of the screen)"), None
    x0, y0, x1, y1 = tap_box(svg, e)
    inside = [c for c in svg["els"] if x0 <= c["center"][0] <= x1 and y0 <= c["center"][1] <= y1]
    if not any(c["index"] == e["index"] for c in inside):
        inside.append(e)
    inside.sort(key=lambda c: (abs(c["center"][1] - e["center"][1]) + abs(c["center"][0] - e["center"][0])))
    inside = sorted(inside[:max_els], key=lambda c: (c["center"][1], c["center"][0]))
    lines = []
    for c in inside:
        ln = element_line(svg[mode] if mode in svg else svg["full"], c["index"]) or element_line(svg["full"], c["index"])
        if c["index"] == e["index"]:
            ln = re.sub(rf'(data-i="{c["index"]}")', r'\1 data-tapped="yes"', ln, count=1)
        lines.append(ln)
    frag = f'<svg viewBox="{int(x0)} {int(y0)} {int(x1 - x0)} {int(y1 - y0)}">\n' + "\n".join(lines) + "\n</svg>"
    where = " Nothing is directly under the tap; the marked one is the nearest element on the same row." if e.get("same_row") else ""
    return BOX_PROMPT.format(desc=desc, where=where, svg=frag), e


def parse_match(reply: str):
    m = re.search(r'"?match"?\s*:\s*(true|false)', reply or "", re.I)
    if m:
        return m.group(1).lower() == "true"
    t = (reply or "").strip().lower()
    return True if t.startswith(("yes", "true")) else False if t.startswith(("no", "false")) else None


def ocr_clean(it: dict, S: dict, svg: dict, accept) -> bool:
    """False when the target's visible text is mis-read in the SVG (OCR noise, fixed later in img_to_svg).
    Targets without any SVG text over them (icons, accessibility-only labels) count as clean."""
    if not accept:
        return True
    import difflib
    kx, ky = svg["w"] / S["w"], svg["h"] / S["h"]
    b = it["tgt_box"]
    tb = (b[0] * kx, b[1] * ky, b[2] * kx, b[3] * ky)
    texts = [e for e in svg["els"] if e["label"] and e["kind"] in ("text", "button", "tab")
             and overlap_ratio(e["bounds"], tb) >= 0.5]
    if not texts:
        return True
    def norm(t):  # bỏ hoa/thường, dấu cách, dấu câu
        return re.sub(r"[\s\W_]+", "", t.lower())

    for e in texts:
        la = e["label"].strip()
        cut = la.endswith(("...", "…"))  # chữ bị chính app cắt ngắn, không phải lỗi OCR
        la = norm(la.rstrip(".…"))
        for a in accept:
            lb = norm(a)
            if not la or not lb:
                continue
            if la == lb or (len(lb) >= 3 and lb in la) or (len(la) >= 0.6 * len(lb) and la in lb) or (cut and lb.startswith(la)):
                return True
    return False


def p_yes(logprobs) -> float | None:
    """P(yes) / (P(yes) + P(no)) from the first generated token's top alternatives (Ollama logprobs)."""
    import math
    if not logprobs:
        return None
    alts = logprobs[0].get("top_logprobs") or [logprobs[0]]
    y = sum(math.exp(a["logprob"]) for a in alts if a["token"].strip().lower().startswith("yes"))
    n = sum(math.exp(a["logprob"]) for a in alts if a["token"].strip().lower().startswith("no"))
    return y / (y + n) if y + n > 0 else None


def call(url: str, model: str, prompt: str, num_ctx: int = 8192, max_out: int = 24, system: bool = True) -> dict:
    """Text-only chat call. URLs ending in /v1 go to an OpenAI-compatible server (llama-server, vLLM)."""
    if url.rstrip("/").endswith("/v1"):
        out, _ = wire.call_openai_wire(url, wire.build_openai_body(model, prompt, no_think=True, max_out=max_out),
                                       api_key=os.environ.get("SVG_API_KEY", ""))  # key from env, never stored
        return dict(reply=out["reply"], wall=out["wall"], in_tok=out.get("in_tok", 0), prefill=out.get("prefill", 0),
                    gen=out.get("gen", 0), load=0.0)
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": ([{"role": "system", "content": wire.SYSTEM_PROMPT}] if system else []) + [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_out},
            "logprobs": True, "top_logprobs": 10}
    t = time.time()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=600))
    out = dict(reply=r["message"]["content"], wall=time.time() - t, in_tok=r.get("prompt_eval_count", 0),
               prefill=r.get("prompt_eval_duration", 0) / 1e9, gen=r.get("eval_duration", 0) / 1e9,
               load=r.get("load_duration", 0) / 1e9, p_yes=p_yes(r.get("logprobs")))
    if out["in_tok"] >= num_ctx - 32:
        out["truncated"] = True
    return out


def judge_box(S: dict, pt, box, svg_wh, judge_q, tol_frac: float = 0.05):
    """Confirm the tap from the picked element box (SVG coords): tap point inside the (non-container) box,
    the box mostly overlapping the element / clickable under the tap (SVG boxes come from OpenCV and do not
    match XML bounds: a radio row's label is often boxed as the radio glyph), or the box centre passing
    judge_q. Returns (pred, centre in screen coords, box in screen coords)."""
    import bench_verify as bv  # already loaded by the caller; avoids a circular import at module load
    kx, ky = S["w"] / svg_wh[0], S["h"] / svg_wh[1]
    b = (box[0] * kx, box[1] * ky, box[2] * kx, box[3] * ky)
    q = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    m = 0.01 * S["w"]
    small = (b[2] - b[0]) * (b[3] - b[1]) < 0.25 * S["w"] * S["h"]  # a whole-screen card would confirm anything
    on = small and b[0] - m <= pt[0] <= b[2] + m and b[1] - m <= pt[1] <= b[3] + m
    under = [e["b"] for e in (bv.element_at(S, pt), bv.clickable_at(S, pt)) if e]
    overlaps = small and any(overlap_ratio(b, u) >= 0.5 for u in under)
    return on or overlaps or judge_q(S, pt, q, tol_frac), q, b


def overlap_ratio(a, b) -> float:
    """Intersection area over the smaller box's area."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1.0, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def judge_reply(reply: str, svg: dict, S: dict, pt, judge_q, refused, tol_frac: float = 0.05) -> dict:
    """pred True/False/None (None = unreadable answer or index not in the SVG; counted against the model)."""
    if refused(reply):
        return dict(pred=False, pred_pt=None, picked_idx=None, picked_label="", picked_box=None)
    idx = wire.parse_reply_index(reply)
    e = next((x for x in svg["els"] if x["index"] == idx), None) if idx is not None else None
    if not e:
        return dict(pred=None, pred_pt=None, picked_idx=idx, picked_label="", picked_box=None)
    pred, q, b = judge_box(S, pt, e["bounds"], (svg["w"], svg["h"]), judge_q, tol_frac)
    return dict(pred=pred, pred_pt=q, picked_idx=idx, picked_label=e.get("label", ""), picked_box=b)


def ocr_excluded(items: list, screens: dict, cases: dict, src_dir: str) -> dict:
    """Cases whose target text the SVG OCR got wrong or dropped: {case: reason}. Benchmark-only filter until
    img_to_svg's OCR is fixed. A target counts when its label is visible text on screen (XML text attribute);
    accessibility-only labels (icons) are kept, that is the icon problem the enrichment works on."""
    out = {}
    for it in items:
        if it["variant"] != "pos":
            continue
        c = cases[it["case"]]
        acc = c.get("accept")
        if not acc:
            continue
        S = screens[it["screen"]]
        svg = load_svg(it["screen"], S["img"])
        if not ocr_clean(it, S, svg, acc):
            out[it["case"]] = "misread"
            continue
        ui = json.load(open(os.path.join(src_dir, "data", it["screen"], "ui_tree.json"), encoding="utf-8"))
        flat = lambda t: re.sub(r"[\s\W_]+", "", (t or "").lower())
        visible = any(flat(e.get("text")) == flat(acc[0]) for e in ui if isinstance(e, dict))
        kx, ky = svg["w"] / S["w"], svg["h"] / S["h"]
        b = it["tgt_box"]
        tb = (b[0] * kx, b[1] * ky, b[2] * kx, b[3] * ky)
        if visible and not any(e["label"] and overlap_ratio(e["bounds"], tb) >= 0.5 for e in svg["els"]):
            out[it["case"]] = "missed"
    return out

