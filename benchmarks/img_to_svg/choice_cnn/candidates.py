"""How many true controls does the converter see as *some* small element (a candidate the classifier could
judge)? Per kind of element it was drawn as. ARTEMIS env:
    uv run python benchmarks/img_to_svg/choice_cnn/candidates.py"""
import collections, json, os, sys
import cv2
HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.dirname(HERE)
sys.path.insert(0, IMG)
from artemis.vision.svg_convert.img_to_svg import convert  # noqa: E402
CB = os.path.join(IMG, "controls_bench")


def match(tb, els):
    cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
    best = None
    for e in els:
        b = e["box"]
        if b[0] - 3 <= cx <= b[2] + 3 and b[1] - 3 <= cy <= b[3] + 3:
            area = (b[2] - b[0]) * (b[3] - b[1])
            if area <= 9 * (tb[2] - tb[0]) * (tb[3] - tb[1]) and (best is None or area < best[1]):
                best = (e["kind"], area)
    return best[0] if best else "none"


def run(items):
    c = collections.Counter()
    for path, truth in items:
        img = cv2.imread(path)
        r = convert(cv2.imencode(".png", img)[1].tobytes(), output="wire", icon_names=False)
        for tb in truth:
            c[match(tb, r["elements"])] += 1
    return c


S = os.path.join(CB, "styles")
R = json.load(open(os.path.join(S, "rects.json")))
items = [(os.path.join(S, "shots", f"{p}_{d}.png"), [[v * float(d) for v in r] for r in R[p]]) for p in R for d in ("1.75", "2.625")]
print("styles", dict(run(items)))
T = json.load(open(os.path.join(CB, "truth.json")))
items = [(os.path.join(CB, "screens", n), [t["bounds"] for t in v]) for n, v in T.items() if v]
print("real", dict(run(items)))
