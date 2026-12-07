"""Screen-map guard, image only: OCR the whole screenshot (no XML), then judge the tap.

  BLOCK  the target text is found at exactly one place on the map, and the tap point is nearer to a
         different text line than to it  -> block and suggest the found place
  ALLOW  everything else (tap near the target line, target not found, target found more than once)

Answer key comes from XML via bench_verify.build_items; the guard itself sees pixels only.

  uv run python benchmarks/click_verify/bench_map_guard.py
"""
import json, math, os, sys, time
from collections import Counter

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from bench_verify import SRC, build_items, exact_match  # noqa: E402
from bench_ocr_pixel import box_dist, text_match  # noqa: E402

RES = os.path.join(HERE, "results")
DUP_RULE = "--dup" in sys.argv
MERGE = "--merge" in sys.argv
_maps = {}


def merge_rows(lines):
    """Join lines on the same row separated by a small gap ("8:30" + "AM"). Pure geometry."""
    ls = sorted(lines, key=lambda l: (l["box"][1], l["box"][0]))
    out = []
    for l in ls:
        b = l["box"]
        h = b[3] - b[1]
        for m in out:
            mb = m["box"]
            mh = mb[3] - mb[1]
            v_overlap = min(b[3], mb[3]) - max(b[1], mb[1])
            gap = b[0] - mb[2]
            if v_overlap > 0.5 * min(h, mh) and -0.2 * h <= gap <= 0.8 * max(h, mh):
                m["text"] = f'{m["text"]} {l["text"]}'
                m["box"] = (mb[0], min(mb[1], b[1]), max(mb[2], b[2]), max(mb[3], b[3]))
                break
        else:
            out.append(dict(l))
    return out


def screen_map(S, cfg):
    """OCR lines of the whole screenshot, in UI coordinates. No XML is passed."""
    from artemis.utils.local_ocr import read_unread, recognize_screenshot

    if S["img"] in _maps:
        return _maps[S["img"]]
    data = open(S["img"], "rb").read()
    w, h = Image.open(S["img"]).size
    sx, sy = S["w"] / w, S["h"] / h
    t = time.time()
    res = recognize_screenshot(data, [], cfg)
    read_unread(data, res, cfg)
    lines = []
    for r in res:
        if not r.get("text"):
            continue
        xs = [p["x"] for p in r["position"]]
        ys = [p["y"] for p in r["position"]]
        lines.append(dict(text=r["text"], box=(min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy)))
    if MERGE:
        lines = merge_rows(lines)
    _maps[S["img"]] = (lines, time.time() - t)
    return _maps[S["img"]]


def guard(pt, accept, lines):
    hits = [l for l in lines if any(text_match(l["text"], t) for t in accept)]
    if not hits:
        return "ALLOW", "target not on map", None
    if len(hits) > 1:
        if not DUP_RULE:
            return "ALLOW", f"target found {len(hits)}x (ambiguous)", None
        near = min(lines, key=lambda l: box_dist(pt, l["box"]))
        if near in hits:
            return "ALLOW", "tap nearest one of the duplicates", None
        tgt = min(hits, key=lambda l: box_dist(pt, l["box"]))
        b = tgt["box"]
        return "BLOCK", f'dup x{len(hits)}; tap is on "{near["text"]}"', ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    tgt = hits[0]
    d_tgt = box_dist(pt, tgt["box"])
    others = [l for l in lines if l is not tgt]
    near = min(others, key=lambda l: box_dist(pt, l["box"]), default=None)
    if near is None or d_tgt <= box_dist(pt, near["box"]):
        return "ALLOW", "tap nearest the target line", None
    b = tgt["box"]
    return "BLOCK", f'tap is on "{near["text"]}"', ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def visible(c):
    ui = json.load(open(os.path.join(SRC, "data", c.get("screen", c["id"]), "ui_tree.json")))
    return any(exact_match(e.get("text") or "", c["accept"]) for e in ui)


def main():
    from artemis.utils.local_ocr import local_ocr_settings

    cfg = local_ocr_settings()
    cases = {c["id"]: c for c in map(json.loads, open(os.path.join(SRC, "cases.jsonl"), encoding="utf-8"))}
    items, screens = build_items()
    items = [it for it in items if it["kind"] == "text"]
    pos_pt = {it["case"]: it["pt"] for it in items if it["variant"] == "pos"}
    out = []
    for it in items:
        c = cases[it["case"]]
        S = screens[it["screen"]]
        lines, _ = screen_map(S, cfg)
        v, why, sug = guard(it["pt"], c["accept"], lines)
        fix_ok = None
        if sug and it["variant"] == "wrong":  # does the suggestion point at the real target?
            fix_ok = math.dist(sug, pos_pt[it["case"]]) < 0.08 * S["w"]
        out.append(dict(id=it["id"], variant=it["variant"], visible=visible(c), verdict=v, why=why,
                        target=c["accept"][0], fix_ok=fix_ok))

    with open(os.path.join(RES, "map_guard" + ("_dup" if DUP_RULE else "") + ("_merge" if MERGE else "") + ".jsonl"), "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for name, sel in (("visible text", True), ("hidden label (icon)", False)):
        print(f"\n== {name}")
        for v in ("pos", "wrong", "changed"):
            s = [r for r in out if r["visible"] == sel and r["variant"] == v]
            extra = ""
            if v == "wrong":
                fx = [r["fix_ok"] for r in s if r["verdict"] == "BLOCK"]
                extra = f"   suggestion points at real target: {sum(fx)}/{len(fx)}"
            print(f"  {v:8s} n={len(s):3d} {dict(Counter(r['verdict'] for r in s))}{extra}")
    print("\nBLOCKED correct taps:")
    for r in out:
        if r["variant"] == "pos" and r["verdict"] == "BLOCK":
            print(f"  {r['id']}  target={r['target']!r}  {r['why']}")
    ts = sorted(t for _, t in _maps.values())
    print(f"\nfull-screen OCR: {len(ts)} screens, median {ts[len(ts)//2]:.2f}s  p90 {ts[int(len(ts)*.9)]:.2f}s")


if __name__ == "__main__":
    main()
