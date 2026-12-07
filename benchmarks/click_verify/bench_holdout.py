"""Holdout for the image-only click guard: steps from traces/replay NOT used in payload_grounding.

Rules were tuned on payload_grounding; this set was never looked at while tuning.

  map    pos   = the big model's REAL recorded tap point; label = visible text of the element it hit
         wrong = centre of the nearest other visible-text element on the same screen
         guard = bench_map_guard.guard (OCR of the whole screenshot, no XML; --dup --merge rules)
  pixel  noise = post.jpg of step N vs pre.jpg of step N+1 when their XML text is identical
                 (same screen, different capture) -> false-alarm rate of the "screen changed" check
         change = pre.jpg of step N vs post.jpg of step N when the XML text differs

  uv run python benchmarks/click_verify/bench_holdout.py [--per-session 2] [--max 200]
"""
import argparse, glob, json, math, os, random, sys, time
from collections import Counter

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.argv += ["--dup", "--merge"]
import bench_map_guard as G  # noqa: E402
from bench_verify import SRC, norm  # noqa: E402

RES = os.path.join(HERE, "results")


def flat(nodes):
    st = list(nodes or [])
    while st:
        n = st.pop()
        if isinstance(n, dict):
            st.extend(n.get("children") or [])
            yield n


def text_sig(ui):
    return tuple(sorted(norm(n.get("text")) for n in flat(ui) if n.get("text")))


