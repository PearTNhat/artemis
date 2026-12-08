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
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG2SVG = HERE.parent / "img_to_svg"
CACHE = HERE / "svg"
sys.path.insert(0, str(IMG2SVG))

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
    if not (path and path.exists()):
        path = CACHE / sid / "screen_wire.svg"
        source = "click_verify/svg (generated)"
        if not path.exists():
            from img_to_svg import convert  # heavy: OCR + OpenCV, only for screens not converted yet
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(convert(Path(jpg_path).read_bytes())["svg_wire"], encoding="utf-8")  # same call as img_to_svg/make_report.py
    full = path.read_text(encoding="utf-8")
    steps = tuple(x for x in enrich if x != "icon")
    if steps:
        full = svg_enrich.enrich(full, steps)
    (w, h), els = wire.parse_wire_svg(full)
    _store[key] = dict(full=full, trim=wire.trim_wire_svg(full), els=els, w=w, h=h, source=source, path=str(path),
                       enrich=tuple(enrich))
    if "icon" in enrich:
        _store[key]["icon_names"] = name_icons(_store[key], jpg_path)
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


def legend(enrich=()) -> str:
    extra = svg_enrich.legend(enrich)
    return wire.WIRE_LEGEND + ("\n" + extra if extra else "")


def build_prompt(svg: str, desc: str, enrich=()) -> str:
    return PROMPT.format(legend=legend(enrich), svg=svg, desc=desc)


def hit_element(svg: dict, S: dict, pt) -> dict | None:
    """The numbered SVG element the tap would hit.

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
    grown = [e for e in svg["els"] if small(e)
             and abs(x - e["center"][0]) <= max(t, e["bounds"][2] - e["bounds"][0]) / 2
             and abs(y - e["center"][1]) <= max(t, e["bounds"][3] - e["bounds"][1]) / 2]
    if grown:
        return dict(min(grown, key=lambda e: (x - e["center"][0]) ** 2 + (y - e["center"][1]) ** 2), grown=True)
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


def build_card_prompt(svg: dict, mode: str, S: dict, pt, desc: str) -> tuple[str, dict | None]:
    """Yes/no on one plain-English line for the element under the tap, no raw SVG and no system prompt (2B models
    answer 'false' to almost everything when given the SVG system prompt plus a JSON reply format)."""
    e = hit_element(svg, S, pt)
    if e is None:
        card = "nothing (an empty area of the screen)"
    else:
        card = ("nothing directly; nearest on the same row: " if e.get("same_row") else "") + describe(e, svg, mode)
    return CARD_PROMPT.format(desc=desc, card=card), e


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


def call(url: str, model: str, prompt: str, num_ctx: int = 8192, max_out: int = 24, system: bool = True) -> dict:
    """Text-only chat call. URLs ending in /v1 go to an OpenAI-compatible server (llama-server, vLLM)."""
    if url.rstrip("/").endswith("/v1"):
        out, _ = wire.call_openai_wire(url, wire.build_openai_body(model, prompt, no_think=True, max_out=max_out),
                                       api_key=os.environ.get("SVG_API_KEY", ""))  # key from env, never stored
        return dict(reply=out["reply"], wall=out["wall"], in_tok=out.get("in_tok", 0), prefill=out.get("prefill", 0),
                    gen=out.get("gen", 0), load=0.0)
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": ([{"role": "system", "content": wire.SYSTEM_PROMPT}] if system else []) + [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_out}}
    t = time.time()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=600))
    out = dict(reply=r["message"]["content"], wall=time.time() - t, in_tok=r.get("prompt_eval_count", 0),
               prefill=r.get("prompt_eval_duration", 0) / 1e9, gen=r.get("eval_duration", 0) / 1e9,
               load=r.get("load_duration", 0) / 1e9)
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

