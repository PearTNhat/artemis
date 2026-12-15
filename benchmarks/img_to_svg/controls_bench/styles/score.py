import sys, json, glob, os, cv2
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ".")
import run_bench as rb
D = os.path.dirname(os.path.abspath(__file__))
T = json.load(open(f"{D}/truth_pages.json"))
tot = ok = 0; out = {}
for f in sorted(glob.glob(f"{D}/shots/*.png")):
    name = os.path.basename(f)[:-4]; style = name.rsplit("_", 1)[0]
    img = cv2.imread(f)
    found, dt = rb.detect(img, None)
    pairs, extra = rb.match(T[style], found)
    a, b, rs = rb._reasons({"pairs": pairs, "extra": extra})
    tot += b; ok += a
    out[name] = {"ok": a, "n": b, "reasons": rs, "time": dt, "pairs": pairs, "extra": extra}
    print(f"{name:28s} {a:2d}/{b:2d} {dt:.1f}s  " + "; ".join(rs)[:400], flush=True)
print("TOTAL", ok, "/", tot)
json.dump(out, open(f"{D}/score.json", "w"), ensure_ascii=False)