def text_els(ui):
    out = []
    for n in flat(ui):
        b = n.get("parsed_bounds")
        t = (n.get("text") or "").strip()
        if not b or not t or n.get("package") == "com.android.systemui":
            continue
        bb = (b["left"], b["top"], b["right"], b["bottom"])
        if bb[2] > bb[0] and bb[3] > bb[1]:
            out.append(dict(t=t, b=bb, c=((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)))
    return out


def used_signatures():
    sigs = set()
    for d in glob.glob(os.path.join(SRC, "data", "*")):
        p = os.path.join(d, "ui_tree.json")
        if os.path.exists(p):
            sigs.add(text_sig(json.load(open(p))))
    return sigs


def thumb(path):
    im = Image.open(path).convert("L")
    im = im.crop((0, int(im.height * 0.05), im.width, im.height))
    return np.asarray(im.resize((64, 64), Image.BILINEAR), dtype=np.float32)


def build(a):
    used = used_signatures()
    items, pix_same, pix_diff = [], [], []
    by_session = {}
    for sj in sorted(glob.glob(f"{REPO}/traces/replay/data/*/step_*/step.json")):
        by_session.setdefault(os.path.dirname(os.path.dirname(sj)), []).append(os.path.dirname(sj))
    rnd = random.Random(11)
    for sess, steps in sorted(by_session.items()):
        steps.sort(key=lambda d: int(d.rsplit("_", 1)[1]) if d.rsplit("_", 1)[1].isdigit() else 0)
        metas = {}
        for d in steps:
            try:
                metas[d] = (json.load(open(f"{d}/pre_image_meta.json")).get("ui_tree") or [],
                            json.load(open(f"{d}/post_image_meta.json")).get("ui_tree") or [])
            except Exception:
                pass
        # pixel pairs
        for d0, d1 in zip(steps, steps[1:]):
            if d0 in metas and d1 in metas and os.path.exists(f"{d0}/post.jpg") and os.path.exists(f"{d1}/pre.jpg"):
                s0, s1 = text_sig(metas[d0][1]), text_sig(metas[d1][0])
                if s0 and s0 == s1:
                    pix_same.append(float(np.abs(thumb(f"{d0}/post.jpg") - thumb(f"{d1}/pre.jpg")).mean()))
        for d in steps:
            if d in metas and os.path.exists(f"{d}/pre.jpg") and os.path.exists(f"{d}/post.jpg"):
                if text_sig(metas[d][0]) and text_sig(metas[d][0]) != text_sig(metas[d][1]):
                    pix_diff.append(float(np.abs(thumb(f"{d}/pre.jpg") - thumb(f"{d}/post.jpg")).mean()))
        # tap cases
        cands = []
        for d in steps:
            if d not in metas:
                continue
            try:
                st = json.load(open(f"{d}/step.json"))
            except Exception:
                continue
            acts = st.get("action_taken") or []
            acts = [acts] if isinstance(acts, dict) else acts
            if len(acts) != 1 or acts[0].get("action") not in ("tap", "click") or not acts[0].get("coordinates"):
                continue
            ui = metas[d][0]
            if not ui or text_sig(ui) in used:
                continue
            els = text_els(ui)
            co = acts[0]["coordinates"]
            if len(co) != 2:
                continue
            w = st.get("extra_metadata", {}).get("width") or 1280
            h = st.get("extra_metadata", {}).get("height") or 2772
            if acts[0].get("coordinate_space") == "normalized":  # 0..1000
                co = (co[0] / 1000 * w, co[1] / 1000 * h)
            pt = tuple(co)
            hit = [e for e in els if e["b"][0] <= pt[0] <= e["b"][2] and e["b"][1] <= pt[1] <= e["b"][3]]
            tt = norm(acts[0].get("target_text"))
            hit = [e for e in hit if norm(e["t"]) == tt]
            if not hit:
                continue  # only taps whose target has visible text
            cands.append(dict(dir=d, pt=pt, label=hit[0]["t"], tb=hit[0]["b"], els=els, w=w, h=h))
        rnd.shuffle(cands)
        for c in cands[: a.per_session]:
            sid = os.path.basename(sess) + "/" + os.path.basename(c["dir"])
            S = dict(img=f'{c["dir"]}/pre.jpg', w=c["w"], h=c["h"])
            items.append(dict(id=sid + ":pos", variant="pos", S=S, pt=c["pt"], label=c["label"]))
            others = [e for e in c["els"] if norm(e["t"]) != norm(c["label"])
                      and not (c["tb"][0] <= e["c"][0] <= c["tb"][2] and c["tb"][1] <= e["c"][1] <= c["tb"][3])
                      and math.dist(e["c"], c["pt"]) >= 0.06 * c["w"]
                      and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.15 * c["w"] * c["h"]]
            if others:
                n = min(others, key=lambda e: math.dist(e["c"], c["pt"]))
                items.append(dict(id=sid + ":wrong", variant="wrong", S=S, pt=n["c"], label=c["label"],
                                  real=c["pt"]))
    rnd.shuffle(items)
    return items[: a.max], pix_same, pix_diff


def main(a):
    from artemis.utils.local_ocr import local_ocr_settings

    cfg = local_ocr_settings()
    t0 = time.time()
    items, same, diff = build(a)
    print(f"built {len(items)} items in {time.time() - t0:.0f}s; pixel pairs same={len(same)} changed={len(diff)}")
    out = []
    for i, it in enumerate(items):
        lines, _ = G.screen_map(it["S"], cfg)
        v, why, sug = G.guard(it["pt"], [it["label"]], lines)
        fix_ok = None
        if sug and it["variant"] == "wrong":
            fix_ok = math.dist(sug, it["real"]) < 0.08 * it["S"]["w"]
        out.append(dict(id=it["id"], variant=it["variant"], label=it["label"], verdict=v, why=why, fix_ok=fix_ok))
        if i % 40 == 0:
            print(f"  {i}/{len(items)}", flush=True)
    with open(os.path.join(RES, "holdout_map_guard.jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print("\nMAP GUARD (holdout, real taps of the big model)")
    for v in ("pos", "wrong"):
        s = [r for r in out if r["variant"] == v]
        extra = ""
        if v == "wrong":
            fx = [r["fix_ok"] for r in s if r["verdict"] == "BLOCK"]
            extra = f"   suggestion near real tap: {sum(fx)}/{len(fx)}"
        print(f"  {v:6s} n={len(s):3d} {dict(Counter(r['verdict'] for r in s))}{extra}")
        print(f"         why: {dict(Counter(r['why'].split(';')[0] if r['why'].startswith('dup') else r['why'] for r in s if (r['verdict'] == 'BLOCK') == (v == 'pos')))}")
    print("\nBLOCKED correct taps:")
    for r in out:
        if r["variant"] == "pos" and r["verdict"] == "BLOCK":
            print(f"  {r['id']}  label={r['label']!r}  {r['why']}")

    same.sort(); diff.sort()
    q = lambda xs, f: xs[min(len(xs) - 1, int(len(xs) * f))] if xs else float("nan")
    print(f"\nPIXEL  same screen (XML text identical) n={len(same)}: median {q(same,.5):.1f}  p90 {q(same,.9):.1f}  "
          f"p99 {q(same,.99):.1f}  max {same[-1] if same else float('nan'):.1f}")
    print(f"       changed screen (XML text differs)  n={len(diff)}: p1 {q(diff,.01):.1f}  p5 {q(diff,.05):.1f}  "
          f"median {q(diff,.5):.1f}")
    for th in (2, 4, 8, 12):
        print(f"  threshold {th:2d}: false alarm on same {sum(x > th for x in same)}/{len(same)}   "
              f"missed change {sum(x <= th for x in diff)}/{len(diff)}")
    ts = sorted(t for _, t in G._maps.values())
    print(f"\nfull-screen OCR: {len(ts)} screens, median {q(ts,.5):.2f}s p90 {q(ts,.9):.2f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-session", type=int, default=2)
    ap.add_argument("--max", type=int, default=240)
    main(ap.parse_args([x for x in sys.argv[1:] if x not in ("--dup", "--merge")]))
