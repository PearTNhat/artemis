"""Train a tiny CNN that names an icon from its binary ink mask (32x32), using only the Material Icons fonts.

No screenshots or XML are used for training. Each glyph of the four Material Icons styles (filled, outlined,
round, sharp) is rendered once at high resolution, then every training sample degrades it the way a real icon is
degraded before it reaches the classifier:
  * rendered small (12-56 px) with anti-aliasing, blurred, noised, thresholded (strokes thicker / thinner),
  * optionally redrawn from a simplified contour (findContours + approxPolyDP, like img_to_svg._icon_path),
  * optionally with a ring or rounded box around it (icon inside a circular / square button),
  * cropped to its ink and fitted into a 32x32 box (same normalisation as icon_match._norm_mask).
Names whose glyphs are pixel-identical (aliases) share one class.

Needs torch (run it from a separate env, not the ARTEMIS project env):
    python train_icon_cnn.py --out assets/icon_cnn [--epochs 30]
Writes icon_cnn.onnx and classes.json; inference is icon_cnn.py (OpenCV DNN, no torch).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets", "material")
STYLES = [("MaterialIcons-Regular.ttf", "MaterialIcons-Regular.codepoints"),
          ("MaterialIconsOutlined-Regular.otf", "MaterialIconsOutlined-Regular.codepoints"),
          ("MaterialIconsRound-Regular.otf", "MaterialIconsRound-Regular.codepoints"),
          ("MaterialIconsSharp-Regular.otf", "MaterialIconsSharp-Regular.codepoints")]
N = 32
BASE = 128


def norm_mask(m: np.ndarray) -> np.ndarray | None:
    """Same as icon_match._norm_mask: crop to ink, fit centred into N x N keeping aspect."""
    ys, xs = np.nonzero(m)
    if len(xs) < 4:
        return None
    m = m[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    h, w = m.shape
    k = (N - 2) / max(h, w)
    nh, nw = max(1, round(h * k)), max(1, round(w * k))
    im = cv2.resize(m.astype(np.uint8) * 255, (nw, nh), interpolation=cv2.INTER_LINEAR)
    out = np.zeros((N, N), bool)
    y0, x0 = (N - nh) // 2, (N - nw) // 2
    out[y0: y0 + nh, x0: x0 + nw] = im > 96
    return out


def render_glyphs():
    """{class index: [base glyph images 128x128 uint8]}, class names (aliases joined by '|')."""
    by_name: dict[str, list[np.ndarray]] = {}
    for font_file, cp_file in STYLES:
        font = ImageFont.truetype(os.path.join(ASSETS, font_file), 96)
        for line in open(os.path.join(ASSETS, cp_file), encoding="utf-8"):
            name, hexcp = line.split()
            im = Image.new("L", (BASE, BASE), 0)
            ImageDraw.Draw(im).text((16, 16), chr(int(hexcp, 16)), font=font, fill=255)
            a = np.asarray(im)
            if (a > 128).sum() < 20:
                continue
            by_name.setdefault(name, []).append(a)
    # aliases: names whose filled glyph normalises to the same mask share one class
    groups: dict[bytes, list[str]] = {}
    for name, ims in by_name.items():
        m = norm_mask(ims[0] > 128)
        groups.setdefault(m.tobytes(), []).append(name)
    classes, glyphs = [], []
    # extra class not in the font: round letter avatar (filled circle with a letter cut out, or a letter in a ring)
    av = []
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX):
            for filled in (True, False):
                for scale, thick in ((1.3, 3), (1.8, 4), (2.4, 6)):  # letter takes 35-75% of the circle
                    a = np.zeros((BASE, BASE), np.uint8)
                    cv2.circle(a, (64, 64), 58, 255, -1 if filled else 6, lineType=cv2.LINE_AA)
                    (tw, th), _ = cv2.getTextSize(ch, font, scale, thick)
                    cv2.putText(a, ch, (64 - tw // 2, 64 + th // 2), font, scale, 0 if filled else 255, thick, cv2.LINE_AA)
                    av.append(a)
    classes.append("letter_avatar")
    glyphs.append(av)
    for names in groups.values():
        names.sort(key=lambda s: (len(s), s))
        classes.append("|".join(names))
        seen, ims = set(), []
        for n in names:
            for a in by_name[n]:
                key = norm_mask(a > 128).tobytes()
                if key not in seen:
                    seen.add(key)
                    ims.append(a)
        glyphs.append(ims)
    return classes, glyphs


def polygonize(m: np.ndarray, eps: float) -> np.ndarray:
    """Redraw a mask from simplified contours with even-odd fill (what the SVG path keeps)."""
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros(m.shape, np.uint8)
    for c in cs:
        if cv2.contourArea(c) < 2:
            continue
        a = cv2.approxPolyDP(c, eps, True)
        if len(a) < 3:
            continue
        one = np.zeros_like(out)
        cv2.fillPoly(one, [a], 1)
        out ^= one
    return out.astype(bool)


def degrade(base: np.ndarray, rng: random.Random) -> np.ndarray:
    a = base.astype(np.float32) / 255.0
    if rng.random() < 0.3:  # icon inside a ring / rounded box (button outline)
        pad = rng.randint(14, 30)
        c = np.zeros((BASE + 2 * pad, BASE + 2 * pad), np.float32)
        c[pad:pad + BASE, pad:pad + BASE] = a
        th = rng.randint(3, 8)
        S = c.shape[0]
        if rng.random() < 0.6:
            cv2.circle(c, (S // 2, S // 2), S // 2 - th, 1.0, th)
        else:
            r = rng.randint(8, 30)
            cv2.rectangle(c, (th, th), (S - th, S - th), 1.0, th, lineType=cv2.LINE_AA) if r < 10 else \
                cv2.ellipse(c, (S // 2, S // 2), (S // 2 - th, S // 2 - th), 0, 0, 360, 1.0, th)
        a = c
    if rng.random() < 0.5:  # small rotation / shear / aspect change
        S = a.shape[0]
        M = cv2.getRotationMatrix2D((S / 2, S / 2), rng.uniform(-6, 6), 1.0)
        M[0, 1] += rng.uniform(-0.06, 0.06)
        M[0, 0] *= rng.uniform(0.9, 1.1)
        a = cv2.warpAffine(a, M, (S, S))
    s = rng.randint(12, 56)  # on-screen size in pixels
    small = cv2.resize(a, (s, s), interpolation=cv2.INTER_AREA)
    if rng.random() < 0.4:
        small = cv2.GaussianBlur(small, (3, 3), rng.uniform(0.3, 0.9))
    small = small + np.float32(rng.uniform(0, 0.12)) * np.random.randn(*small.shape).astype(np.float32)
    up = rng.choice([1, 2, 3])  # screenshots are sometimes upscaled before vectorising
    if up > 1:
        small = cv2.resize(small, (s * up, s * up), interpolation=cv2.INTER_LINEAR)
    m = small > rng.uniform(0.3, 0.7)  # threshold -> thicker / thinner strokes
    if rng.random() < 0.5:
        m = polygonize(m, rng.uniform(0.6, 2.0) * up)
    r = rng.random()
    if r < 0.1:
        m = cv2.dilate(m.astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool)
    elif r < 0.2:
        m = cv2.erode(m.astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool)
    out = norm_mask(m)
    return out if out is not None else norm_mask(base > 128)


class GlyphSet(torch.utils.data.Dataset):
    def __init__(self, glyphs, per_class: int, seed: int):
        self.glyphs, self.per_class, self.seed = glyphs, per_class, seed
        self.epoch = 0

    def __len__(self):
        return len(self.glyphs) * self.per_class

    def __getitem__(self, i):
        c = i % len(self.glyphs)
        rng = random.Random(hash((self.seed, self.epoch, i)))
        np.random.seed(rng.randrange(2 ** 31))
        m = degrade(rng.choice(self.glyphs[c]), rng)
        return torch.from_numpy(m.astype(np.float32))[None], c


class IconCNN(nn.Module):
    def __init__(self, n_classes: int, w: int = 48):
        super().__init__()

        def block(i, o):
            return nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True),
                                 nn.Conv2d(o, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True))
        self.f = nn.Sequential(block(1, w), nn.MaxPool2d(2), block(w, 2 * w), nn.MaxPool2d(2),
                               block(2 * w, 4 * w), nn.MaxPool2d(2), block(4 * w, 4 * w))
        self.head = nn.Sequential(nn.Flatten(), nn.Dropout(0.2), nn.Linear(4 * w * 16, 256), nn.ReLU(inplace=True),
                                  nn.Linear(256, n_classes))

    def forward(self, x):
        x = self.f(x)  # 4x4 spatial map kept (position of strokes matters: arrow left vs right)
        return self.head(x)


def load_extra_glyphs(extra_dir: str, classes: list[str], glyphs: list[list[np.ndarray]]) -> int:
    """Merge real-app icon PNGs from ``<extra_dir>/<snake_label>/*.png`` into (classes, glyphs)."""
    if not extra_dir or not os.path.isdir(extra_dir):
        return 0
    name_to_idx: dict[str, int] = {}
    for idx, cls in enumerate(classes):
        for alias in cls.split("|"):
            name_to_idx[alias] = idx
    added = 0
    for label_name in sorted(os.listdir(extra_dir)):
        sub = os.path.join(extra_dir, label_name)
        if not os.path.isdir(sub):
            continue
        ims = []
        for fn in sorted(os.listdir(sub)):
            if not fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                continue
            img = cv2.imread(os.path.join(sub, fn), cv2.IMREAD_GRAYSCALE)
            if img is None or img.size == 0:
                continue
            _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            border = np.concatenate([bw[0], bw[-1], bw[:, 0], bw[:, -1]])
            ink = (255 - bw) if border.mean() >= 127.5 else bw
            if (ink > 128).sum() < 4:
                continue
            # Fit centred into BASE x BASE canvas like Material glyphs
            ys, xs = np.nonzero(ink > 128)
            crop = ink[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
            h, w = crop.shape
            k = (BASE - 24) / max(h, w)
            nh, nw = max(1, round(h * k)), max(1, round(w * k))
            resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_LINEAR)
            canvas = np.zeros((BASE, BASE), np.uint8)
            y0, x0 = (BASE - nh) // 2, (BASE - nw) // 2
            canvas[y0: y0 + nh, x0: x0 + nw] = resized
            ims.append(canvas)
        if not ims:
            continue
        if label_name in name_to_idx:
            glyphs[name_to_idx[label_name]].extend(ims)
        else:
            name_to_idx[label_name] = len(classes)
            classes.append(label_name)
            glyphs.append(ims)
        added += len(ims)
    return added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "assets", "icon_cnn"))
    ap.add_argument("--extra-dir", default="", help="Optional folder <label>/*.png exported by icon_studio")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--per-class", type=int, default=24, help="degraded samples per class per epoch")
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()
    classes, glyphs = render_glyphs()
    extra_n = load_extra_glyphs(args.extra_dir, classes, glyphs)
    if extra_n:
        print(f"merged {extra_n} real-app icon samples from {args.extra_dir}", flush=True)
    print(f"{len(classes)} classes from {sum(map(len, glyphs))} glyph images ({time.time() - t0:.0f}s)", flush=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = IconCNN(len(classes)).to(dev)
    print(f"{sum(p.numel() for p in model.parameters()) / 1e6:.2f}M params on {dev}", flush=True)
    train = GlyphSet(glyphs, args.per_class, seed=1)
    val = GlyphSet(glyphs, 2, seed=999)
    dl = torch.utils.data.DataLoader(train, batch_size=args.batch, shuffle=True, num_workers=args.workers,
                                     persistent_workers=True, drop_last=True)
    vl = torch.utils.data.DataLoader(val, batch_size=1024, num_workers=args.workers)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=3e-3, total_steps=args.epochs * len(dl))
    for ep in range(args.epochs):
        train.epoch = ep
        model.train()
        tl, n = 0.0, 0
        for x, y in dl:
            x, y = x.to(dev, non_blocking=True), y.to(dev, non_blocking=True)
            loss = F.cross_entropy(model(x), y, label_smoothing=0.1)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
            tl += loss.item() * len(y)
            n += len(y)
        model.eval()
        ok = tot = 0
        with torch.no_grad():
            for x, y in vl:
                p = model(x.to(dev)).argmax(1).cpu()
                ok += (p == y).sum().item()
                tot += len(y)
        print(f"epoch {ep + 1}/{args.epochs} loss {tl / n:.3f} val-acc {ok / tot:.3f} ({time.time() - t0:.0f}s)",
              flush=True)
    model.eval().cpu()
    torch.save(model.state_dict(), os.path.join(args.out, "icon_cnn.pt"))
    torch.onnx.export(model, torch.zeros(1, 1, N, N), os.path.join(args.out, "icon_cnn.onnx"),
                      input_names=["mask"], output_names=["logits"], opset_version=13, dynamo=False)
    json.dump(classes, open(os.path.join(args.out, "classes.json"), "w"))
    print("saved", args.out, flush=True)


if __name__ == "__main__":
    main()
