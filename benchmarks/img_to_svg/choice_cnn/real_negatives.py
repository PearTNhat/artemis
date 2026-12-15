"""Real "not a control" crops for training: icons the converter finds on screenshots of earlier runs
(traces/images), skipping every screenshot that is part of a measuring set (controls_bench, svg_regression).
Icons whose name says they may be a tick / ring / box are left out (a missed checkbox read as an icon), and so is
every icon with a text line right beside it on its row: that is how a choice control sits, so a control the rules
missed would otherwise be taught as "other" (found 15/12: green radios / ticked circles among the negatives).

    uv run python benchmarks/img_to_svg/choice_cnn/real_negatives.py --n 300   (ARTEMIS env: needs the converter)
"""
import argparse, glob, hashlib, os, random, sys
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)
from artemis.vision.svg_observation import build_svg_observation  # noqa: E402

AMBIGUOUS = ("check", "radio", "toggle", "circle", "square", "verified", "done", "task", "stop", "lens", "box",
             "record", "dot", "brightness", "adjust", "panorama", "blank")


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def label_beside(e, elements, unit):
    b = e["bounds"]
    cy, h = (b[1] + b[3]) / 2, b[3] - b[1]
    for t in elements:
        if t is e or t.get("data_kind") in ("icon", "image", "block", "outline", "tile") or not (t.get("text") or "").strip():
            continue
        tb = t["bounds"]
        if not (tb[1] - 0.3 * h <= cy <= tb[3] + 0.3 * h):
            continue
        gap = tb[0] - b[2] if tb[0] >= b[2] - 2 else b[0] - tb[2]
        if -2 <= gap <= 40 * unit:
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--out", default=os.path.join(HERE, "data", "real_neg.npz"))
    a = ap.parse_args()
    held = {md5(p) for p in glob.glob(os.path.join(ROOT, "benchmarks/img_to_svg/controls_bench/screens/*"))
            + glob.glob(os.path.join(ROOT, "tests/fixtures/svg_regression/*"))}
    paths = sorted(glob.glob(os.path.join(ROOT, "traces/images/*.jpg")))
    random.seed(3)
    random.shuffle(paths)
    X, META, used, beside = [], [], 0, 0
    for p in paths:
        if used >= a.n:
            break
        if md5(p) in held:
            continue
        img = cv2.imread(p)
        if img is None or img.shape[0] < img.shape[1]:
            continue
        used += 1
        o = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
        unit = img.shape[1] / 360
        for e in o["elements"]:
            b = e["bounds"]
            w, h = b[2] - b[0], b[3] - b[1]
            if e.get("data_kind") != "icon" or not (6 * unit <= max(w, h) <= 34 * unit):
                continue
            if any(k in str(e.get("data_icon") or e.get("text") or "").lower() for k in AMBIGUOUS):
                continue
            if label_beside(e, o["elements"], unit):
                beside += 1
                continue
            side = max(w, h) * 1.35
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            s = int(round(side))
            pad = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_REPLICATE)
            x1, y1 = int(round(cx - side / 2)) + s, int(round(cy - side / 2)) + s
            X.append(cv2.resize(pad[y1:y1 + s, x1:x1 + s], (40, 40), interpolation=cv2.INTER_AREA))
            META.append(f"{os.path.basename(p)}|{','.join(str(int(v)) for v in b)}")
        if used % 25 == 0:
            print(used, len(X), flush=True)
    np.savez_compressed(a.out, x=np.array(X, np.uint8), meta=np.array(META))
    print("screens", used, "crops", len(X), "skipped (text beside)", beside)


if __name__ == "__main__":
    main()
