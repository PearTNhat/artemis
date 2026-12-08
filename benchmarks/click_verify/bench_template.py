"""Model-free tap check: find the decision-time patch of the target on the live screen (OpenCV).

The decision screenshot is kept; right before the tap a fresh one is taken. We cut a patch of the target
from the decision screenshot and search it on the live one with cv2.matchTemplate (TM_CCOEFF_NORMED):

  no peak >= thr                   -> BLOCK   (target gone / covered / screen changed)
  a peak within tol of the tap     -> ALLOW   (target still under the tap)
  exactly one peak elsewhere       -> RETARGET to that peak (e.g. the user scrolled)
  several peaks elsewhere          -> BLOCK   (ambiguous: repeated identical controls)

The dataset has one screenshot per screen, so the live screen is simulated:
  same     same screenshot re-encoded as JPEG q60 (compression noise)      expect ALLOW
  scroll   whole screen shifted by 15% of its height (fill = median gray)  expect RETARGET to the moved target
  changed  the screenshot of a different trace (same as bench_verify)      expect BLOCK

Patch modes:
  bounds   the target's bounds (+1% of width)      -> index taps, bounds come from the UI tree
  context  bounds + 5% of width on every side      -> same, with neighbours for disambiguation
  square   fixed square of 10% of width around the tap point -> coordinate-only taps (no tree)

  uv run python benchmarks/click_verify/bench_template.py
"""
import json, math, os, sys, time
from collections import Counter

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bench_verify import build_items  # noqa: E402

OUT = os.path.join(HERE, "results", "template.jsonl")
WORK_W = 640  # matching resolution (screen width in px)
SCROLL = 0.15
TOL = 0.03  # of screen width


def load(path, w=WORK_W):
    g = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    k = w / g.shape[1]
    return cv2.resize(g, (w, int(round(g.shape[0] * k))), interpolation=cv2.INTER_AREA)


def jpeg(g, q=60):
    ok, buf = cv2.imencode(".jpg", g, [cv2.IMWRITE_JPEG_QUALITY, q])
    return cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)


def shift(g, dy):
    out = np.full_like(g, int(np.median(g)))
    if dy > 0:
        out[: g.shape[0] - dy] = g[dy:]
    else:
        out[-dy:] = g[: g.shape[0] + dy]
    return out


def patch_box(mode, box, pt, W, H):
    if mode == "square":
        h = 0.05 * W
        b = (pt[0] - h, pt[1] - h, pt[0] + h, pt[1] + h)
    else:
        pad = (0.01 if mode == "bounds" else 0.05) * W
        b = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
    return (max(0, b[0]), max(0, b[1]), min(W, b[2]), min(H, b[3]))


