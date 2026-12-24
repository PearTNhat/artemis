"""Benchmark the pre-tap re-check (img_to_svg/svg_recheck.py): SVG of the planning screen A vs SVG of a fresh capture B.

Two sources:
  bench  - click_verify items: changed (other screen) and changed_same (same app); expect block.
  traces - consecutive captures from traces/: (post_k, pre_k+1) mostly the same screen captured again,
           (pre_k, post_k) of a tap mostly a new screen. Tap points: centres of labelled clickable nodes on A.
           Ground truth from the XML only (never given to the check): the same node (text / content-desc /
           resource-id) is still at about the same bounds on B -> expect pass, else expect block.

    uv run python benchmarks/click_verify/recheck_bench.py --sessions 40
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "img_to_svg"))

import svg_enrich  # noqa: E402
import svg_recheck  # noqa: E402

CACHE = HERE / "svg_trace_cache"
ENRICH = ("group", "shape", "role")


def svg_of(img_path: str) -> str:
    raw = Path(img_path).read_bytes()
    f = CACHE / (hashlib.sha1(raw).hexdigest()[:16] + ".svg")
    if not f.exists():
        from artemis.vision.svg_convert.img_to_svg import convert
        CACHE.mkdir(exist_ok=True)
        f.write_text(convert(raw, output="wire")["svg_wire"], encoding="utf-8")
    return svg_enrich.enrich(f.read_text(encoding="utf-8"), ENRICH)


def nodes(meta_path: str) -> list[dict]:
    t = json.load(open(meta_path, encoding="utf-8")).get("ui_tree") or []
    out = []
    for n in t if isinstance(t, list) else []:
        b = n.get("parsed_bounds")
        if not b or n.get("package") == "com.android.systemui":
            continue
        out.append(dict(text=(n.get("text") or "").strip(), desc=(n.get("content-desc") or "").strip(),
                        rid=n.get("resource-id") or "", clickable=n.get("clickable") == "true",
                        box=(b["left"], b["top"], b["right"], b["bottom"])))
    return out


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / u if u > 0 else 0


def trace_cases(n_sessions: int, seed: int = 0) -> list[dict]:
    rnd = random.Random(seed)
    sessions = sorted({os.path.dirname(os.path.dirname(p)) for p in glob.glob(str(ROOT / "traces/**/step_*/pre.jpg"), recursive=True)})
    rnd.shuffle(sessions)
    cases = []
    for s in sessions[:n_sessions]:
        steps = sorted(glob.glob(os.path.join(s, "step_*")))
        for k, st in enumerate(steps):
            pairs = []
            if os.path.exists(f"{st}/post.jpg"):
                pairs.append(("after_tap", f"{st}/pre", f"{st}/post"))
                if k + 1 < len(steps) and os.path.exists(f"{steps[k + 1]}/pre.jpg"):
                    pairs.append(("recapture", f"{st}/post", f"{steps[k + 1]}/pre"))
            for kind, a, b in pairs:
                if not (os.path.exists(a + "_image_meta.json") and os.path.exists(b + "_image_meta.json")):
                    continue
                na, nb = nodes(a + "_image_meta.json"), nodes(b + "_image_meta.json")
                cand = [n for n in na if n["clickable"] and (n["text"] or n["desc"])
                        and 20 < n["box"][2] - n["box"][0] < 700 and 20 < n["box"][3] - n["box"][1] < 400]
                for n in rnd.sample(cand, min(2, len(cand))):
                    same = any(m["text"] == n["text"] and m["desc"] == n["desc"] and m["rid"] == n["rid"]
                               and iou(m["box"], n["box"]) > 0.6 for m in nb)
                    cases.append(dict(src="traces", kind=kind, a=a + ".jpg", b=b + ".jpg",
                                      pt=((n["box"][0] + n["box"][2]) / 2, (n["box"][1] + n["box"][3]) / 2),
                                      label=n["text"] or n["desc"], expect=same,
                                      identical=Path(a + ".jpg").read_bytes() == Path(b + ".jpg").read_bytes()))
    return cases


def bench_cases() -> list[dict]:
    import bench_verify as bv
    import extra_items
    items, screens = bv.build_items()[:2]
    items = items + extra_items.build_extra_items(items, screens)
    out = []
    for it in items:
        if it["variant"] not in ("changed", "changed_same"):
            continue
        A, B = screens[it["tgt_screen"]], screens[it["screen"]]
        out.append(dict(src="bench", kind=it["variant"], a=A["img"], b=B["img"], id=it["id"], S=(B["w"], B["h"]),
                        pt=it["pt"], label=it["desc"], expect=False, identical=False))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=40)
    ap.add_argument("--no-nav", action="store_true", help="block even global navigation when the context changed")
    args = ap.parse_args()
    cases = bench_cases() + trace_cases(args.sessions)
    t0 = time.time()
    rows = []
    for c in cases:
        sa, sb = svg_recheck.parse(svg_of(c["a"])), svg_recheck.parse(svg_of(c["b"]))
        pt = c["pt"]
        if "S" in c:  # benchmark points are in the UI coordinates of the tapped screen B
            pt = (pt[0] * sa["w"] / c["S"][0], pt[1] * sa["h"] / c["S"][1])
        if (sb["w"], sb["h"]) != (sa["w"], sa["h"]):  # same device in real use: bring B to A's pixel frame
            kx, ky = sa["w"] / sb["w"], sa["h"] / sb["h"]
            sb = dict(sb, w=sa["w"], h=sa["h"], els=[dict(e, box=(e["box"][0] * kx, e["box"][1] * ky, e["box"][2] * kx,
                                                                  e["box"][3] * ky)) for e in sb["els"]])
        t = time.perf_counter()
        ok, why = svg_recheck.recheck(sa, sb, pt, nav_ok=not args.no_nav)
        rows.append(dict({k: v for k, v in c.items() if k != "S"}, pred=ok, why=why, ms=1000 * (time.perf_counter() - t)))
    out = HERE / "results" / f"recheck{'_nonav' if args.no_nav else ''}.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows)} cases in {time.time() - t0:.0f}s -> {out.name}")
    groups = {}
    for r in rows:
        groups.setdefault((r["src"], r["kind"], r["expect"]), []).append(r)
    for (src, kind, exp), rs in sorted(groups.items()):
        good = sum(r["pred"] == exp for r in rs)
        print(f"  {src:6s} {kind:12s} expect={'pass ' if exp else 'block'} : {good}/{len(rs)} correct"
              f"  (identical images {sum(r['identical'] for r in rs)})")
    print("  check time: median %.2f ms" % sorted(r["ms"] for r in rows)[len(rows) // 2])


if __name__ == "__main__":
    main()
