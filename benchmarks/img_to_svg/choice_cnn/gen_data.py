"""Synthetic training data for the choice-control classifier (radio / checkbox / switch, on / off, or not a
control). Pages of randomly styled controls are drawn with HTML/CSS and screenshotted with headless Chrome at
several pixel densities; every control sits at a known place, so the label comes from the page itself.

    python gen_data.py --pages 160 --out data/synth      # writes crops_*.npz (uint8 crops + labels)

No phone XML, no screenshots of real apps: the real screens stay for measuring only.
"""
from __future__ import annotations

import argparse
import colorsys
import json
import os
import random
import subprocess
import tempfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MAT = os.path.join(os.path.dirname(HERE), "assets", "material")
CLASSES = ["radio_off", "radio_on", "check_off", "check_on", "switch_off", "switch_on", "other"]
CELL_W, CELL_H, COLS, ROWS = 104, 58, 4, 24  # css px; page = 416 x 1392
CROP = 40  # stored crop size (training resizes to 32 with jitter)


def rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def accent():
    return rgb(random.random(), random.uniform(0.45, 1.0), random.uniform(0.35, 0.95))


def theme():
    if random.random() < 0.28:  # dark
        v = random.uniform(0.04, 0.2)
        return dict(bg=rgb(random.random(), random.uniform(0, 0.25), v), fg=rgb(0, 0, random.uniform(0.7, 0.95)),
                    line=rgb(0, 0, random.uniform(0.45, 0.75)), dark=True)
    v = random.uniform(0.9, 1.0)
    return dict(bg=rgb(random.random(), random.uniform(0, 0.08), v), fg=rgb(0, 0, random.uniform(0.05, 0.3)),
                line=rgb(0, 0, random.uniform(0.35, 0.8)), dark=False)


def tick(color, size, thick):
    w, h = size * 0.28, size * 0.55
    return (f'<i style="position:absolute;left:50%;top:44%;width:{w:.1f}px;height:{h:.1f}px;border:solid {color};'
            f'border-width:0 {thick}px {thick}px 0;transform:translate(-50%,-50%) rotate(45deg)"></i>')


