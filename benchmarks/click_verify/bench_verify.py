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
def build_items():
    cases = [json.loads(l) for l in open(os.path.join(SRC, "cases.jsonl"), encoding="utf-8") if l.strip()]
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
            desc = c["instruction"]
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
            desc = f'the element labeled "{c["accept"][0]}"'
            kind = "text"
        base = dict(case=c["id"], kind=kind, desc=desc, tags=c.get("tags", []))
        items.append(dict(base, id=f'{c["id"]}:pos', variant="pos", expect=True, screen=sid, pt=tgt))
        # hard negative: nearest other element whose center is clearly outside the target
        min_d = 0.06 * W
        cands = [e for e in S["els"]
                 if (e["lab"] or e["click"])
                 and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.15 * W * H
                 and not any(inside(e["c"], b) for b in boxes)
                 and not any(inside(tgt, e["b"]) for _ in [0])
                 and not label_match(e["lab"], c.get("accept") or [])
                 and math.dist(e["c"], tgt) >= min_d
                 and not occluded(e, S["els"])]  # never a node hidden under a menu / sheet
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


def judge_point(uv, mapping, S, pt, tol_frac=0.05):
    """Tap is confirmed when the model's point lands on the element under the tap, or within tol of it."""
    if uv is None:
        return None, None
    x0, y0, w, h = mapping
    q = (x0 + uv[0] * w, y0 + uv[1] * h)
    e = element_at(S, pt)
    m = 0.01 * S["w"]
    on_el = bool(e) and e["b"][0] - m <= q[0] <= e["b"][2] + m and e["b"][1] - m <= q[1] <= e["b"][3] + m
    return on_el or math.dist(q, pt) <= tol_frac * S["w"], q


PROMPTS = {
    "yesno": ("{intro} A red circle marks the exact point an automation agent "
              "is about to tap.\nThe agent wants to tap: {desc}\n"
              "Is the red circle on that element? Answer with exactly one word: YES or NO."),
    "seen": ("{intro} A red circle marks the exact point an automation agent "
             "is about to tap.\nThe agent wants to tap: {desc}\n"
             "First describe in a few words the UI element under the red circle, then decide if it is the element "
             "the agent wants. Reply only JSON: {{\"under_circle\": \"...\", \"match\": true or false}}"),
    # no ring: the model only has to find the target; the code decides if it is where we will tap
    "ground": ("{intro}\nFind this UI element: {desc}\n"
               "Reply only JSON with its center point: {{\"point_2d\": [x, y]}}"),
}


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


def call(url, model, prompt, imgs, max_out):
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": [{"role": "user", "content": prompt, "images": imgs}],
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


def run(a):
    items, screens = build_items()
    if a.limit:
        items = items[: a.limit]
    os.makedirs(RES, exist_ok=True)
    os.makedirs(CROPS, exist_ok=True)
    tag = f"{a.model.replace(':', '_').replace('/', '_')}__{a.prompt}__f{int(a.frac * 100)}"
    tag += f"__{a.view}__v2" + (f"__j{int(a.jitter * 100)}" if a.jitter else "")  # v2: ring r=0.07, wrong taps never on nodes hidden under a menu/sheet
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
            if a.prompt == "ground":
                gim, mapping = ground_view(it, screens[it["screen"]], a.view, a.frac, a.px, a.jitter)
                prompt = PROMPTS["ground"].format(desc=it["desc"], intro=INTRO[a.view])
                if a.min_ram and mem_available_gb() < a.min_ram:
                    print(f"  RAM {mem_available_gb():.1f}GB < {a.min_ram}GB -> unload model", flush=True)
                    unload(a.url, a.model)
                    time.sleep(3)
                r = call(a.url, a.model, prompt, [b64(gim)], 40)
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
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--pause", type=float, default=0.3)
    ap.add_argument("--min-ram", type=float, default=2.5, help="unload the model when MemAvailable drops below this (GB)")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()
    if a.summary:
        summary()
    elif a.build_only:
        items, screens = build_items()
        from collections import Counter
        print(len(items), Counter((i["variant"], i["kind"]) for i in items))
        os.makedirs(CROPS, exist_ok=True)
        for it in items[:: max(1, len(items) // 12)]:
            crop_image(it, screens[it["screen"]], a.frac, a.px).save(os.path.join(CROPS, "preview_" + it["id"].replace(":", "_") + ".jpg"))
    else:
        run(a)
