"""Image-only pre-tap re-check (tiers 1 + 2) on the same cases as recheck_bench.py, combined with the SVG check.

Tier 1: whole screen 64x64 gray, status bar masked: mean abs diff < T1 -> pass.
Tier 2: patch around the tap point + title strip, found again on B by cv2.matchTemplate within a small shift:
        both match (score >= T2, shift <= SHIFT) -> pass.
Else:   tier 3 = SVG recheck (svg_recheck.py), result read from results/recheck.jsonl (run recheck_bench.py first).
Ground truth is the one recheck_bench.py builds from the XML (only for scoring).

    uv run python benchmarks/click_verify/patch_recheck_bench.py --sessions 40
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recheck_bench as rb  # noqa: E402

STATUS = 0.04        # top share of the screen masked (clock, battery)
T1 = 2.0             # tier 1: mean abs diff of 64x64 gray (0-255)
PATCH_W, PATCH_H = 0.30, 0.06   # tap patch, share of width / height (wide enough to hold the row's label)
TITLE = (0.04, 0.12)  # title strip, share of height
SHIFT = 0.012         # largest shift accepted, share of width (about 13 px on 1080)
SEARCH = 0.03         # search margin, share of width
T2 = 0.90
ROW = False


def load(path, size=None):
    im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if size is not None and im.shape[::-1] != size:
        im = cv2.resize(im, size, interpolation=cv2.INTER_AREA)
    return im


def tier1(a, b) -> float:
    H = a.shape[0]
    s = int(STATUS * H)
    x, y = cv2.resize(a[s:], (64, 64), interpolation=cv2.INTER_AREA), cv2.resize(b[s:], (64, 64), interpolation=cv2.INTER_AREA)
    return float(np.abs(x.astype(np.int16) - y.astype(np.int16)).mean())


def find(a, b, box) -> tuple[float, float]:
    """(score, shift in px) of patch box of A searched on B around the same place."""
    H, W = a.shape
    x1, y1, x2, y2 = [int(v) for v in box]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
    p = a[y1:y2, x1:x2]
    if p.size == 0:
        return 0.0, 1e9
    m = int(SEARCH * W)
    sx1, sy1, sx2, sy2 = max(0, x1 - m), max(0, y1 - m), min(W, x2 + m), min(H, y2 + m)
    r = b[sy1:sy2, sx1:sx2]
    if p.std() < 4:  # flat patch: no texture to match, compare the same place directly
        q = b[y1:y2, x1:x2]
        return (1.0 if np.abs(q.astype(np.int16) - p.astype(np.int16)).mean() < 6 else 0.0), 0.0
    res = cv2.matchTemplate(r, p, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    dx, dy = loc[0] + sx1 - x1, loc[1] + sy1 - y1
    return float(score), float((dx * dx + dy * dy) ** 0.5)


def tier2(a, b, pt) -> tuple[bool, dict]:
    H, W = a.shape
    pw, ph = PATCH_W * W, PATCH_H * H
    tap = (pt[0] - pw / 2, pt[1] - ph / 2, pt[0] + pw / 2, pt[1] + ph / 2)
    if ROW:  # whole row: the label of a toggle / radio on the far side is part of what is matched
        tap = (0, pt[1] - ph / 2, W, pt[1] + ph / 2)
    title = (0, TITLE[0] * H, W, TITLE[1] * H)
    s1, d1 = find(a, b, tap)
    s2, d2 = find(a, b, title)
    ok = s1 >= T2 and d1 <= SHIFT * W and s2 >= T2 and d2 <= SHIFT * W
    return ok, dict(tap=round(s1, 3), tap_shift=round(d1, 1), title=round(s2, 3), title_shift=round(d2, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=40)
    ap.add_argument("--row", action="store_true", help="tap patch = whole row (full width)")
    args = ap.parse_args()
    global ROW
    ROW = args.row
    cases = rb.bench_cases() + rb.trace_cases(args.sessions)
    svg = {}
    f = HERE / "results" / "recheck.jsonl"
    if f.exists():
        for ln in f.open(encoding="utf-8"):
            r = json.loads(ln)
            svg[(r["a"], r["b"], tuple(r["pt"]))] = r["pred"]
    rows = []
    for c in cases:
        a = load(c["a"])
        b = load(c["b"], a.shape[::-1])
        pt = c["pt"]
        if "S" in c:
            pt = (pt[0] * a.shape[1] / c["S"][0], pt[1] * a.shape[0] / c["S"][1])
        t = time.perf_counter()
        d = tier1(a, b)
        t1_ms = 1000 * (time.perf_counter() - t)
        t = time.perf_counter()
        ok2, info = tier2(a, b, pt)
        t2_ms = 1000 * (time.perf_counter() - t)
        if d < T1:
            stage, pred = "tier1", True
        elif ok2:
            stage, pred = "tier2", True
        else:
            stage, pred = "svg", svg.get((c["a"], c["b"], tuple(c["pt"])))
        rows.append(dict(src=c["src"], kind=c["kind"], expect=c["expect"], a=c["a"], b=c["b"], pt=c["pt"],
                         label=c.get("label"), t1=round(d, 2), t2=ok2, **info, stage=stage, pred=pred,
                         svg_pred=svg.get((c["a"], c["b"], tuple(c["pt"]))), t1_ms=t1_ms, t2_ms=t2_ms))
    out = HERE / "results" / f"patch_recheck{'_row' if ROW else ''}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    groups = {}
    for r in rows:
        groups.setdefault((r["src"], r["kind"], r["expect"]), []).append(r)
    print(f"{len(rows)} cases -> {out.name}")
    print("group                         | SVG only | tier1+2 alone (pass/block) | 3 tiers | reached SVG")
    for (src, kind, exp), rs in sorted(groups.items()):
        rs_all = rs
        rs = [r for r in rs if r["svg_pred"] is not None]  # compare on the cases the SVG run covered
        if not rs:
            print(f"  {src:6s} {kind:12s} no SVG result (n={len(rs_all)})")
            continue
        svg_good = sum(r["svg_pred"] == exp for r in rs)
        img_pred = [r["t1"] < T1 or r["t2"] for r in rs]
        img_good = sum(p == exp for p in img_pred)
        all_good = sum(r["pred"] == exp for r in rs)
        reach = sum(r["stage"] == "svg" for r in rs)
        print(f"  {src:6s} {kind:12s} {'pass ' if exp else 'block'} n={len(rs):3d} | {svg_good:3d} | {img_good:3d} | "
              f"{all_good:3d} | {reach:3d}")
    t1 = sorted(r["t1_ms"] for r in rows)
    t2 = sorted(r["t2_ms"] for r in rows)
    print(f"  tier1 median {t1[len(t1) // 2]:.1f} ms, tier2 median {t2[len(t2) // 2]:.1f} ms (max {t2[-1]:.1f})")
    bad = [r for r in rows if not r["expect"] and r["stage"] in ("tier1", "tier2")]
    print(f"  WRONG PASS by image tiers (expect block): {len(bad)}")
    for r in bad[:15]:
        print("   ", r["kind"], r["stage"], r["label"], r["t1"], r["tap"], r["tap_shift"], r["title"], Path(r["a"]).parent.name)


if __name__ == "__main__":
    main()
