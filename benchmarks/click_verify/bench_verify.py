"""Click-verify benchmark: can a small VLM confirm "the tap point is on the intended element"?

Built from benchmarks/payload_grounding (real taps from ARTEMIS traces). For every case:
  pos      crop around the correct target                          -> expected YES
  wrong    crop around a different element on the same screen      -> expected NO
  changed  same tap point, but on a different screen (screen moved) -> expected NO

The model sees only a crop (default 40% of screen width, resized to 448px) with a red ring on the
tap point, plus the intended target description. Two prompts:
  yesno  answer YES / NO
  seen   say what is under the ring first, then {"match": true|false}

  uv run python benchmarks/click_verify/bench_verify.py --model qwen3-vl:2b-instruct --prompt yesno
  uv run python benchmarks/click_verify/bench_verify.py --summary
"""
import argparse, base64, glob, io, json, math, os, random, re, sys, time, urllib.request

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "payload_grounding")
RES = os.path.join(HERE, "results")
CROPS = os.path.join(HERE, "crops")


def norm(s):
    return re.sub(r"\s+", " ", (s or "").replace(" ", " ")).strip().lower()


def label(e):
    return e.get("text") or e.get("content-desc") or ""


def exact_match(lab, accept):
    lab = norm(lab)
    return bool(lab) and any(lab == norm(t) for t in accept)


def label_match(lab, accept):
    lab = norm(lab)
    return bool(lab) and any(lab == t or (len(t) > 3 and len(lab) > 3 and (t in lab or lab in t))
                             for t in map(norm, accept))


def els_of(ui):
    out = []
    for i, e in enumerate(ui):
        b = e.get("parsed_bounds")
        if not b or e.get("package") == "com.android.systemui":
            continue
        bb = (b["left"], b["top"], b["right"], b["bottom"])
        if bb[2] <= bb[0] or bb[3] <= bb[1]:
            continue
        out.append(dict(lab=label(e), b=bb, c=((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2),
                        click=e.get("clickable") == "true", i=i))
    return out


def occluded(e, els):
    """Flat trees are pre-order: descendants follow their parent and stay inside its bounds. A later
    node covering e's center that is NOT inside e's bounds is drawn on top (menu, sheet, dialog)."""
    b = e["b"]
    return any(o["i"] > e["i"] and inside(e["c"], o["b"])
               and not (b[0] <= o["b"][0] and b[1] <= o["b"][1] and o["b"][2] <= b[2] and o["b"][3] <= b[3])
               for o in els)


def inside(p, b):
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


# ------------------------------------------------------------------ dataset
DESC_CLEAR = {k: v for k, v in json.load(open(os.path.join(HERE, "desc_clear.json"), encoding="utf-8")).items()
              if not k.startswith("_")} if os.path.exists(os.path.join(HERE, "desc_clear.json")) else {}


def build_items():
    cases = [json.loads(l) for l in open(os.path.join(SRC, "cases.jsonl"), encoding="utf-8") if l.strip()]
    ov_path = os.path.join(HERE, "case_overrides.json")  # benchmark-only fixes: clearer target text, same-action labels
    overrides = json.load(open(ov_path, encoding="utf-8")) if os.path.exists(ov_path) else {}
    cases = [{**c, **overrides.get(c["id"], {})} for c in cases]
    screens = {}
    for c in cases:
        sid = c.get("screen", c["id"])
        if sid not in screens:
            d = os.path.join(SRC, "data", sid)
            screens[sid] = dict(img=os.path.join(d, "screen.jpg"), els=els_of(json.load(open(os.path.join(d, "ui_tree.json")))),
                                w=c["width"], h=c["height"], src=c.get("source", "").split("/")[0])
    sids = sorted(screens)
    items = []
    for c in cases:
        sid = c.get("screen", c["id"])
        S = screens[sid]
        W, H = S["w"], S["h"]
        if c.get("accept_box"):
            boxes = [tuple(b) for b in c["accept_box"]]
            tgt = ((boxes[0][0] + boxes[0][2]) / 2, (boxes[0][1] + boxes[0][3]) / 2)
            desc = c.get("desc") or c["instruction"]
            kind = "icon"
        else:
            ts = [e for e in S["els"] if exact_match(e["lab"], c["accept"])] or [
                e for e in S["els"] if label_match(e["lab"], c["accept"])
            ]
            if not ts:
                continue
            if c.get("near_y") is not None:
                best = min(abs(e["c"][1] - c["near_y"]) for e in ts)
                ts = [e for e in ts if abs(e["c"][1] - c["near_y"]) == best]
            t = min(ts, key=lambda e: (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]))
            boxes = [e["b"] for e in ts]
            tgt = t["c"]
            desc = c.get("desc") or f'the element labeled "{c["accept"][0]}"'
            kind = "text"
        tbox = tuple(boxes[0]) if kind == "icon" else t["b"]  # what the agent aimed at, on the decision screen
        base = dict(case=c["id"], kind=kind, desc=desc, desc_clear=DESC_CLEAR.get(c["id"]), instruction=c.get("instruction") or desc, tags=c.get("tags", []),
                    tgt_box=tbox, tgt_screen=sid)
        items.append(dict(base, id=f'{c["id"]}:pos', variant="pos", expect=True, screen=sid, pt=tgt))
        # hard negative: nearest other element whose center is clearly outside the target
        min_d = 0.06 * W
        tc = clickable_at(S, tgt)
        same_action = lambda p: tc is not None and (clickable_at(S, p) or {}).get("i") == tc["i"]
        cands = [e for e in S["els"]
                 if (e["lab"] or e["click"])
                 and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.15 * W * H
                 and not any(inside(e["c"], b) for b in boxes)
                 and not any(inside(tgt, e["b"]) for _ in [0])
                 # same label = a legit target, not a wrong tap; a non-clickable title merely containing the word is fine
                 and not exact_match(e["lab"], c.get("accept") or [])
                 and not (e["click"] and label_match(e["lab"], c.get("accept") or []))
                 and not exact_match(e["lab"], c.get("same_action") or [])
                 and math.dist(e["c"], tgt) >= min_d
                 and not occluded(e, S["els"])  # never a node hidden under a menu / sheet
                 and not same_action(e["c"])]  # a summary line inside the target's row fires the same action
        if cands:
            n = min(cands, key=lambda e: math.dist(e["c"], tgt))
            items.append(dict(base, id=f'{c["id"]}:wrong', variant="wrong", expect=False, screen=sid,
                              pt=n["c"], neg_label=n["lab"]))
        # screen changed: same relative point on a screen from another trace
        rnd = random.Random(c["id"])
        others = [s for s in sids if screens[s]["src"] != S["src"] and s != sid]
        for _ in range(10):
            o = rnd.choice(others)
            O = screens[o]
            p = (tgt[0] / W * O["w"], tgt[1] / H * O["h"])
            hit = [e for e in O["els"] if inside(p, e["b"]) and label_match(e["lab"], c.get("accept") or [])]
            if not hit:
                items.append(dict(base, id=f'{c["id"]}:changed', variant="changed", expect=False, screen=o, pt=p))
                break
    return items, screens