def control(kind: str, on: bool, th: dict) -> tuple[str, float, float]:
    """HTML of one control (absolutely positioned box of w x h css px, centred on its own origin)."""
    acc = accent()
    off_line = th["line"] if random.random() < 0.7 else acc
    faint = random.random() < 0.2  # hairline, low-contrast outline (Bootstrap / Bulma / native)
    if faint:
        off_line = rgb(0, 0, random.uniform(0.25, 0.4) if th["dark"] else random.uniform(0.72, 0.88))
    disabled = random.random() < 0.15
    op = f"opacity:{random.uniform(0.3, 0.5):.2f};" if disabled else ""
    if kind in ("radio", "check"):
        # Classes follow the SHAPE seen in the crop (the crop shows no HTML), so no picture carries two labels:
        #   radio = a circle; selected = a dot / light dot inside (never a tick)
        #   check = a square or a slightly rounded square (corner <= 30% of the side, never a circle);
        #           selected = a tick INSIDE the frame (filled + white tick, or frame + coloured tick)
        # A circle is ALWAYS a radio (user's convention, 15/12): no round checkbox is drawn.
        s = random.uniform(9, 13) if random.random() < SMALL else random.uniform(13, 30)  # tiny native boxes
        max_bw = max(1.0, min(2.6, s * 0.13))  # keep ring thin on tiny boxes so radio_off never looks like a filled disc
        bw = 1 if faint else round(random.uniform(1.0, max_bw), 1)
        rad = "50%" if kind == "radio" else f"{random.choice([0, 0.08, 0.12, 0.16, 0.2, 0.25, 0.3]) * s:.1f}px"
        inner = ""
        fill = "transparent" if random.random() < 0.6 else th["bg"]
        line = off_line
        if on:
            mode = random.random()
            if kind == "radio":
                dot = random.uniform(0.35, 0.65) * s
                if mode < 0.65:  # ring + dot
                    line = acc
                    inner = (f'<i style="position:absolute;left:50%;top:50%;width:{dot:.1f}px;height:{dot:.1f}px;'
                             f'border-radius:50%;background:{acc};transform:translate(-50%,-50%)"></i>')
                else:  # filled disc, light dot (a plain disc without a dot is NOT drawn: alone it is a colour dot)
                    line, fill = acc, acc
                    inner = (f'<i style="position:absolute;left:50%;top:50%;width:{dot * 0.6:.1f}px;height:{dot * 0.6:.1f}px;'
                             f'border-radius:50%;background:{th["bg"] if random.random() < 0.5 else "#fff"};'
                             f'transform:translate(-50%,-50%)"></i>')
            else:
                if mode < 0.55:  # filled + white tick
                    line, fill = acc, acc
                    inner = tick("#fff" if random.random() < 0.85 else th["bg"], s, max(1.5, s / 10))
                else:  # outline + coloured tick (a tick is always inside its frame: no bare tick)
                    line = acc if random.random() < 0.5 else off_line
                    inner = tick(acc, s, max(1.5, s / 9))
        if disabled and random.random() < 0.5:
            line = th["line"]
        if disabled and not on and kind == "check" and random.random() < 0.4:
            fill = th["line"]  # a greyed-out checkbox drawn as a grey-filled square (a filled circle alone = a dot)
        html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;box-sizing:border-box;'
                f'border:{bw}px solid {line};border-radius:{rad};background:{fill};{op}">{inner}</div>')
        return html, s, s
    # switch
    h = random.uniform(12, 30)
    w = h * random.uniform(1.55, 2.3)
    style = random.random()
    knob_on = acc if random.random() < 0.4 else "#fff"
    if style < 0.5:  # filled track (iOS / Material 2)
        track = acc if on else (th["line"] if random.random() < 0.7 else rgb(0, 0, random.uniform(0.6, 0.85)))
        k = h * random.uniform(0.78, 0.92)
        knob = "#fff" if on else rgb(0, 0, random.uniform(0.9, 1.0))
        tb = ""
    elif style < 0.8:  # Material 3: outlined track off, small knob off
        track = acc if on else th["bg"]
        tb = "" if on else f"border:{max(1.5, h / 14):.1f}px solid {th['line']};"
        k = h * (0.72 if on else 0.5)
        knob = (th["bg"] if random.random() < 0.6 else "#fff") if on else th["line"]
    else:  # thin track, big knob (Material 1)
        track = acc if on else th["line"]
        tb = ""
        k = h
        h_t = h * 0.6
        knob = acc if on else rgb(0, 0, random.uniform(0.85, 1.0))
        pos = (w - k) if on else 0
        html = (f'<div style="position:absolute;width:{w:.1f}px;height:{h:.1f}px;{op}">'
                f'<i style="position:absolute;left:0;right:0;top:{(h - h_t) / 2:.1f}px;height:{h_t:.1f}px;'
                f'border-radius:{h_t / 2:.1f}px;background:{track};opacity:.55"></i>'
                f'<i style="position:absolute;left:{pos:.1f}px;top:0;width:{k:.1f}px;height:{k:.1f}px;border-radius:50%;'
                f'background:{knob};box-shadow:0 1px 2px rgba(0,0,0,.35)"></i></div>')
        return html, w, h
    pad = (h - k) / 2
    pos = (w - k - pad) if on else pad
    html = (f'<div style="position:absolute;width:{w:.1f}px;height:{h:.1f}px;box-sizing:border-box;border-radius:{h / 2:.1f}px;'
            f'background:{track};{tb}{op}"><i style="position:absolute;left:{pos:.1f}px;top:50%;width:{k:.1f}px;'
            f'height:{k:.1f}px;border-radius:50%;background:{knob};transform:translateY(-50%);'
            f'box-shadow:0 1px 2px rgba(0,0,0,.25)"></i></div>')
    return html, w, h


SMALL = float(os.environ.get("CHOICE_SMALL", "0"))  # share of tiny (9-13 css px) radios / checkboxes
_GLYPHS = None
CONTROL_GLYPHS = ("radio", "check", "toggle", "circle", "square", "fish_eye", "lens", "done", "task_alt", "verified",
                  "adjust", "stop", "crop", "fiber_manual_record", "panorama", "blank", "indeterminate", "select",
                  "brightness_1", "trip_origin", "album", "donut", "contrast", "tonality", "rectangle", "dot")


