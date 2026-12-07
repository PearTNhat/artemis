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


def label_match(lab, accept):
    lab = norm(lab)
    return bool(lab) and any(lab == t or (len(t) > 3 and len(lab) > 3 and (t in lab or lab in t))
                             for t in map(norm, accept))


def els_of(ui):
    out = []
    for e in ui:
        b = e.get("parsed_bounds")
        if not b or e.get("package") == "com.android.systemui":
            continue
        bb = (b["left"], b["top"], b["right"], b["bottom"])
        if bb[2] <= bb[0] or bb[3] <= bb[1]:
            continue
        out.append(dict(lab=label(e), b=bb, c=((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2),
                        click=e.get("clickable") == "true"))
    return out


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
            ts = [e for e in S["els"] if label_match(e["lab"], c["accept"])]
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
                 and math.dist(e["c"], tgt) >= min_d]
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
    r = max(14, out_px * 0.045)
    d = ImageDraw.Draw(cr)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 0, 0), width=4)
    return cr


PROMPTS = {
    "yesno": ("This is a crop of an Android phone screen. A red circle marks the exact point an automation agent "
              "is about to tap.\nThe agent wants to tap: {desc}\n"
              "Is the red circle on that element? Answer with exactly one word: YES or NO."),
    "seen": ("This is a crop of an Android phone screen. A red circle marks the exact point an automation agent "
             "is about to tap.\nThe agent wants to tap: {desc}\n"
             "First describe in a few words the UI element under the red circle, then decide if it is the element "
             "the agent wants. Reply only JSON: {{\"under_circle\": \"...\", \"match\": true or false}}"),
}


def parse(prompt, reply):
    r = (reply or "").strip()
    if prompt == "yesno":
        m = re.search(r"\b(yes|no)\b", r, re.I)
        return None if not m else m.group(1).lower() == "yes"
    m = re.search(r'"match"\s*:\s*(true|false)', r, re.I)
    return None if not m else m.group(1).lower() == "true"


def call(url, model, prompt, img_b64, max_out):
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": [{"role": "user", "content": prompt, "images": [img_b64]}],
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
    path = os.path.join(RES, tag + ".jsonl")
    done = {json.loads(l)["id"] for l in open(path)} if os.path.exists(path) else set()
    todo = [it for it in items if it["id"] not in done]
    print(f"{len(items)} items, {len(todo)} to run -> {path}", flush=True)
    with open(path, "a") as f:
        for i, it in enumerate(todo):
            cr = crop_image(it, screens[it["screen"]], a.frac, a.px)
            cp = os.path.join(CROPS, f'{it["id"].replace(":", "_")}_f{int(a.frac * 100)}.jpg')
            if not os.path.exists(cp):
                cr.save(cp, quality=85)
            buf = io.BytesIO()
            cr.save(buf, "JPEG", quality=85)
            prompt = PROMPTS[a.prompt].format(desc=it["desc"])
            if a.min_ram and mem_available_gb() < a.min_ram:  # llama-server RSS grows per image request
                print(f"  RAM {mem_available_gb():.1f}GB < {a.min_ram}GB -> unload model", flush=True)
                unload(a.url, a.model)
                time.sleep(3)
            r = call(a.url, a.model, prompt, base64.b64encode(buf.getvalue()).decode(), 8 if a.prompt == "yesno" else 60)
            pred = parse(a.prompt, r["reply"])
            rec = dict(id=it["id"], case=it["case"], variant=it["variant"], kind=it["kind"], expect=it["expect"],
                       pred=pred, ok=pred == it["expect"], model=a.model, prompt=a.prompt, frac=a.frac, **r)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} {it['id']} -> {r['reply'][:60]!r} {r['wall']:.2f}s", flush=True)
            time.sleep(a.pause)


def summary():
    for p in sorted(glob.glob(os.path.join(RES, "*.jsonl"))):
        rs = [json.loads(l) for l in open(p)]
        if not rs:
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
    ap.add_argument("--px", type=int, default=448)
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