def full_image(item, S, width=540):
    im = Image.open(S["img"]).convert("RGB")
    k = width / im.width
    im = im.resize((width, int(im.height * k)))
    cx, cy = item["pt"][0] / S["w"] * im.width, item["pt"][1] / S["h"] * im.height
    r = 26  # wide enough that a small icon stays visible inside the ring
    ImageDraw.Draw(im).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 0, 0), width=4)
    return im


INTRO = {
    "crop": "This is a crop of an Android phone screen.",
    "full": "This is a full Android phone screenshot.",
    "both": "Image 1 is the full Android phone screenshot; image 2 is a zoomed crop around the same point.",
}


def crop_image(item, S, frac, out_px):
    im = Image.open(S["img"]).convert("RGB")
    sx, sy = im.width / S["w"], im.height / S["h"]  # ui coords -> image pixels
    px, py = item["pt"][0] * sx, item["pt"][1] * sy
    side = int(frac * im.width)
    x0 = int(min(max(px - side / 2, 0), im.width - side))
    y0 = int(min(max(py - side / 2, 0), im.height - side))
    cr = im.crop((x0, y0, x0 + side, y0 + side)).resize((out_px, out_px))
    k = out_px / side
    cx, cy = (px - x0) * k, (py - y0) * k
    r = max(24, out_px * 0.07)  # wide enough that a small icon stays visible inside the ring
    d = ImageDraw.Draw(cr)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 0, 0), width=4)
    return cr


def ground_view(item, S, view, frac, out_px, jitter=0.0):
    """Image WITHOUT the red ring for the grounding prompt, plus the mapping back to UI coordinates:
    screen_xy = (x0 + u * side_x, y0 + v * side_y) for a model point (u, v) in [0, 1]."""
    im = Image.open(S["img"]).convert("RGB")
    sx, sy = im.width / S["w"], im.height / S["h"]
    if view == "full":
        k = 540 / im.width
        return im.resize((540, int(im.height * k))), (0.0, 0.0, S["w"], S["h"])
    px, py = item["pt"][0] * sx, item["pt"][1] * sy
    side = int(frac * im.width)
    if jitter:  # move the window so the tap point is not always the image center (center-bias check)
        rnd = random.Random(item["id"])
        px += rnd.uniform(-jitter, jitter) * side
        py += rnd.uniform(-jitter, jitter) * side
    x0 = int(min(max(px - side / 2, 0), im.width - side))
    y0 = int(min(max(py - side / 2, 0), im.height - side))
    return im.crop((x0, y0, x0 + side, y0 + side)).resize((out_px, out_px)), (x0 / sx, y0 / sy, side / sx, side / sy)