def peaks(live, tpl, thr, n=5):
    res = cv2.matchTemplate(live, tpl, cv2.TM_CCOEFF_NORMED)
    th, tw = tpl.shape
    out = []
    for _ in range(n):
        _, mx, _, loc = cv2.minMaxLoc(res)
        if mx < thr:
            break
        out.append((loc[0] + tw / 2, loc[1] + th / 2, float(mx)))
        x0, y0 = max(0, loc[0] - tw // 2), max(0, loc[1] - th // 2)
        res[y0: loc[1] + th // 2 + 1, x0: loc[0] + tw // 2 + 1] = -1
    best = float(cv2.minMaxLoc(cv2.matchTemplate(live, tpl, cv2.TM_CCOEFF_NORMED))[1])
    return out, best


def decide(pks, pt_px, tol_px):
    if not pks:
        return "BLOCK", None
    near = [p for p in pks if math.dist(p[:2], pt_px) <= tol_px]
    if near:
        return "ALLOW", near[0]
    if len(pks) == 1:
        return "RETARGET", pks[0]
    return "BLOCK_AMBIGUOUS", pks[0]


def main():
    items, screens = build_items()
    by_case = {}
    for it in items:
        by_case.setdefault(it["case"], {})[it["variant"]] = it
    cache = {}

    def gray(sid):
        if sid not in cache:
            cache[sid] = load(screens[sid]["img"])
        return cache[sid]

    rows = []
    for cid, vm in by_case.items():
        pos = vm["pos"]
        S = screens[pos["screen"]]
        W, H = S["w"], S["h"]
        g = gray(pos["screen"])
        k = g.shape[1] / W  # ui px -> work px
        pt = pos["pt"]
        dy_ui = SCROLL * H if pt[1] - SCROLL * H > 0.12 * H else -SCROLL * H  # scroll up unless it would leave the screen
        dy = int(round(dy_ui * k))
        lives = {"same": (jpeg(g), pt),
                 "scroll": (jpeg(shift(g, dy)), (pt[0], pt[1] - dy_ui))}
        if "changed" in vm:
            o = gray(vm["changed"]["screen"])
            lives["changed"] = (jpeg(cv2.resize(o, (g.shape[1], g.shape[0]))), None)
        for mode in ("bounds", "context", "square"):
            b = patch_box(mode, pos["tgt_box"], pt, W, H)
            x0, y0, x1, y1 = (int(round(v * k)) for v in b)
            tpl = g[y0:y1, x0:x1]
            if tpl.shape[0] < 6 or tpl.shape[1] < 6:
                continue
            for thr in (0.8, 0.9):
                for var, (live, expect_pt) in lives.items():
                    t = time.perf_counter()
                    pks, best = peaks(live, tpl, thr)
                    dec, p = decide(pks, (pt[0] * k, pt[1] * k), TOL * W * k)
                    ms = (time.perf_counter() - t) * 1000
                    if var == "same":
                        outcome = "ok" if dec == "ALLOW" else "blocked_ok_tap"
                    elif var == "scroll":
                        if dec == "RETARGET" and math.dist(p[:2], (expect_pt[0] * k, expect_pt[1] * k)) <= TOL * W * k:
                            outcome = "ok"
                        elif dec.startswith("BLOCK"):
                            outcome = "safe_block"
                        else:
                            outcome = "danger"  # taps the old spot or a wrong spot
                    else:
                        outcome = "ok" if dec.startswith("BLOCK") else "danger"
                    rows.append(dict(case=cid, kind=pos["kind"], mode=mode, thr=thr, variant=var, decision=dec,
                                     outcome=outcome, best=round(best, 3), n_peaks=len(pks), ms=round(ms, 2),
                                     tpl_px=[tpl.shape[1], tpl.shape[0]],
                                     peak_ui=[round(p[0] / k), round(p[1] / k)] if p else None))
    with open(OUT, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary(rows)


STRESS_OUT = os.path.join(HERE, "results", "template_scroll_stress.jsonl")


def stress(thr=0.9, fracs=(0.03, 0.05, 0.08, 0.10, 0.12, 0.20, 0.25, 0.30)):
    """Scroll by many amounts: a repeated identical control (list rows) may land exactly under the old tap."""
    items, screens = build_items()
    pos = [it for it in items if it["variant"] == "pos"]
    cache = {}
    rows = []
    for frac in fracs:
        for mode in ("bounds", "context", "square"):
            for it in pos:
                S = screens[it["screen"]]
                W, H = S["w"], S["h"]
                if it["screen"] not in cache:
                    cache[it["screen"]] = load(S["img"])
                g = cache[it["screen"]]
                k = g.shape[1] / W
                pt = it["pt"]
                dy_ui = frac * H if pt[1] - frac * H > 0.12 * H else -frac * H
                live = jpeg(shift(g, int(round(dy_ui * k))))
                x0, y0, x1, y1 = (int(round(v * k)) for v in patch_box(mode, it["tgt_box"], pt, W, H))
                tpl = g[y0:y1, x0:x1]
                if min(tpl.shape) < 6:
                    continue
                pks, best = peaks(live, tpl, thr)
                dec, p = decide(pks, (pt[0] * k, pt[1] * k), TOL * W * k)
                if dec == "RETARGET" and math.dist(p[:2], (pt[0] * k, (pt[1] - dy_ui) * k)) <= TOL * W * k:
                    o = "ok"
                elif dec.startswith("BLOCK"):
                    o = "safe_block"
                else:
                    o = "danger"
                rows.append(dict(case=it["case"], kind=it["kind"], mode=mode, thr=thr, scroll=frac, decision=dec, outcome=o))
    with open(STRESS_OUT, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    for mode in ("bounds", "context", "square"):
        c = Counter(r["outcome"] for r in rows if r["mode"] == mode)
        bad = sorted({r["case"] for r in rows if r["mode"] == mode and r["outcome"] == "danger"})
        print(f"stress {mode:8s} ok {c['ok']} safe_block {c['safe_block']} danger {c['danger']} {bad}")


def summary(rows=None):
    rows = rows or [json.loads(l) for l in open(OUT)]
    print(f"{'mode':8s} {'thr':>4s} | {'same ALLOW':>11s} | {'scroll: retarget đúng / chặn / NGUY':>36s} | {'changed chặn':>12s} | ms med")
    for mode in ("bounds", "context", "square"):
        for thr in (0.8, 0.9):
            rs = [r for r in rows if r["mode"] == mode and r["thr"] == thr]
            if not rs:
                continue
            c = Counter((r["variant"], r["outcome"]) for r in rs)
            n = Counter(r["variant"] for r in rs)
            ms = sorted(r["ms"] for r in rs)[len(rs) // 2]
            print(f"{mode:8s} {thr:4.1f} | {c['same','ok']:4d}/{n['same']:<6d} | "
                  f"{c['scroll','ok']:4d} / {c['scroll','safe_block']:4d} / {c['scroll','danger']:4d}  (n={n['scroll']}) {'':10s}| "
                  f"{c['changed','ok']:4d}/{n['changed']:<7d} | {ms:.1f}")


if __name__ == "__main__":
    if "--summary" in sys.argv:
        summary()
    else:
        main()
        stress()
