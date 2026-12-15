"""Measuring sets for the choice-control classifier (never used for training):
  real   : the 343 controls of controls_bench (hand-checked, real app screenshots)
  styles : the 196 controls of controls_bench/styles (5 CSS kits + 5 custom looks, truth from HTML)
  realneg: icons the converter finds on the controls_bench screens that are not controls (ARTEMIS env: --neg)
Crops are made like at inference: a square 1.35 x the box's long side, centred on the box, resized to 40 px."""
import argparse, glob, json, os, sys
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CB = os.path.join(os.path.dirname(HERE), "controls_bench")
CLASSES = ["radio_off", "radio_on", "check_off", "check_on", "switch_off", "switch_on", "other"]


def _edge_bg(img, b):
    """Off-screen part of a crop is filled with the background around the box (not a stretched edge row:
    a control cut by the screen edge became a smear, 15/12)."""
    import numpy as _np
    h, w = img.shape[:2]
    x1, y1, x2, y2 = (int(max(0, min(v, lim))) for v, lim in zip(b, (w, h, w, h)))
    pad = max(4, int((b[3] - b[1]) * 0.3))
    ring = img[max(0, y1 - pad):min(h, y2 + pad), max(0, x1 - pad):min(w, x2 + pad)].reshape(-1, 3)
    return [int(v) for v in _np.median(ring, axis=0)] if len(ring) else [255, 255, 255]


def crop(img, b):
    w, h = b[2] - b[0], b[3] - b[1]
    side = max(w, h) * 1.35
    s = max(2, int(round(side)))
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    pad = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_CONSTANT, value=_edge_bg(img, b))
    x1, y1 = int(round(cx - side / 2)) + s, int(round(cy - side / 2)) + s
    return cv2.resize(pad[y1:y1 + s, x1:x1 + s], (40, 40), interpolation=cv2.INTER_AREA)


def label(kind, state):
    k = {"radio": "radio", "checkbox": "check", "switch": "switch"}[kind]
    return CLASSES.index(k + ("_on" if state in ("checked", "on") else "_off"))


def real():
    T = json.load(open(os.path.join(CB, "truth.json")))
    X, Y, meta = [], [], []
    for name, items in sorted(T.items()):
        if not items:
            continue
        img = cv2.imread(os.path.join(CB, "screens", name))
        for t in items:
            X.append(crop(img, t["bounds"])); Y.append(label(t["kind"], t["state"]))
            meta.append(f"{name}|{t['label'][:20]}|{'dis' if t.get('disabled') else ''}")
    return X, Y, meta


def styles():
    S = os.path.join(CB, "styles")
    sys.path.insert(0, S)
    from convention import load_truth_pages
    T = load_truth_pages()
    R = json.load(open(os.path.join(S, "rects.json")))
    X, Y, meta = [], [], []
    for page, items in T.items():
        for dpr in ("1.75", "2.625"):
            img = cv2.imread(os.path.join(S, "shots", f"{page}_{dpr}.png"))
            for t, r in zip(items, R[page]):
                b = [v * float(dpr) for v in r]
                X.append(crop(img, b)); Y.append(label(t["kind"], t["state"]))
                meta.append(f"{page}_{dpr}|{t['label']}|{'dis' if t['disabled'] else ''}|{'outside' if t.get('outside') else ''}")
    return X, Y, meta


def realneg():
    root = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
    sys.path.insert(0, root)
    from artemis.vision.svg_observation import build_svg_observation
    T = json.load(open(os.path.join(CB, "truth.json")))
    X, meta = [], []
    for name in sorted(T):
        img = cv2.imread(os.path.join(CB, "screens", name))
        unit = img.shape[1] / 360
        o = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
        for e in o["elements"]:
            b = e["bounds"]
            w, h = b[2] - b[0], b[3] - b[1]
            if e.get("data_kind") not in ("icon",) or not (6 * unit <= max(w, h) <= 34 * unit):
                continue
            if any(min(b[2], t["bounds"][2]) > max(b[0], t["bounds"][0]) and min(b[3], t["bounds"][3]) > max(b[1], t["bounds"][1])
                   for t in T[name]):
                continue
            X.append(crop(img, b)); meta.append(f"{name}|{(e.get('data_icon') or e.get('text') or '')[:20]}|")
    return X, meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--neg", action="store_true"); a = ap.parse_args()
    out = os.path.join(HERE, "data")
    os.makedirs(out, exist_ok=True)
    if a.neg:
        X, meta = realneg()
        np.savez_compressed(os.path.join(out, "eval_realneg.npz"), x=np.array(X, np.uint8), meta=np.array(meta))
        print("realneg", len(X))
    else:
        for n, f in (("real", real), ("styles", styles)):
            X, Y, meta = f()
            groups = {n: [i for i, m in enumerate(meta) if not m.endswith("|outside")]}
            if n == "styles":  # drawings outside the shape convention: a set of their own (convention.py)
                groups["styles_out"] = [i for i, m in enumerate(meta) if m.endswith("|outside")]
            for g, idx in groups.items():
                np.savez_compressed(os.path.join(out, f"eval_{g}.npz"), x=np.array([X[i] for i in idx], np.uint8),
                                    y=np.array([Y[i] for i in idx]), meta=np.array([meta[i] for i in idx]))
                print(g, len(idx), np.bincount([Y[i] for i in idx], minlength=7))