def glyphs():
    global _GLYPHS
    if _GLYPHS is None:
        _GLYPHS = []
        for f in ("MaterialIcons-Regular.codepoints", "MaterialIconsOutlined-Regular.codepoints"):
            for ln in open(os.path.join(MAT, f)):
                p = ln.split()
                # glyphs that ARE choice controls (radio_button_checked, check_box, toggle_on, circle, lens…)
                # must not be taught as "other"
                if len(p) == 2 and not any(k in p[0] for k in CONTROL_GLYPHS):
                    _GLYPHS.append((f, p[1]))
    return _GLYPHS


def other(th: dict) -> tuple[str, float, float]:
    """Something that is not a choice control but looks small and boxy: an icon, a letter, an avatar, a badge."""
    s = random.uniform(13, 30)
    col = th["fg"] if random.random() < 0.6 else accent()
    r = random.random()
    if r < 0.55:
        f, cp = random.choice(glyphs())
        fam = "mi" if "Outlined" not in f else "mio"
        html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;font:{s:.1f}px/{s:.1f}px {fam};'
                f'color:{col};text-align:center">&#x{cp};</div>')
    elif r < 0.7:
        ch = random.choice("oOQ0e@cCaGDuUnm8B%&#")
        html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;font:{random.choice(["", "bold "])}{s:.1f}px/{s:.1f}px sans-serif;'
                f'color:{col};text-align:center">{ch}</div>')
    elif r < 0.85:  # avatar / badge: filled circle or rounded square with a letter or glyph
        rad = "50%" if random.random() < 0.6 else f"{s * 0.25:.1f}px"
        f, cp = random.choice(glyphs())
        inner = random.choice([random.choice("ABCDEHKLMNPT"), f'<span style="font-family:mi">&#x{cp};</span>'])
        html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;border-radius:{rad};background:{accent()};'
                f'color:#fff;font:bold {s * 0.55:.1f}px/{s:.1f}px sans-serif;text-align:center">{inner}</div>')
    elif r < 0.93:  # pill badge with short rating/count text (e.g. "4.6", "99+", "New") — must not read as switch
        h = random.uniform(13, 24)
        w = h * random.uniform(1.6, 2.4)
        txt = random.choice(["4.6", "4.9", "5.0", "99+", "12", "24", "New", "Hot", "PRO"])
        bg_c = accent() if random.random() < 0.5 else th["line"]
        fg_c = "#fff" if random.random() < 0.7 else th["fg"]
        html = (f'<div style="position:absolute;width:{w:.1f}px;height:{h:.1f}px;border-radius:{h / 2:.1f}px;'
                f'background:{bg_c};color:{fg_c};font:bold {h * 0.58:.1f}px/{h:.1f}px sans-serif;text-align:center">{txt}</div>')
        return html, w, h
    else:  # ring / box holding an icon (a button), or a photo-like patch
        if random.random() < 0.5:
            f, cp = random.choice(glyphs())
            rad = "50%" if random.random() < 0.6 else f"{s * 0.2:.1f}px"
            html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;box-sizing:border-box;border:1.5px solid {col};'
                    f'border-radius:{rad};color:{col};font:{s * 0.6:.1f}px/{s - 3:.1f}px mi;text-align:center">&#x{cp};</div>')
        else:
            stops = ",".join(accent() for _ in range(4))
            html = (f'<div style="position:absolute;width:{s:.1f}px;height:{s:.1f}px;border-radius:{random.choice(["4px", "50%", "0"])};'
                    f'background:linear-gradient({random.randint(0, 360)}deg,{stops})"></div>')
    return html, s, s


WORDS = ["Size M", "Ít đá", "Thêm trân châu", "Wi-Fi", "Dark theme", "Không", "Notifications", "Bình thường",
         "Giao nhanh", "Remember me", "Sữa yến mạch", "Topping", "Auto", "Bluetooth", "Kem cheese", "50% đường"]


