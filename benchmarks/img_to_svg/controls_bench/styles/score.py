import sys, json, glob, os, cv2
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ".")
import run_bench as rb
D = os.path.dirname(os.path.abspath(__file__))
from convention import load_truth_pages
T = load_truth_pages()
R = json.load(open(f"{D}/rects.json"))  # CSS-px boxes of each control, same order as the truth  # shape convention: see convention.py
tot = ok = otot = ook = 0; out = {}
for f in sorted(glob.glob(f"{D}/shots/*.png")):
    name = os.path.basename(f)[:-4]; style = name.rsplit("_", 1)[0]
    if style not in T:
        continue  # fields_* pages are scored by score_fields.py
    img = cv2.imread(f)
    found, dt = rb.detect(img, None)
    dpr = float(name.rsplit("_", 1)[1])
    truth = [dict(t, bounds=[v * dpr for v in r]) for t, r in zip(T[style], R[style])]
    pairs, extra = rb.match(truth, found, by_pos=True)
    main = [p for p in pairs if not p[0].get("outside")]
    a, b, rs = rb._reasons({"pairs": main, "extra": extra})
    oa, ob, _ = rb._reasons({"pairs": [p for p in pairs if p[0].get("outside")], "extra": []})
    tot += b; ok += a; otot += ob; ook += oa
    out[name] = {"ok": a, "n": b, "reasons": rs, "time": dt, "pairs": pairs, "extra": extra}
    print(f"{name:28s} {a:2d}/{b:2d} {dt:.1f}s  " + "; ".join(rs)[:400], flush=True)
print("TOTAL", ok, "/", tot, "  (outside the shape convention, scored apart:", ook, "/", otot, ")")
json.dump(out, open(f"{D}/score.json", "w"), ensure_ascii=False)