def element_at(S, pt):
    """Smallest on-screen element containing the tap point (what the tap would hit)."""
    W, H = S["w"], S["h"]
    hits = [e for e in S["els"] if inside(pt, e["b"]) and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.15 * W * H]
    return min(hits, key=lambda e: (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1])) if hits else None


def parse_point(reply, img_px):
    """Qwen3-VL points are relative 0..1000; fall back to image pixels if a value exceeds 1000."""
    br = re.search(r"\[([^\[\]]+)\]", reply or "")  # numbers inside [...], not the "2" of "point_2d"
    nums = re.findall(r"-?\d+(?:\.\d+)?", br.group(1) if br else "")
    if len(nums) < 2:
        return None
    vals = [float(n) for n in nums]
    if len(vals) >= 4 and "bbox" in (reply or ""):
        x, y = (vals[0] + vals[2]) / 2, (vals[1] + vals[3]) / 2
    else:
        x, y = vals[0], vals[1]
    scale = 1000.0 if max(x, y) <= 1000 else float(img_px)
    return x / scale, y / scale


def ref_image(item, screens, pad_frac=0.02, max_side=224, min_side=64):
    """The target as the agent saw it: its box cut from the decision-time screenshot."""
    S = screens[item["tgt_screen"]]
    im = Image.open(S["img"]).convert("RGB")
    sx, sy = im.width / S["w"], im.height / S["h"]
    p = pad_frac * S["w"]
    b = item["tgt_box"]
    box = (max(0, (b[0] - p) * sx), max(0, (b[1] - p) * sy), min(im.width, (b[2] + p) * sx), min(im.height, (b[3] + p) * sy))
    cr = im.crop(tuple(int(v) for v in box))
    k = min(max_side / max(cr.size), max(1.0, min_side / min(cr.size)))
    return cr.resize((max(1, int(cr.width * k)), max(1, int(cr.height * k))))


def clickable_at(S, pt, margin=0.0):
    """The clickable node a tap at pt would trigger: the topmost (last in pre-order) clickable containing pt
    (bounds grown by margin px). Full-screen containers are skipped. Two points with the same clickable_at fire
    the same action (a bottom-nav tab = icon + label, a settings row = title + summary)."""
    W, H = S["w"], S["h"]
    m = margin
    hits = [e for e in S["els"] if e["click"]
            and e["b"][0] - m <= pt[0] <= e["b"][2] + m and e["b"][1] - m <= pt[1] <= e["b"][3] + m
            and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.25 * W * H]
    return max(hits, key=lambda e: e["i"]) if hits else None


def judge_q(S, pt, q, tol_frac=0.05):
    """Tap at pt is confirmed by the model point q (screen coords) when q lands on the element under the tap,
    hits the same clickable as the tap, or is within tol of it."""
    e = element_at(S, pt)
    m = 0.01 * S["w"]
    on_el = bool(e) and e["b"][0] - m <= q[0] <= e["b"][2] + m and e["b"][1] - m <= q[1] <= e["b"][3] + m
    c = clickable_at(S, pt)
    # the model point may sit a pixel off a small button inside a clickable card: look with the same 1% margin,
    # so the button (topmost) wins over the card around it
    same_click = c is not None and (clickable_at(S, q, m) or {}).get("i") == c["i"]
    return on_el or same_click or math.dist(q, pt) <= tol_frac * S["w"]


def judge_point(uv, mapping, S, pt, tol_frac=0.05):
    if uv is None:
        return None, None
    x0, y0, w, h = mapping
    q = (x0 + uv[0] * w, y0 + uv[1] * h)
    return judge_q(S, pt, q, tol_frac), q