def page(dpr: float, rnd: random.Random) -> tuple[str, list]:
    th = theme()
    cells, labels = [], []
    for k in range(COLS * ROWS):
        c, r = k % COLS, k // COLS
        x0, y0 = c * CELL_W, r * CELL_H
        pick = random.random()
        if pick < 0.2:
            cls = "other"
            html, w, h = other(th)
        else:
            kind = random.choices(["radio", "check", "switch"], [0.37, 0.37, 0.26])[0]
            on = random.random() < 0.5
            cls = {"radio": "radio", "check": "check", "switch": "switch"}[kind] + ("_on" if on else "_off")
            html, w, h = control(kind, on, th)
        cx = x0 + 6 + w / 2 if random.random() < 0.75 else x0 + CELL_W - 6 - w / 2
        cy = y0 + CELL_H / 2
        label = ""
        if random.random() < 0.7:
            lx = (cx + w / 2 + 6) if cx < x0 + CELL_W / 2 else x0 + 2
            lw = (x0 + CELL_W - lx) if cx < x0 + CELL_W / 2 else (cx - w / 2 - 6 - lx)
            if lw > 10:
                label = (f'<div style="position:absolute;left:{lx:.1f}px;top:{cy - 9:.1f}px;width:{lw:.1f}px;height:18px;'
                         f'overflow:hidden;white-space:nowrap;font:{random.randint(12, 16)}px sans-serif;color:{th["fg"]}">'
                         f'{random.choice(WORDS)}</div>')
        cells.append(f'<div style="position:absolute;left:{cx - w / 2:.2f}px;top:{cy - h / 2:.2f}px">{html}</div>{label}')
        labels.append((cls, cx, cy, w, h))
    css = (f"@font-face{{font-family:mi;src:url('file://{MAT}/MaterialIcons-Regular.ttf')}}"
           f"@font-face{{font-family:mio;src:url('file://{MAT}/MaterialIconsOutlined-Regular.otf')}}"
           f"body{{margin:0;background:{th['bg']};width:{COLS * CELL_W}px;height:{ROWS * CELL_H}px;position:relative}}"
           "i{display:block}")
    doc = f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{css}</style></head><body>{"".join(cells)}</body></html>'
    return doc, labels


def crop(img: np.ndarray, cx: float, cy: float, w: float, h: float, dpr: float) -> np.ndarray:
    side = max(w, h) * 1.35 * dpr
    x1, y1 = int(round(cx * dpr - side / 2)), int(round(cy * dpr - side / 2))
    s = int(round(side))
    H, W = img.shape[:2]
    pad = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_REPLICATE)
    c = pad[y1 + s:y1 + 2 * s, x1 + s:x1 + 2 * s]
    return cv2.resize(c, (CROP, CROP), interpolation=cv2.INTER_AREA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=160)
    ap.add_argument("--out", default=os.path.join(HERE, "data", "synth"))
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    random.seed(a.seed)
    os.makedirs(a.out, exist_ok=True)
    X, Y = [], []
    tmp = tempfile.mkdtemp()
    for p in range(a.pages):
        dpr = random.choice([1.5, 2.0, 2.625, 3.0, 3.5])
        doc, labels = page(dpr, random)
        hp, sp = os.path.join(tmp, "p.html"), os.path.join(tmp, "p.png")
        open(hp, "w").write(doc)
        subprocess.run(["google-chrome", "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        f"--window-size={COLS * CELL_W},{ROWS * CELL_H}", f"--force-device-scale-factor={dpr}",
                        "--allow-file-access-from-files", f"--screenshot={sp}", f"file://{hp}"],
                       capture_output=True, timeout=60)
        img = cv2.imread(sp)
        if img is None:
            continue
        for cls, cx, cy, w, h in labels:
            X.append(crop(img, cx, cy, w, h, dpr))
            Y.append(CLASSES.index(cls))
        if p % 20 == 0:
            print(p, len(X), flush=True)
            cv2.imwrite(os.path.join(a.out, f"page_{p}.png"), img)
    np.savez_compressed(os.path.join(a.out, "crops.npz"), x=np.array(X, np.uint8), y=np.array(Y, np.int64))
    json.dump(CLASSES, open(os.path.join(a.out, "classes.json"), "w"))
    print("done", len(X))


if __name__ == "__main__":
    main()
