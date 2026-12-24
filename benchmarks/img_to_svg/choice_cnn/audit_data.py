"""Automatic checks of the training pictures before training (L-166): run after gen_data.py.
    python audit_data.py --synth synth,synth_small [--model model/choice_cnn_v2.onnx]
1. the same crop carrying two different labels;
2. radio_off whose centre holds ink (looks like a selected radio);
3. check_off whose frame is round (looks like a radio);
4. pictures an earlier model reads, very sure, as another class (listed for a look by eye; review/audit_*.png).
Prints counts; writes contact sheets of every flagged picture to data/review/."""
import argparse, collections, hashlib, json, os, sys
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from artemis.vision.svg_convert.choice_cnn import MODEL, prep  # noqa: E402

C = json.load(open(os.path.join(MODEL, "choice_cnn_classes.json")))


def centre_ink(x):
    """Share of the inner disc (r < 0.22 of the crop's control) differing from the ring's inside background."""
    g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(int)
    n = g.shape[0]
    yy, xx = np.mgrid[:n, :n]
    r = np.hypot(yy - (n - 1) / 2, xx - (n - 1) / 2) / (n / 1.35 / 2)  # 1.0 = the control's half size
    inner = g[r < 0.22]
    ring_in = g[(r > 0.35) & (r < 0.5)]
    return float(np.mean(np.abs(inner - np.median(ring_in)) > 40))


def roundness(x):
    """Ink in the box's corners vs along its edges: ~0 for a circle, ~1 for a square frame."""
    g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(int)
    n = g.shape[0]
    bg = np.median(np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]]))
    ink = np.abs(g - bg) > 30
    h = n / 1.35 / 2
    c0, c1 = int(n / 2 - h), int(n / 2 + h)
    k = max(2, int(0.18 * 2 * h))
    corners = [ink[c0:c0 + k, c0:c0 + k], ink[c0:c0 + k, c1 - k:c1], ink[c1 - k:c1, c0:c0 + k], ink[c1 - k:c1, c1 - k:c1]]
    mid = ink[int(n / 2 - k / 2):int(n / 2 + k / 2), c0:c0 + k]
    return float(np.mean([c.mean() for c in corners]) / max(1e-3, mid.mean()))


def sheet(xs, path, cols=30):
    if not xs:
        return
    t = [cv2.resize(x, (40, 40)) for x in xs[:600]]
    t += [np.full_like(t[0], 255)] * ((-len(t)) % cols)
    cv2.imwrite(path, np.vstack([np.hstack(t[k:k + cols]) for k in range(0, len(t), cols)]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--synth", default="synth,synth_small")
    ap.add_argument("--model", default=os.path.join(HERE, "model", "choice_cnn_v2.onnx"))
    a = ap.parse_args()
    X, Y = [], []
    for s in a.synth.split(","):
        d = np.load(os.path.join(HERE, "data", s, "crops.npz"))
        X += list(d["x"]); Y += list(d["y"])
    Y = np.array(Y)
    out = os.path.join(HERE, "data", "review")
    os.makedirs(out, exist_ok=True)
    print("pictures", len(Y), dict(zip(C, np.bincount(Y, minlength=len(C)).tolist())))
    # 1. same picture, two labels
    seen = collections.defaultdict(set)
    for x, y in zip(X, Y):
        seen[hashlib.md5(x.tobytes()).hexdigest()].add(int(y))
    print("1. same picture with two labels:", sum(1 for v in seen.values() if len(v) > 1))
    # 2. radio_off with ink in the centre
    ro = np.where(Y == C.index("radio_off"))[0]
    bad2 = [i for i in ro if centre_ink(X[i]) > 0.3]
    print(f"2. radio_off with ink in the centre: {len(bad2)} / {len(ro)}")
    sheet([X[i] for i in bad2], os.path.join(out, "audit_radio_off_centre.png"))
    # 2b. a radio whose inside is solid (no ring visible): alone it is a plain dot, not a control
    def solid(x):
        g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(int)
        n = g.shape[0]
        yy, xx = np.mgrid[:n, :n]
        r = np.hypot(yy - (n - 1) / 2, xx - (n - 1) / 2) / (n / 1.35 / 2)
        ctr, mid, ring = (np.median(g[r < 0.15]), np.median(g[(r > 0.35) & (r < 0.6)]),
                          np.median(g[(r > 0.75) & (r < 0.92)]))
        return max(ctr, mid, ring) - min(ctr, mid, ring) < 25 and abs(mid - np.median(g[r > 1.2])) > 30
    rr = np.where(np.isin(Y, [C.index("radio_off"), C.index("radio_on")]))[0]
    bad2b = [i for i in rr if solid(X[i])]
    print(f"2b. radio drawn as a solid disc (no ring, no dot): {len(bad2b)} / {len(rr)}")
    sheet([X[i] for i in bad2b], os.path.join(out, "audit_radio_solid.png"))
    # 3. check_off drawn round
    co = np.where(Y == C.index("check_off"))[0]
    rn = [roundness(X[i]) for i in co]
    bad3 = [i for i, r in zip(co, rn) if r < 0.25]
    print(f"3. check_off with an empty-corner (round) frame: {len(bad3)} / {len(co)}")
    sheet([X[i] for i in bad3], os.path.join(out, "audit_check_off_round.png"))
    # 4. another model very sure of another class
    net = cv2.dnn.readNetFromONNX(a.model)
    P = []
    for k in range(0, len(X), 512):
        net.setInput(np.stack([prep(x) for x in X[k:k + 512]]))
        z = net.forward(); z = np.exp(z - z.max(1, keepdims=True)); P.append(z / z.sum(1, keepdims=True))
    P = np.concatenate(P)
    pr, pp = P.argmax(1), P.max(1)
    bad4 = np.where((pr != Y) & (pp > 0.9))[0]
    pairs = collections.Counter(f"{C[Y[i]]}->{C[pr[i]]}" for i in bad4)
    print(f"4. read very surely as another class by {os.path.basename(a.model)}: {len(bad4)}", dict(pairs.most_common(10)))
    for pair in pairs:
        idx = [i for i in bad4 if f"{C[Y[i]]}->{C[pr[i]]}" == pair]
        sheet([X[i] for i in idx], os.path.join(out, f"audit_{pair.replace('->', '_as_')}.png"))


if __name__ == "__main__":
    main()