def block_reason(r, it, S):
    """Why a 'wrong' tap was blocked. Well-founded: 'target' = the model found the real target (so it knows the
    tap is off); 'not_in_view' = it said "not here" and the target is indeed outside the crop it got.
    By luck: 'refused' = "not here" although the target is in what it got; 'elsewhere' = it pointed at some other
    element. The lucky ones would block the correct tap just the same.
    None for anything that is not a blocked 'wrong' sample."""
    if it.get("variant") != "wrong" or r.get("pred") is not False:
        return None
    b = it["tgt_box"]
    m = 0.01 * S["w"]
    if refused(r.get("reply")):
        if r.get("view") == "crop" and not r.get("jitter"):  # the crop window is centred on the (wrong) tap point
            side = r.get("frac", 0.4) * S["w"]
            x0 = min(max(it["pt"][0] - side / 2, 0), S["w"] - side)
            y0 = min(max(it["pt"][1] - side / 2, 0), S["h"] - side)
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if not (x0 <= cx <= x0 + side and y0 <= cy <= y0 + side):
                return "not_in_view"  # the target really is not in the image it got: a well-founded "not here"
        return "refused"
    if r.get("picked_box"):  # --input svg: the picked element box
        pb = r["picked_box"]
        ix = max(0, min(pb[2], b[2]) - max(pb[0], b[0])) * max(0, min(pb[3], b[3]) - max(pb[1], b[1]))
        small = min((pb[2] - pb[0]) * (pb[3] - pb[1]), (b[2] - b[0]) * (b[3] - b[1]))
        if small > 0 and ix / small >= 0.5:
            return "target"
    q = r.get("pred_pt")
    if not q:
        return "elsewhere"
    on = b[0] - m <= q[0] <= b[2] + m and b[1] - m <= q[1] <= b[3] + m
    c = clickable_at(S, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
    same = c is not None and (clickable_at(S, q, m) or {}).get("i") == c["i"]
    return "target" if on or same else "elsewhere"

PROMPTS = {
    "yesno": ("{intro} A red circle marks the exact point an automation agent "
              "is about to tap.\nThe agent wants to tap: {desc}\n"
              "Is the red circle on that element? Answer with exactly one word: YES or NO."),
    "seen": ("{intro} A red circle marks the exact point an automation agent "
             "is about to tap.\nThe agent wants to tap: {desc}\n"
             "First describe in a few words the UI element under the red circle, then decide if it is the element "
             "the agent wants. Reply only JSON: {{\"under_circle\": \"...\", \"match\": true or false}}"),
    # no ring: the model only has to find the target; the code decides if it is where we will tap
    # same, but the model may say the target is not there (it otherwise always returns some point)
    "ground_null": ("{intro}\nFind this UI element: {desc}\n"
                    "If it is visible, reply only JSON with its center point: {{\"point_2d\": [x, y]}}\n"
                    "If it is NOT in the image, reply only: {{\"point_2d\": null}}"),
    # visual exemplar instead of words: image 1 = the target cut from the decision-time screenshot
    "ground_ref": ("Image 1 is a UI element cut from an earlier screenshot of an Android phone. "
                   "Image 2 is a crop of the phone screen now.\nFind the same element in image 2.\n"
                   "If it is there, reply only JSON with its center point in image 2: {{\"point_2d\": [x, y]}}\n"
                   "If it is not in image 2, reply only: {{\"point_2d\": null}}"),
    "ground": ("{intro}\nFind this UI element: {desc}\n"
               "Reply only JSON with its center point: {{\"point_2d\": [x, y]}}"),
    # official grounding prompts of GUI-specialist 2B models (both answer in 0..1000 coordinates and may refuse)
    # UI-Venus-1.5: inclusionAI/UI-Venus@UI-Venus-1.5 models/grounding/ui_venus1_5_gd.py (refusal -> [-1,-1])
    "ground_venus": ("Output the center point of the position corresponding to the following instruction: \n{desc}. \n\n"
                     "The output should just be the coordinates of a point, in the format [x,y]. Additionally, if the "
                     "task is infeasible (e.g., the task is not related to the image), the output should be [-1,-1]."),
    # GUI-Owl-1.5: X-PLUG/MobileAgent Mobile-Agent-v3.5/grounding_and_kb/eval_grounding_benchmarks.py
    # (system prompt below; user turn = the bare instruction; refusal -> terminate/failure)
    "ground_owl": "{desc}",
}

SYSTEMS = {
    "ground_owl": (
        '# Tools\n\nYou may call one or more functions to assist with the user query.\n\nYou are provided with function '
        'signatures within <tools></tools> XML tags:\n<tools>\n{"type": "function", "function": {"name": "computer_use", '
        '"description": "Use a mouse to interact with a computer.\\n* The screen\'s resolution is 1000x1000.\\n* Make sure '
        'to click any buttons, links, icons, etc with the cursor tip in the center of the element. Don\'t click boxes on '
        'their edges unless asked.\\n* don\'t use any other computer use tool like type, key, scroll, left_click_drag and '
        'so on.\\n* you can only use the left_click and mouse_move action to interact with the computer. if you can\'t '
        'find the element, you should terminate the task and report the failure.", "parameters": {"properties": '
        '{"action": {"description": "The action to perform. The available actions are:\\n* `mouse_move`: Move the cursor '
        'to a specified (x, y) pixel coordinate on the screen.\\n* `left_click`: Click the left mouse button with '
        'coordinate (x, y) pixel coordinate on the screen.", "enum": ["mouse_move", "left_click"], "type": "string"}, '
        '"coordinate": {"description": "(x, y): The x (pixels from the left edge) and y (pixels from the top edge) '
        'coordinates to move the mouse to. Required only by `action=mouse_move` and `action=left_click`.", "type": '
        '"array"}}, "required": ["action"], "type": "object"}}}\n</tools>\n\nFor each function call, return a json object '
        'with function name and arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n{"name": '
        '<function-name>, "arguments": <args-json-object>}\n</tool_call>\n'
        '\nAdditionally, if you think the task is infeasible (e.g., the task is not related to the image), return '
        '<tool_call>\n{"name": "computer_use", "arguments": {"action": "terminate", "status": "failure"}}\n</tool_call>'),
}


def refused(reply):
    """The model says the target is not in the image (ground_null / UI-Venus [-1,-1] / GUI-Owl terminate)."""
    r = reply or ""
    return bool(re.search(r"\bnull\b|\[\s*-1\s*,\s*-1\s*\]|\"terminate\"", r))


def parse(prompt, reply):
    r = (reply or "").strip()
    if prompt == "yesno":
        m = re.search(r"\b(yes|no)\b", r, re.I)
        return None if not m else m.group(1).lower() == "yes"
    m = re.search(r'"match"\s*:\s*(true|false)', r, re.I)
    return None if not m else m.group(1).lower() == "true"


def b64(im):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def call(url, model, prompt, imgs, max_out, system=None):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt, "images": imgs}]
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": msgs,
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": max_out}}
    t = time.time()
    req = urllib.request.Request(f"{url}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=300))
    return dict(reply=r["message"]["content"], wall=time.time() - t, in_tok=r.get("prompt_eval_count", 0),
                prefill=r.get("prompt_eval_duration", 0) / 1e9, gen=r.get("eval_duration", 0) / 1e9,
                load=r.get("load_duration", 0) / 1e9)


def mem_available_gb():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable"):
            return int(line.split()[1]) / 1024 / 1024
    return 99.0


def unload(url, model):
    body = json.dumps({"model": model, "keep_alive": 0}).encode()
    urllib.request.urlopen(urllib.request.Request(f"{url}/api/generate", body, {"Content-Type": "application/json"}), timeout=60).read()


def run_svg(a):
    """--input svg: text-only verifier on the wireframe SVG of the tap-time screen (see svg_input.py)."""
    import svg_input
    items, screens = build_items()
    enrich = tuple(x for x in a.svg_enrich.split(",") if x)
    if a.ocr_clean:
        cases = {c["id"]: c for c in (json.loads(l) for l in open(os.path.join(SRC, "cases.jsonl"), encoding="utf-8") if l.strip())}
        ov_path = os.path.join(HERE, "case_overrides.json")
        ov = json.load(open(ov_path, encoding="utf-8")) if os.path.exists(ov_path) else {}
        cases = {k: {**c, **ov.get(k, {})} for k, c in cases.items()}
        excl = svg_input.ocr_excluded(items, screens, cases, SRC)
        json.dump(excl, open(os.path.join(HERE, "svg_ocr_excluded.json"), "w"), indent=1)
        items = [it for it in items if it["case"] not in excl]
        print(f"OCR filter: dropped {len(excl)} cases {sorted(excl)}", flush=True)
    if a.extra:  # harder set: off-centre right taps, wrong taps next to the target, same-app screen changes
        import extra_items
        items = extra_items.build_extra_items(items, screens)
    if a.limit:
        items = items[: a.limit]
    os.makedirs(RES, exist_ok=True)
    tag = (f"{a.model.replace(':', '_').replace('/', '_')}__svg_{a.svg_mode}"
           + (f"__e-{'-'.join(enrich)}" if enrich else "") + ({"yesno": "__yesno", "card": "__card__h3" + ("__fs" if a.fewshot else "") + ("__ctx" if a.context else ""), "snippet": "__snip", "element": "__elem__h3", "box": "__box__h3"}.get(a.svg_ask, "")) + ("__pre" if a.precheck else "")
           + ("__ocr" if a.ocr_clean else "") + "__v2" + {"instruction": "__instr", "clear": "__clear"}.get(a.desc, "")
           + ("__x" if a.extra else ""))
    path = os.path.join(RES, tag + ".jsonl")
    done = {json.loads(l)["id"] for l in open(path)} if os.path.exists(path) else set()
    todo = [it for it in items if it["id"] not in done]
    print(f"{len(items)} items, {len(todo)} to run -> {path}", flush=True)
    remote = not a.url.startswith(("http://127.0.0.1:11434", "http://localhost:11434"))
    with open(path, "a") as f:
        for i, it in enumerate(todo):
            S = screens[it["screen"]]
            svg = svg_input.load_svg(it["screen"], S["img"], enrich)
            desc = it["instruction"] if a.desc == "instruction" else it.get("desc_clear") or it["desc"] if a.desc == "clear" else it["desc"]
            if a.svg_ask == "yesno":
                prompt, hit = svg_input.build_yesno_prompt(svg, a.svg_mode, S, it["pt"], desc)
            elif a.svg_ask == "card":
                prompt, hit = svg_input.build_card_prompt(svg, a.svg_mode, S, it["pt"], desc, fewshot=a.fewshot, context=a.context)
            elif a.svg_ask == "element":
                prompt, hit = svg_input.build_element_prompt(svg, a.svg_mode, S, it["pt"], desc)
            elif a.svg_ask == "box":
                prompt, hit = svg_input.build_box_prompt(svg, a.svg_mode, S, it["pt"], desc)
            elif a.svg_ask == "snippet":
                prompt, hit = svg_input.build_snippet_prompt(svg, a.svg_mode, S, it["pt"], desc)
            else:
                prompt = svg_input.build_prompt(svg[a.svg_mode], desc, enrich)
            if not remote and a.min_ram and mem_available_gb() < a.min_ram:
                print(f"  RAM {mem_available_gb():.1f}GB < {a.min_ram}GB -> unload model", flush=True)
                unload(a.url, a.model)
                time.sleep(3)
            verdict, why = (svg_input.precheck(svg, a.svg_mode, hit, desc) if a.precheck and a.svg_ask in ("card", "snippet", "element", "box")
                            else (None, ""))
            if verdict is not None:  # decided by code, no model call
                r = dict(reply=f"precheck:{why}", wall=0.0, in_tok=0, prefill=0.0, gen=0.0, load=0.0)
            else:
                r = svg_input.call(a.url, a.model, prompt, num_ctx=a.num_ctx, system=a.svg_ask not in ("card", "snippet", "element", "box"))
            if a.svg_ask in ("yesno", "card", "snippet", "element", "box"):
                j = dict(pred=verdict if verdict is not None else svg_input.parse_match(r["reply"]), pred_pt=None, hit_idx=hit["index"] if hit else None,
                         hit_label=(hit or {}).get("label", ""), picked_box=None,
                         hit_box=[v * S["w"] / svg["w"] if k % 2 == 0 else v * S["h"] / svg["h"]
                                  for k, v in enumerate(hit["bounds"])] if hit else None)
            else:
                j = svg_input.judge_reply(r["reply"], svg, S, it["pt"], judge_q, refused, a.tol)
            rec = dict(id=it["id"], case=it["case"], variant=it["variant"], kind=it["kind"], expect=it["expect"],
                       pred=j["pred"], ok=j["pred"] == it["expect"], model=a.model, prompt=f"svg_{a.svg_mode}",
                       svg_enrich=list(enrich), svg_ask=a.svg_ask,
                       input="svg", desc_mode=a.desc, tol=a.tol, pt=it["pt"], svg_bytes=len(svg[a.svg_mode]),
                       **{k: v for k, v in j.items() if k != "pred"}, **r)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} {it['id']} -> {r['reply'][:40]!r} {r['wall']:.2f}s tok={r['in_tok']}", flush=True)
            time.sleep(a.pause)


