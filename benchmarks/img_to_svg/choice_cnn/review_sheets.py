"""Numbered contact sheets of the real "other" crops the current model finds most control-like, for a second
opinion (a person or a vision model) on label noise. Writes data/review/sheet_K.png + data/review/index.json.
    python review_sheets.py --neg real_neg2.npz --top 200"""
import argparse, json, os
import cv2, numpy as np
from artemis.vision.svg_convert.choice_cnn import MODEL, prep

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--neg", default="real_neg2.npz"); ap.add_argument("--top", type=int, default=200)
    a = ap.parse_args()
    x = np.load(os.path.join(HERE, "data", a.neg))["x"]
    net = cv2.dnn.readNetFromONNX(os.path.join(MODEL, "choice_cnn.onnx"))
    net.setInput(np.stack([prep(c) for c in x])); z = net.forward()
    p = np.exp(z - z.max(1, keepdims=True)); p /= p.sum(1, keepdims=True)
    order = np.argsort(p[:, 6])[:a.top]  # least "other" first
    out = os.path.join(HERE, "data", "review"); os.makedirs(out, exist_ok=True)
    idx = {}
    for k in range(0, len(order), 40):
        tiles = []
        for j, i in enumerate(order[k:k + 40]):
            n = k + j + 1
            idx[n] = int(i)
            t = cv2.resize(x[i], (96, 96), interpolation=cv2.INTER_CUBIC)
            t = cv2.copyMakeBorder(t, 0, 22, 2, 2, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            cv2.putText(t, str(n), (4, 113), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 200), 2, cv2.LINE_AA)
            tiles.append(t)
        tiles += [np.full_like(tiles[0], 255)] * ((-len(tiles)) % 8)
        cv2.imwrite(os.path.join(out, f"sheet_{k // 40 + 1}.png"),
                    np.vstack([np.hstack(tiles[r:r + 8]) for r in range(0, len(tiles), 8)]))
    json.dump(idx, open(os.path.join(out, "index.json"), "w"))
    print("sheets", (len(order) + 39) // 40, "crops", len(order))


if __name__ == "__main__":
    main()
