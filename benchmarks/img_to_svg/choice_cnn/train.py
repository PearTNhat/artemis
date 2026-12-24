"""Train the choice-control classifier: 32x32 colour crop -> radio_off/on, check_off/on, switch_off/on, other.

Training data: data/synth/crops.npz (gen_data.py) + data/real_neg.npz (real_negatives.py, "other" only).
Measured after every epoch on data/eval_real.npz and data/eval_styles.npz (never trained on).
Needs torch (separate env):  python train.py --epochs 25  -> model/choice_cnn.onnx + classes.json
To ship it: copy them to artemis/vision/svg_convert/models/ (classes.json as choice_cnn_classes.json).
Inference: choice_cnn.py (OpenCV DNN, no torch).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = ["radio_off", "radio_on", "check_off", "check_on", "switch_off", "switch_on", "other"]
N = 32


def prep(crop: np.ndarray) -> np.ndarray:
    """40x40 BGR crop -> 3x32x32 float: centre 36 px resized, each crop normalised on its own (the page colour,
    the accent and the brightness of the app do not matter, only the shape and the contrast)."""
    c = crop[2:38, 2:38] if crop.shape[0] == 40 else crop
    c = cv2.resize(c, (N, N), interpolation=cv2.INTER_AREA).astype(np.float32)
    c = (c - c.mean()) / (c.std() + 8.0)
    return c.transpose(2, 0, 1)


def augment(c: np.ndarray, rng: random.Random) -> np.ndarray:
    """A training crop degraded like a real one: framed a bit differently, smaller / blurred, JPEG, colours
    swapped or inverted, a little noise."""
    s = rng.uniform(0.82, 1.18)
    side = int(round(40 * s))
    dx, dy = rng.randint(-3, 3), rng.randint(-3, 3)
    pad = cv2.copyMakeBorder(c, 20, 20, 20, 20, cv2.BORDER_REPLICATE)
    x1, y1 = 20 + (40 - side) // 2 + dx, 20 + (40 - side) // 2 + dy
    c = cv2.resize(pad[max(0, y1):y1 + side, max(0, x1):x1 + side], (40, 40), interpolation=cv2.INTER_AREA)
    if rng.random() < 0.35:  # a small control on a low-resolution screen
        k = rng.uniform(0.35, 0.7)
        c = cv2.resize(cv2.resize(c, (max(8, int(40 * k)),) * 2, interpolation=cv2.INTER_AREA), (40, 40),
                       interpolation=cv2.INTER_LINEAR)
    if rng.random() < 0.2:
        c = cv2.GaussianBlur(c, (3, 3), rng.uniform(0.3, 0.9))
    if rng.random() < 0.5:
        _, enc = cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(55, 95)])
        c = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    if rng.random() < 0.5:
        c = c[:, :, rng.sample([0, 1, 2], 3)]
    if rng.random() < 0.1:
        c = 255 - c
    if rng.random() < 0.3:
        c = np.clip(c.astype(np.int16) + np.random.randint(-6, 7, c.shape), 0, 255).astype(np.uint8)
    return c


class Net(nn.Module):
    def __init__(self, n=len(CLASSES)):
        super().__init__()
        ch = [3, 24, 48, 96]
        self.convs = nn.ModuleList()
        for a, b in zip(ch, ch[1:]):
            self.convs.append(nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(),
                                            nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(), nn.MaxPool2d(2)))
        self.head = nn.Sequential(nn.Flatten(), nn.Linear(96 * 4 * 4, 128), nn.ReLU(), nn.Dropout(0.3), nn.Linear(128, n))

    def forward(self, x):
        for c in self.convs:
            x = c(x)
        return self.head(x)


def load_eval(name):
    p = os.path.join(HERE, "data", f"eval_{name}.npz")
    if not os.path.exists(p):
        return None
    d = np.load(p)
    return np.stack([prep(c) for c in d["x"]]), d["y"] if "y" in d else np.full(len(d["x"]), 6), d["meta"]


def evaluate(net, ev):
    net.eval()
    with torch.no_grad():
        p = F.softmax(net(torch.from_numpy(ev[0])), 1).numpy()
    pred = p.argmax(1)
    return float((pred == ev[1]).mean()), pred, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--out", default=os.path.join(HERE, "model"))
    ap.add_argument("--synth", default="synth", help="comma-separated folders under data/ holding crops.npz")
    ap.add_argument("--neg", default="real_neg.npz", help="real 'other' crops under data/")
    ap.add_argument("--drop", default="", help="file with indexes of --neg crops to leave out (one per line)")
    a = ap.parse_args()
    torch.manual_seed(0)
    rng = random.Random(0)
    X, Y = [], []
    for sd in a.synth.split(","):
        d = np.load(os.path.join(HERE, "data", sd, "crops.npz"))
        X += list(d["x"]); Y += list(d["y"])
    rn = os.path.join(HERE, "data", a.neg)
    if os.path.exists(rn):
        neg = np.load(rn)["x"]
        if a.drop:
            drop = {int(l) for l in open(a.drop) if l.strip()}
            neg = np.array([c for i, c in enumerate(neg) if i not in drop])
        X += list(neg) * 2
        Y += [CLASSES.index("other")] * (2 * len(neg))
    Y = np.array(Y)
    # 10% of the training pictures held out to pick the epoch: the measuring sets never choose the model
    vrng = np.random.default_rng(7)
    vmask = vrng.random(len(X)) < 0.1
    VX = np.stack([prep(X[i]) for i in np.where(vmask)[0]]); VY = Y[vmask]
    X = [X[i] for i in np.where(~vmask)[0]]; Y = Y[~vmask]
    print("train", len(X), "val", len(VY), np.bincount(Y, minlength=len(CLASSES)), flush=True)
    evs = {n: load_eval(n) for n in ("real", "styles", "realneg")}
    net = Net()
    opt = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 3e-3, total_steps=a.epochs * (len(X) // 128 + 1))
    best = -1
    os.makedirs(a.out, exist_ok=True)
    for ep in range(a.epochs):
        net.train()
        t0 = time.time()
        order = np.random.permutation(len(X))
        tot = 0.0
        for k in range(0, len(order), 128):
            idx = order[k:k + 128]
            xb = torch.from_numpy(np.stack([prep(augment(X[i], rng)) for i in idx]))
            yb = torch.from_numpy(Y[idx])
            loss = F.cross_entropy(net(xb), yb, label_smoothing=0.05)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tot += float(loss) * len(idx)
        msg = f"ep {ep} loss {tot / len(X):.3f} {time.time() - t0:.0f}s"
        score = 0.0
        for n, ev in evs.items():
            if ev is not None:
                acc, _, _ = evaluate(net, ev)
                msg += f" {n} {acc:.3f}"
                score += acc if n != "realneg" else 0.5 * acc
        net.eval()
        with torch.no_grad():
            vacc = float(sum((net(torch.from_numpy(VX[k:k + 512])).argmax(1).numpy() == VY[k:k + 512]).sum()
                             for k in range(0, len(VY), 512)) / len(VY))
        msg += f" | val {vacc:.4f}"
        print(msg, flush=True)
        if vacc >= best:  # the held-out training pictures pick the epoch, never the measuring sets
            best = vacc
            torch.save(net.state_dict(), os.path.join(a.out, "best.pt"))
    net.load_state_dict(torch.load(os.path.join(a.out, "best.pt")))
    print("picked by val", best, flush=True)
    net.eval()
    torch.onnx.export(net, torch.zeros(1, 3, N, N), os.path.join(a.out, "choice_cnn.onnx"), input_names=["x"],
                      output_names=["logits"], dynamic_axes={"x": {0: "n"}}, opset_version=13, dynamo=False)
    json.dump(CLASSES, open(os.path.join(a.out, "classes.json"), "w"))
    print("saved", os.path.join(a.out, "choice_cnn.onnx"))


if __name__ == "__main__":
    main()