def run(a):
    if a.input == "svg":
        return run_svg(a)
    items, screens = build_items()
    if a.limit:
        items = items[: a.limit]
    os.makedirs(RES, exist_ok=True)
    os.makedirs(CROPS, exist_ok=True)
    tag = f"{a.model.replace(':', '_').replace('/', '_')}__{a.prompt}__f{int(a.frac * 100)}"
    tag += f"__{a.view}__v2" + (f"__j{int(a.jitter * 100)}" if a.jitter else "") + {"instruction": "__instr", "clear": "__clear"}.get(a.desc, "")  # v2: ring r=0.07, wrong taps never on nodes hidden under a menu/sheet
    path = os.path.join(RES, tag + ".jsonl")
    done = {json.loads(l)["id"] for l in open(path)} if os.path.exists(path) else set()
    todo = [it for it in items if it["id"] not in done]
    print(f"{len(items)} items, {len(todo)} to run -> {path}", flush=True)
    with open(path, "a") as f:
        for i, it in enumerate(todo):
            cr = crop_image(it, screens[it["screen"]], a.frac, a.px)
            cp = os.path.join(CROPS, f'{it["id"].replace(":", "_")}_f{int(a.frac * 100)}_v2.jpg')
            if not os.path.exists(cp):
                cr.save(cp, quality=85)
            if a.prompt.startswith("ground"):
                gim, mapping = ground_view(it, screens[it["screen"]], a.view, a.frac, a.px, a.jitter)
                desc = it["instruction"] if a.desc == "instruction" else it.get("desc_clear") or it["desc"] if a.desc == "clear" else it["desc"]
                desc = desc.rstrip(".") if a.prompt == "ground_venus" else desc
                prompt = PROMPTS[a.prompt].format(desc=desc, intro=INTRO[a.view])
                imgs = [ref_image(it, screens), gim] if a.prompt == "ground_ref" else [gim]
                if a.min_ram and mem_available_gb() < a.min_ram:
                    print(f"  RAM {mem_available_gb():.1f}GB < {a.min_ram}GB -> unload model", flush=True)
                    unload(a.url, a.model)
                    time.sleep(3)
                r = call(a.url, a.model, prompt, [b64(x) for x in imgs], 80 if a.prompt == "ground_owl" else 40,
                         system=SYSTEMS.get(a.prompt))
                if refused(r["reply"]):
                    pred, q = False, None  # model says the target is not there -> block
                else:
                    pred, q = judge_point(parse_point(r["reply"], gim.width), mapping, screens[it["screen"]], it["pt"], a.tol)
                rec = dict(id=it["id"], case=it["case"], variant=it["variant"], kind=it["kind"], expect=it["expect"],
                           pred=pred, ok=pred == it["expect"], model=a.model, prompt=a.prompt, frac=a.frac, view=a.view,
                           tol=a.tol, pt=it["pt"], pred_pt=q, **r)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                if i % 20 == 0:
                    print(f"  {i}/{len(todo)} {it['id']} -> {r['reply'][:60]!r} {r['wall']:.2f}s", flush=True)
                time.sleep(a.pause)
                continue
            full = full_image(it, screens[it["screen"]]) if a.view != "crop" else None
            imgs = {"crop": [cr], "full": [full], "both": [full, cr]}[a.view]
            prompt = PROMPTS[a.prompt].format(desc=it["desc"], intro=INTRO[a.view])
            if a.min_ram and mem_available_gb() < a.min_ram:  # llama-server RSS grows per image request
                print(f"  RAM {mem_available_gb():.1f}GB < {a.min_ram}GB -> unload model", flush=True)
                unload(a.url, a.model)
                time.sleep(3)
            r = call(a.url, a.model, prompt, [b64(x) for x in imgs], 8 if a.prompt == "yesno" else 60)
            pred = parse(a.prompt, r["reply"])
            rec = dict(id=it["id"], case=it["case"], variant=it["variant"], kind=it["kind"], expect=it["expect"],
                       pred=pred, ok=pred == it["expect"], model=a.model, prompt=a.prompt, frac=a.frac, view=a.view, **r)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} {it['id']} -> {r['reply'][:60]!r} {r['wall']:.2f}s", flush=True)
            time.sleep(a.pause)


