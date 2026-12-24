"""Rules vs rules + classifier on whole screens. The converter's small elements (radio / checkbox / switch /
icon / tile of control size) are the candidates; the classifier decides what each one is. Converter output is
cached (data/cache_*.json) so thresholds can be tried quickly. ARTEMIS env (needs the converter):
    uv run python benchmarks/img_to_svg/choice_cnn/simulate.py [--thr 0.6]"""
import argparse, json, os, sys
import cv2
HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.dirname(HERE)
sys.path.insert(0, IMG); sys.path.insert(0, HERE)
CB = os.path.join(IMG, "controls_bench")
KIND = {"radio": "radio", "checkbox": "check", "switch": "switch"}


def items():
    S = os.path.join(CB, "styles")
    R = json.load(open(os.path.join(S, "rects.json")))
    sys.path.insert(0, S)
    from convention import load_truth_pages
    TP = load_truth_pages()
    TP = {k: [t for t in v if not t.get("outside")] for k, v in TP.items()}
    st = [(f"{p}_{d}", os.path.join(S, "shots", f"{p}_{d}.png"),
           [dict(t, bounds=[v * float(d) for v in r]) for t, r in zip(TP[p], R[p])]) for p in R for d in ("1.75", "2.625")]
    T = json.load(open(os.path.join(CB, "truth.json")))
    re_ = [(n, os.path.join(CB, "screens", n), v) for n, v in sorted(T.items())]
    return {"styles": st, "real": re_}


def load(path, width):
    img = cv2.imread(path)
    if width and img.shape[1] != width:
        k = width / img.shape[1]
        img = cv2.resize(img, (width, int(round(img.shape[0] * k))), interpolation=cv2.INTER_AREA)
        img = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1], cv2.IMREAD_COLOR)
    return img


def converted(set_name, name, path, width=None):
    os.makedirs(os.path.join(HERE, "data", "cache"), exist_ok=True)
    cp = os.path.join(HERE, "data", "cache", f"{set_name}_{name}{'_w%d' % width if width else ''}.json")
    if os.path.exists(cp):
        return json.load(open(cp))
    from artemis.vision.svg_convert.img_to_svg import convert
    img = load(path, width)
    r = convert(cv2.imencode(".png", img)[1].tobytes(), output="wire", icon_names=False)
    els = [{"kind": e["kind"], "box": [int(v) for v in e["box"]], "state": str(e.get("state") or "")} for e in r["elements"]]
    json.dump(els, open(cp, "w"))
    return els


def cls_of(kind, state):
    return KIND[kind] + ("_on" if state in ("checked", "on") else "_off")


def inside(tb, b, m=3):
    cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
    return b[0] - m <= cx <= b[2] + m and b[1] - m <= cy <= b[3] + m


def has_label_beside(e, els, u):
    """A choice control has its label on the same row, right beside it (left or right); an app icon or a picture
    has its name under it or none."""
    b = e["box"]
    cy, h = (b[1] + b[3]) / 2, b[3] - b[1]
    for t in els:
        if t["kind"] != "text":
            continue
        tb = t["box"]
        if not (tb[1] - 0.3 * h <= cy <= tb[3] + 0.3 * h):
            continue
        gap = tb[0] - b[2] if tb[0] >= b[2] - 2 else b[0] - tb[2]
        if -2 <= gap <= 40 * u:
            return True
    return False


def score(truth, pred):
    """pred: [(box, cls)]. strict = kind+state, loose = on/off right (radio/check mixed up allowed)."""
    used, strict, loose = set(), 0, 0
    for t in truth:
        want = cls_of(t["kind"], t["state"])
        k = next((i for i, (b, c) in enumerate(pred) if i not in used and inside(t["bounds"], b)), None)
        if k is None:
            continue
        used.add(k)
        c = pred[k][1]
        strict += c == want
        loose += (c.split("_")[1] == want.split("_")[1]) and ((c.startswith("switch")) == (want.startswith("switch")))
    return strict, loose, len(pred) - len(used)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--thr", type=float, default=0.5)
    ap.add_argument("--override", type=float, default=0.9, help="model overrules a rule-found control at this prob")
    ap.add_argument("--width", type=int, default=0, help="resize every screen to this width first")
    ap.add_argument("--set", default="")
    ap.add_argument("--show", action="store_true"); a = ap.parse_args()
    from artemis.vision.svg_convert.choice_cnn import predict
    for set_name, its in items().items():
        if a.set and set_name != a.set:
            continue
        tot = {"rules": [0, 0, 0], "model": [0, 0, 0], "hybrid": [0, 0, 0]}
        n = 0
        for name, path, truth in its:
            img = load(path, a.width or None)
            if a.width:
                k = img.shape[1] / cv2.imread(path).shape[1]
                truth = [dict(t, bounds=[v * k for v in t["bounds"]]) for t in truth]
            els = converted(set_name, name, path, a.width or None)
            u = img.shape[1] / 360
            n += len(truth)
            rules = [(e["box"], cls_of(e["kind"], e["state"])) for e in els if e["kind"] in KIND]
            cands = [e for e in els if e["kind"] in KIND or (e["kind"] in ("icon", "tile") and 5 * u <= max(e["box"][2] - e["box"][0], e["box"][3] - e["box"][1]) <= 34 * u)]
            preds = predict(img, [e["box"] for e in cands])
            model = [(e["box"], c) for e, (c, p) in zip(cands, preds) if c != "other" and p >= a.thr]
            hybrid = []
            for e, (c, p) in zip(cands, preds):
                if e["kind"] in KIND:  # the rules found a control: the model overrules it only when sure
                    rc = cls_of(e["kind"], e["state"])
                    if p >= a.override and c != rc:
                        if c != "other":
                            hybrid.append((e["box"], c))
                    else:
                        hybrid.append((e["box"], rc))
                elif c != "other" and p >= a.thr and has_label_beside(e, els, u):  # an icon the rules left
                    hybrid.append((e["box"], c))
            if a.show and set_name == "real":
                for k, pr in (("hybrid", hybrid),):
                    used = set()
                    for t in truth:
                        j = next((i for i, (b, c) in enumerate(pr) if inside(t["bounds"], b)), None)
                        want = cls_of(t["kind"], t["state"])
                        if j is None or pr[j][1] != want:
                            print("  MISS", name, t["label"][:20], want, None if j is None else pr[j][1])
                        if j is not None:
                            used.add(j)
                    for i, (b, c) in enumerate(pr):
                        if i not in used:
                            print("  EXTRA", name, c, b)
            for k, pr in (("rules", rules), ("model", model), ("hybrid", hybrid)):
                s = score(truth, pr)
                tot[k] = [x + y for x, y in zip(tot[k], s)]
        for k, (s, l, ex) in tot.items():
            print(f"{set_name:7s} {k:6s} strict {s}/{n}  on/off {l}/{n}  extra {ex}")


if __name__ == "__main__":
    main()
