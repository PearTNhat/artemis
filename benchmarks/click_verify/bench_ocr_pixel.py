"""Image-only click verification without an LLM, on the same items as bench_verify.py.

  pixel  screen changed?  64x64 grayscale diff between the screen the agent saw and the screen at tap time
         (status bar masked). Runs on every item.
  ocr    text targets only: OCR (local_ocr: RapidOCR detector + configured recognizer) on a crop around the
         tap point, take the text line nearest the tap point, fuzzy-match it with the target label.

XML is used only to build the answer key (bench_verify.build_items); the checks see pixels only.

  uv run python benchmarks/click_verify/bench_ocr_pixel.py [--limit N] [--frac 0.4] [--radius 0.08]
"""
import argparse, difflib, io, json, math, os, resource, sys, time, unicodedata

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from bench_verify import SRC, build_items, norm  # noqa: E402

RES = os.path.join(HERE, "results")


def fold(s):
    s = unicodedata.normalize("NFD", norm(s).replace("đ", "d"))
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


def text_match(ocr, target):
    a, b = fold(ocr), fold(target)
    if not a or not b:
        return False
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return True
    wa, wb = set(a.split()), set(b.split())
    if (wa <= wb or wb <= wa) and any(len(w) >= 4 for w in wa & wb):  # "alarm" vs "add alarm"
        return True
    if min(len(a), len(b)) <= 8:  # short labels ("Size M" vs "Size L"): no fuzzy
        return False
    if b in a or a in b:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


# ------------------------------------------------------------------ pixel
_thumbs = {}


def thumb(path):
    if path not in _thumbs:
        im = Image.open(path).convert("L")
        im = im.crop((0, int(im.height * 0.05), im.width, im.height))  # mask status bar (clock, icons)
        _thumbs[path] = np.asarray(im.resize((64, 64), Image.BILINEAR), dtype=np.float32)
    return _thumbs[path]


def pixel_diff(p_seen, p_now):
    return float(np.abs(thumb(p_seen) - thumb(p_now)).mean())


# ------------------------------------------------------------------ ocr
def ocr_crop(img, pt_px, frac, cfg):
    from artemis.utils.local_ocr import read_unread, recognize_screenshot

    side = int(frac * img.width)
    x0 = int(min(max(pt_px[0] - side / 2, 0), img.width - side))
    y0 = int(min(max(pt_px[1] - side / 2, 0), img.height - side))
    cr = img.crop((x0, y0, x0 + side, y0 + side))
    buf = io.BytesIO()
    cr.save(buf, "PNG")
    data = buf.getvalue()
    res = recognize_screenshot(data, [], cfg)
    read_unread(data, res, cfg)
    lines = []
    for r in res:
        xs = [p["x"] for p in r["position"]]
        ys = [p["y"] for p in r["position"]]
        lines.append(dict(text=r.get("text", ""), box=(min(xs) + x0, min(ys) + y0, max(xs) + x0, max(ys) + y0)))
    return lines


def box_dist(p, b):
    dx = max(b[0] - p[0], 0, p[0] - b[2])
    dy = max(b[1] - p[1], 0, p[1] - b[3])
    return math.hypot(dx, dy)


def main(a):
    from artemis.utils.local_ocr import local_ocr_settings

    cfg = local_ocr_settings()
    cases = {c["id"]: c for c in map(json.loads, open(os.path.join(SRC, "cases.jsonl"), encoding="utf-8")) if c}
    items, screens = build_items()
    if a.limit:
        items = items[: a.limit]
    out = []
    t_ocr = []
    for i, it in enumerate(items):
        c = cases[it["case"]]
        seen = screens[c.get("screen", c["id"])]
        now = screens[it["screen"]]
        d = pixel_diff(seen["img"], now["img"])
        rec = dict(id=it["id"], variant=it["variant"], kind=it["kind"], expect=it["expect"], pix=round(d, 2))
        if it["kind"] == "text":
            img = Image.open(now["img"]).convert("RGB")
            sx, sy = img.width / now["w"], img.height / now["h"]
            p = (it["pt"][0] * sx, it["pt"][1] * sy)
            t = time.time()
            lines = ocr_crop(img, p, a.frac, cfg)
            t_ocr.append(time.time() - t)
            r = a.radius * img.width
            near = sorted((box_dist(p, l["box"]), l["text"]) for l in lines if l["text"])
            near = [x for x in near if x[0] <= r]
            nearest = near[0][1] if near else ""
            rec.update(ocr_nearest=nearest, ocr_hit=any(text_match(nearest, t) for t in c["accept"]),
                       ocr_any=any(text_match(x[1], t) for x in near for t in c["accept"]),
                       target=c["accept"][0], ocr_s=round(t_ocr[-1], 3))
        out.append(rec)
        if i % 25 == 0:
            print(f"  {i}/{len(items)} {it['id']} pix={d:.1f} {rec.get('ocr_nearest', '')!r}", flush=True)

    os.makedirs(RES, exist_ok=True)
    with open(os.path.join(RES, "ocr_pixel.jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- pixel report
    same = sorted(r["pix"] for r in out if r["variant"] != "changed")
    chg = sorted(r["pix"] for r in out if r["variant"] == "changed")
    print(f"\nPIXEL (64x64 gray, mean abs diff 0-255)  changed n={len(chg)}: min {chg[0]:.1f}  "
          f"p10 {chg[len(chg)//10]:.1f}  median {chg[len(chg)//2]:.1f}")
    for th in (2, 4, 8):
        print(f"  threshold {th}: changed detected {sum(x > th for x in chg)}/{len(chg)}")
    print(f"  same-screen pairs here are byte-identical (diff {same[-1]:.1f}); real same-screen noise is NOT measured")

    # ---- ocr report
    tx = [r for r in out if r["kind"] == "text"]
    for key in ("ocr_hit", "ocr_any"):
        pos = [r for r in tx if r["expect"]]
        neg = [r for r in tx if not r["expect"]]
        ok = sum(r[key] == r["expect"] for r in tx)
        print(f"\nOCR rule={key}  text n={len(tx)}  acc {ok}/{len(tx)} ({ok/len(tx):.1%})")
        print(f"  blocked correct tap: {sum(not r[key] for r in pos)}/{len(pos)}   "
              f"let-through wrong tap: {sum(r[key] for r in neg)}/{len(neg)}")
        for v in ("pos", "wrong", "changed"):
            s = [r for r in tx if r["variant"] == v]
            print(f"  {v:8s} {sum(r[key] == r['expect'] for r in s)}/{len(s)}")
    ts = sorted(t_ocr)
    print(f"\nOCR time per crop: median {ts[len(ts)//2]:.2f}s  p90 {ts[int(len(ts)*.9)]:.2f}s  "
          f"(first incl. model load {t_ocr[0]:.2f}s)   peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--frac", type=float, default=0.4)
    ap.add_argument("--radius", type=float, default=0.08, help="max distance tap->text line, fraction of width")
    main(ap.parse_args())