def rescore():
    """Re-judge saved runs after a scoring/dataset fix, without calling any model:
    drop rows whose sample changed (tap point differs from the current build -> rerun them with the
    original command, it resumes), and recompute pred/ok of point-based prompts from the saved pred_pt."""
    items, screens = build_items()
    cur = {it["id"]: it for it in items}
    for p in sorted(glob.glob(os.path.join(RES, "*__v2*.jsonl"))):
        rs = [json.loads(l) for l in open(p) if l.strip()]
        if not rs or "expect" not in rs[0] or "pt" not in rs[0]:
            continue
        keep, dropped, flipped = [], 0, 0
        for r in rs:
            it = cur.get(r["id"])
            if it is None or [round(v, 3) for v in r["pt"]] != [round(v, 3) for v in it["pt"]]:
                dropped += 1
                continue
            if r.get("svg_ask") in ("yesno", "card", "snippet", "element"):
                pass  # the model's own yes/no: nothing to re-judge
            elif r["prompt"].startswith("svg"):
                import svg_input
                S = screens[it["screen"]]
                if refused(r.get("reply")):
                    pred = False
                elif r.get("picked_box"):  # saved in screen coords
                    pred, _, _ = svg_input.judge_box(S, it["pt"], r["picked_box"], (S["w"], S["h"]), judge_q, r.get("tol", 0.05))
                else:
                    pred = None
                flipped += pred != r["pred"]
                r["pred"], r["ok"] = pred, pred == r["expect"]
            elif r["prompt"].startswith("ground"):
                if refused(r.get("reply")):
                    pred = False
                elif r.get("pred_pt"):
                    pred = judge_q(screens[it["screen"]], it["pt"], r["pred_pt"], r.get("tol", 0.05))
                else:
                    pred = None
                flipped += pred != r["pred"]
                r["pred"], r["ok"] = pred, pred == r["expect"]
            keep.append(r)
        with open(p, "w") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in keep)
        print(f"{os.path.basename(p)}: dropped {dropped} stale rows, re-judged {flipped} changed verdicts")


def summary():
    for p in sorted(glob.glob(os.path.join(RES, "*.jsonl"))):
        rs = [json.loads(l) for l in open(p)]
        if not rs or "expect" not in rs[0] or "wall" not in rs[0]:
            continue
        def acc(sel):
            s = [r for r in rs if sel(r)]
            return f"{sum(r['ok'] for r in s)}/{len(s)}" if s else "-"
        pos = [r for r in rs if r["expect"]]
        neg = [r for r in rs if not r["expect"]]
        miss_block = sum(r["pred"] is not False for r in neg)  # wrong tap let through (incl. unparsable)
        false_block = sum(r["pred"] is not True for r in pos)
        walls = sorted(r["wall"] for r in rs)
        print(f"\n{os.path.basename(p)}  n={len(rs)}  acc={sum(r['ok'] for r in rs)/len(rs):.1%}  "
              f"median {walls[len(walls)//2]:.2f}s  p90 {walls[int(len(walls)*.9)]:.2f}s  "
              f"in_tok~{sorted(r['in_tok'] for r in rs)[len(rs)//2]}")
        print(f"  let-through wrong tap: {miss_block}/{len(neg)} ({miss_block/max(1,len(neg)):.1%})   "
              f"blocked correct tap: {false_block}/{len(pos)} ({false_block/max(1,len(pos)):.1%})")
        for v in ("pos", "wrong", "changed"):
            print(f"  {v:8s} text {acc(lambda r: r['variant']==v and r['kind']=='text'):>8s}   "
                  f"icon {acc(lambda r: r['variant']==v and r['kind']=='icon'):>8s}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3-vl:2b-instruct")
    ap.add_argument("--prompt", choices=list(PROMPTS), default="yesno")
    ap.add_argument("--frac", type=float, default=0.4, help="crop side as fraction of screen width")
    ap.add_argument("--view", choices=["crop", "full", "both"], default="crop")
    ap.add_argument("--px", type=int, default=448)
    ap.add_argument("--jitter", type=float, default=0.0, help="ground: shift the crop window by up to this fraction of its side")
    ap.add_argument("--tol", type=float, default=0.05, help="ground: max distance to the tap point, fraction of screen width")
    ap.add_argument("--input", choices=["image", "svg"], default="image",
                    help="svg: send the img_to_svg wireframe as text (no image); the model picks a data-i (svg_input.py)")
    ap.add_argument("--svg-mode", choices=["trim", "full"], default="trim", help="--input svg: wire_trim or wire_full SVG")
    ap.add_argument("--svg-enrich", default="", help="--input svg: comma list of steps: group,shape,role (svg_enrich), icon (Material glyph match on the image)")
    ap.add_argument("--context", action="store_true", help="--svg-ask card: add same-row texts / bottom-nav position")
    ap.add_argument("--fewshot", action="store_true", help="--svg-ask card: prepend 5 generic worked examples")
    ap.add_argument("--extra", action="store_true",
                    help="--input svg: run the harder extra set (extra_items.py) instead of the base set")
    ap.add_argument("--precheck", action="store_true",
                    help="--svg-ask card: decide by code first (tapped text = wanted text, wanted text shown elsewhere, icon shape conflict)")
    ap.add_argument("--svg-ask", choices=["pick", "yesno", "card", "snippet", "element", "box"], default="pick",
                    help="--input svg: pick = which data-i is the target; yesno = code finds the element under the tap, model says match or not")
    ap.add_argument("--ocr-clean", action="store_true", help="--input svg: drop cases whose target text the SVG OCR misread")
    ap.add_argument("--num-ctx", type=int, default=8192, help="--input svg: context window (SVG prompts are ~3k tokens)")
    ap.add_argument("--desc", choices=["label", "instruction", "clear"], default="label",
                    help="target text sent to the model: 'the element labeled X' (icons: the instruction) or the case instruction")
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--pause", type=float, default=0.3)
    ap.add_argument("--min-ram", type=float, default=2.5, help="unload the model when MemAvailable drops below this (GB)")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--rescore", action="store_true", help="re-judge saved results after a scoring fix (no model calls)")
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()
    if a.summary:
        summary()
    elif a.rescore:
        rescore()
    elif a.build_only:
        items, screens = build_items()
        from collections import Counter
        print(len(items), Counter((i["variant"], i["kind"]) for i in items))
        os.makedirs(CROPS, exist_ok=True)
        for it in items[:: max(1, len(items) // 12)]:
            crop_image(it, screens[it["screen"]], a.frac, a.px).save(os.path.join(CROPS, "preview_" + it["id"].replace(":", "_") + ".jpg"))
    else:
        run(a)
