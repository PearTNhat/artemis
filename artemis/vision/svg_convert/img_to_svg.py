"""Ảnh chụp màn hình (PNG/JPG) -> SVG có ngữ nghĩa, không cần cây XML.

Khác với các thư viện vectorize (VTracer, Potrace) vẽ lại từng pixel thành hàng nghìn path, file này
chỉ xuất những gì một LLM cần để hiểu và bấm:

  <text>    chữ thật (OCR của ARTEMIS: RapidOCR tìm dòng + VietOCR đọc tiếng Việt)
  <rect>    khối màu (nút, chip, thẻ, thanh) và khung viền (ô nhập, thẻ có viền)
  <circle>  radio, kèm trạng thái checked / unchecked
  <rect>    checkbox, kèm trạng thái
  <path>    icon: đường viền đã giản lược của chính icon đó
  <rect>    vùng ảnh/minh hoạ (nhiều màu): chỉ đánh dấu "image"
  <line>    đường kẻ phân cách

Mỗi phần tử có thể bấm mang số thứ tự (data-i) và nhãn. Chữ có độ tương phản thấp so với nền được đánh dấu
"low-contrast" (thường là nút/chữ disabled).

Ý tưởng tìm khối dựa theo UIED (MulongXie/UIED, Apache-2.0): tách vùng bằng màu/gradient, lọc, gộp chữ vào khối.
Mọi ngưỡng tính theo tỉ lệ màn hình, không có luật riêng cho app nào.

Chạy trong .venv của ARTEMIS (cần opencv + OCR cục bộ):
  python -m artemis.vision.svg_convert.img_to_svg --image screen.jpg --out out/screen
  python -m artemis.vision.svg_convert.img_to_svg --serial emulator-5554 --out out/live
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import base64
import html
import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from artemis.utils.foreign_script import UNREAD, Reading, has_han, is_han_only, is_han_page, latin_only, lone_han, same_word

from .captioned_icons import detect_pictorial, find_captioned_icons
from .icon_vector import paths_svg, vectorize
from .icon_vector import compact_path
from .ocr_symbols import clean_repeated_ocr_words, reattach as reattach_symbols, split_symbols, starts_with_star
from .wireframe import _absolute, _text_fit, _text_x, to_wireframe
from .svg_compact import compact_svg, prune_dividers
from .glyph_icons import clean_block_labels, strip_text_from_icons, merge_split_icons, drop_cut_by_screen_edge, drop_cut_by_sheet, drop_glyph_text_in_icons, fill_empty_buttons, ink_box, solid_glyph_icon, trail_icon
from .thick_slider import thick_sliders
from .block_extend import drop_split_fills, extend_cut_blocks
from .photo_grow import grow_photos, photo_bands, snap_to_backdrop, snap_to_screen_edges
from .photo_frame import textured_frame
from .tinted_icons import tinted_icons
from .toolbar_icons import toolbar_icons
from .key_labels import normalize_key_rows, read_blank_keys
from .app_grid import complete_app_grid
from .dot_menus import free_dot_menus
from .sheet_handle import sheet_handles
from .lead_color import colored_lead_icon
from .bottom_bar import clip_under_bottom_bar
from .tab_bar import bottom_tab_bar
from .line_glyphs import fix_range_dash, merge_line_glyphs
from .line_match import ink_of, same_line

_REREAD: list[tuple[tuple, str, str]] = []  # (box, text as read, text without the invented words) of this screen
_DROPPED_LINES: list = []  # hộp các dòng chữ bị bỏ vì nằm trên ảnh (dùng làm nhãn để tìm icon trên hình nền)


# --------------------------------------------------------------------------- #
# Kiểu dữ liệu
# --------------------------------------------------------------------------- #

@dataclass
class El:
    kind: str                      # text | block | outline | radio | checkbox | icon | image | divider
    box: tuple[int, int, int, int]  # x1, y1, x2, y2 (pixel ảnh)
    color: str = ""                # màu nền/màu chữ
    label: str = ""
    state: str = ""                # checked | unchecked | low-contrast
    radius: int = 0
    path: str = ""                 # path của icon
    children: list[int] = field(default_factory=list)
    lines: list = field(default_factory=list)  # các dòng của một đoạn: [(box, label, color, state)]
    track: str = ""                # màu rãnh của công tắc
    bg: str = ""                   # chữ: màu nền ngay sau chữ (đo trên ảnh)
    bold: bool = False             # chữ: nét dày (tiêu đề, nút)
    paths: list = field(default_factory=list)  # icon/avatar nhiều màu: [(màu, path)]
    i: int = -1                    # số thứ tự cho phần tử bấm được (-2: thêm sau bước đánh số, chờ đánh lại)
    thick: bool = False            # thanh trượt rãnh dày (viên thuốc tô một phần), không phải nét mảnh
    icon: str = ""                 # tên icon do model nhận icon đặt (icon_names.py) -> data-icon
    word: bool = False             # chữ: 2 ký tự mà cả hai model OCR đọc giống nhau (không phải icon)
    fill: str = ""                 # "solid" | "outline": độ đặc của icon trên ảnh thật (icon_names.py) -> data-fill

    @property
    def w(self):
        return self.box[2] - self.box[0]

    @property
    def h(self):
        return self.box[3] - self.box[1]

    @property
    def cx(self):
        return (self.box[0] + self.box[2]) / 2

    @property
    def cy(self):
        return (self.box[1] + self.box[3]) / 2


def _hex(bgr) -> str:
    b, g, r = (int(v) for v in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def _bgr(hex_color: str) -> np.ndarray:
    return np.array([int(hex_color[5:7], 16), int(hex_color[3:5], 16), int(hex_color[1:3], 16)], float)


def _iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if not inter:
        return 0.0
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def _overlap_frac(a, b) -> float:
    """Phần diện tích của hộp a nằm trong hộp b."""
    iw = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return iw * ih / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def _inside(inner, outer, slack=0.85) -> bool:
    """Phần lớn diện tích `inner` nằm trong `outer`."""
    ix = max(0, min(inner[2], outer[2]) - max(inner[0], outer[0]))
    iy = max(0, min(inner[3], outer[3]) - max(inner[1], outer[1]))
    area = max(1, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return ix * iy / area >= slack


def _dist(c1, c2) -> float:
    return float(np.linalg.norm(np.asarray(c1, float) - np.asarray(c2, float)))


# --------------------------------------------------------------------------- #
# 1. Chữ (OCR của ARTEMIS)
# --------------------------------------------------------------------------- #

_LINE_CACHE: list = []  # [(vector nét mực, chữ, nét mực)]: màn sau (chờ, cuộn) không phải đọc lại dòng đã gặp
_CACHE_MAX = 600


def _line_vec(ink):
    """Nét mực cắt sát chữ -> vector 64x16 đã chuẩn hoá. Hộp OCR của cùng một dòng lệch vài px sau khi cuộn, nét mực
    thì không (L-290)."""
    if ink is None:
        return None
    g = cv2.resize(ink, (64, 16), interpolation=cv2.INTER_AREA).astype(np.float32)
    g -= g.mean()
    n = float(np.linalg.norm(g))
    return g.ravel() / n if n > 1e-3 else None


def _cache_lookup(vec, ink) -> str | None:
    """Chữ của dòng đã đọc có cùng hình: tương quan cả dòng để lọc nhanh, rồi so từng ký tự (line_match)."""
    near = [(c, t2, ink2) for v2, t2, ink2 in _LINE_CACHE if (c := float(vec @ v2)) >= 0.9]
    near.sort(key=lambda n: -n[0])
    return next((t2 for _, t2, ink2 in near[:6] if same_line(ink, ink2)), None)


def _split_line(img, r) -> list[dict]:
    """Tách hộp dòng chữ tại:
      - khoảng trống >= 0.5 chiều cao dòng (khoảng cách giữa hai từ thường ~0.2–0.35), hoặc
      - chỗ kiểu chữ đổi: màu mực khác hẳn, hoặc một phần có gạch ngang phần kia không
        (giá mới cam | giá cũ xám gạch ngang | "-40%"). Khoảng trống ở đó có khi chỉ bằng khoảng giữa hai chữ số,
        nên chia theo cụm ký tự rồi gom cụm liền nhau cùng màu. Không tách thì giá cũ bị đọc gộp, mất gạch ngang."""
    if not r.get("unread") or not r.get("position"):
        return [r]
    x1, y1, x2, y2 = _box_of(r)
    h = y2 - y1
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0 or h < 6 or (x2 - x1) < 3 * h:
        return [r]
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    dist = np.linalg.norm(crop - np.median(border, axis=0), axis=2)
    ink = dist > 40  # đủ thấp để thấy chữ xám trên nền tối (lớp phủ mờ), vẫn trên nhiễu JPEG
    col = ink.any(axis=0)
    # cụm ký tự: chuỗi cột có mực, cách nhau >= 2 px; gaps[i] = độ rộng khoảng trống sau cụm i
    atoms, gaps = [], []
    idx = np.flatnonzero(col)
    if len(idx) == 0:
        return [r]
    a0 = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > 2:
            atoms.append((a0, prev + 1))
            gaps.append(i - prev - 1)
            a0 = i
        prev = i
    atoms.append((a0, prev + 1))
    if len(atoms) < 2:
        return [r]

    def color(a, b):
        if b - a < 0.3 * h:
            return None  # dấu chấm/phẩy, nét mảnh: màu đo lệch vì khử răng cưa, không dùng để so
        # chỉ dải giữa thân chữ: dấu thanh, icon nằm sát trên/dưới dòng (bánh xe giỏ hàng) không làm lệch màu mực
        r1, r2 = h // 4, max(h // 4 + 1, 3 * h // 4)
        d = dist[r1:r2, a:b]
        m = d >= max(40.0, float(np.percentile(d, 85)))
        return crop[r1:r2, a:b][m].mean(axis=0) if m.sum() >= 0.25 * h else None

    # gom cụm liền nhau (khoảng trống < 0.5h) cùng màu thành đoạn
    groups = [[0]]
    for i in range(1, len(atoms)):
        g = groups[-1]
        c1 = next((c for c in (color(*atoms[j]) for j in reversed(g)) if c is not None), None)
        c2 = color(*atoms[i])
        same = c1 is None or c2 is None or _dist(c1, c2) <= 70
        if gaps[i - 1] < 0.5 * h and same:
            g.append(i)
        else:
            groups.append([i])
    spans = [(atoms[g[0]][0], atoms[g[-1]][1]) for g in groups]
    # đoạn cùng màu nhưng một bên gạch ngang một bên không: tách thêm theo khoảng trống lớn nhất trong đoạn
    def strike(a, b):
        return b - a >= 1.5 * h and _strikethrough(img, (x1 + a, y1, x1 + b, y2))

    out_spans = []
    for (a, b), g in zip(spans, groups):
        cut = None
        for j in sorted(range(len(g) - 1), key=lambda j: -gaps[g[j]]):  # khoảng trống lớn trước
            if gaps[g[j]] < 0.2 * h:
                break
            m1, m2 = atoms[g[j]][1], atoms[g[j + 1]][0]
            if strike(a, m1) != strike(m2, b):
                cut = (m1, m2)
                break
        out_spans += [(a, cut[0]), (cut[1], b)] if cut else [(a, b)]
    if len(out_spans) < 2:
        return [r]
    out = []
    for a, b in out_spans:
        if b - a >= 0.4 * h:
            seg = dict(r)
            sx1, sx2 = x1 + a, x1 + b
            seg["position"] = [{"x": sx1, "y": y1}, {"x": sx2, "y": y1}, {"x": sx2, "y": y2}, {"x": sx1, "y": y2}]
            out.append(seg)
    return out or [r]


def _longest_run(row) -> int:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(np.int8), [0]])))
    return int((edges[1::2] - edges[::2]).max(initial=0))


def _strikethrough(img, box) -> bool:
    """Đường gạch ngang chữ: một hàng gần giữa dòng có mực phủ gần hết bề ngang (giá cũ)."""
    x1, y1, x2, y2 = box
    crop = img[y1:y2, x1:x2].astype(np.int16)
    h = y2 - y1
    if crop.size == 0 or h < 8:
        return False
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    ink = np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 50
    cov = ink.mean(axis=1)
    lo, hi = int(0.3 * h), int(0.72 * h)
    # nét gạch liền qua cả khe giữa các ký tự; nét ngang của chữ Hán thì đứt ở khe
    full = [i for i in range(lo, hi) if cov[i] >= 0.85 and _longest_run(ink[i]) >= 0.85 * ink.shape[1]]
    if not full or len(full) > max(2, 0.15 * h):
        return False  # không có hàng phủ kín, hoặc dải phủ kín quá dày (chữ đậm trên nền khối, không phải nét gạch)
    a, b = full[0], full[-1]
    # chỉ xét sát nét gạch: xa hơn là chân số 0, 9, phủ hơn nửa bề ngang (L-326)
    gap = max(2, int(0.12 * h))
    near = max(1, gap // 2)
    around = [cov[i] for i in [*range(max(0, a - gap - near), a - gap + 1), *range(b + gap, min(h, b + gap + near + 1))]]
    return bool(around) and max(around) < 0.6


def _box_of(r) -> tuple[int, int, int, int]:
    xs, ys = [p["x"] for p in r["position"]], [p["y"] for p in r["position"]]
    return max(0, min(xs)), max(0, min(ys)), max(xs), max(ys)


def _ring_clean(img, box, unit, pad_dp: float = 3) -> float:
    """Tỉ lệ pixel ở dải quanh dòng chữ (rộng ~3 dp) gần màu nền chủ đạo của dải đó.
    Chữ trên nền phẳng (nút, thẻ, trang) -> gần 1; chữ in trên ảnh chụp/banner -> thấp."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    p = max(2, int(pad_dp * unit))
    X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)
    reg = img[Y1:Y2, X1:X2].astype(np.int16)
    mask = np.ones(reg.shape[:2], bool)
    mask[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1] = False
    ring = reg[mask]
    if len(ring) < 20:
        return 1.0
    q = (ring // 16).astype(np.int32)
    code = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, cnt = np.unique(code, return_counts=True)
    dom = ring[code == vals[cnt.argmax()]].mean(axis=0)
    return float((np.linalg.norm(ring - dom, axis=1) < 28).mean())


def _lines_on_images(img, res) -> set[int]:
    """Dòng chữ nằm trên ảnh chụp/banner (chữ in trong ảnh sản phẩm, quảng cáo): bỏ trước khi đọc.
    Dấu hiệu chung: (a) nằm trong vùng ảnh 'bận' phát hiện từ pixel, hoặc (b) dải nền quanh dòng không phẳng."""
    H, W = img.shape[:2]
    unit = W / 360.0
    k = W / 360.0 if W > 720 else 1.0  # dò vùng ảnh trên bản 360 px ngang cho rẻ
    small = cv2.resize(img, (round(W / k), round(H / k)), interpolation=cv2.INTER_AREA) if k != 1.0 else img
    boxes = {n: _box_of(r) for n, r in enumerate(res) if r.get("position")}
    stexts = [El("text", tuple(int(v / k) for v in b)) for b in boxes.values()]
    sblocks, _ = detect_blocks(small, stexts, page_background(small))
    images = [tuple(int(v * k) for v in b) for b in
              _clip_by_blocks([im.box for im in detect_images(small, stexts, small.shape[1] / 360.0)], sblocks,
                              small.shape[1] / 360.0)]
    # khối màu phẳng không nằm gọn trong ảnh nào (nút CTA bị vùng ảnh lấn vào): chữ trong đó là chữ giao diện.
    # Mảng màu phẳng NẰM TRONG ảnh (nền banner, nhãn in trên ảnh sản phẩm) thì không tính.
    # Chỉ khối cỡ nút (cao <= 64 dp) không chứa ảnh: thẻ sản phẩm lớn cũng là "khối phẳng" nhưng chứa ảnh có chữ in.
    flat = [fb for fb in (tuple(int(v * k) for v in sb.box) for sb in sblocks)
            if fb[3] - fb[1] <= 64 * unit and not any(_inside(fb, im, 0.9) or _overlap_frac(im, fb) > 0.5
                                                      for im in images)]
    drop = set()
    for n, b in boxes.items():
        # nhãn nhỏ trên nền đặc (badge "Ad", "99+", "-40%") đè lên ảnh vẫn là thông tin -> giữ
        badge = _ring_clean(img, b, unit, 1) >= 0.85 and (b[2] - b[0]) < 90 * unit
        if badge:
            continue
        if _ring_clean(img, b, unit) < 0.55:
            drop.add(n)
        # chữ nằm gọn trong khối màu phẳng (nút CTA bị vùng ảnh lấn vào) là chữ giao diện, dù "nằm trong ảnh"
        elif any(_inside(b, im, 0.6) for im in images) and not any(_inside(b, fb, 0.9) for fb in flat):
            drop.add(n)
    return drop


def _han_beside(boxes: list, texts: list[str], n: int) -> int | None:
    """The Chinese text right after line ``n`` on its row, cut off by ``_split_line``; a dash may stand between."""
    x1, y1, x2, y2 = boxes[n]
    return next((m for m, b in enumerate(boxes) if m != n and is_han_only(texts[m]) and 0 <= b[0] - x2 <= 2 * (y2 - y1)
                 and y1 < (b[1] + b[3]) / 2 < y2), None)


def _read_wrapped_han(img, res: list[dict], fresh) -> None:
    """One Chinese character alone on a line may be an icon; right below a line that has them it is the rest of it."""
    texts, boxes = [r.get("text") or "" for r in res], [_box_of(r) for r in res]
    for n in fresh:
        if not 0 < len(texts[n]) <= 3 or has_han(texts[n]):
            continue
        x1, y1, x2, y2 = boxes[n]
        h = y2 - y1
        if any(abs(b[0] - x1) <= h // 2 and -h // 2 <= y1 - b[3] <= h
               and (has_han(texts[m]) or _han_beside(boxes, texts, m) is not None)
               for m, b in enumerate(boxes) if m != n):
            crop = img[max(0, y1 - h // 7):y2 + h // 7, max(0, x1 - h // 7):x2 + h // 7]
            res[n]["text"] = lone_han(Image.fromarray(crop[:, :, ::-1])) or texts[n]


def _confirm_stars(img, res: list[dict], fresh) -> None:
    """A "★" that starts a line is a picture: the icon model has the last word, not the recognizer (L-292)."""
    for n in fresh:
        text = res[n].get("text") or ""
        if text.startswith("★ ") and not starts_with_star(img, _box_of(res[n])):
            res[n]["text"] = text[2:]


def settle_labels(els: list[El], reread: list[tuple[tuple, str, str]]) -> None:
    """Take the invented words out of the finished labels. A row that cannot be read at all stays, under a neutral
    name; an icon has none."""
    for box, read, settled in reread:
        cx, cy, h = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[3] - box[1]
        for e in els:
            if e.kind in ("radio", "checkbox", "switch"):  # its label stands beside it, on up to three lines
                here = e.box[1] - 2 * h <= cy <= e.box[3] + 2 * h
            else:
                here = e.box[0] <= cx <= e.box[2] and e.box[1] <= cy <= e.box[3]
            if read not in e.label or not here:
                continue
            if settled != UNREAD:
                e.label = e.label.replace(read, settled, 1)
            elif e.label != read:
                e.label = " ".join(e.label.replace(read, " ", 1).split())
            else:
                e.label = "" if e.kind in ("icon", "image", "tile") else "(unread text)"


def _without_han(res: list[dict]) -> list[dict]:
    """The lines of a page that is not in Chinese, without the Chinese added to its names. A piece that was cut off its
    line goes back into it, so its ink is not taken for an icon."""
    if not any(has_han(r["text"]) for r in res) or is_han_page([r["text"] for r in res]):
        return res
    texts, boxes = [r["text"] for r in res], [_box_of(r) for r in res]
    joined: set[int] = set()
    for n, text in enumerate(texts):
        m = None if n in joined or is_han_only(text) else _han_beside(boxes, texts, n)
        if m is not None and m not in joined:
            a, b = boxes[n], boxes[m]
            joined |= {m, *(k for k, c in enumerate(boxes) if a[2] <= c[0] and c[2] <= b[0] and a[1] < (c[1] + c[3]) / 2 < a[3])}
            x1, y1, x2, y2 = a[0], min(a[1], b[1]), b[2], max(a[3], b[3])
            res[n] = {**res[n], "text": f"{text} {texts[m]}", "position": [
                {"x": x1, "y": y1}, {"x": x2, "y": y1}, {"x": x2, "y": y2}, {"x": x1, "y": y2}]}
    res = [r for n, r in enumerate(res) if n not in joined]
    return [{**r, "text": t} for r, t in zip(res, latin_only([r["text"] for r in res]))]


def detect_text(img_bytes: bytes, img=None, det_width: int | None = None, recognizer: str | None = None,
                skip_on_images: bool = True) -> list[El]:
    """OCR: tìm dòng (có thể trên ảnh thu nhỏ `det_width`), đọc chữ trên ảnh gốc; dòng đã gặp lấy từ cache."""
    import copy

    from artemis.utils.local_ocr import local_ocr_settings, read_unread, recognize_screenshot

    cfg = local_ocr_settings()
    if recognizer:
        cfg = copy.copy(cfg)
        object.__setattr__(cfg, "recognizer", recognizer)
    det_bytes, k = img_bytes, 1.0
    if det_width and img is not None and img.shape[1] > det_width:
        k = img.shape[1] / det_width
        small = cv2.resize(img, (det_width, round(img.shape[0] / k)), interpolation=cv2.INTER_AREA)
        det_bytes = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
    res = [dict(r) for r in recognize_screenshot(det_bytes, [], cfg)]
    if k != 1.0:
        for r in res:
            r["position"] = [{"x": int(p["x"] * k), "y": int(p["y"] * k)} for p in r.get("position") or []]
    if img is not None:  # một dòng phát hiện có khoảng trống lớn (giá mới | giá cũ | -40%, các tab sát nhau) -> tách
        res = [seg for r in res for seg in _split_line(img, r)]
        res = [split_symbols(img, r) for r in res]  # "≥4★": OCR reads only "4"; symbols go back after reading
    if img is not None and skip_on_images:  # chữ in trên ảnh: bỏ luôn, không tốn công đọc
        drop = _lines_on_images(img, res)
        _DROPPED_LINES[:] = [dict(r) for n, r in enumerate(res) if n in drop and r.get("position")]
        res = [r for n, r in enumerate(res) if n not in drop]
    vecs = {}
    if img is not None:  # dòng đã đọc ở màn trước (giống >= 0.95) -> lấy lại chữ, không gọi VietOCR
        for n, r in enumerate(res):
            if r.get("unread"):
                xs, ys = [p["x"] for p in r["position"]], [p["y"] for p in r["position"]]
                ink = ink_of(img[max(0, min(ys)):max(ys), max(0, min(xs)):max(xs)])
                vec = _line_vec(ink)
                if vec is None:
                    continue
                hit = _cache_lookup(vec, ink)
                if hit is None:  # dòng đã có trong bộ đệm thì không cần ghi thêm
                    vecs[n] = (vec, ink)
                if hit is not None:
                    r["text"] = hit
                    r.pop("unread", None)
    read_unread(img_bytes, res, cfg)
    if img is not None:
        reattach_symbols(res)
        _read_wrapped_han(img, res, vecs)
        _confirm_stars(img, res, vecs)
    for n, (vec, ink) in vecs.items():
        if res[n].get("text") and not res[n].get("unread"):
            _LINE_CACHE.append((vec, res[n]["text"], ink))
    del _LINE_CACHE[:-_CACHE_MAX]
    _REREAD.clear()
    for r in res:
        if r.get("text"):
            read, r["text"] = r["text"], clean_repeated_ocr_words(str(r["text"]).strip())
            if isinstance(read, Reading) and r.get("position"):
                _REREAD.append((_box_of(r), r["text"], clean_repeated_ocr_words(read.settled)))
    out = []
    for r in _without_han([r for r in res if (r.get("text") or "").strip() and r.get("position")]):
        t = r["text"].strip()
        pts = r.get("position") or []
        if not t or not pts:
            continue
        xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
        out.append(El("text", (min(xs), min(ys), max(xs), max(ys)), label=t))
    if img is not None:
        for t in out:
            x1, y1, x2, y2 = (max(0, v) for v in t.box)
            if len(t.label) == 2 and t.label.isalpha() and t.w < 1.3 * t.h and x2 > x1 and y2 > y1:
                t.word = same_word(Image.fromarray(np.ascontiguousarray(img[y1:y2, x1:x2, ::-1])), t.label)
    return out


def _luminance(bgr) -> float:
    c = np.asarray(bgr, float)[::-1] / 255.0
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def contrast_ratio(c1, c2) -> float:
    """Tỉ lệ tương phản WCAG (1..21). Chữ thường >= 4.5; chữ/nút disabled thường < 2.5."""
    l1, l2 = sorted((_luminance(c1), _luminance(c2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def _stroke_ratio(crop, bg) -> tuple[float, int]:
    """(độ dày nét chữ / chiều cao thân chữ, chiều cao thân chữ px). Tỉ lệ của chữ thường tuỳ font (Grab ~0.12,
    Settings Android ~0.15, MIUI ~0.19) nên chỉ so tương đối trong cùng màn (xem _mark_bold).
    Độ dày nét = 2 * diện tích mực (có khử răng cưa) / chu vi nét: liên tục, không bị lượng tử 2px như distance
    transform. Thân chữ = dải hàng chứa 80% mực ở giữa: không phụ thuộc dấu tiếng Việt, chữ hoa hay chân chữ (g, y),
    nên "COMBO 3 LY" và "SIGNATURE" cùng kiểu chữ cho cùng kết quả."""
    dd = np.linalg.norm(crop.astype(float) - bg, axis=2)
    fg = float(np.percentile(dd, 97)) if dd.size else 0.0
    if fg < 1:
        return 0.0, 0
    soft = np.clip(dd / fg, 0, 1)
    soft[soft < 0.15] = 0
    mask = (soft > 0.5).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    per = sum(cv2.arcLength(c, True) for c in contours)
    rows = soft.sum(axis=1)
    if per < 1 or rows.sum() <= 0:
        return 0.0, 0
    cum = np.cumsum(rows) / rows.sum()
    body = int(np.searchsorted(cum, 0.9) - np.searchsorted(cum, 0.1)) + 1
    return 2 * float(soft.sum()) / per / body, body


def _mark_bold(texts: list[El], strokes: list[tuple[float, int]], factor: float = 1.3) -> None:
    """Đậm = nét dày hơn hẳn (>= factor lần) trung vị các dòng cỡ thân chữ gần bằng (±30%) trên cùng màn.
    Không đủ 3 dòng cùng cỡ thì so với trung vị cả màn; màn quá ít chữ (< 3) thì không đánh dấu đậm.
    So tương đối nên cùng font + cùng kiểu luôn ra cùng kết quả, không phụ thuộc chữ hoa / dấu / độ phân giải."""
    valid = [(r, b) for r, b in strokes if b > 0 and r > 0]
    if len(valid) < 3:
        return
    page = float(np.median([r for r, _ in valid]))
    for t, (r, b) in zip(texts, strokes):
        if b <= 0 or r <= 0:
            t.bold = False
            continue
        near = [rr for rr, bb in valid if abs(bb - b) <= 0.3 * b]
        ref = float(np.median(near)) if len(near) >= 3 else page
        t.bold = r >= factor * ref


def text_colors(img, texts: list[El], low_contrast=2.5) -> None:
    """Màu chữ = nhóm pixel khác nền nhất trong hộp; nền = màu viền hộp. Tương phản WCAG thấp -> low-contrast."""
    H, W = img.shape[:2]
    strokes = []
    for t in texts:
        strokes.append((0.0, 0))
        x1, y1, x2, y2 = t.box
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
        crop = img[y1:y2, x1:x2].reshape(-1, 3).astype(float)
        if len(crop) < 4:
            continue
        border = np.concatenate([img[y1:y2, x1].reshape(-1, 3), img[y1:y2, x2 - 1].reshape(-1, 3),
                                 img[y1, x1:x2].reshape(-1, 3), img[y2 - 1, x1:x2].reshape(-1, 3)]).astype(float)
        bg = np.median(border, axis=0)
        d = np.linalg.norm(crop - bg, axis=1)
        ink = crop[d >= np.percentile(d, 85)]
        fg = ink.mean(axis=0) if len(ink) else bg
        t.color = _hex(fg)
        t.bg = _hex(bg)
        strokes[-1] = _stroke_ratio(img[y1:y2, x1:x2], bg)
        if contrast_ratio(fg, bg) < low_contrast:
            t.state = "low-contrast"
        # 1-2 characters are never a struck-out price; a lone "4", "+" or "t" has its own crossbar across its box
        if len(t.label.strip()) > 2 and _strikethrough(img, (x1, y1, x2, y2)):
            t.state = "strikethrough"
    _mark_bold(texts, strokes)


_X_HEIGHT = set("acemnorsuvwxz")
_DESCENT = set("gjpqy")


def fit_short_labels(img, texts: list[El], others: list[El] | None = None) -> None:
    """Nhãn 1-2 ký tự (phím, số trên nút): hộp OCR ôm sát mực nên cỡ chữ suy từ hộp lệch theo từng ký tự ("a" thấp,
    "t" cao, "4" hộp sát). Suy cỡ chữ từ chiều cao mực: chữ số / chữ hoa / nét lên ~0.72 cỡ chữ, chữ thường thấp
    ~0.52, có nét xuống (g, p, q, y) ~0.72 kể cả phần xuống. Rồi dựng lại hộp dòng để đường chân chữ trùng ảnh."""
    for t in texts:
        lab = t.label.strip()
        if not (1 <= len(lab) <= 2) or t.lines or not lab.isalnum():
            continue
        # hộp OCR có khi cắt cụt đầu/chân ký tự: đo trên vùng nới thêm 40% mỗi phía, lấy các cụm mực chạm hộp gốc
        x1, y1, x2, y2 = t.box
        p = int(0.4 * t.h)
        X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(img.shape[1], x2 + p), min(img.shape[0], y2 + p)
        ink = _ink(img, (X1, Y1, X2, Y2))
        if ink is None:
            continue
        n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
        keep = [k for k in range(1, n) if st[k][1] < y2 - Y1 and st[k][1] + st[k][3] > y1 - Y1
                and st[k][0] < x2 - X1 and st[k][0] + st[k][2] > x1 - X1 and st[k][4] >= 4]
        if not keep:
            continue
        # cụm chạm mép vùng nới = viền nút / hình bao (phím ⌫ có chữ "x" bên trong): không phải ký tự, bỏ qua dòng
        if any(st[k][0] == 0 or st[k][1] == 0 or st[k][0] + st[k][2] >= X2 - X1 or st[k][1] + st[k][3] >= Y2 - Y1
               for k in keep):
            continue
        top = min(st[k][1] for k in keep)
        bot = max(st[k][1] + st[k][3] for k in keep)
        ink_h, bottom = bot - top, Y1 + bot
        if ink_h < 4 or ink_h > 1.4 * t.h:
            continue  # mực cao hơn hẳn hộp OCR: đã lấy phải hình khác (viền, icon bao quanh), không phải ký tự này
        if set(lab) & _DESCENT:
            fs = ink_h / 0.72
            base = bottom - 0.21 * fs
        else:
            fs = ink_h / (0.52 if set(lab) <= _X_HEIGHT else 0.72)
            base = bottom
        lh = fs / 0.78
        y2 = int(round(base + 0.2 * lh))
        nb = (t.box[0], int(round(y2 - lh)), t.box[2], y2)
        if any(o is not t and o.kind not in ("block", "outline", "image", "patch") and _overlap_frac(o.box, nb) > _overlap_frac(o.box, t.box) + 0.05 for o in (others or texts)):
            continue  # hộp mới đè lên chữ/icon bên cạnh: giữ hộp OCR
        t.box = nb


def even_key_rows(texts: list[El]) -> None:
    """Hàng nhãn ngắn (1-2 ký tự) như phím bàn phím / bàn số: nét đậm đo trên một ký tự không ổn định ("t", "f"
    ra đậm, "q" ra nhạt). Cùng hàng (>= 3 nhãn ngắn) -> cùng kiểu đậm theo số đông."""
    short = [t for t in texts if 1 <= len(t.label.strip()) <= 2 and not t.lines]
    done = set()
    for t in short:
        if id(t) in done:
            continue
        row = [o for o in short if id(o) not in done and abs(o.cy - t.cy) < 0.5 * max(o.h, t.h)]
        if len(row) < 3:
            continue
        bold = sum(o.bold for o in row) * 2 > len(row)
        for o in row:
            o.bold = bold
            done.add(id(o))


def _bar_symbol(mask: np.ndarray, line_h: int) -> str:
    """Ký hiệu toán chỉ gồm vạch ngang: "=" (hai vạch dài bằng nhau chồng lên nhau), "-" (một vạch, ở giữa dòng)."""
    n, _, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    bars = [s for s in st[1:] if s[4] >= 4]
    if not bars or len(bars) > 2:
        return ""
    for x, y, w, h, area in bars:
        if w < 2.5 * h or area < 0.75 * w * h or w > 1.2 * line_h:
            return ""  # không phải vạch đặc nằm ngang cỡ một ký tự
    if len(bars) == 2:
        a, b = sorted(bars, key=lambda s: s[1])
        ox = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
        if ox >= 0.8 * max(a[2], b[2]) and b[1] - (a[1] + a[3]) >= 0.5 * max(a[3], b[3]):
            return "="
        return ""
    cy = bars[0][1] + bars[0][3] / 2
    return "-" if 0.3 * line_h <= cy <= 0.7 * line_h else ""


def lead_symbols(img, texts: list[El]) -> None:
    """VietOCR bỏ sót ký hiệu chỉ có vạch ngang ở đầu dòng ("= 3.000" đọc thành "3.000"): cụm mực đầu tiên của hộp
    chữ, cách phần sau một khoảng trống, có hình "=" / "-" mà chữ đọc được chưa bắt đầu bằng nó -> thêm vào."""
    for t in texts:
        x1, y1, x2, y2 = t.box
        crop = img[y1:y2, x1:x2].astype(np.int16)
        h = y2 - y1
        if crop.size == 0 or h < 6 or not t.label or not t.label.lstrip()[:1].isalnum():
            continue  # OCR đã đọc ra một ký hiệu ở đầu (dù sai): không chồng thêm
        border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
        ink = np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60
        cols = np.flatnonzero(ink.any(axis=0))
        if len(cols) < 2:
            continue
        breaks = np.flatnonzero(np.diff(cols) > max(2, 0.2 * h))
        if not len(breaks):
            continue
        a, b = cols[0], cols[breaks[0]] + 1
        sym = _bar_symbol(ink[:, a:b], h)
        if sym and not t.label.lstrip().startswith(sym):
            t.label = f"{sym} {t.label.lstrip()}"


def _ink(img, box):
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0 or crop.shape[0] < 6:
        return None
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    return np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60


def _ink_h(mask) -> int:
    rows = np.flatnonzero(mask.any(axis=1))
    return int(rows[-1] - rows[0] + 1) if len(rows) else 0


def _iconlike(mask, rest_h: int) -> bool:
    """Cụm mực OCR đọc thành 1 ký tự nhưng thật ra là icon (kính lúp, đồng hồ, sao, tia sét): rộng >= cao
    (chữ/số ~0.5-0.8), hoặc cao hơn hẳn chữ đứng sau (icon 24 dp cạnh chữ 14 sp)."""
    cols = np.flatnonzero(mask.any(axis=0))
    ih = _ink_h(mask)
    if not len(cols) or ih < 4 or not rest_h:
        return False
    w = cols[-1] - cols[0] + 1
    return w / ih >= 0.95 or ih / rest_h >= 1.15


def lead_icons(img, texts: list[El]) -> tuple[list[El], list[tuple[int, int, int, int]]]:
    """Icon đứng đầu nhãn bị OCR đọc thành một ký tự ("D Trà Sữa", "Q giày", "1" cạnh "Mì Cay"): bỏ ký tự đó,
    thu hộp chữ về phần chữ thật. Trả về (chữ còn giữ, hộp các icon tách ra). Chữ thật ("4 Giờ", "4 tháng 12")
    hẹp hơn cao và cao bằng chữ sau nên giữ nguyên. Chạy SAU bước dò hình (hộp chữ gốc vẫn che đúng chỗ khi dò ảnh)."""
    drop, trimmed, icons = set(), [], []
    for t in texts:
        tok = t.label.split()
        if not t.lines and tok and not (len(tok[0]) == 1 and tok[0].isalnum()):
            cut = colored_lead_icon(img, t, _ink(img, t.box))  # icon khác màu OCR bỏ qua không ra ký tự ("Kfc")
            if cut is not None:
                icons.append(cut[0])
                t.box = cut[1]
                trimmed.append(t)  # nhãn cũ có thể dính ký tự rác của icon ("Qup"): đọc lại phần chữ
            continue
        if t.lines or not tok or len(tok[0]) != 1 or not tok[0].isalnum():
            continue
        ink = _ink(img, t.box)
        if ink is None:
            continue
        h = t.h
        if len(tok) >= 2:  # icon nằm trong cùng hộp chữ
            cols = np.flatnonzero(ink.any(axis=0))
            br = np.flatnonzero(np.diff(cols) > max(2, 0.2 * h)) if len(cols) > 1 else []
            if not len(br):
                continue
            a, b, c = cols[0], cols[br[0]] + 1, cols[br[0] + 1]
            if _iconlike(ink[:, a:b], _ink_h(ink[:, c:])):
                icons.append((t.box[0] + int(a), t.box[1], t.box[0] + int(b), t.box[3]))
                t.box = (t.box[0] + int(c), t.box[1], t.box[2], t.box[3])
                t.label = " ".join(tok[1:])
                trimmed.append(t)
        else:  # icon thành một "dòng chữ" riêng, sát ngay bên trái dòng chữ thật cùng hàng
            # hộp OCR của "icon" có thể chồng nửa sang chữ bên phải ("1" + "Cơm"): cho phép chồng <= 0.5 chiều cao,
            # nhưng tâm "icon" vẫn phải nằm trước chữ
            nxt = [o for o in texts if o is not t and len(o.label) > 1 and -0.5 * max(h, o.h) <= o.box[0] - t.box[2] <= 1.0 * h
                   and o.box[0] > t.cx and abs(o.cy - t.cy) < 0.4 * h]
            if not nxt:
                continue
            o = min(nxt, key=lambda o: o.box[0])
            on = _ink(img, o.box)
            if on is None or not _iconlike(ink, _ink_h(on)):
                continue
            if _plus_sign(ink):  # "+8.000": dấu cộng OCR đọc thành "t"/"4" -> là chữ, gộp vào dòng bên phải
                o.label, o.box = "+" + o.label, (t.box[0], min(t.box[1], o.box[1]), o.box[2], max(t.box[3], o.box[3]))
            else:
                icons.append(t.box)
                if o.box[0] < t.box[2]:  # hộp chữ bên phải lấn vào icon: chữ bắt đầu sau icon
                    o.box = (int(t.box[2]) + 2, o.box[1], o.box[2], o.box[3])
            drop.add(id(t))
    if trimmed:  # OCR có khi đọc icon thành ký tự VÀ đọc đủ chữ sau ("3 - 5 ngày" có xe tải): đọc lại phần đã cắt
        from artemis.utils.local_ocr import local_ocr_settings, read_unread
        rs = [{"unread": True, "position": [{"x": t.box[0], "y": t.box[1]}, {"x": t.box[2], "y": t.box[3]}]}
              for t in trimmed]
        read_unread(cv2.imencode(".jpg", img)[1].tobytes(), rs, local_ocr_settings())
        for t, r in zip(trimmed, rs):
            again = str(r.get("text") or "").strip()
            if len(again) >= len(t.label):  # đọc lại ngắn hơn (mất chữ) thì giữ bản cắt
                t.label = again
    return [t for t in texts if id(t) not in drop], icons


def dot_menu_box(img, t: El):
    """Nút menu ⋮ / ⋯ bị OCR đọc thành "8", "i", ":"...: trong vùng quanh hộp chữ có đúng 3 chấm tròn bằng nhau,
    thẳng hàng (dọc hoặc ngang), cách đều. Trả về hộp bao 3 chấm, hoặc None."""
    if len(t.label.strip()) > 2:
        return None
    x1, y1, x2, y2 = t.box
    p = max(2, t.h // 2)
    X1, Y1 = max(0, x1 - p), max(0, y1 - p)
    ink = _ink(img, (X1, Y1, x2 + p, y2 + p))
    if ink is None:
        return None
    n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    dots = [s for s in st[1:] if s[4] >= 4]
    if len(dots) != 3:
        return None
    ws, hs, areas = [d[2] for d in dots], [d[3] for d in dots], [d[4] for d in dots]
    if max(areas) > 1.5 * min(areas) or any(not 0.7 <= w / max(1, h) <= 1.4 or a < 0.5 * w * h
                                             for w, h, a in zip(ws, hs, areas)):
        return None
    size = float(np.mean(ws))
    cx = [d[0] + d[2] / 2 for d in dots]
    cy = [d[1] + d[3] / 2 for d in dots]
    for along, across in ((cy, cx), (cx, cy)):  # dọc (⋮) hoặc ngang (⋯)
        if max(across) - min(across) <= 0.3 * size:
            g = np.diff(sorted(along))
            if g.min() >= size and g.max() <= 1.3 * g.min():
                bx = [d[0] for d in dots] + [d[0] + d[2] for d in dots]
                by = [d[1] for d in dots] + [d[1] + d[3] for d in dots]
                return (int(X1 + min(bx)), int(Y1 + min(by)), int(X1 + max(bx)), int(Y1 + max(by)))
    return None


def dot_menu_paths(img, box) -> list[tuple[str, str]]:
    """3 chấm của nút ⋮/⋯ vẽ lại thành 3 hình tròn đặc (đa giác 16 cạnh), màu mực thật: gọn hơn và rõ hơn
    đường viền dò từ ảnh JPEG (ra bát giác rỗng)."""
    x1, y1, x2, y2 = box
    vertical = y2 - y1 > x2 - x1
    r = (x2 - x1 if vertical else y2 - y1) / 2
    p = max(2, (min(x2 - x1, y2 - y1)) // 2)
    X1, Y1 = max(0, x1 - p), max(0, y1 - p)
    ink = _ink(img, (X1, Y1, x2 + p, y2 + p))
    crop = img[Y1:y2 + p, X1:x2 + p]
    col = _hex(np.median(crop[ink], axis=0)) if ink is not None and ink.shape == crop.shape[:2] and ink.any() else "#000000"
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    span = (y2 - y1 if vertical else x2 - x1) / 2 - r
    d = ""
    for off in (-span, 0.0, span):
        ox, oy = (cx, cy + off) if vertical else (cx + off, cy)
        pts = [(round(ox + r * np.cos(a)), round(oy + r * np.sin(a))) for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)]
        d += "M " + " L ".join(f"{px},{py}" for px, py in pts) + " Z "
    return [(col, d.strip())]


def _plus_sign(mask) -> bool:
    """Dấu "+": một vạch ngang và một vạch dọc đặc cắt nhau ở giữa, phần còn lại trống."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 8:
        return False
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = m.shape
    if not 0.75 <= w / h <= 1.33:
        return False
    row, col = m[h // 2 - 1:h // 2 + 2].any(axis=0).mean(), m[:, w // 2 - 1:w // 2 + 2].any(axis=1).mean()
    return row >= 0.85 and col >= 0.85 and m.mean() < 0.5


def merge_paragraphs(texts: list[El], unit: float) -> list[El]:
    """Gộp các dòng liền nhau thành đoạn: cùng lề trái (hoặc cùng tâm), cao gần bằng nhau, khoảng cách dòng nhỏ.
    Hàng trong danh sách cách nhau xa hơn nhiều nên không bị gộp."""
    texts = sorted(texts, key=lambda t: (t.box[1], t.box[0]))
    out: list[El] = []
    for t in texts:
        merged = False
        # Duyệt ngược tìm dòng gần nhất phía trên trong cùng cột (lưới 2–3 cột bị xen kẽ theo thứ tự (y, x),
        # ví dụ tên món 2 dòng ở adca94c7 và de0134c1).
        for prev in reversed(out):
            last = prev.lines[-1][0] if prev.lines else prev.box
            lh = last[3] - last[1]
            gap = t.box[1] - last[3]
            if gap > 2.5 * max(lh, t.h, 1):
                continue
            same_left = abs(t.box[0] - last[0]) <= 6 * unit
            same_mid = abs((t.box[0] + t.box[2]) / 2 - (last[0] + last[2]) / 2) <= 6 * unit
            if not (same_left or same_mid):
                continue
            # Giữ chặt cận dưới 0.85 để phụ đề nhỏ không gộp vào tiêu đề lớn; cận trên 1.30 chịu hộp OCR dòng ngắn có dấu.
            similar_h = 0.85 <= t.h / max(1, lh) <= 1.30
            last_col = prev.lines[-1][2] if prev.lines else prev.color
            same_col = bool(t.color and last_col) and _dist(_bgr(t.color), _bgr(last_col)) < 45
            if similar_h and same_col and -0.2 * lh <= gap <= 0.6 * lh and t.state == prev.state:
                if not prev.lines:
                    prev.lines = [(prev.box, prev.label, prev.color, prev.state)]
                label = "" if is_han_only(t.label) and not has_han(prev.label) else t.label  # see latin_only
                prev.lines.append((t.box, label, t.color, t.state))
                prev.label = f"{prev.label} {label}".strip() if label or not t.label else prev.label.rstrip(" -–—·")
                prev.box = (min(prev.box[0], t.box[0]), prev.box[1], max(prev.box[2], t.box[2]), t.box[3])
                merged = True
            break  # chỉ xét dòng gần nhất phía trên trong cùng cột
        if not merged:
            out.append(t)
    return out


# --------------------------------------------------------------------------- #
# 2. Khối màu (nút, chip, thẻ) và đường kẻ
# --------------------------------------------------------------------------- #

def page_background(img) -> np.ndarray:
    """Màu nền trang = màu phổ biến nhất ở lề trái/phải (thẻ, nút thường thụt vào so với mép màn hình)."""
    H, W = img.shape[:2]
    m = max(2, W // 100)
    edge = np.concatenate([img[H // 10:H * 9 // 10, :m], img[H // 10:H * 9 // 10, W - m:]], axis=1)
    q = (edge // 8).reshape(-1, 3)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    return vals[counts.argmax()] * 8 + 4


def detect_blocks(img, texts: list[El], bg) -> tuple[list[El], list[El]]:
    """Vùng liền một màu khác nền trang, đủ lớn và gần chữ nhật -> block. Vùng mỏng dài -> divider."""
    H, W = img.shape[:2]
    unit = W / 360.0                               # 1 dp xấp xỉ (màn rộng 360 dp)
    q = (img // 8).astype(np.int32)
    code = q[..., 0] * 10000 + q[..., 1] * 100 + q[..., 2]
    vals, counts = np.unique(code, return_counts=True)
    bq = (np.asarray(bg) // 8).astype(np.int32)
    bg_code = bq[0] * 10000 + bq[1] * 100 + bq[2]
    blocks, dividers = [], []
    close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, int(2 * unit)), max(3, int(2 * unit))))
    top = np.argsort(counts)[::-1][:40]
    for v, n in zip(vals[top], counts[top]):
        if v == bg_code or n < 0.0015 * H * W:
            continue
        mask = (code == v).astype(np.uint8)
        mask[:int(26 * unit)] = 0  # icon thanh trạng thái không được nối các khối lại với nhau
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, close_k)
        num, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        for k in range(1, num):
            x, y, w, h, area = stats[k]
            if w >= 0.5 * W and h <= max(3, 2 * unit):
                dividers.append(El("divider", (x, y, x + w, y + h), color=_hex(img[y + h // 2, x + w // 2])))
                continue
            if w < 12 * unit or h < 12 * unit or area < 300 * unit * unit:
                continue
            if w * h > 0.9 * W * H:
                continue
            box = (x, y, x + w, y + h)
            if any(_covered_by_text(box, t.box) for t in texts):
                continue  # nét chữ dính lại sau khi "close": không phải khối
            region = lab[y:y + h, x:x + w] == k
            if _filled_ratio(region) < 0.72:  # tính cả lỗ do chữ/icon; nút tròn ~0.785
                continue
            color = img[y:y + h, x:x + w][region].mean(axis=0)
            el = El("block", box, color=_hex(color), radius=_corner_radius(region))
            el.area = int(area)  # pixel thật (chưa lấp lỗ)
            blocks.append(el)
    blocks = _nms(blocks, 0.6)
    return blocks, _merge_dividers(dividers)


def _filled_ratio(region: np.ndarray) -> float:
    """Diện tích vùng sau khi lấp lỗ bên trong / diện tích hộp bao."""
    cs, _ = cv2.findContours(region.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return 0.0
    filled = np.zeros(region.shape, np.uint8)
    cv2.drawContours(filled, cs, -1, 1, cv2.FILLED)
    return float(filled.mean())


def _covered_by_text(box, tbox) -> bool:
    """Khối thật (nút/chip) rộng hơn chữ bên trong; khối gần trùng hộp chữ là nét chữ."""
    ix = max(0, min(box[2], tbox[2]) - max(box[0], tbox[0]))
    iy = max(0, min(box[3], tbox[3]) - max(box[1], tbox[1]))
    area = (box[2] - box[0]) * (box[3] - box[1])
    return area > 0 and ix * iy / area > 0.55


def _corner_radius_tl(region: np.ndarray) -> int:
    """Bán kính bo của góc trên-trái: đi theo đường chéo tới khi gặp vùng."""
    h, w = region.shape
    for d in range(min(h, w) // 2):
        if region[d, d]:
            return int(round(d / 0.29)) if d else 0  # điểm chéo của cung tròn ở r*(1-1/√2)
    return min(h, w) // 2


def _corner_radius(region: np.ndarray) -> int:
    """Bán kính bo góc, đo ở góc trên-trái. Riêng khi hai góc "bo" khổng lồ (> 3 lần) còn hai góc kia bo nhỏ thật
    (> 0): hai góc to là chỗ ảnh/khối khác khuyết vào (thẻ sản phẩm nằm dưới ảnh) -> lấy bán kính hai góc nhỏ.
    Bottom sheet (hai góc dưới vuông = 0) và các khối bình thường giữ nguyên cách đo cũ."""
    tl = _corner_radius_tl(region)
    rs = sorted(_corner_radius_tl(r) for r in (region, region[:, ::-1], region[::-1, :], region[::-1, ::-1]))
    if rs[0] >= 5 and rs[2] > 3 * rs[1] + 4 and rs[2] > 0.25 * min(region.shape) and tl >= rs[2]:  # góc nhỏ < 5 px: răng cưa JPEG, không phải bo thật
        return min(rs[1], min(region.shape) // 2)
    return tl


def _merge_dividers(divs: list[El]) -> list[El]:
    divs.sort(key=lambda e: e.box[1])
    out: list[El] = []
    for d in divs:
        if out and abs(d.box[1] - out[-1].box[1]) <= 3 and _iou(d.box, out[-1].box) > 0.3:
            continue
        out.append(d)
    return out


def _nms(els: list[El], thr: float) -> list[El]:
    """Bỏ hộp trùng. Ưu tiên hộp có nhiều pixel thật nhất: viền/bóng đổ bao quanh một hộp thoại có hộp bao
    gần bằng hộp thoại nhưng ruột rỗng, không được thắng chính hộp thoại."""
    els = sorted(els, key=lambda e: getattr(e, "area", e.w * e.h), reverse=True)
    keep: list[El] = []
    for e in els:
        if all(_iou(e.box, k.box) < thr for k in keep):
            keep.append(e)
    return keep


# --------------------------------------------------------------------------- #
# 3. Hình viền: radio, checkbox, khung ô nhập / thẻ
# --------------------------------------------------------------------------- #

def _notched_label(edges, box, texts: list[El]) -> str | None:
    """Label of a notched outlined field (see _notched_field), or None."""
    field = _notched_field(edges, box, texts)
    return field[0] if field else None


def _notched_field(edges, box, texts: list[El]) -> tuple[str, int] | None:
    """Ô nhập viền có nhãn nổi (Material outlined field): nhãn nằm vắt qua cạnh trên nên đường bao bị hở,
    contourArea ~0 và bị loại. Nhận khi trái/phải/dưới gần đủ nét và cạnh trên đủ nét ngoài đúng đoạn có chữ
    vắt qua viền. Trả về chữ của nhãn (tên ô), None nếu không phải."""
    x1, y1, x2, y2 = box
    H, W = edges.shape[:2]
    if x2 - x1 < 20 or y2 - y1 < 20:
        return None

    # dải dò lệch vào trong ô: hộp bao có thể rộng hơn viền vài px (nét icon sát bên, dilate)
    def cov_row(y, xa, xb, inward=0):
        ya, yb = (y - 2, y + 3 + inward) if inward >= 0 else (y - 2 + inward, y + 3)
        band = edges[max(0, ya):min(H, yb), max(0, xa):min(W, xb)]
        return float(band.any(axis=0).mean()) if band.size else 0.0

    def cov_col(x, ya, yb, inward=0):
        xa, xb = (x - 2, x + 3 + inward) if inward >= 0 else (x - 2 + inward, x + 3)
        band = edges[max(0, ya):min(H, yb), max(0, xa):min(W, xb)]
        return float(band.any(axis=1).mean()) if band.size else 0.0

    r = max(4, (y2 - y1) // 5)  # bỏ góc bo
    # một nét nhô xuống dưới viền (tay cầm con trỏ của ô đang gõ, run e2eb8a81) kéo hộp bao dài ra: viền dưới
    # thật là hàng đủ nét gần nhất trong 1/4 cuối hộp
    bottom = next((y for y in range(y2 - 1, y2 - 1 - max(4, (y2 - y1) // 4), -1)
                   if cov_row(y, x1 + r, x2 - r, -6) >= 0.85), None)
    if bottom is None:
        return None
    y2 = bottom + 1
    r = max(4, (y2 - y1) // 5)
    if min(cov_col(x1, y1 + r, y2 - r, 6), cov_col(x2 - 1, y1 + r, y2 - r, -6)) < 0.85:
        return None
    straddle = [t for t in texts if t.kind == "text" and t.label and t.box[1] < y1 + 2 < t.box[3]
                and t.box[0] >= x1 and t.box[2] <= x2]
    if not straddle:
        return None
    # OCR có thể tách / đọc thêm mảnh chữ trên khe (cờ, "1"): khe = hợp các mảnh, nhãn = mảnh dài nhất
    gap_l = max(x1 + r, min(t.box[0] for t in straddle) - 12)
    gap_r = min(x2 - r, max(t.box[2] for t in straddle) + 12)
    t = max(straddle, key=lambda e: len(e.label.strip()))
    rest = [(x1 + r, gap_l), (gap_r, x2 - r)]
    covered = sum(cov_row(y1, a, b) * (b - a) for a, b in rest if b - a > 4)
    total = sum(b - a for a, b in rest if b - a > 4)
    if total <= 0 or covered / total < 0.85 or (gap_r - gap_l) > 0.7 * (x2 - x1):
        return None
    return t.label, y2


def detect_outlines(img, texts: list[El], bg) -> list[El]:
    H, W = img.shape[:2]
    unit = W / 360.0
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(grey, 30, 90)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    found: list[El] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w < 12 * unit or h < 12 * unit:
            continue
        box = (x, y, x + w, y + h)
        # hình nằm trong dòng chữ = nét của chữ; nhưng chữ nằm gọn trong hình (số "99+" trong badge) thì hình là nền chữ
        if any(_inside(box, t.box, 0.6) and not _inside(t.box, box, 0.9) for t in texts):
            continue
        area = cv2.contourArea(c)
        peri = cv2.arcLength(c, True) or 1
        circ = 4 * np.pi * area / (peri * peri)
        ratio = w / h
        small = w <= 40 * unit and h <= 40 * unit
        extent = area / (w * h)  # hình tròn ~0.785, ô vuông bo góc ~0.9+
        # a square's outer contour (border + its anti-aliased rim) reads circ 0.69 on JPEG frames (Chrome checkbox,
        # run 665aac6d): a square box may go down to 0.65; _square_border / _protrudes still check it below
        if small and 0.8 <= ratio <= 1.25 and (circ > 0.7 or (circ > 0.65 and extent >= 0.85
                                                              and _empty_inside(img, box, _local_bg(img, box)))):
            kind = "radio" if extent < 0.85 else "checkbox"
            lbg = _local_bg(img, box)  # nền ngay quanh nút (hộp thoại, thẻ) chứ không phải nền trang
            if _protrudes(img, box, lbg):
                continue  # có nét chìa ra ngoài (tay cầm kính lúp, kim đồng hồ): là icon
            if not (_radially_uniform(img, box, lbg) if kind == "radio" else _square_border(img, box, lbg)) \
                    and _empty_inside(img, box, lbg):
                # only the INNER contour of a thin border was found (the outer one merged with a bar right above
                # it, Chrome form run 665aac6d): the border lies just outside this box, retry on the box grown
                g = max(2, int(round(1.5 * unit)))
                grown = (max(0, x - g), max(0, y - g), min(W, x + w + g), min(H, y + h + g))
                ok = (_radially_uniform(img, grown, lbg) if kind == "radio" else _square_border(img, grown, lbg))
                if ok and not _protrudes(img, grown, lbg, allow_bar=True):
                    box = grown
                    x, y, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
            if kind == "radio" and not _radially_uniform(img, box, lbg):
                fill = _pill_fill(img, box, lbg)
                if fill is not None and any(x <= t.cx <= x + w and y <= t.cy <= y + h and len(t.label) <= 4
                                            and any(ch.isdigit() for ch in t.label) for t in texts):
                    # đĩa đặc có SỐ: badge đếm ("29"); đĩa có chữ cái là avatar, để bước dò icon vẽ
                    found.append(El("badge", box, color=_hex(fill), state="unread"))
                continue  # icon tròn đặc / icon có hình tròn bên trong, không phải radio
            if kind == "checkbox" and not _square_border(img, box, lbg):
                continue
            el = El(kind, box)
            found.append(_radio_state(img, el, lbg) if kind == "radio" else _with_state(img, el, lbg))
            continue
        if 1.5 <= ratio <= 2.6 and 14 * unit <= h <= 40 * unit and w <= 80 * unit and extent > 0.7:
            lbg = _local_bg(img, box)
            sw = _switch_state(img, El("switch", box), lbg)
            if sw is not None:
                found.append(sw)
                continue
            fill = _pill_fill(img, box, lbg)
            if fill is not None:  # viên thuốc màu đặc không phải công tắc: có thể là badge số ("99+"), đọc chữ sau
                found.append(El("badge", box, color=_hex(fill), state="unread"))
                continue
        if w >= 60 * unit and h >= 28 * unit and w * h < 0.85 * W * H and area / (w * h) <= 0.85:
            field = _notched_field(edges, box, texts)
            if field:
                notch, bottom = field
                box = (box[0], box[1], box[2], bottom)  # hộp cắt về viền dưới thật (bỏ phần nhô xuống)
                col = _border_color(img, box)
                found.append(El("outline", box, color=_hex(col), label=notch,
                                state="error" if _is_error_color(col) else "", radius=0))
                continue
        if w >= 60 * unit and h >= 28 * unit and w * h < 0.85 * W * H and area / (w * h) > 0.85:
            col = _border_color(img, box)
            filled = np.zeros((h, w), np.uint8)  # đường bao tô đặc -> đo bo góc như khối màu
            cv2.drawContours(filled, [c - np.array([x, y])], -1, 1, -1)
            found.append(El("outline", box, color=_hex(col), state="error" if _is_error_color(col) else "",
                            radius=_corner_radius(filled.astype(bool))))
    # viền trong/ngoài của cùng một hình -> giữ hình ngoài
    found = _nms(found, 0.5)
    switches = [f for f in found if f.kind == "switch"]  # núm công tắc không phải radio
    return [f for f in found if f.kind == "switch" or not any(_inside(f.box, sw.box, 0.7) for sw in switches)]


def detect_lines_sliders(img, texts: list[El]) -> tuple[list[El], list[El]]:
    """Nét ngang mảnh (gạch chân ô nhập, đường kẻ ngắn, thanh trượt) trên ảnh gốc.
    Thanh trượt = đường ngang có một chấm tròn dày (núm) nằm trên nó -> kind 'slider', state 'NN%'."""
    H, W = img.shape[:2]
    unit = W / 360.0
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sft = max(2, int(2.5 * unit))
    up, down = np.roll(g, sft, 0), np.roll(g, -sft, 0)
    cand = ((np.abs(g - up) > 18) & (np.abs(g - down) > 18)).astype(np.uint8)
    cand[:int(26 * unit)] = 0
    for t in texts:
        x1, y1, x2, y2 = t.box
        cand[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2] = 0
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((1, max(8, int(24 * unit))), np.uint8))
    num, lab, stats, _ = cv2.connectedComponentsWithStats(cand, 8)
    segs = []
    for k in range(1, num):
        x, y, w, h, a = stats[k]
        if w >= 24 * unit and h <= 4 * unit:
            col = np.median(img[lab == k], axis=0)
            segs.append([x, y, x + w, y + h, col])
    # nối các đoạn thẳng hàng (phần đã chạy / chưa chạy của thanh trượt, bị núm cắt đôi)
    segs.sort(key=lambda s: (s[1], s[0]))
    tracks: list[list] = []
    for sg in segs:
        for tr in tracks:
            if abs((tr[1] + tr[3]) / 2 - (sg[1] + sg[3]) / 2) <= 3 * unit and sg[0] - tr[2] <= 36 * unit and sg[2] > tr[0]:
                tr[0], tr[2] = min(tr[0], sg[0]), max(tr[2], sg[2])
                tr[1], tr[3] = min(tr[1], sg[1]), max(tr[3], sg[3])
                tr[5].append(sg)
                break
        else:
            tracks.append([sg[0], sg[1], sg[2], sg[3], sg[4], [sg]])
    lines, sliders = [], []
    for x1, y1, x2, y2, col, parts in tracks:
        cy = (y1 + y2) // 2
        # a track that is the top/bottom edge of a box (both ends turn into vertical sides) is a border:
        # the focused field's text-cursor handle (a drop on its bottom border) is not a slider knob
        thumb = None if _framed_edge(g, x1, x2, cy, unit) else _find_thumb(img, x1, x2, cy, unit)
        if thumb is not None:
            tx, tr, tcol = thumb
            left = [p for p in parts if (p[0] + p[2]) / 2 < tx]
            right = [p for p in parts if (p[0] + p[2]) / 2 >= tx]
            el = El("slider", (x1, cy - tr, x2, cy + tr), color=_hex(tcol),
                    state=f"{round(100 * (tx - x1) / max(1, x2 - x1))}%",
                    track=_hex(right[0][4]) if right else _hex(col))
            el.radius = tr
            el.path = f"{tx}"
            if left:
                el.children = [_hex(left[0][4])]
            sliders.append(el)
        else:
            lines.append(El("divider", (x1, y1, x2, y2), color=_hex(col)))
    return lines, sliders


def _framed_edge(g, x1, x2, cy, unit) -> bool:
    """True when both ends of a horizontal line continue as vertical strokes on the same side (up or down):
    the line is an edge of a rectangle (input field border), not a free-standing slider track
    (run e2eb8a81: focused Phone field + caret handle read as a slider at 31%)."""
    H, W = g.shape[:2]
    reach, off = int(18 * unit), max(2, int(1.5 * unit))

    def side(x: int, ys: range) -> float:
        xa, xb = max(0, x - off), min(W - 1, x + off)
        ys = [y for y in ys if 0 <= y < H]
        if not ys:
            return 0.0
        return float(np.mean([abs(int(g[y, xa]) - int(g[y, xb])) > 18 for y in ys]))

    for ys in (range(cy - reach, cy - int(3 * unit)), range(cy + int(3 * unit), cy + reach)):
        # the side stroke sits within a few px of the line's end
        ends = [max(side(x, ys) for x in range(x0 - off, x0 + off + 1)) for x0 in (x1, x2 - 1)]
        if min(ends) >= 0.7:
            return True
    return False


def _find_thumb(img, x1, x2, cy, unit):
    """Núm thanh trượt: cột liên tiếp có vệt màu dày (>= 8 dp) khác nền, cắt ngang đường tại cy."""
    H, W = img.shape[:2]
    r = int(14 * unit)
    y0, y1 = max(0, cy - r), min(H, cy + r)
    pad = int(4 * unit)  # núm có thể chờm nhẹ ra ngoài đầu thanh, không hơn
    bx0 = max(0, x1 - pad)
    band = img[y0:y1, bx0:min(W, x2 + pad)].astype(np.int16)
    if band.size == 0:
        return None
    ref = np.median(np.concatenate([band[0], band[-1]]), axis=0)
    ink = np.linalg.norm(band - ref, axis=2) > 50
    thick = ink.sum(axis=0)
    cols = np.where(thick >= 8 * unit)[0]
    if len(cols) == 0 or len(cols) > 40 * unit:
        return None
    # nhóm cột liền nhau lớn nhất
    groups = np.split(cols, np.where(np.diff(cols) > 1)[0] + 1)
    gmax = max(groups, key=len)
    if len(gmax) < 8 * unit or len(gmax) > 32 * unit:
        return None
    if gmax[0] == 0 or gmax[-1] == band.shape[1] - 1:
        return None  # vệt chạm mép dải: là cạnh của khối khác, không phải núm
    rows = np.where(ink[:, gmax[len(gmax) // 2]])[0]
    if len(rows) == 0 or not 0.6 <= (rows[-1] - rows[0] + 1) / len(gmax) <= 1.6:
        return None  # núm gần tròn: cao xấp xỉ rộng
    tx = int(gmax.mean()) + bx0
    tcol = band[:, gmax][ink[:, gmax]].mean(axis=0)
    return tx, int(len(gmax) / 2), tcol


P2 = 16


def detect_overlay_buttons(img, images: list[El]) -> list[El]:
    """Nút tròn nổi trên ảnh/video (quay lại, chia sẻ, giỏ, ⋮, play, đóng): đĩa tròn gần một màu, khác hẳn
    phần ảnh ngay bên ngoài, ở giữa có một hình icon tương phản chiếm 3–55% diện tích đĩa."""
    H, W = img.shape[:2]
    unit = W / 360.0
    grey_full = None
    out: list[El] = []
    for im in images:
        x1, y1, x2, y2 = im.box
        crop = img[y1:y2, x1:x2]
        if crop.size == 0:
            continue
        # Hough trên bản thu nhỏ còn ~2 px/dp (nhanh hơn nhiều với ảnh lớn), kiểm đĩa trên ảnh gốc
        f = min(1.0, 2.0 / unit)
        small = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else crop
        su = unit * f
        grey = cv2.medianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 3 if f < 1 else 5)
        cs = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, dp=1.2, minDist=int(20 * su), param1=90, param2=P2 if f < 1 else 32,
                              minRadius=int(11 * su), maxRadius=int(44 * su))
        cands = [(cx / f + x1, cy / f + y1, float(r) / f) for cx, cy, r in (cs[0] if cs is not None else [])]
        cands += _flat_disc_candidates(small, f, x1, y1, su)
        for cx, cy, r in cands:
            el = _check_disc(img, cx, cy, r, unit)
            if el is not None and not any(_iou(el.box, o.box) > 0.3 for o in out):
                out.append(el)
        for cx, cy, r in _translucent_disc_candidates(small, f, x1, y1, su):
            if any(_iou((cx - r, cy - r, cx + r, cy + r), o.box) > 0.2 for o in out):
                continue
            if grey_full is None:
                grey_full = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
            el = _check_translucent_disc(img, grey_full, cx, cy, r, unit)
            if el is not None:
                out.append(el)
    return out


def _ring_offsets(r: float, n: int = 48):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.round(r * np.cos(a)).astype(int), np.round(r * np.sin(a)).astype(int)


def _translucent_disc_candidates(small, f: float, ox: int, oy: int, su: float) -> list:
    """Nút tròn bán trong suốt nổi trên ảnh (lớp xám/đen mờ đè lên ảnh, như nút quay lại/chia sẻ/giỏ trên ảnh bìa
    sản phẩm): màu đĩa đổi theo ảnh bên dưới nên không phải một màu, nhưng mép đĩa thì ở MỌI hướng bên trong
    đều sáng hơn (hoặc đều tối hơn) bên ngoài. Quét lưới tâm x bán kính 14–28 dp, giữ chỗ mép nhất quán >= 80%."""
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.int16)
    h, w = g.shape
    step = max(2, int(1.5 * su))
    out = []
    for rd in range(14, 30, 2):
        r = rd * su
        pad = int(1.2 * r) + 2
        if h <= 2 * pad or w <= 2 * pad:
            continue
        ys = np.arange(pad, h - pad, step)
        xs = np.arange(pad, w - pad, step)
        ix, iy = _ring_offsets(0.88 * r)
        ox2, oy2 = _ring_offsets(1.14 * r)
        def shifted(dx, dy):
            return g[pad + dy:h - pad + dy:step, pad + dx:w - pad + dx:step]

        lighter = np.zeros((len(ys), len(xs)), np.uint8)
        darker = lighter.copy()
        for a in range(len(ix)):
            d = shifted(ix[a], iy[a]) - shifted(ox2[a], oy2[a])
            lighter += d > 6
            darker += d < -6
        cons = np.maximum(lighter, darker) / len(ix)  # only shares >= 75% count, so the larger side is the edge's sign
        for yi, xi in zip(*np.nonzero(cons >= 0.75)):
            out.append((float(cons[yi, xi]), (xs[xi]) / f + ox, (ys[yi]) / f + oy, r / f))
    out.sort(reverse=True)
    keep: list = []
    for c, cx, cy, r in out:  # giữ ứng viên tốt nhất trong mỗi vùng
        if all(np.hypot(cx - k[0], cy - k[1]) > 0.8 * max(r, k[2]) for k in keep):
            keep.append((cx, cy, r))
    return keep[:24]


def _check_translucent_disc(img, g, cx, cy, r, unit):
    """Kiểm đĩa bán trong suốt. Dò lại bán kính (mép rõ nhất), rồi đòi:
      - mép nhất quán >= 75% chu vi (chừa chỗ badge "99+" đè lên mép);
      - ở giữa có icon gọn (một hình hoặc vài mảnh như ⋮), nằm giữa, chiếm 3–45% đĩa;
      - icon màu trung tính trắng/đen (icon hệ thống trên lớp phủ), không phải mảng màu của ảnh chụp."""
    H, W = img.shape[:2]
    best = None
    for rr in np.arange(0.6 * r, 1.3 * r, max(1.0, 0.5 * unit)):
        if not (1.2 * rr <= cx < W - 1.2 * rr and 1.2 * rr <= cy < H - 1.2 * rr) or rr < 11 * unit:
            continue
        ix, iy = _ring_offsets(0.9 * rr, 64)
        ox2, oy2 = _ring_offsets(1.1 * rr, 64)
        d = g[int(cy) + iy, int(cx) + ix] - g[int(cy) + oy2, int(cx) + ox2]
        cons = ((d * np.sign(np.median(d))) > 6).mean()
        score = cons * float(np.median(np.abs(d)))
        if best is None or score > best[0]:
            best = (score, rr, cons)
    if best is None or best[2] < 0.75:
        return None
    r = best[1]
    X1, Y1, X2, Y2 = int(cx - r), int(cy - r), int(cx + r), int(cy + r)
    reg = g[Y1:Y2, X1:X2]
    yy, xx = np.mgrid[Y1:Y2, X1:X2]
    inner = np.hypot(xx - cx, yy - cy) < 0.8 * r
    ix, iy = _ring_offsets(0.88 * r, 64)
    disc = float(np.median(g[int(cy) + iy, int(cx) + ix]))
    glyph = (np.abs(reg - disc) > 60) & inner
    frac = glyph.sum() / max(1, inner.sum())
    if not 0.03 <= frac <= 0.45:
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(glyph.astype(np.uint8), 8)
    parts = st[1:, 4]
    main = parts[parts >= 0.1 * glyph.sum()]
    if n < 2 or len(main) > 4 or main.sum() < 0.85 * glyph.sum():
        return None
    ys, xs = np.nonzero(glyph)
    if np.hypot(xs.mean() + X1 - cx, ys.mean() + Y1 - cy) > 0.3 * r:
        return None
    gpx = cv2.cvtColor(img[Y1:Y2, X1:X2], cv2.COLOR_BGR2HSV)[glyph]
    if gpx[:, 1].mean() > 50 or 60 <= gpx[:, 2].mean() <= 200:
        return None
    el = El("icon", (X1, Y1, X2, Y2), color=_hex(img[Y1:Y2, X1:X2][glyph].mean(axis=0)),
            path=_icon_path(glyph, X1, Y1, unit / 2.5), radius=int(r))
    el.track = _hex(img[Y1:Y2, X1:X2][inner & ~glyph].mean(axis=0))
    return el


def _flat_disc_candidates(small, f: float, ox: int, oy: int, su: float) -> list:
    """Ứng viên nút tròn mà Hough bỏ sót trên nền nhiều vân (lá cây, ảnh chụp): vùng màu phẳng đều, liền một
    khối, hình gần tròn (lấp >= 70% hộp bao, rộng ~ cao), bán kính 11–44 dp. Icon ở giữa làm thủng vùng phẳng,
    nên lấp đầy lỗ trước khi đo. Toạ độ trả về theo ảnh gốc; bộ kiểm _check_disc quyết định cuối."""
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = max(3, int(1.5 * su) | 1)
    mu = cv2.blur(g, (k, k))
    sd = np.sqrt(np.maximum(cv2.blur(g * g, (k, k)) - mu * mu, 0))
    flat = (sd < 6).astype(np.uint8)
    e = max(1, int(1.5 * su))  # bào mỏng mép để đĩa không dính vào vùng phẳng sát bên (nhãn, nền trời)
    flat = cv2.erode(flat, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * e + 1, 2 * e + 1)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(flat, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        x, y, w, h = x - e, y - e, w + 2 * e, h + 2 * e
        r = (w + h) / 4
        if not (11 * su <= r <= 44 * su) or not 0.8 <= w / max(1, h) <= 1.25:
            continue
        comp = (lab[y + e:y + h - e, x + e:x + w - e] == i).astype(np.uint8)
        filled = comp.copy()
        cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(filled, cnts, -1, 1, -1)
        cw, ch = w - 2 * e, h - 2 * e
        if not 0.7 * cw * ch <= filled.sum() <= 0.86 * cw * ch:  # hình tròn lấp ~78.5% hộp bao
            continue
        out.append(((x + w / 2) / f + ox, (y + h / 2) / f + oy, r / f))
    return out


def _colour_dist(px: np.ndarray, colour: np.ndarray) -> np.ndarray:
    b, g, r = (px[:, c] - colour[c] for c in range(3))
    return np.sqrt(b * b + g * g + r * r)


def _check_disc(img, cx, cy, r, unit):
    """Every test must pass, so the cheap one (the edge, 96 points) goes first: photos give thousands of candidates."""
    H, W = img.shape[:2]

    def around(half):
        box = int(max(0, cx - half)), int(max(0, cy - half)), int(min(W, cx + half)), int(min(H, cy + half))
        x1, y1, x2, y2 = box
        return box, np.hypot(np.arange(x1, x2) - cx, np.arange(y1, y2)[:, None] - cy)

    R = int(r * 1.35)
    (x1, y1, x2, y2), d = around(min(R, int(0.85 * r) + 2))
    inner = img[y1:y2, x1:x2][d < 0.85 * r]
    if len(inner) < 50:
        return None
    q = (inner >> 4).astype(np.int32)
    code = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    disc = inner[code == np.bincount(code).argmax()].mean(axis=0)
    # mép đĩa: quanh toàn bộ chu vi, ngay trong mép cùng màu đĩa, ngay ngoài mép khác màu đĩa
    ang = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    def ring(f):
        px = np.clip((cx + f * r * np.cos(ang)).astype(int), 0, W - 1)
        py = np.clip((cy + f * r * np.sin(ang)).astype(int), 0, H - 1)
        return _colour_dist(img[py, px], disc)
    # ngoài mép khác màu đĩa gần như khắp chu vi: vùng trắng của ô tìm kiếm quanh kính lúp chạy tiếp sang ngang
    # (~30% chu vi ngoài vẫn trắng) không phải nút tròn nổi
    if (ring(0.88) < 28).mean() < 0.7 or (ring(1.18) > 28).mean() < 0.85:
        return None
    far = _colour_dist(inner, disc)
    glyph = far > 70
    if (far < 30).mean() < 0.45 or not 0.03 <= glyph.mean() <= 0.55:
        return None
    (X1, Y1, X2, Y2), d = around(R)
    reg = img[Y1:Y2, X1:X2]
    outer = reg[(d > 1.12 * r) & (d < 1.32 * r)]
    if len(outer) < 30 or (_colour_dist(outer, disc) > 30).mean() < 0.5:
        return None
    gm = np.zeros(d.shape, np.uint8)
    gm[d < 0.85 * r] = glyph.astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(gm, 8)
    if n < 2:
        return None
    big = 1 + int(np.argmax(st[1:, 4]))
    if st[big, 4] < 0.5 * glyph.sum():  # icon là một hình gọn, không phải vân ảnh lốm đốm
        return None
    ys, xs = np.nonzero(gm)
    if np.hypot(xs.mean() + X1 - cx, ys.mean() + Y1 - cy) > 0.3 * r:
        return None  # hình icon nằm giữa nút
    box = (int(cx - r), int(cy - r), int(cx + r), int(cy + r))
    el = El("icon", box, color=_hex(reg[gm.astype(bool)].mean(axis=0)),
            path=_icon_path(gm.astype(bool), X1, Y1, unit / 2.5), radius=int(r))
    el.track = _hex(disc)  # màu đĩa nền của nút
    return el


def _border_color(img, box):
    """Màu viền: trung vị các điểm ngay trên 4 cạnh (giữa mỗi cạnh, lấy pixel khác nền xung quanh nhất)."""
    x1, y1, x2, y2 = box
    H, W = img.shape[:2]
    pts = []
    for fx in (0.3, 0.5, 0.7):
        xm = int(x1 + fx * (x2 - x1))
        for yy in (y1, y2 - 1):
            col = img[max(0, yy - 2):min(H, yy + 3), xm].astype(np.int16)
            pts.append(col[np.argmax(np.abs(col - col.mean(axis=0)).sum(axis=1))])
    return np.median(np.array(pts), axis=0)


def _is_error_color(bgr) -> bool:
    """Viền/chữ báo lỗi theo quy ước Material (colorError): đỏ bão hoà. Chỉ dựa trên màu, không dựa vào chữ."""
    hsv = cv2.cvtColor(np.uint8([[np.clip(bgr, 0, 255)]]), cv2.COLOR_BGR2HSV)[0, 0]
    return (hsv[0] <= 8 or hsv[0] >= 172) and hsv[1] >= 110 and hsv[2] >= 100


def _local_bg(img, box):
    """Màu nền ngay quanh một hộp: trung vị dải viền rộng ~25% cạnh bên ngoài hộp."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    p = max(2, (x2 - x1) // 4)
    X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)
    reg = img[Y1:Y2, X1:X2]
    m = np.ones(reg.shape[:2], bool)
    m[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1] = False
    return np.median(reg[m], axis=0) if m.any() else np.array([255, 255, 255])


def _protrudes(img, box, bg, n=36, allow_bar: bool = False) -> bool:
    """Radio/checkbox là hình khép kín, xung quanh trống. Icon (kính lúp, đồng hồ) có nét chìa ra ngoài:
    cùng một hướng có điểm khác nền ở cả 1.25r và 1.5r."""
    x1, y1, x2, y2 = box
    cx, cy, r = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) / 2
    H, W = img.shape[:2]
    out = []
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        ok = True
        for f in (1.25, 1.5):
            px, py = int(round(cx + f * r * np.cos(a))), int(round(cy + f * r * np.sin(a)))
            if not (0 <= px < W and 0 <= py < H) or _dist(img[py, px], bg) <= 50:
                ok = False
                break
        out.append(ok)
    # a stroke sticking out is narrow (a few directions); a wide arc of hits is a large shape next to the
    # control (a pinned header bar 3 px above a Chrome radio, run 665aac6d): not part of it, not counted
    if not allow_bar:
        return sum(out) >= 2
    start = next((i for i, v in enumerate(out) if not v), None)
    if start is None:
        return True  # surrounded on every side: not a clear control
    angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
    hits, run = 0, []
    for i in list(range(start, n)) + list(range(start)) + [None]:
        if i is not None and out[i]:
            run.append(i)
            continue
        if run:
            mid = float(np.arctan2(np.mean(np.sin(angles[run])), np.mean(np.cos(angles[run]))))
            bar_edge = len(run) > max(4, n // 9) and abs(np.cos(mid)) <= np.cos(np.radians(60))
            if bar_edge:  # a bar runs on past both sides of the control; a neighbouring icon does not
                by = int(round(cy + 1.4 * r * np.sin(mid)))
                sides = [(int(round(cx + d * r)), by) for d in (-2.0, 2.0)]
                bar_edge = 0 <= by < H and all(0 <= px < W and _dist(img[by, px], bg) > 50 for px, _ in sides)
            if not bar_edge:  # a wide arc straight above / below = a horizontal bar's edge, not a stroke
                hits += len(run)
        run = []
    return hits >= 2


def _ring_profile(img, box, bg, frac: float, n=36) -> float:
    """Tỉ lệ điểm trên vòng tròn bán kính frac*r khác nền (> 50 RGB)."""
    x1, y1, x2, y2 = box
    cx, cy, r = (x1 + x2) / 2, (y1 + y2) / 2, min(x2 - x1, y2 - y1) / 2
    H, W = img.shape[:2]
    hits = 0
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        px = int(round(cx + frac * r * np.cos(a)))
        py = int(round(cy + frac * r * np.sin(a)))
        if 0 <= px < W and 0 <= py < H and _dist(img[py, px], bg) > 50:
            hits += 1
    return hits / n


RADII = (0.15, 0.3, 0.45, 0.6, 0.75, 0.86)


def _side_ring(img, box, bg, frac: float, n=36) -> float:
    """``_ring_profile`` on the left and right sides only (within 50 deg of horizontal): the neighbouring letters
    of a logo's "o" sit there. Above / below is left out: a radio right under a pinned header bar (Chrome form,
    run 665aac6d) has the bar's edge at 1.5 r and was dropped as clutter."""
    x1, y1, x2, y2 = box
    cx, cy, r = (x1 + x2) / 2, (y1 + y2) / 2, min(x2 - x1, y2 - y1) / 2
    H, W = img.shape[:2]
    hits = tot = 0
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        if abs(np.cos(a)) < np.cos(np.radians(50)):
            continue
        tot += 1
        px, py = int(round(cx + frac * r * np.cos(a))), int(round(cy + frac * r * np.sin(a)))
        if 0 <= px < W and 0 <= py < H and _dist(img[py, px], bg) > 50:
            hits += 1
    return hits / max(1, tot)


def _edge_ring(img, box, bg, n=36) -> float:
    """Share of directions in which some point between 0.84 r and the box edge differs from the background: a thin
    border near the edge (1-2 px, blurred by JPEG, circle a pixel off-centre) misses any single radius in places."""
    x1, y1, x2, y2 = box
    cx, cy, r = (x1 + x2) / 2, (y1 + y2) / 2, min(x2 - x1, y2 - y1) / 2
    H, W = img.shape[:2]
    hits = 0
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        for f in np.arange(0.84, 1.001, 0.03):
            px, py = int(round(cx + f * r * np.cos(a))), int(round(cy + f * r * np.sin(a)))
            if 0 <= px < W and 0 <= py < H and _dist(img[py, px], bg) > 50:
                hits += 1
                break
    return hits / n


def _radially_uniform(img, box, bg) -> bool:
    """Radio = các vòng đồng tâm: ở mỗi bán kính, gần như toàn bộ là nền hoặc toàn bộ là màu (đối xứng tròn),
    và có vòng viền ở gần mép. Icon tròn (home, quả địa cầu, mũi tên trong hình tròn) không đối xứng như vậy."""
    prof = [_ring_profile(img, box, bg, f) for f in RADII]
    w, h = box[2] - box[0], box[3] - box[1]
    round_box = 0.9 <= w / max(1, h) <= 1.11  # the edge-ring rescues below are for true circles only (not a folder)
    if round_box and prof[-2] >= 0.8 and 0.2 < prof[-1] < 0.8 and _edge_ring(img, box, bg) >= 0.8:
        prof[-1] = 1.0  # outer ring blurred / a pixel off-centre (checked Chrome radio with its focus ring)
    if round_box and max(prof[-2:]) < 0.8:
        # thin grey border right at the edge of its box (Chrome's radio: 2 px ring at r ~0.92, [0, 0, 0, 0, 0, 0.39]);
        # anti-aliasing keeps even the best radius near 0.7 of the ring, so >= 0.6 there counts as the full ring
        edge = _edge_ring(img, box, bg)
        prof.append(1.0 if edge >= 0.8 else edge)
    uniform = all(p <= 0.2 or p >= 0.8 for p in prof)
    if not uniform:
        # a ring sampled on an anti-aliased edge reads partly coloured: the inner edge of a thin border
        # (empty radio [0, 0, 0, 0, 0.44, 1]) or the rim of the dot (checked radio [1, 1, 0.72, 0, 0.44, 1]),
        # emulator 720x1280 "Screen timeout". A partial ring is accepted only between a full and an empty
        # ring, and only with clear background around the circle: a letter "o" of a logo has its neighbouring
        # letters there (launcher n14).
        def edge_ok(i: int) -> bool:
            nb = [prof[j] for j in (i - 1, i + 1) if 0 <= j < len(prof)]
            return any(q <= 0.2 for q in nb) and any(q >= 0.8 for q in nb)
        uniform = (all(p <= 0.2 or p >= 0.8 or edge_ok(i) for i, p in enumerate(prof))
                   and _side_ring(img, box, bg, 1.5) <= 0.1)
    return uniform and max(prof[-2:]) >= 0.8 and min(prof) <= 0.2


def _square_border(img, box, bg) -> bool:
    """Checkbox = viền vuông liền ở mép (đã chọn thì cả ô đặc màu cũng được)."""
    x1, y1, x2, y2 = box
    best = 0.0
    base = max(1, (x2 - x1) // 10)
    # a thin border may sit right at the box edge (Chrome's checkbox: 2 px grey, rounded corners): try a few
    # insets, but only for a plain box (empty, or one fill with a tick): an icon drawn in a rounded square
    # (Shopee's camera) has its drawing inside
    insets = [base] + ([i for i in (1, 2, 3) if i != base] if _plain_inside(img, box, bg) else [])
    for inset in insets:
        if 2 * inset >= min(x2 - x1, y2 - y1) - 2:
            continue
        edge = np.concatenate([img[y1 + inset, x1 + inset:x2 - inset], img[y2 - 1 - inset, x1 + inset:x2 - inset],
                               img[y1 + inset:y2 - inset, x1 + inset], img[y1 + inset:y2 - inset, x2 - 1 - inset]]).astype(float)
        if len(edge):
            best = max(best, float((np.linalg.norm(edge - bg, axis=1) > 50).mean()))
    return best >= 0.75


def _empty_inside(img, box, bg) -> bool:
    """The middle half of a box is the background colour only (an unchecked radio / checkbox; an icon drawn in a
    circle or square has its drawing there)."""
    x1, y1, x2, y2 = box
    mx, my = (x2 - x1) // 4, (y2 - y1) // 4
    core = img[y1 + my:y2 - my, x1 + mx:x2 - mx].reshape(-1, 3).astype(float)
    return bool(len(core)) and float((np.linalg.norm(core - bg, axis=1) <= 40).mean()) >= 0.97


def _plain_inside(img, box, bg) -> bool:
    """The middle of a box is background only, or mostly one colour (a checked box: fill + tick)."""
    x1, y1, x2, y2 = box
    mx, my = (x2 - x1) // 4, (y2 - y1) // 4
    core = img[y1 + my:y2 - my, x1 + mx:x2 - mx].reshape(-1, 3).astype(float)
    if not len(core):
        return False
    if float((np.linalg.norm(core - bg, axis=1) <= 50).mean()) >= 0.9:
        return True
    med = np.median(core, axis=0)
    return float((np.linalg.norm(core - med, axis=1) <= 50).mean()) >= 0.6 and _dist(med, bg) > 60


def _knob_side_from_row(img, box) -> bool | None:
    """Đọc dòng ngang qua tâm công tắc: núm = đoạn màu dài 0.4–1.05 chiều cao, kẹp giữa hai đoạn cùng màu khác nó
    (rãnh hai bên). Trả True nếu núm lệch phải (on), False nếu lệch trái, None nếu không tìm được.
    Núm to của công tắc đang bật (giao diện tối, run 4f5f3bff) phủ cả điểm giữa rãnh, nên mốc "màu ở giữa" đọc
    nhầm thành off; đoạn kẹp giữa không phụ thuộc vào cỡ núm."""
    x1, y1, x2, y2 = box
    h = y2 - y1
    cy = (y1 + y2) // 2
    row = img[max(0, cy - 1):cy + 2, x1:x2].astype(float).mean(axis=0)
    if len(row) < 8:
        return None
    segs = []  # [start, end, colour]
    start = 0
    for i in range(1, len(row) + 1):
        if i == len(row) or _dist(row[i], row[start]) > 45:
            segs.append((start, i, row[start:i].mean(axis=0)))
            start = i
    segs = [sg for sg in segs if sg[1] - sg[0] >= 3]  # bỏ dải chuyển màu chống răng cưa
    for k in range(1, len(segs) - 1):
        a0, a1, col = segs[k]
        left, right = segs[k - 1][2], segs[k + 1][2]
        if 0.4 * h <= a1 - a0 <= 1.05 * h and _dist(left, right) < 45 and _dist(col, left) > 45:
            c = (a0 + a1) / 2
            if abs(c - len(row) / 2) > 0.08 * len(row):
                return c > len(row) / 2
    return None


def _switch_state(img, e: El, bg) -> El:
    """Công tắc: núm là vùng tròn khác màu rãnh. Núm bên phải -> on, bên trái -> off."""
    x1, y1, x2, y2 = e.box
    cy, r = (y1 + y2) // 2, max(2, e.h // 4)
    def patch(cx):
        return img[cy - r:cy + r, cx - r:cx + r].reshape(-1, 3).astype(float).mean(axis=0)
    left, right, mid = patch(x1 + e.h // 2), patch(x2 - e.h // 2), patch((x1 + x2) // 2)
    if _dist(left, right) < 30:  # hai đầu cùng màu (vd tab đang chọn có icon ở giữa) -> không phải công tắc
        return None
    on = _knob_side_from_row(img, e.box)
    if on is None:
        on = _dist(right, mid) > _dist(left, mid)  # núm khác rãnh (giữa) nhiều hơn phía kia
    if not _knob_is_disc(img, e.box, on):
        return None  # đầu "núm" là chữ/hình khác (badge "99+", tag "★ 4.6", "12-12"): viên thuốc màu, không phải công tắc
    e.state = "on" if on else "off"
    e.color = _hex(right if on else left)
    e.track = _hex(mid)
    return e


def _pill_fill(img, box, bg):
    """Màu nền của một viên thuốc đặc (>= 50% điểm trong hộp cùng một màu, khác hẳn nền quanh): badge số đếm.
    Viên thuốc viền (tag "★ 4.6") hay ảnh/banner nhiều màu trả về None."""
    x1, y1, x2, y2 = box
    px = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
    if len(px) == 0:
        return None
    q = (px // 32).astype(np.int32)
    keys, counts = np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], return_counts=True)
    k = keys[np.argmax(counts)]
    fill = px[(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]) == k].mean(axis=0)
    share = float((np.linalg.norm(px - fill, axis=1) < 40).mean())
    if share < 0.5 or _dist(fill, bg) <= 80:
        return None
    h = y2 - y1
    q = max(1, h // 4)
    core = img[y1 + q:y2 - q, x1 + q:x2 - q].reshape(-1, 3).astype(np.float32)
    glyph = float((np.linalg.norm(core - fill, axis=1) > 80).mean()) if len(core) else 0.0
    return fill if glyph >= 0.05 else None  # lõi phải có nét chữ/số tương phản; viên màu trơn là mảnh ảnh/khối


def _renumber(els: list[El], unit: float) -> None:
    """Phần tử thêm sau bước đánh số (icon tách từ chữ, nút ⋮, thanh trượt rãnh dày: i == -2) cũng bấm được:
    đánh số lại toàn bộ theo thứ tự hàng rồi cột như assemble()."""
    if not any(e.i == -2 for e in els):
        return
    click = [e for e in els if e.i >= 0 or e.i == -2]
    for n, e in enumerate(sorted(click, key=lambda e: (round(e.cy / (8 * unit)), e.box[0]))):
        e.i = n


def read_pill_badges(img, els: list[El], unit: float, k: int) -> list[El]:
    """Viên thuốc màu đặc (badge "unread" từ detect_outlines): có chữ OCR nằm trong -> lấy làm nhãn; không có thì
    đọc riêng vùng đó. Nhãn ngắn (1-4 ký tự, vd "99+", "12") -> badge số đếm; không đọc được -> bỏ (để icon/khối
    khác vẽ). Icon bị badge đè lên góc được dò lại sau khi xoá vùng badge, để chữ số không lẫn vào nét icon."""
    pills = [e for e in els if e.kind == "badge" and e.state == "unread"]
    if not pills:
        return els
    texts = [e for e in els if e.kind == "text"]
    unread = []
    for p in pills:
        inner = [t for t in texts if p.box[0] <= t.cx <= p.box[2] and p.box[1] <= t.cy <= p.box[3]]
        if inner:
            p.label = " ".join(t.label for t in inner)
            els = [e for e in els if not any(e is t for t in inner)]
        else:
            unread.append(p)
    if unread:
        from artemis.utils.local_ocr import local_ocr_settings, read_unread
        rs = [{"unread": True, "position": [{"x": p.box[0], "y": p.box[1]}, {"x": p.box[2], "y": p.box[3]}]} for p in unread]
        read_unread(cv2.imencode(".jpg", img)[1].tobytes(), rs, local_ocr_settings())
        for p, r in zip(unread, rs):
            p.label = str(r.get("text") or "").strip()
    out = []
    for e in els:
        if e.kind == "badge" and e.state == "unread":
            if not 1 <= len(e.label) <= 4 or not any(c.isalnum() for c in e.label):
                continue
            e.state = ""
            x1, y1, x2, y2 = e.box
            q = max(1, e.h // 4)
            core = img[y1 + q:y2 - q, x1 + q:x2 - q].reshape(-1, 3).astype(np.float32)
            fill = np.asarray(_bgr(e.color), np.float32)
            glyph = core[np.linalg.norm(core - fill, axis=1) > 80]
            e.track = _hex(np.median(glyph, axis=0)) if len(glyph) else "#ffffff"  # màu chữ thật trong badge
            nclus = _trailing_plus(img, e.box, fill)
            if nclus and not e.label.endswith("+"):  # "99+": OCR bỏ dấu cộng cuối hoặc đọc nó thành "4"/"t"
                e.label = e.label[:-1] + "+" if nclus == len(e.label) else e.label + "+"
        out.append(e)
    badges = [e for e in out if e.kind == "badge" and e.state == "" and e.label]
    for ic in out:
        if ic.kind != "icon" or not ic.paths or ic.label:
            continue
        hit = [b for b in badges if _overlap_frac(b.box, ic.box) > 0.5 and not _inside(ic.box, b.box, 0.8)]
        if hit:
            clean = img.copy()
            for b in hit:
                bx1, by1, bx2, by2 = b.box
                pad = max(2, int(unit))
                clean[max(0, by1 - pad):by2 + pad, max(0, bx1 - pad):bx2 + pad] = _local_bg(img, ic.box)
            ic.paths = vectorize(clean, ic.box, unit, k=k, grow=False) or ic.paths
    return out


def _trailing_plus(img, box, fill) -> int:
    """Cụm nét ngoài cùng bên phải của chữ trong badge là dấu "+": trả về số cụm nét, không thì 0."""
    x1, y1, x2, y2 = box
    crop = img[y1:y2, x1:x2].astype(np.float32)
    mask = (np.linalg.norm(crop - np.asarray(fill, np.float32), axis=2) > 80).astype(np.uint8)
    q = max(1, (y2 - y1) // 6)
    mask[:q], mask[-q:], mask[:, :q], mask[:, -q:] = 0, 0, 0, 0  # bỏ góc nền ngoài viên thuốc
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, 8)
    comps = [k for k in range(1, n) if st[k, 4] >= 6]
    if len(comps) < 2:
        return 0
    k = max(comps, key=lambda c: st[c, 0])
    return len(comps) if _plus_sign(lab == k) else 0  # số cụm nét (0 = cụm cuối không phải dấu "+")


def _knob_is_disc(img, box, on: bool) -> bool:
    """Núm công tắc = một đĩa tròn đặc một màu ở một đầu rãnh: các điểm cùng màu tâm núm tạo thành một cụm gần tròn
    (rộng ~ cao), đặc (>= 60% hộp của nó) và to (>= 40% chiều cao rãnh). Đầu viên thuốc là chữ/số ("99+", "4.6",
    "12-12") thì màu tâm lẫn chữ với nền, không ra đĩa."""
    x1, y1, x2, y2 = box
    h = y2 - y1
    sx1, sx2 = (x2 - h, x2) if on else (x1, x1 + h)
    sq = img[y1:y2, max(0, sx1):sx2].astype(np.int16)
    if sq.size == 0:
        return False
    c = h // 2
    core = sq[max(0, c - h // 10):c + h // 10 + 1, max(0, c - h // 10):c + h // 10 + 1].reshape(-1, 3)
    knob = np.median(core, axis=0)
    if float(np.linalg.norm(core - knob, axis=1).mean()) > 25:
        return False  # tâm không phẳng một màu: chữ/hình, không phải núm
    mask = (np.linalg.norm(sq - knob, axis=2) < 40).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, 8)
    k = int(lab[c, c]) if lab[c, c] else 0
    if not k:
        return False
    _, _, bw, bh, area = st[k]
    return 0.7 <= bw / max(1, bh) <= 1.4 and min(bw, bh) >= 0.4 * h and area >= 0.6 * bw * bh and bw < 0.98 * h + 2


def _radio_state(img, e: El, bg) -> El:
    """Chưa chọn = chỉ có vòng viền, bên trong là nền. Đã chọn = có chấm/đĩa màu bên trong."""
    inner = [_ring_profile(img, e.box, bg, f) for f in RADII[:4]]
    outer = [_ring_profile(img, e.box, bg, f) for f in RADII[4:]]
    e.state = "checked" if max(inner) >= 0.8 else "unchecked"
    x1, y1, x2, y2 = e.box
    ring = img[y1:y2, x1:x1 + max(2, e.w // 8)].reshape(-1, 3).astype(float)
    d = np.linalg.norm(ring - bg, axis=1)
    e.color = _hex(ring[d.argmax()]) if len(ring) and max(outer) > 0 else _hex(bg)
    return e


def _with_state(img, e: El, bg) -> El:
    """checked nếu lõi (40% giữa) khác nền rõ rệt; unchecked nếu lõi giống nền."""
    x1, y1, x2, y2 = e.box
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    r = max(1, int(min(e.w, e.h) * 0.2))
    core = img[cy - r:cy + r + 1, cx - r:cx + r + 1].reshape(-1, 3).astype(float)
    ring = np.concatenate([img[y1:y2, x1:x1 + 3].reshape(-1, 3), img[y1:y1 + 3, x1:x2].reshape(-1, 3)]).astype(float)
    ring_d = np.linalg.norm(ring - bg, axis=1)
    edge_col = ring[ring_d.argmax()] if len(ring) else bg
    core_mean = core.mean(axis=0)
    e.color = _hex(edge_col)
    e.state = "checked" if _dist(core_mean, bg) > 60 else "unchecked"
    return e


# --------------------------------------------------------------------------- #
# 4. Icon và vùng ảnh
# --------------------------------------------------------------------------- #

def _loose_cluster(img, box, texts: list[El], unit: float) -> bool:
    """Vùng "ảnh" thật ra là nhiều vật rời nhau trên nền trống (không phải một ảnh).

    Ô lưới "bận" ở nét viền mảnh của một icon và ở mép khử răng cưa của một nút bên cạnh bị MORPH_CLOSE nối thành
    một khối: icon ngôi sao + mép trái nút Save (form Danh bạ), hai nút AM / PM của đồng hồ. Ảnh thật (ảnh chụp,
    icon app, logo) là MỘT vật liền: nền của nó là dải quanh khung; bỏ nền và chữ đi thì còn một mảng. Ở đây:
    nền (màu trung vị dải ~2 dp quanh khung) chiếm >= 40% khung, phần còn lại (đã bỏ chữ OCR) tách thành
    >= 2 mảng đáng kể, VÀ khung gần như chỉ có màu phẳng (3 màu lượng tử hoá chiếm >= 83%, không tính chữ).
    Điều kiện màu giữ ảnh sản phẩm nhiều vật trên nền trơn (đôi giày, combo, khung video: <= 0.80) - các vùng
    gộp nhầm đo được >= 0.856. Chỉ hình học và màu, không theo app."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    p = max(2, int(2 * unit))
    X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return False
    outer = img[Y1:Y2, X1:X2].astype(np.int16)
    ring_mask = np.ones(outer.shape[:2], bool)
    ring_mask[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1] = False
    ring = outer[ring_mask]
    if len(ring) < 20:
        return False
    bg = np.median(ring, axis=0)
    reg = img[y1:y2, x1:x2].astype(np.int16)
    fg = (np.abs(reg - bg).max(axis=2) > 40).astype(np.uint8)
    if fg.mean() > 0.6:
        return False  # khung gần như đầy: ảnh chụp / icon đặc
    for t in texts:  # chữ không phải một vật (chữ trong nút AM/PM)
        tx1, ty1, tx2, ty2 = t.box
        a, b, c, d = max(x1, tx1), max(y1, ty1), min(x2, tx2), min(y2, ty2)
        if a < c and b < d:
            fg[b - y1:d - y1, a - x1:c - x1] = 0
    n, _, st, _ = cv2.connectedComponentsWithStats(fg, 8)
    min_area = (6 * unit) ** 2
    if sum(1 for k in range(1, n) if st[k][4] >= min_area) < 2:
        return False
    keep = np.ones(reg.shape[:2], bool)
    for t in texts:
        tx1, ty1, tx2, ty2 = t.box
        a, b, c, d = max(x1, tx1), max(y1, ty1), min(x2, tx2), min(y2, ty2)
        if a < c and b < d:
            keep[b - y1:d - y1, a - x1:c - x1] = False
    px = img[y1:y2, x1:x2][keep]
    if len(px) == 0:
        return False
    q = (px // 32).astype(np.int32)
    counts = np.sort(np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], return_counts=True)[1])[::-1]
    return bool(counts[:3].sum() / counts.sum() >= 0.83)


def _flat_button(img, box, unit: float) -> bool:
    """Vùng "ảnh" thật ra là MỘT nút tô phẳng (nút nổi tròn) cùng bóng đổ mờ quanh nó: mép khử răng cưa + bóng
    làm các ô lưới quanh nút "bận" (run 79d5fb64: nút chat nổi trên nền trơn thành IMG phủ lên nút).
    Vật duy nhất trong khung (so với màu nền dải quanh khung) là một mảng đặc (lấp >= 70% khung bao của nó,
    đĩa tròn ~79%), một màu nền nút chiếm >= 75% điểm ảnh của vật và 3 màu lượng tử >= 88% (nền nút + nét icon
    + mép khử răng cưa), và phần
    khung ngoài vật là nền/bóng gần xám. Ảnh chụp, ảnh sản phẩm, logo nhiều chi tiết có nhiều màu hơn.
    Chỉ hình học và màu, không theo app."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    p = max(2, int(2 * unit))
    X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return False
    outer = img[Y1:Y2, X1:X2].astype(np.int16)
    ring_mask = np.ones(outer.shape[:2], bool)
    ring_mask[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1] = False
    ring = outer[ring_mask]
    if len(ring) < 20:
        return False
    bg = np.median(ring, axis=0)
    reg = img[y1:y2, x1:x2]
    fg = (np.abs(reg.astype(np.int16) - bg).max(axis=2) > 40).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg, 8)
    if n < 2:
        return False
    k = 1 + int(np.argmax(st[1:, 4]))
    bx, by, bw, bh, area = st[k]
    if area < (16 * unit) ** 2:
        return False
    obj = (lab == k).astype(np.uint8)
    hull = cv2.convexHull(cv2.findNonZero(obj))
    filled = np.zeros_like(obj)
    cv2.fillConvexPoly(filled, hull, 1)  # vật + nét icon bên trong nó (lỗ trong mảng), không lấy góc nền
    filled = filled.astype(bool)
    if filled.sum() / float(bw * bh) < 0.7:
        return False  # không phải một mảng đặc (đĩa / khối bo góc)
    if (fg.astype(bool) & ~filled).sum() > 0.1 * fg.sum():
        return False  # còn vật khác ngoài mảng: không phải MỘT nút
    px = reg[filled]
    q = (px // 32).astype(np.int32)
    counts = np.sort(np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], return_counts=True)[1])[::-1]
    if counts[0] / counts.sum() < 0.75 or counts[:3].sum() / counts.sum() < 0.88:
        return False  # vật nhiều màu: ảnh / logo chi tiết
    rest = reg[~filled].astype(np.int16)
    if len(rest) and np.percentile(rest.max(axis=1) - rest.min(axis=1), 90) > 24:
        return False  # ngoài vật còn màu khác (ảnh thật quanh vật), không chỉ nền/bóng xám
    return True


def detect_images(img, texts: list[El], unit: float) -> list[El]:
    """Ảnh/minh hoạ = vùng nhiều màu và nhiều chi tiết liên tục (ô lưới 8 dp 'bận'), không phải chữ."""
    H, W = img.shape[:2]
    cell = max(8, int(8 * unit))
    gh, gw = H // cell, W // cell
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    q = (img[:gh * cell, :gw * cell] // 32).astype(np.int32)
    code = (q[..., 0] * 64 + q[..., 1] * 8 + q[..., 2]).reshape(gh, cell, gw, cell)
    std = grey[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).std(axis=(1, 3))
    busy = np.zeros((gh, gw), np.uint8)
    for r, c in zip(*np.nonzero(std > 18)):
        if len(np.unique(code[r, :, c, :])) >= 6:
            busy[r, c] = 1
    for t in texts:  # ô chủ yếu là chữ thì không tính, trừ chữ in trên nền ảnh (vòng quanh chữ không phẳng)
        x1, y1, x2, y2 = t.box
        if _ring_clean(img, t.box, unit) < 0.5:
            continue
        busy[y1 // cell:(y2 + cell - 1) // cell, x1 // cell:(x2 + cell - 1) // cell] = 0
    busy[:max(1, int(26 * unit) // cell + 1)] = 0  # thanh trạng thái (icon sóng/pin) không phải ảnh
    raw = busy
    busy = cv2.morphologyEx(busy, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    num, _, stats, _ = cv2.connectedComponentsWithStats(busy, 8)
    comps = [stats[k] for k in range(1, num)]
    out = []
    while comps:
        x, y, w, h, area = comps.pop()
        if w * h > 0.08 * gw * gh:
            # lưới ảnh (feed sản phẩm): khe trắng giữa các thẻ hẹp hơn nhân "close" nên bị nối thành một khối
            # -> tách lại trên mặt nạ gốc, chỉ nối 4 hướng
            sub = raw[y:y + h, x:x + w]
            n2, _, st2, _ = cv2.connectedComponentsWithStats(sub, 4)
            parts = [s2 for s2 in st2[1:] if s2[2] * s2[3] < 0.9 * w * h]
            good = [p2 for p2 in parts if p2[2] * cell >= 40 * unit and p2[3] * cell >= 40 * unit]
            if len(good) > 1 and sum(p2[2] * p2[3] for p2 in good) >= 0.5 * w * h:  # tách thật thành nhiều ảnh
                for x2, y2, w2, h2, a2 in parts:
                    sb = sub[y2:y2 + h2, x2:x2 + w2]
                    a2 = int(cv2.morphologyEx(sb, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).sum())
                    out_box = (x + x2, y + y2, w2, h2, a2)
                    if w2 * cell >= 40 * unit and h2 * cell >= 40 * unit and a2 / (w2 * h2) > 0.45:
                        bx, by, bw, bh, _ = out_box
                        out.append(El("image", (bx * cell, by * cell, min(W, (bx + bw) * cell), min(H, (by + bh) * cell))))
                continue
            # khe trắng giữa các thẻ hẹp hơn một ô lưới nên 4 hướng vẫn dính: tách theo cột/hàng toàn màu nền
            pieces = _split_by_bg_gaps(img, (x * cell, y * cell, min(W, (x + w) * cell), min(H, (y + h) * cell)), unit)
            if len(pieces) > 1:
                for pb in pieces:
                    if pb[2] - pb[0] >= 40 * unit and pb[3] - pb[1] >= 40 * unit:
                        sb = busy[pb[1] // cell:(pb[3] + cell - 1) // cell, pb[0] // cell:(pb[2] + cell - 1) // cell]
                        if sb.size and sb.mean() > 0.4:
                            # co theo hàng có ô ảnh: mảnh cột có thể kéo theo thanh màu phẳng dính bên dưới (nút CTA)
                            rows = np.flatnonzero(raw[pb[1] // cell:(pb[3] + cell - 1) // cell,
                                                      pb[0] // cell:(pb[2] + cell - 1) // cell].mean(axis=1) >= 0.3)
                            if len(rows):
                                y0 = pb[1] // cell
                                pb = (pb[0], max(pb[1], (y0 + rows[0]) * cell), pb[2],
                                      min(pb[3], (y0 + rows[-1] + 1) * cell))
                            out.append(El("image", pb))
                continue
        if w * cell >= 40 * unit and h * cell >= 40 * unit and area / (w * h) > 0.45:
            box = (x * cell, y * cell, min(W, (x + w) * cell), min(H, (y + h) * cell))
            if not _loose_cluster(img, box, texts, unit) and not _flat_button(img, box, unit):
                out.append(El("image", box))
    return out


def _cut_by_divider(img, box, unit: float) -> bool:
    """Đường kẻ ngang chạy suốt bề ngang màn hình cắt qua khúc giữa "ảnh": vùng đó là hai hàng giao diện khác nhau
    (header + hàng chip có icon), không phải một ảnh. Ảnh thật không bị đường kẻ phân cách hàng cắt ngang."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    m = int(8 * unit)
    for y in range(y1 + m, y2 - m):
        row = img[y].astype(np.int16)
        med = np.median(row, axis=0)
        if (np.abs(row - med).max(axis=1) < 10).mean() < 0.97:
            continue
        up = np.median(img[max(0, y - 3)].astype(np.int16), axis=0)
        dn = np.median(img[min(H - 1, y + 3)].astype(np.int16), axis=0)
        if _dist(med, up) > 12 and _dist(med, dn) > 12:
            return True
    return False


def _text_tag(box, texts: list[El], unit: float) -> bool:
    """"Ảnh" nhỏ cỡ tag (cao <= 24 dp, rộng <= 80 dp) mà chữ bên trong phủ >= 25% diện tích: tag có viền/nền
    ("★ 4.9", "Mall"), không phải ảnh; để bước dò icon còn thấy icon nhỏ trong tag."""
    x1, y1, x2, y2 = box
    if y2 - y1 > 24 * unit or x2 - x1 > 80 * unit:
        return False
    area = max(1, (x2 - x1) * (y2 - y1))
    inside = sum((min(x2, t.box[2]) - max(x1, t.box[0])) * (min(y2, t.box[3]) - max(y1, t.box[1]))
                 for t in texts if x1 <= t.cx <= x2 and y1 <= t.cy <= y2)
    return inside >= 0.25 * area


def _over_text_block(box, blocks: list[El], texts: list[El]) -> bool:
    """Vùng "ảnh" mà >= 40% diện tích đè lên một khối có chữ (ô tìm kiếm, nút) nhưng không nằm gọn trong khối đó:
    là vùng icon/nền header bị dò nhầm (vd dải icon giỏ hàng/chat cạnh ô tìm kiếm), không phải ảnh."""
    x1, y1, x2, y2 = box
    area = max(1, (x2 - x1) * (y2 - y1))
    for b in blocks:
        bx1, by1, bx2, by2 = b.box
        if not any(bx1 <= t.cx <= bx2 and by1 <= t.cy <= by2 for t in texts):
            continue
        ov = max(0, min(x2, bx2) - max(x1, bx1)) * max(0, min(y2, by2) - max(y1, by1))
        if ov >= 0.4 * area and not _inside(box, b.box, 0.9):
            return True
    return False


def _clip_by_blocks(boxes: list, blocks: list[El], unit: float = 2.0) -> list:
    """Ảnh không chui xuống dưới một khối màu phẳng phủ hết bề ngang của nó (nút CTA / thanh đáy dính sát đáy ảnh):
    cắt ảnh tại mép trên khối. Ô chứa chữ trên khối bị tính là 'ô ảnh bận' nên vùng ảnh hay lan xuống đó."""
    out = []
    for b in boxes:
        x1, y1, x2, y2 = b
        for k in blocks:
            kx1, ky1, kx2, ky2 = k.box
            wider = x1 - kx1 >= 8 * unit or kx2 - x2 >= 8 * unit  # khối trải rộng hơn ảnh: thanh/nút riêng, không phải
            if wider and kx1 <= x1 + 2 and kx2 >= x2 - 2 and y1 + 0.5 * (y2 - y1) < ky1 < y2 <= ky2:  # mảng của ảnh
                y2 = ky1
        out.append((x1, y1, x2, y2))
    return out


def _extend_to_content(img, box, unit: float):
    """Nới hộp theo chiều ngang tới hết phần nội dung (hộp ảnh dò theo lưới ô có thể cắt ngang ảnh cuối hàng):
    nới từng cột chừng nào cột đó còn >= 30% điểm khác màu nền trang, tối đa 48 dp mỗi bên."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    g = img[y1:y2].astype(np.int16)
    bgc = _page_bg_near(img, box)

    def content(x):
        return 0 <= x < W and (np.linalg.norm(g[:, x] - bgc, axis=1) >= 24).mean() >= 0.3
    lim = int(48 * unit)
    n = 0
    while n < lim and content(x2):
        x2 += 1
        n += 1
    n = 0
    while n < lim and content(x1 - 1):
        x1 -= 1
        n += 1
    return (x1, y1, x2, y2)


def _page_bg_near(img, box):
    """Màu nền trang quanh hộp: trong 4 dải 3 px sát bốn cạnh, lấy dải đều màu nhất (dải dưới có thể là thanh màu
    khác dính sát, dải đều nhất mới là nền)."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    strips = [img[max(0, y1 - 4):max(0, y1 - 1), x1:x2], img[min(H, y2 + 1):min(H, y2 + 4), x1:x2],
              img[y1:y2, max(0, x1 - 4):max(0, x1 - 1)], img[y1:y2, min(W, x2 + 1):min(W, x2 + 4)]]
    best = None
    for st in strips:
        if st.size < 30:
            continue
        px = st.reshape(-1, 3).astype(np.float32)
        sd = float(px.std(axis=0).mean())
        if best is None or sd < best[0]:
            best = (sd, np.median(px, axis=0))
    return best[1] if best else np.median(img[y1:y2, x1:x2].reshape(-1, 3), axis=0)


def _split_by_bg_gaps(img, box, unit: float) -> list[tuple[int, int, int, int]]:
    """Tách một vùng thành các ô theo cột (rồi hàng) mà gần như toàn màu nền trang (>= 92% điểm gần màu nền).
    Mỗi ô được thu hẹp về phần không phải nền."""
    x1, y1, x2, y2 = box
    reg = img[y1:y2, x1:x2].astype(np.int16)
    if reg.size == 0:
        return [box]
    bgc = _page_bg_near(img, box)
    isbg = np.linalg.norm(reg - bgc, axis=2) < 24

    def runs(mask_1d, min_len):
        out, start = [], None
        for i, v in enumerate(list(mask_1d) + [True]):
            if not v and start is None:
                start = i
            elif v and start is not None:
                if i - start >= min_len:
                    out.append((start, i))
                start = None
        return out
    def longest(col):  # dải nền liền dài nhất trong cột
        best = cur = 0
        for v in col:
            cur = cur + 1 if v else 0
            best = max(best, cur)
        return best
    # cột khe: gần như toàn nền, hoặc nền liền >= 75% chiều cao (khe giữa hai ảnh bị thanh đáy cắt ở cuối)
    gap_col = np.array([m >= 0.92 or longest(isbg[:, i]) >= 0.75 * len(isbg) for i, m in enumerate(isbg.mean(axis=0))])
    pieces = []
    for cx1, cx2 in runs(gap_col, int(20 * unit)):
        for ry1, ry2 in runs(isbg[:, cx1:cx2].mean(axis=1) >= 0.92, int(20 * unit)):
            pieces.append((x1 + cx1, y1 + ry1, x1 + cx2, y1 + ry2))
    return pieces or [box]


def detect_icons_images(img, taken: list[El], bg) -> list[El]:
    H, W = img.shape[:2]
    unit = W / 360.0
    diff = np.linalg.norm(img.astype(np.int16) - bg.astype(np.int16), axis=2)
    ink = (diff > 40).astype(np.uint8)
    for e in taken:  # bỏ phần đã giải thích bằng chữ / khối / hình viền
        x1, y1, x2, y2 = e.box
        if e.kind in ("block", "outline", "image"):
            continue  # icon có thể nằm trong khối
        ink[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2] = 0
    for e in taken:
        if e.kind == "block":  # trong khối: ink = khác màu khối
            x1, y1, x2, y2 = e.box
            col = np.array([int(e.color[5:7], 16), int(e.color[3:5], 16), int(e.color[1:3], 16)])
            sub = np.linalg.norm(img[y1:y2, x1:x2].astype(np.int16) - col, axis=2) > 40
            keep = ink[y1:y2, x1:x2] & sub
            ink[y1:y2, x1:x2] = keep
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((max(3, int(3 * unit)),) * 2, np.uint8))
    num, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    out: list[El] = []
    for k in range(1, num):
        x, y, w, h, area = stats[k]
        if max(w, h) < 8 * unit or min(w, h) < 1.5 * unit:  # cho phép icon hẹp như ⋮, −
            continue
        box = (x, y, x + w, y + h)
        crop = img[y:y + h, x:x + w]
        if any(_inside(box, e.box, 0.7) for e in taken if e.kind == "image"):
            continue
        if _edge_sliver(box, taken, unit):
            continue
        if w > 64 * unit and h > 40 * unit and area / (w * h) < 0.3 and w * h < 0.5 * W * H:
            # hình nét mảnh cỡ lớn (vòng tiến trình, khung minh hoạ): vẽ lại, không đánh số
            mask = (lab[y:y + h, x:x + w] == k)
            out.append(El("shape", box, color=_hex(crop[mask].mean(axis=0)), path=_icon_path(mask, x, y, unit)))
            continue
        if w <= 64 * unit and h <= 64 * unit and 0.08 <= w / h <= 12:
            mask = (lab[y:y + h, x:x + w] == k)
            col = crop[mask].mean(axis=0)
            if _block_rim(box, np.median(crop[mask], axis=0), taken, unit):
                continue
            out.append(El("icon", box, color=_hex(col), path=_icon_path(mask, x, y, unit)))
    return out


def _block_rim(box, col, taken: list[El], unit: float) -> bool:
    """Mảnh cùng màu với khối mà nó chạm/chồng lên (mép khối lệch 1 px khi dò ở ảnh thu nhỏ): là chính khối."""
    t = 2 * unit
    for e in taken:
        if e.kind != "block" or not e.color:
            continue
        bx1, by1, bx2, by2 = e.box
        if box[0] >= bx1 - t and box[2] <= bx2 + t and box[1] >= by1 - t and box[3] <= by2 + t \
                and _dist(col, _bgr(e.color)) < 30:
            return True
    return False


def _edge_sliver(box, taken: list[El], unit: float) -> bool:
    """Vệt mảnh (<= 2 dp) dọc theo mép một khối/khung (viền khử răng cưa của đầu bo tròn): không phải icon."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    t = 2 * unit
    for e in taken:
        if e.kind not in ("block", "outline"):
            continue
        bx1, by1, bx2, by2 = e.box
        if w <= t and h > w and by1 - t <= y1 and y2 <= by2 + t and (abs(x1 - bx1) <= t or abs(x2 - bx2) <= t):
            return True
        if h <= t and w > h and bx1 - t <= x1 and x2 <= bx2 + t and (abs(y1 - by1) <= t or abs(y2 - by2) <= t):
            return True
    return False


def _icon_path(mask: np.ndarray, ox: int, oy: int, unit: float) -> str:
    """Đường viền icon đã giản lược (vài chục điểm), giữ cả lỗ (evenodd)."""
    m = mask.astype(np.uint8)
    contours, _ = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    parts = []
    for c in contours:
        if cv2.contourArea(c) < 4:
            continue
        a = cv2.approxPolyDP(c, max(1.0, 0.6 * unit), True).reshape(-1, 2)
        if len(a) < 3:
            continue
        parts.append("M" + "L".join(f"{int(px) + ox},{int(py) + oy}" for px, py in a) + "Z")
    return "".join(parts)


# --------------------------------------------------------------------------- #
# 5. Gộp: chữ vào khối, nhãn cho radio/checkbox/icon, đánh số
# --------------------------------------------------------------------------- #

def _is_container(c: El, inner: list[El], unit: float) -> bool:
    """Khối chứa nhiều chữ rời nhau theo cột/hàng (thanh điều hướng, thẻ nội dung) là vùng chứa, không phải nút."""
    if len(inner) <= 1:
        return False
    rows = len({round(t.cy / (12 * unit)) for t in inner})
    cols = sum(1 for a in inner for b in inner if a is not b and a.box[2] < b.box[0] - 12 * unit
               and abs(a.cy - b.cy) < 12 * unit)
    return len(inner) > 3 or cols > 0 or rows > 2


def _chip_rows(cands: list[El], unit: float, H: int | None = None, page_bg=None) -> None:
    """Hàng chip / tab phân đoạn: >= 2 khối có nhãn, cùng hàng, cao gần bằng nhau. Khối có màu nền khác số đông
    (hoặc là khối đặc giữa các khung viền) -> selected; còn lại -> unselected."""
    chips = [c for c in cands if c.label and 20 * unit <= c.h <= 60 * unit and c.w < 0.6 * 360 * unit]
    used = set()
    for c in chips:
        if id(c) in used:
            continue
        row = [d for d in chips if abs(d.cy - c.cy) < 8 * unit and 0.75 <= d.h / c.h <= 1.33]
        if len(row) < 2:
            continue
        used |= {id(d) for d in row}
        # nhóm theo kiểu: khung viền, hoặc khối đặc có màu gần nhau (lệch vài đơn vị do nén JPEG vẫn là cùng màu)
        groups: list[list[El]] = []
        for d in row:
            for g in groups:
                h = g[0]
                if (d.kind == "block") == (h.kind == "block") and (
                        d.kind != "block" or _dist(_bgr(d.color), _bgr(h.color)) < 25):
                    g.append(d)
                    break
            else:
                groups.append([d])
        if len(row) == 2 and H and min(d.box[1] for d in row) > 0.85 * H:
            continue  # cặp nút ghim đáy (Thiết lập lại | Tìm kiếm): nút hành động chính/phụ, không phải tab đang chọn
        major = max(groups, key=lambda g: (len(g), any(d.kind != "block" for d in g)))  # hoà: khung viền là số đông
        odd = [d for d in row if d not in major]
        if len(row) == 2 and len(groups) == 2 and page_bg is not None:
            # hai chip khác kiểu: chip nổi bật hơn so với nền trang (nền tối / màu đậm) là chip đang chọn
            def pop(d):  # khối đặc: màu nền; khung viền: màu viền (viền đỏ đang chọn giữa các chip nền xám)
                return _dist(_bgr(d.color), page_bg) if d.color else 0.0
            odd = [max(row, key=pop)]
        # "đang chọn" chỉ khi số đông rõ ràng (hàng 2 chip: phải khác hẳn kiểu, không chỉ lệch màu nhẹ)
        clear = len(major) > len(row) / 2 or (len(row) == 2 and (
            row[0].kind != row[1].kind or _dist(_bgr(row[0].color), _bgr(row[1].color)) > 60))
        if 0 < len(odd) < len(row) and clear and len(odd) <= max(1, len(row) // 2):
            for d in row:
                d.state = "selected" if d in odd else (d.state if d.state == "low-contrast" else "unselected")


def _short_word(t: El) -> bool:
    """Từ 2 chữ cái thật (AM, PM, OK): hộp rộng >= 1.3 lần cao. Icon bị OCR đọc nhầm ("ID", "B") có hộp gần
    vuông theo hình icon, nên giữ luật icon cho chúng (đo trên clock_time_picker: AM 1.70, PM 1.51, OK 1.47)."""
    return t.word or (len(t.label) == 2 and t.label.isalpha() and t.w >= 1.3 * t.h)


def assemble(texts, blocks, outlines, icons, unit, H: int | None = None, page_bg=None) -> list[El]:
    els = blocks + outlines + icons + texts
    # chữ 1–2 ký tự trùng/chạm icon (OCR đọc icon X thành "X", số trong icon đếm tab "15") -> gộp vào icon,
    # icon được vẽ lại cả phần chữ số từ pixel, bỏ chữ đoán sai
    for t in list(texts):
        if len(t.label) <= 2 and _short_word(t):
            # từ thật nằm đè icon do bước dò icon vẽ ra từ chính nét chữ: bỏ icon, giữ chữ
            for ic in [ic for ic in icons if ic.kind == "icon" and _iou(t.box, ic.box) > 0.3 and ic in els]:
                els.remove(ic)
            continue
        if len(t.label) <= 2:
            for ic in icons:
                if ic.kind != "icon":
                    continue
                g = 3 * unit
                touch = not (t.box[2] + g < ic.box[0] or ic.box[2] + g < t.box[0] or t.box[3] + g < ic.box[1] or ic.box[3] + g < t.box[1])
                if _iou(t.box, ic.box) > 0.3 or (touch and max(t.w, t.h) < 30 * unit):
                    if _iou(t.box, ic.box) <= 0.3:
                        bx = (min(t.box[0], ic.box[0]), min(t.box[1], ic.box[1]), max(t.box[2], ic.box[2]), max(t.box[3], ic.box[3]))
                        m = int(0.18 * max(bx[2] - bx[0], bx[3] - bx[1]))
                        ic.box = (bx[0] - m, bx[1] - m, bx[2] + m, bx[3] + m)
                    els.remove(t)
                    break
    texts = [t for t in texts if t in els]
    # thanh trạng thái hệ thống (~24–30 dp trên cùng): giữ để vẽ, không đánh số
    for e in els:
        if e.cy < 30 * unit:
            e.state = "status-bar"
    # chữ 1–2 ký tự đứng riêng (không trong khối, không cạnh radio) thường là icon dạng ký tự
    # (OCR hay đọc icon thành "B", "ID", "O") -> coi là icon, vẽ lại từ pixel, bỏ chữ đoán sai
    for t in texts:
        lone = not any(o is not t and abs(o.cy - t.cy) < t.h and min(abs(o.box[0] - t.box[2]), abs(t.box[0] - o.box[2])) < 2 * t.h
                       for o in texts)
        short = len(t.label) == 1 or (len(t.label) == 2 and (not t.label.isalnum() or lone)) \
            or (len(t.label) <= 3 and not any(ch.isalnum() for ch in t.label))
        # the label of a radio/checkbox on the same row is a word ("Ít" = little, run on Chrome form), not an icon
        # (also the 2nd line of a wrapped label: "... Hoàng Kim" / "L", run 62a3f568)
        by_control = any(o.kind in ("radio", "checkbox") and (abs(o.cy - t.cy) < min(o.h, t.h) * 0.6
                                                             or (o.box[1] - 1.2 * o.h < t.cy < o.box[3] + 1.2 * o.h
                                                                 and 0 <= t.box[0] - o.box[2] < 3 * o.w))
                         and (0 <= t.box[0] - o.box[2] < 3 * o.w or 0 <= o.box[0] - t.box[2] < 3 * o.w) for o in outlines)
        if short and not by_control and not t.label.isdigit() and not _short_word(t) and t.state != "status-bar" \
                and (lone or not any(_inside(t.box, c.box) for c in blocks + outlines)):
            t.kind, t.label, t.path, t.state = "icon", "", "", ""
            side = max(t.w, t.h) * 1.1  # hộp OCR chỉ ôm phần nét đọc được (vd vạch của "÷"): mở thành ô vuông
            t.box = (int(t.cx - side / 2), int(t.cy - side / 2), int(t.cx + side / 2), int(t.cy + side / 2))
    texts = [t for t in texts if t.kind == "text"]
    # chữ nằm trong khối/khung -> khối đó là nút/chip có nhãn
    for c in blocks + outlines:
        inner = [t for t in texts if _inside(t.box, c.box)]
        if not inner or _is_container(c, inner, unit):
            continue
        c.label = " ".join(t.label for t in sorted(inner, key=lambda t: (t.box[1], t.box[0])))
        if all(t.state == "low-contrast" for t in inner):
            c.state = "low-contrast"
    # radio/checkbox: nhãn = các dòng chữ bên cạnh chồng lên hàng của ô (nhãn 2 dòng); ô có nhãn mờ = disabled
    from .choice_controls import label_controls, mark_disabled
    label_map = label_controls(outlines, texts)
    mark_disabled(outlines, label_map)
    error_containers: set[int] = set()
    for o in outlines:  # khung báo lỗi: gắn tên nhóm (dòng chữ ngay trên khung) để LLM biết nhóm nào lỗi
        if o.kind == "outline" and o.state == "error" and not o.label:
            above = [t for t in texts if 0 <= o.box[1] - t.box[3] <= 40 * unit and t.box[0] < o.box[2] and t.box[2] > o.box[0]]
            if above:
                o.label = max(above, key=lambda t: t.box[3]).label
                if any(_inside(t.box, o.box) for t in texts):
                    # khung chứa nhiều phần tử (vd thẻ nhóm radio viền đỏ): giữ data-i cho tiêu đề con bên trong
                    error_containers.add(id(o))
    _chip_rows([c for c in blocks + outlines if c.kind in ("block", "outline")], unit, H, page_bg)
    for o in outlines:  # radio/checkbox luôn có chữ nhãn cùng hàng; không có -> là icon tròn/vuông
        if o.kind in ("radio", "checkbox") and not o.label:
            o.kind, o.state = "icon", ""
    for o in outlines:  # thanh trượt: nhãn = dòng chữ ngay phía trên, cùng lề
        if o.kind == "slider":
            above = [t for t in texts if 0 <= o.box[1] - t.box[3] <= 40 * unit and t.box[0] < o.box[2] and t.box[2] > o.box[0]]
            if above:
                o.label = max(above, key=lambda t: t.box[3]).label
    from .choice_controls import switch_label_lines
    sws = [o for o in outlines if o.kind == "switch"]
    for o in sws:  # công tắc: nhãn = tiêu đề (dòng chữ to nhất) của cụm dòng bên trái, không phải dòng mô tả
        lines = switch_label_lines(o, texts, sws)
        if lines:
            o.label = " ".join(t.label for t in lines)
    # đánh số: những thứ người dùng có thể bấm
    labelled = [c for c in blocks + outlines if c.label and id(c) not in error_containers]
    row_labels = {id(t) for o in outlines if o.kind in ("radio", "checkbox") for t in label_map.get(id(o), ())}
    # khối cỡ nút không có chữ (nút chỉ có icon, FAB) cũng bấm được; icon bên trong nó không đánh số riêng
    icon_buttons = [b for b in blocks if not b.label and 24 * unit <= b.w <= 120 * unit
                    and 24 * unit <= b.h <= 120 * unit and 0.5 <= b.w / b.h <= 3]
    for b in icon_buttons:
        b.label = ""
    in_button = {id(ic) for ic in icons for b in icon_buttons if _inside(ic.box, b.box, 0.8)}
    clickable = [e for e in els if e.state != "status-bar" and id(e) not in in_button and (
        e.kind in ("radio", "checkbox", "switch", "slider", "icon", "glyph", "tile", "badge") or (e.kind in ("block", "outline") and e.label)
        or (e.kind == "image" and e.w * e.h < 0.35 * (360 * unit) ** 2 * 2)  # ảnh vừa/nhỏ (thumbnail, avatar)
        or any(e is b for b in icon_buttons)
        or (e.kind == "text" and id(e) not in row_labels and not any(_inside(e.box, c.box) for c in labelled)))]
    for n, e in enumerate(sorted(clickable, key=lambda e: (round(e.cy / (8 * unit)), e.box[0]))):
        e.i = n
    return els


# --------------------------------------------------------------------------- #
# 6. Xuất SVG + danh sách gọn cho LLM
# --------------------------------------------------------------------------- #

def to_svg(W, H, bg, els: list[El], dividers: list[El], show_index: bool = False) -> str:
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="sans-serif">',
           f'<rect width="{W}" height="{H}" fill="{_hex(bg)}"/>']
    for d in dividers:
        y = (d.box[1] + d.box[3]) // 2
        out.append(f'<line x1="{d.box[0]}" y1="{y}" x2="{d.box[2]}" y2="{y}" stroke="{d.color}" stroke-width="{max(1, d.h)}"/>')
    order = {"image": 0, "block": 1, "patch": 1.5, "outline": 2, "shape": 2, "badge": 3, "tile": 3, "radio": 3, "checkbox": 3, "switch": 3, "slider": 3, "icon": 4,
             "text": 5, "glyph": 5}
    # ảnh đã vẽ thành hình nhiều màu (icon app, avatar) nằm trên khối/nền như icon, không nằm dưới cùng như ảnh lớn
    for e in sorted(els, key=lambda e: (3.5 if e.kind == "image" and e.paths else order[e.kind], -(e.w * e.h))):
        x1, y1, x2, y2 = e.box
        meta = f' data-kind="{e.kind}"' + (f' data-i="{e.i}"' if e.i >= 0 else "") \
            \
            + (f' data-state="{e.state}"' if e.state else "") \
            + (f' data-label="{html.escape(e.label, quote=True)}"' if e.label and e.kind not in ("text", "glyph") else "") \
            + (f' data-icon="{html.escape(e.icon, quote=True)}"' if e.icon else "")
        if e.kind == "image":
            if e.paths:  # avatar/icon app: vẽ hình nhiều màu
                out.append(paths_svg(e.paths, meta))
            else:
                out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="6" fill="{e.color or "#e0e0e0"}"/>')
        elif e.kind == "tile":  # ô icon màu: nền bo góc + hình
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{e.w // 4}" fill="{e.color}"/>'
                       f'<path d="{e.path}" fill="{e.track}" fill-rule="evenodd"/></g>')
        elif e.kind == "patch":
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{0 if y1 == 0 else 10}" fill="{e.color}"/>')
        elif e.kind == "badge":
            r = min(e.w, e.h) / 2
            shape = (f'<circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r:.0f}" fill="{e.color}"/>' if e.w < 1.3 * e.h else
                     f'<rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" fill="{e.color}"/>')  # "99+": viên thuốc
            out.append(f'<g{meta}>{shape}'
                       f'<text x="{e.cx:.0f}" y="{e.cy + r * 0.38:.0f}" font-size="{r * 1.1:.0f}" text-anchor="middle" '
                       f'font-weight="bold" fill="{e.track or "#fff"}">{html.escape(e.label)}</text></g>')
        elif e.kind == "block":
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{min(e.radius, e.h // 2)}" fill="{e.color}"/>')
        elif e.kind == "outline":
            sw = 5 if e.state == "error" else 2
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{max(8, e.radius)}" fill="none" stroke="{e.color}" stroke-width="{sw}"/>')
        elif e.kind == "radio":
            r = min(e.w, e.h) / 2
            dot = f'<circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r * 0.45:.0f}" fill="{e.color}"/>' if e.state == "checked" else ""
            out.append(f'<g{meta}><circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r - 2:.0f}" fill="none" '
                       f'stroke="{e.color}" stroke-width="3"/>{dot}</g>')
        elif e.kind == "switch":
            r = e.h / 2
            kx = x2 - r if e.state == "on" else x1 + r
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" '
                       f'fill="{e.track or "none"}" stroke="#888" stroke-width="2"/>'
                       f'<circle cx="{kx:.0f}" cy="{e.cy:.0f}" r="{r * 0.7:.0f}" fill="{e.color}"/></g>')
        elif e.kind == "checkbox":
            fill = e.color if e.state == "checked" else "none"
            tick = (f'<polyline points="{x1 + e.w * 0.22:.0f},{y1 + e.h * 0.52:.0f} {x1 + e.w * 0.42:.0f},{y1 + e.h * 0.72:.0f} '
                    f'{x1 + e.w * 0.78:.0f},{y1 + e.h * 0.3:.0f}" fill="none" stroke="#fff" stroke-width="{max(2, e.w // 9)}" '
                    f'stroke-linecap="round" stroke-linejoin="round"/>') if e.state == "checked" else ""
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="4" fill="{fill}" '
                       f'stroke="{e.color}" stroke-width="3"/>{tick}</g>')
        elif e.kind == "slider" and e.thick:  # rãnh dày: viên thuốc màu rãnh, phần trái tô màu nhấn, núm (nếu có)
            tx, r = int(e.path), e.h / 2
            act = e.children[0] if e.children else e.color
            knob = f'<circle cx="{tx}" cy="{e.cy:.0f}" r="{e.radius}" fill="{e.color}"/>' if e.radius else ""
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" fill="{e.track}"/>'
                       f'<rect x="{x1}" y="{y1}" width="{max(0, tx - x1)}" height="{e.h}" rx="{r:.0f}" fill="{act}"/>{knob}</g>')
        elif e.kind == "slider":
            tx, cy = int(e.path), int(e.cy)
            act = e.children[0] if e.children else e.color
            out.append(f'<g{meta}><line x1="{x1}" y1="{cy}" x2="{tx}" y2="{cy}" stroke="{act}" stroke-width="4"/>'
                       f'<line x1="{tx}" y1="{cy}" x2="{x2}" y2="{cy}" stroke="{e.track}" stroke-width="4"/>'
                       f'<circle cx="{tx}" cy="{cy}" r="{e.radius}" fill="{e.color}"/></g>')
        elif e.kind == "shape":
            out.append(f'<path{meta} d="{e.path}" fill="{e.color}" fill-rule="evenodd"/>')
        elif e.kind == "icon" and e.paths:
            out.append(paths_svg(e.paths, meta))
        elif e.kind == "icon" and e.path and e.track:  # nút tròn nổi: đĩa + hình icon
            out.append(f'<g{meta}><circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{e.radius}" fill="{e.track}"/>'
                       f'<path d="{e.path}" fill="{e.color}" fill-rule="evenodd"/></g>')
        elif e.kind == "icon" and e.path:
            out.append(f'<path{meta} d="{e.path}" fill="{e.color}" fill-rule="evenodd"/>')
        elif e.kind == "icon":  # icon tròn/vuông hạ cấp từ radio/checkbox: vẽ khung
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{e.w // 2}" fill="none" '
                       f'stroke="{e.color or "#888"}" stroke-width="3"/>')
        elif e.kind in ("text", "glyph"):
            parts = e.lines or [(e.box, e.label, e.color, e.state)]
            spans = []
            for (lx1, ly1, lx2, ly2), lab, col, st in parts:
                if not lab:
                    continue
                lh = ly2 - ly1
                spans.append(f'<tspan {_text_x(lx1, lx2, lab)} y="{ly2 - lh * 0.2:.0f}" font-size="{max(10, int(lh * 0.78))}"'
                             + (' font-weight="bold"' if e.bold else "") + ' '
                             + f'fill="{col or "#000"}"{_text_fit(lx1, lx2, lab)}'
                             + (' text-decoration="line-through"' if st == "strikethrough" else "") + '>'
                             f'{html.escape(lab)}</tspan>')
            out.append(f'<text{meta}>{"".join(spans)}</text>')
        if show_index and e.i >= 0:  # số thứ tự vẫn có trong data-i; chỉ vẽ ra khi cần gỡ lỗi
            out.append(f'<text x="{x2 + 2}" y="{y1 + 14}" font-size="16" fill="#d32f2f" font-weight="bold">{e.i}</text>')
    out.append("</svg>")
    # mọi path viết bằng toạ độ tương đối (không mất thông tin, ngắn hơn ~2 lần)
    return re.sub(r' d="([^"]*)"', lambda m: f' d="{compact_path(_absolute(m.group(1)))}"', "\n".join(out))


def to_grayscale(svg: str) -> str:
    """Bản đen trắng (thang xám) của SVG: mọi màu #rrggbb -> xám cùng độ sáng (luminance), giữ nguyên hình và
    độ tương phản sáng/tối. Dùng để so sánh: phần nào còn đọc được khi không có màu."""
    def grey(m):
        h = m.group(1)
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        v = int(round(0.299 * r + 0.587 * g + 0.114 * b))
        return f"#{v:02x}{v:02x}{v:02x}"
    svg = re.sub(r"#([0-9a-fA-F]{6})\b", grey, svg)
    named = {"red": "#4c4c4c", "white": "#ffffff", "black": "#000000"}
    return re.sub(r'(fill|stroke)="(red|white|black)"', lambda m: f'{m.group(1)}="{named[m.group(2)]}"', svg)


def to_listing(els: list[El]) -> str:
    """Danh sách gọn, cùng thông tin với SVG, để gửi LLM nếu không muốn gửi SVG."""
    lines = []
    for e in sorted(els, key=lambda e: (e.box[1], e.box[0])):
        if (e.kind == "text" and e.i < 0) or e.state == "status-bar" \
                or (e.kind in ("block", "outline") and e.i < 0 and not e.label and e.state != "error") or e.kind in ("shape", "patch"):
            continue
        idx = f"[{e.i}]" if e.i >= 0 else "   "
        st = f" ({e.state})" if e.state else ""
        lab = f' "{e.label}"' if e.label else ""
        lines.append(f"{idx} {e.kind}{lab}{st} @{e.cx:.0f},{e.cy:.0f}")
    loose = [t for t in els if t.kind == "text" and t.state != "status-bar"]
    loose = [t for t in loose if t.i < 0]
    if loose:
        lines.append("-- chữ là nhãn của phần tử ở trên --")
        lines += [f'"{t.label}" @{t.cx:.0f},{t.cy:.0f}' + (f" ({t.state})" if t.state else "")
                  for t in sorted(loose, key=lambda e: (e.box[1], e.box[0]))]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #

def _refine_icon(img, e: El, unit: float) -> None:
    """Vẽ lại icon trên ảnh gốc (không qua ảnh thu nhỏ): tách nét khỏi nền cục bộ, giữ chi tiết nhỏ, giản lược nhẹ."""
    H, W = img.shape[:2]
    p = max(3, int(4 * unit))
    x1, y1, x2, y2 = max(0, e.box[0] - p), max(0, e.box[1] - p), min(W, e.box[2] + p), min(H, e.box[3] + p)
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0:
        return
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    bgc = np.median(border, axis=0)
    ink = (np.linalg.norm(crop - bgc, axis=2) > 45).astype(np.uint8)
    num, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    keep = np.zeros_like(ink)
    for k in range(1, num):  # bỏ hạt nhiễu và phần chạm mép (nét của khối bên cạnh)
        x, y, w, h, a = stats[k]
        touches = x == 0 or y == 0 or x + w >= ink.shape[1] or y + h >= ink.shape[0]
        if a >= max(3, unit * unit) and not touches:
            keep[lab == k] = 1
    if keep.sum() < 6:  # hộp (vd từ OCR) sát nét quá: lấy cả thành phần chạm mép, trừ cái lớn chiếm cả dải mép
        keep = np.zeros_like(ink)
        for k in range(1, num):
            x, y, w, h, a = stats[k]
            if a >= max(3, unit * unit) and not (w >= ink.shape[1] - 1 and h >= ink.shape[0] - 1):
                keep[lab == k] = 1
    if keep.sum() < 6:
        return
    path = _icon_path(keep, x1, y1, unit / 2.5)
    if path:
        e.path = path
        e.color = _hex(crop[keep.astype(bool)].mean(axis=0))


def _scale_el(e: El, k: float) -> El:
    import re
    e.box = tuple(int(round(v * k)) for v in e.box)
    e.radius = int(round(e.radius * k))
    if e.path:
        e.path = re.sub(r"-?\d+", lambda m: str(int(round(int(m.group()) * k))), e.path)
    return e


def _ink_gap_ratio(img, t: El) -> float:
    """Widest horizontal gap between ink blobs inside a text box, as a fraction of the box height.
    Letters of one word sit close together (< ~0.35 h; a word space ~0.3–0.5 h); two icons OCR read as one
    short "word" are separated by an icon-wide gap."""
    x1, y1, x2, y2 = (int(v) for v in t.box)
    crop = img[max(0, y1):y2, max(0, x1):x2]
    if crop.size == 0 or t.h <= 0:
        return 0.0
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.int16)
    ink = np.abs(grey - int(np.median(grey))) > 50
    cols = np.flatnonzero(ink.any(axis=0))
    if cols.size < 2:
        return 0.0
    return float(np.diff(cols).max() - 1) / t.h


def _icons_read_as_text(t: El, img=None) -> bool:
    """A line of 1–3 characters whose box gives each character more width than 1.1x its height (1.6x when it
    has lowercase letters) is not text: glyphs are narrower than tall (digits ~0.55, "W"/"M" ~1.0). It is a row of icons OCR read as characters
    (run f6af3753: the edit pencil and the contact-settings icon read as "01", box 163x66, so the model could
    not find Edit). Dropped before shape detection, so the icon pass sees the icons themselves."""
    label = t.label.strip()
    n = len(label)
    # lowercase "m"/"w" boxes are only x-height tall and ~1.15x as wide: real text, looser limit
    limit = 1.6 if any(ch.islower() for ch in label) else 1.1
    if not (0 < n <= 3 and t.h > 0):
        return False
    if t.w / (n * t.h) > limit:
        return True
    # same icons read as "gia" in the next frame (run 0b9ef75b): lowercase passes the width limit, but the
    # ink is two blobs an icon apart
    return img is not None and t.w / (n * t.h) > 0.9 and _ink_gap_ratio(img, t) > 0.6


def convert(img_bytes: bytes, shape_width: int | None = 720, det_width: int | None = None,
            recognizer: str | None = None, skip_on_images: bool = True, output: str = "both",
            icon_names: bool = True) -> dict:
    """output: "color" (chỉ SVG màu) | "wire" (chỉ wireframe đen trắng, bỏ các bước chỉ cần cho màu) | "both".
    shape_width: chạy phần hình học trên ảnh thu nhỏ còn chừng này px ngang (None = ảnh gốc).
    det_width: OCR tìm dòng trên ảnh thu nhỏ (đọc chữ vẫn trên ảnh gốc). recognizer: "paddle" để đọc nhanh hơn.
    icon_names: đặt tên icon không chữ từ ảnh thật (Dekho -> CNN, icon_names.py), ghi data-icon vào SVG."""
    t0 = time.perf_counter()
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    H, W = img.shape[:2]
    unit = W / 360.0
    timing = {}
    t = time.perf_counter()
    texts = detect_text(img_bytes, img, det_width, recognizer, skip_on_images)
    texts = [x for x in texts if not _icons_read_as_text(x, img)]
    timing["ocr"] = time.perf_counter() - t
    t = time.perf_counter()
    bg = page_background(img)
    text_colors(img, texts)
    lead_symbols(img, texts)
    texts = merge_paragraphs(texts, unit)
    els, dividers = _shapes(img, texts, bg, shape_width, for_wire=output == "wire")
    # icon đầu nhãn bị đọc thành ký tự: tách sau khi dò hình (tách trước thì ô icon lộ ra, nối vùng ảnh sang thẻ bên
    # cạnh và làm hỏng bước dò ảnh), vẽ lại icon tại chỗ
    kept, lead = lead_icons(img, [e for e in els if e.kind == "text"])
    for tx in list(kept):  # nút menu ⋮ đọc thành "8": thành icon, bỏ các mảnh icon vụn trùng chỗ
        db = dot_menu_box(img, tx)
        if db is not None:
            kept.remove(tx)
            els = [e for e in els if not (e.kind == "icon" and (_overlap_frac(e.box, db) > 0.5 or (
                db[0] <= e.cx <= db[2] and db[1] <= e.cy <= db[3] and e.w <= 3 * (db[2] - db[0]))))]
            ic = El("icon", db, label="⋮" if db[3] - db[1] > db[2] - db[0] else "⋯", i=-2)
            ic.paths = dot_menu_paths(img, db)
            els.append(ic)
        elif solid_glyph_icon(img, tx.box, tx.label):  # icon khối đặc đứng riêng đọc thành "18"/"8"/"0"
            kept.remove(tx)
            lead.append(ink_box(img, tx.box))
        else:
            tr = trail_icon(img, tx)  # icon cuối dòng đọc thành 2 ký tự ("455.240đ co")
            if tr is not None:
                lead.append(tr[0])
                tx.box, tx.label = tr[1], tr[2]
    if lead or len(kept) != sum(e.kind == "text" for e in els):
        kept_ids = {id(e) for e in kept}
        els = [e for e in els if e.kind != "text" or id(e) in kept_ids]
        for bx in lead:
            ic = El("icon", bx, i=-2)
            ic.paths = vectorize(img, bx, unit, k=3 if output == "wire" else 4, grow=True)
            if ic.paths:
                els.append(ic)
    els = read_pill_badges(img, els, unit, k=3 if output == "wire" else 4)
    els, dividers = grow_photos(img, snap_to_backdrop(els), dividers, unit, bg)
    els, dividers = photo_bands(img, els, dividers, unit, bg,
                                lambda box: El("image", box, color=_hex(img[box[1]:box[3], box[0]:box[2]].reshape(-1, 3).mean(axis=0)), i=-2))
    els = drop_cut_by_sheet(els, W, unit, img)
    els = drop_glyph_text_in_icons(els)
    els = drop_cut_by_screen_edge(els, H, unit, W)
    # thanh trượt thật luôn dài (>= ~120 dp); "thanh trượt" ngắn là thanh kéo của sheet, viên thuốc, đáy icon chuông
    els = sheet_handles(els, W, unit)  # ngắn: thanh kéo của sheet giữ thành vạch, còn lại bỏ
    els = fix_range_dash(merge_line_glyphs(img, els, unit))
    els = drop_split_fills(extend_cut_blocks(img, els, bg, unit), unit)
    els = thick_sliders(img, els, unit, lambda kind, box: El(kind, box))
    els = fill_empty_buttons(img, els, unit, 3 if output == "wire" else 4, lambda box, paths: El("icon", box, paths=paths))
    els, dividers = snap_to_screen_edges(img, els, dividers, unit, bg)  # sau nút nổi: ảnh nới có thể phủ nút
    def _tint_icon(box):
        paths = vectorize(img, box, unit, k=3 if output == "wire" else 4, grow=True)
        return El("icon", box, paths=paths, i=-2) if paths else None
    els += tinted_icons(img, els, bg, unit, _tint_icon)
    els += toolbar_icons(img, els, unit, _tint_icon)
    els = read_blank_keys(img, els, unit)
    els = complete_app_grid(img, els, unit,
                            lambda box: El("image", box, color=_hex(img[box[1]:box[3], box[0]:box[2]].reshape(-1, 3).mean(axis=0)), i=-2),
                            lambda t: dataclasses.replace(t, i=-2))
    els = strip_text_from_icons(els)
    els = merge_split_icons(els, unit, lambda box: vectorize(img, box, unit, k=3 if output == "wire" else 4, grow=False))
    # nút tròn nổi (đóng ✕, play...) trên hình nền lớn / vùng bị phủ mờ: bước dò nút nổi chính chỉ chạy trên ảnh thường
    walls = [e for e in els if e.kind == "image" and e.state == "pictorial"]
    if walls:
        for o in detect_overlay_buttons(img, walls):
            if not any(_overlap_frac(o.box, e.box) > 0.3 for e in els if e.kind != "divider"
                       and e.state != "pictorial" and e.w < 3 * o.w):
                o.i = -2
                els.append(o)
    els = clean_block_labels(els)
    els, dividers = bottom_tab_bar(img, els, dividers, unit, _tint_icon,
                                   lambda box: El("divider", box, color=_hex(img[min(H - 1, box[1]), W // 2])))
    els, dividers = clip_under_bottom_bar(els, dividers, W, H, unit)
    for db, lab in free_dot_menus(img, els, unit):  # ⋮ mà OCR không đọc ra ký tự nào
        ic = El("icon", db, label=lab, i=-2)
        ic.paths = dot_menu_paths(img, db)
        els.append(ic)
    _renumber(els, unit)
    # cỡ chữ nhãn ngắn chỉ ảnh hưởng lúc vẽ: chỉnh sau khi dò hình (chữ giả trong icon, như "x" của ⌫, đã bị loại)
    fit_short_labels(img, [e for e in els if e.kind == "text"], els)
    even_key_rows([e for e in els if e.kind == "text"])
    normalize_key_rows(els, unit)  # sau fit_short_labels: chữ cùng hàng phím về chung cỡ/vị trí
    dividers = prune_dividers(dividers, els, unit)  # đường kẻ trùng đôi / trùng cạnh khung: nét thừa
    timing["shapes"] = time.perf_counter() - t
    settle_labels(els, _REREAD)
    if icon_names:  # icon nhận trên ảnh thật, trước khi bị đơn giản hoá thành path
        t = time.perf_counter()
        from .icon_names import name_icons
        name_icons(img, els)
        timing["icons"] = time.perf_counter() - t
    svg = wire = ""
    if output in ("color", "both"):
        t = time.perf_counter()
        svg = compact_svg(to_svg(W, H, bg, els, dividers), "s")
        timing["svg"] = time.perf_counter() - t
    if output in ("wire", "both"):
        t = time.perf_counter()
        wire = compact_svg(to_wireframe(W, H, els, dividers), "w")
        timing["wire"] = time.perf_counter() - t
    timing["total"] = time.perf_counter() - t0
    counts = {}
    for e in els + dividers:
        counts[e.kind] = counts.get(e.kind, 0) + 1
    return {"svg": svg, "svg_gray": to_grayscale(svg) if svg else "", "svg_wire": wire, "listing": to_listing(els), "elements": [asdict(e) for e in els + dividers],
            "size": [W, H], "counts": counts, "timing_s": {k: round(v, 3) for k, v in timing.items()}}


def _shapes(img, texts: list[El], bg, shape_width: int | None, for_wire: bool = False) -> tuple[list[El], list[El]]:
    """Khối, hình viền, ảnh, icon (trên ảnh thu nhỏ nếu cần) rồi gộp với chữ ở toạ độ gốc."""
    H, W = img.shape[:2]
    k = 1.0
    work, wtexts = img, texts
    if shape_width and W > shape_width:
        k = W / shape_width
        work = cv2.resize(img, (shape_width, round(H / k)), interpolation=cv2.INTER_AREA)
        wtexts = [El("text", tuple(int(v / k) for v in t.box), label=t.label, state=t.state) for t in texts]
    wunit = work.shape[1] / 360.0
    blocks, dividers = detect_blocks(work, wtexts, bg)
    # radio/checkbox/công tắc có nét mảnh: dò trên ảnh gốc (rẻ), rồi đưa về toạ độ ảnh thu nhỏ để lọc chung
    full_outlines = detect_outlines(img, texts, bg)
    outlines = [El(o.kind, tuple(int(v / k) for v in o.box), o.color, o.label, o.state) for o in full_outlines]
    for o, f in zip(outlines, full_outlines):
        o.track, o.children = f.track, [id(f)]
    for o in outlines:  # hình tròn/vuông nằm trong một nút vừa khít (logo trong nút "Đăng nhập bằng..."): là icon
        if o.kind in ("radio", "checkbox") and any(_inside(o.box, b.box, 0.9) and b.h < 3.2 * o.h and b.w > 4 * o.w
                                                   for b in blocks):
            o.kind, o.state = "icon", ""
    blocks = [b for b in blocks if not any(_iou(b.box, o.box) > 0.5 for o in outlines if o.kind in ("radio", "checkbox"))
              and not any(_inside(b.box, o.box, 0.8) for o in outlines if o.kind == "switch")]  # núm công tắc
    # viền của chính một khối màu (nút có viền + nền) -> giữ khối
    outlines = [o for o in outlines if o.kind != "outline" or not any(_iou(o.box, b.box) > 0.7 for b in blocks)]
    images = detect_images(work, wtexts, wunit)
    for im, cb in zip(images, _clip_by_blocks([im.box for im in images], blocks, wunit)):
        im.box = cb
    images = [im for im in images if not _over_text_block(im.box, blocks, wtexts) and not _text_tag(im.box, wtexts, wunit)]
    images = [im for im in images if not _cut_by_divider(work, im.box, wunit)]
    # khung viền không nhãn bao một vùng ảnh chụp = mép bo của chính tấm ảnh (ảnh sản phẩm bo góc):
    # giữ ảnh với đúng hộp của khung (khít hơn lưới ô 8 dp), bỏ khung
    for o in list(outlines):
        if o.kind != "outline" or o.label:
            continue
        hit = [im for im in images if _iou(im.box, o.box) > 0.2 or _inside(o.box, im.box, 0.6)]
        # ảnh nhạt màu mà bộ dò ảnh bỏ sót (không có hit): nhận theo vân, đo trên ảnh gốc
        pale = textured_frame(img, tuple(v * k for v in o.box))
        if (pale or hit and _photo_inside(work, o.box)) and not _text_tag(o.box, wtexts, wunit):
            for im in hit:
                images.remove(im)
            images.append(El("image", o.box))
            outlines.remove(o)
    images = [im for im in images
              if not any(_iou(im.box, o.box) > 0.2 or _inside(o.box, im.box, 0.6) and o.w * o.h > 0.3 * im.w * im.h
                         for o in outlines)]
    # "ảnh" trùng gần hết một khối màu (nút cam có ký hiệu "=") là nút, không phải ảnh
    def _flat_block(im, b):  # phần lớn pixel trong "ảnh" trùng màu khối -> nút phẳng có ký hiệu, không phải ảnh/icon app
        x1, y1, x2, y2 = (max(0, int(v)) for v in im.box)
        reg = work[y1:y2, x1:x2].reshape(-1, 3).astype(float)
        return len(reg) > 0 and b.color and (np.linalg.norm(reg - _bgr(b.color), axis=1) < 30).mean() > 0.7
    images = [im for im in images if not any(_iou(im.box, b.box) > 0.6 and _flat_block(im, b) for b in blocks)]
    icons = images + detect_icons_images(work, wtexts + blocks + outlines + images, bg)
    by_id = {id(f): f for f in full_outlines}
    restored = []
    for o in outlines:  # bản toạ độ gốc của các hình viền còn giữ (mang theo loại đã hạ cấp, nếu có)
        f = by_id[o.children[0]]
        if o.kind == "icon":
            f.kind, f.state = "icon", ""
        restored.append(f)
    outlines = restored
    if k != 1.0:
        for e in blocks + dividers + icons:
            _scale_el(e, k)
    lines, sliders = detect_lines_sliders(img, texts)
    for ln in lines:
        if not any(abs(ln.cy - d.cy) <= 4 and _iou(ln.box, d.box) > 0.2 for d in dividers):
            dividers.append(ln)
    icons = [ic for ic in icons if not any(_inside(ic.box, sl.box, 0.6) for sl in sliders)]
    unit = W / 360.0
    # bản đồ/tranh lớn mịn (bộ dò ô 'bận' bỏ sót): thành một ảnh; bỏ khối/ảnh con lớn bên trong (mảng đất, biển)
    for pb in detect_pictorial(img, unit):
        pic = El("image", pb, state="pictorial")
        area = pic.w * pic.h
        covered = sum(max(0, min(pb[2], im.box[2]) - max(pb[0], im.box[0])) * max(0, min(pb[3], im.box[3]) - max(pb[1], im.box[1]))
                      for im in icons if im.kind == "image")
        if covered > 0.15 * area:
            continue  # đã có nhiều ảnh riêng bên trong (lưới ảnh sản phẩm): là trang danh sách, không phải một tranh
        if _few_colors(img[pb[1]:pb[3], pb[0]:pb[2]]) >= 0.8:
            continue  # 3 màu chiếm >= 80%: giao diện (thẻ, nút, chữ trên nền phẳng/chuyển sắc), không phải tranh/bản đồ
        def big_inside(e):
            return _inside(e.box, pb, 0.8) and e.w * e.h > 0.04 * area and not any(_inside(t.box, e.box) for t in texts)
        blocks = [b for b in blocks if not big_inside(b)]
        icons = [ic for ic in icons if not (ic.kind == "image" and big_inside(ic))]
        # trên bản đồ/tranh chỉ giữ thứ nổi lên trên: icon trong nút/chip, nút tròn; hình vẽ của chính tranh
        # (nhãn vùng, ranh giới, ảnh nhỏ cắt từ tranh) bỏ đi
        holders = [b.box for b in blocks + outlines if _inside(b.box, pb, 0.6)]
        icons = [ic for ic in icons if not (_inside(ic.box, pb, 0.8) and not ic.track
                                            and not any(_inside(ic.box, hb, 0.8) for hb in holders))]
        icons.append(pic)
    imgs = [im for im in icons if im.kind == "image"]
    for im in imgs:  # ảnh: tô bằng màu trung bình thay cho ô xám
        x1, y1, x2, y2 = im.box
        im.color = _hex(img[y1:y2, x1:x2].reshape(-1, 3).mean(axis=0)) if im.w > 0 and im.h > 0 else "#e0e0e0"
    # chữ OCR nằm trong ảnh (chữ in trên ảnh sản phẩm) -> bỏ, trừ nhãn nhỏ trên nền đặc (badge "-40%", "Ad")
    texts = [t for t in texts if not any(_inside(t.box, im.box, 0.7) for im in imgs if im.state != "pictorial")
             or (_ring_clean(img, t.box, unit, 1) >= 0.85 and t.w < 90 * unit)]
    for o in outlines:  # checkbox "đã tick" mà hình bên trong không phải dấu tick: là ô icon màu (Cài đặt)
        if o.kind == "checkbox" and o.state == "checked":
            tile = _icon_tile(img, o, unit)
            if tile is not None and _dist(_bgr(tile[0]), _local_bg(img, o.box)) < 30:
                o.kind, o.state = "icon", ""  # "ô" cùng màu nền = icon dạng viền (tài liệu, ô đếm tab), không phải ô màu
            elif tile is not None:
                o.kind, o.state, o.color, o.track, o.path = "tile", "", tile[0], tile[1], tile[2]
    # hình tròn/vuông có chữ ở trong (số thông báo "7", "99+") là badge, không phải radio/checkbox
    for o in outlines:
        if o.kind in ("radio", "checkbox"):
            inner = [t for t in texts if o.box[0] <= t.cx <= o.box[2] and o.box[1] <= t.cy <= o.box[3]]
            if inner:
                o.kind, o.state = "badge", ""
                o.label = " ".join(t.label for t in inner)
                o.track = inner[0].color  # màu chữ trong badge
                o.color = _hex(img[int(o.box[1] + 0.2 * o.h), int(o.cx)])
                texts = [t for t in texts if t not in inner]
    # options come in columns of equal boxes: a box like its neighbours is an option, a lone one must look exact
    from .choice_controls import (check_lone, drop_enclosed, measure_label_ink, rescue_in_columns,
                                  split_by_controls)
    enclosed = drop_enclosed(img, outlines)  # app-icon glyphs (a folder in its disc) are icons, not options
    outlines = [o for o in outlines if o not in enclosed]
    icons = icons + enclosed
    moved = rescue_in_columns(img, outlines, icons, texts)
    icons = [ic for ic in icons if ic not in moved]
    outlines = outlines + [m for m in moved if m not in outlines]
    check_lone(img, outlines)
    from .choice_controls import classify_controls
    if os.environ.get("ARTEMIS_CHOICE_CNN") != "0":
        # faint option boxes beside a column of labels (hairline grey frames the global rules take for background)
        from .choice_candidates import label_anchored_candidates
        icons = icons + [El("icon", b, state="label-anchored") for b in label_anchored_candidates(img, texts, [e.box for e in outlines + icons], unit,
                                                                              [o.box for o in outlines if o.kind in ("radio", "checkbox", "switch")])]
    moved, demoted = classify_controls(img, outlines, icons, texts)  # small classifier after the rules (L-166)
    # faint spots the model did not take for an option were only candidates: they never reach the SVG
    icons = [ic for ic in icons if ic not in moved and ic.state != "label-anchored"] + demoted
    outlines = [o for o in outlines if o not in demoted] + [m for m in moved if m not in outlines]
    from .choice_controls import unify_column_kinds
    unify_column_kinds(outlines)  # an empty circle in a column of ticked circles is a checkbox (L-166)
    measure_label_ink(img, outlines, texts)
    texts = split_by_controls(texts, outlines)
    overlay = [o for o in detect_overlay_buttons(img, imgs)  # đĩa nằm gọn trong một khối (ô tìm kiếm) không phải nút nổi
               if not any(_inside(o.box, b.box, 0.8) for b in blocks)
               # dòng chữ chạy xuyên qua và vượt ra ngoài đĩa: là đầu/đuôi một nút chữ (pill), không phải nút tròn
               and not any(_overlap_frac(t.box, o.box) > 0.2 and (t.box[0] < o.box[0] or t.box[2] > o.box[2])
                           and t.w > 0.8 * o.w for t in texts)]
    icons = [ic for ic in icons if not any(_inside(ic.box, o.box, 0.6) for o in overlay)]
    switches = [o for o in outlines if o.kind == "switch"]
    sliders = [sl for sl in sliders if not any(_iou(sl.box, sw.box) > 0.1 or _inside(sl.box, sw.box, 0.5) for sw in switches)]
    blocks = _merge_row_blocks(img, blocks, unit)
    icons = [ic for ic in icons if not _text_tail(ic, texts, unit)]
    icons = [ic for ic in icons if not any(_in_rounded_corner(ic.box, b, unit) for b in blocks)
             and not _corner_wedge(ic.box, blocks, W, unit)]
    els = assemble(texts, blocks, outlines + sliders, icons + overlay, W / 360.0, H, bg)
    # thanh trạng thái: OCR đọc icon sóng/pin thành chữ rác -> chỉ giữ giờ (dạng HH:MM)
    els = [e for e in els if not (e.state == "status-bar" and e.kind == "text"
                                  and not re.fullmatch(r"\d{1,2}[:.]\d{2}", e.label.strip()))]
    for e in els:
        if e.kind == "icon" and not e.track:
            if _indicator_bar(img, e, unit):  # vạch đánh dấu mục đang chọn (cạnh trái tab dọc): thanh màu, không phải icon
                e.kind, e.i = "block", -1
                continue
            if max(e.w, e.h) > 3 * max(1, min(e.w, e.h)):  # hộp dẹt = một phần của ký hiệu (vạch của "÷", "="): mở vuông
                side = max(e.w, e.h)
                e.box = (int(e.cx - side / 2), int(e.cy - side / 2), int(e.cx + side / 2), int(e.cy + side / 2))
            e.paths = vectorize(img, e.box, unit, k=3 if for_wire else 4, grow=True)
            if not e.paths:
                _refine_icon(img, e, unit)
        # ảnh (avatar, icon app, ảnh sản phẩm): chỉ giữ khung + màu trung bình, không vector hoá nội dung ảnh —
        # AI điều khiển chỉ cần biết "có một ảnh bấm được ở đây", hình bên trong ảnh không giúp gì mà làm nhoè SVG
    els += _button_glyphs(img, els, unit)
    els = _icons_holding_text(els, img, unit)
    els += _read_captions(img, els, unit)
    # icon đứng trên nhãn, nằm trên hình nền/ảnh: nhãn = dòng bị bỏ vì nằm trên ảnh + dòng giữ lại mà nền quanh
    # không phẳng
    # chỉ dòng chữ đã bị bỏ vì nằm trên hình nền (tên app trên màn hình chính). Lấy cả dòng giữ lại có nền không
    # phẳng thì mọi dòng chữ cạnh ảnh sản phẩm đều sinh ra "icon có nhãn" giả, thành hàng chục khung ảnh trôi nổi.
    # chỉ tên app nằm trên hình nền (màn hình chính): dòng chữ bị bỏ vì nằm trên vùng tranh lớn (pictorial).
    # Chữ in trên ảnh sản phẩm / banner không phải tên icon (sinh ra khung ảnh giả trôi nổi).
    walls = [e.box for e in els if e.kind == "image" and e.state == "pictorial"]
    labels = [b for b in (_box_of(r) for r in _DROPPED_LINES) if any(_overlap_frac(b, w) > 0.8 for w in walls)]
    if labels:
        for bx in find_captioned_icons(img, labels, [(0, int(26 * unit), W, H)], unit):
            if any(_iou(bx, e.box) > 0.2 or _inside(e.box, bx, 0.7) and e.w * e.h > 0.3 * (bx[2] - bx[0]) * (bx[3] - bx[1])
                   or e.kind == "image" and _inside(bx, e.box, 0.5)  # nằm trong ảnh đã có (ảnh sản phẩm): không phải icon
                   for e in els if e.kind in ("icon", "image", "tile", "block") and e.w * e.h < 0.2 * W * H):
                continue
            if any(_overlap_frac(e.box, bx) > 0.25 or _overlap_frac(bx, e.box) > 0.15 for e in els if e.kind == "text"):
                continue  # vùng phủ lên dòng chữ đã đọc (dòng sao/giá có icon nhỏ xen giữa): vẽ lại sẽ chồng chữ
            if _text_tag(bx, [e for e in els if e.kind == "text"], unit):
                continue  # tag có chữ ("★ 4.9" có viền) dưới lớp phủ mờ, không phải icon ảnh
            reg = img[max(0, bx[1]):bx[3], max(0, bx[0]):bx[2]].reshape(-1, 3).astype(float)
            if len(reg) and reg.std(axis=0).max() > 20:  # vùng phẳng một màu: không phải icon
                els.append(El("image", bx, color=_hex(reg.mean(axis=0))))
    els = _tidy_images(img, els, unit)
    if for_wire:  # wireframe không tô nền sau chữ
        return els, dividers
    return els + _text_patches(img, els, bg, unit), dividers



def _few_colors(reg) -> float:
    """Phần diện tích của 3 màu nhiều nhất (lượng tử 16 mức): giao diện ~0.85-0.95, bản đồ/ảnh nền ~0.15-0.55."""
    if reg.size == 0:
        return 1.0
    q = (reg // 16).reshape(-1, 3).astype(np.int32)
    _, n = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    return float(np.sort(n)[::-1][:3].sum() / q.shape[0])


def _photo_inside(img, box) -> bool:
    """Bên trong hộp là ảnh chụp/minh hoạ (nhiều màu, nhiều chi tiết), không phải nền phẳng của thẻ/nút."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3])
    m = max(2, int(0.1 * min(x2 - x1, y2 - y1)))
    reg = img[y1 + m:y2 - m, x1 + m:x2 - m]
    if reg.size == 0:
        return False
    q = (reg // 32).reshape(-1, 3).astype(np.int32)
    colors = len(np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]))
    return float(cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY).std()) > 30 and colors >= 24


def _tidy_images(img, els: list[El], unit: float) -> list[El]:
    """Ảnh chỉ là khung giữ chỗ, nên:
      - các mảnh ảnh chồng nhau / lồng nhau (một ảnh sản phẩm bị dò thành nhiều mảnh) gộp thành một khung;
      - icon nằm trong ảnh là hình vẽ của ảnh (bát phở, logo, chữ quảng cáo): bỏ, trừ nút nổi trên ảnh
        (✕, chia sẻ, +: đĩa tròn đã nhận ra, có `track`) vì đó là thứ AI bấm được.
    Ảnh lớn kiểu tranh/banner nền (pictorial) không gộp và vẫn giữ icon giao diện nằm trên nó (header)."""
    for e in els:  # "icon" lớn (> 56 dp) mà bên trong là ảnh chụp: ảnh bị vẽ lại (dây cáp, hình món) -> khung ảnh
        if e.kind == "icon" and not e.track and max(e.w, e.h) > 56 * unit and _photo_inside(img, e.box):
            e.kind, e.paths, e.path = "image", [], ""
    els = [e for e in els if not (e.kind == "image" and e.state == "status-bar")]  # icon thông báo trên thanh trạng thái
    imgs = [e for e in els if e.kind == "image" and e.state != "pictorial"]
    rest = [e for e in els if not (e.kind == "image" and e.state != "pictorial")]

    def touching(A, B):  # chạm sát (< 2 dp) và chồng nhau >= 50% theo trục kia: hai mảnh của cùng một ảnh
        gx = max(A.box[0], B.box[0]) - min(A.box[2], B.box[2])
        gy = max(A.box[1], B.box[1]) - min(A.box[3], B.box[3])
        if gx < 0 and 0 <= gy < 2 * unit:
            return -gx >= 0.5 * min(A.w, B.w)
        if gy < 0 and 0 <= gx < 2 * unit:
            return -gy >= 0.5 * min(A.h, B.h)
        return False
    merged = True
    while merged:
        merged = False
        for a in range(len(imgs)):
            for b in range(a + 1, len(imgs)):
                A, B = imgs[a], imgs[b]
                small, big = (A, B) if A.w * A.h <= B.w * B.h else (B, A)
                if _overlap_frac(small.box, big.box) > 0.3 or touching(A, B):
                    big.box = (min(A.box[0], B.box[0]), min(A.box[1], B.box[1]),
                               max(A.box[2], B.box[2]), max(A.box[3], B.box[3]))
                    if big.i < 0:
                        big.i = small.i
                    imgs.pop(imgs.index(small))
                    merged = True
                    break
            if merged:
                break

    # khung ảnh chứa một hàng ảnh nhỏ cách nhau bởi khe nền (ảnh biến thể, thumbnail): tách thành từng ảnh
    # khi các ô gần bằng nhau (ảnh sản phẩm nền trắng thì các mảnh lệch kích thước -> giữ nguyên)
    split = []
    for im in imgs:
        pieces = _split_by_bg_gaps(img, _extend_to_content(img, im.box, unit), unit) if im.w > 1.6 * im.h else [im.box]
        ws = [pb[2] - pb[0] for pb in pieces]
        if len(pieces) > 1 and min(ws) >= 24 * unit and max(ws) <= 1.2 * min(ws):
            # mỗi ô là một ảnh bấm được riêng: các ô sau cũng được đánh số nếu khung gốc bấm được (i = -2: đánh số sau)
            later = -2 if (im.i >= 0 or im.i == -2) else -1
            split += [El("image", pb, color=im.color, i=im.i if k == 0 else later) for k, pb in enumerate(pieces)]
        else:
            split.append(im)
    imgs = split
    # ảnh phủ phần lớn màn hình mà có nhiều dòng chữ đè lên (hình nền màn hình chính, ảnh nền trang): là nền,
    # không phải một ảnh bấm được -> coi như tranh nền (giữ thứ nổi lên trên, bỏ hình vẽ của chính nó)
    HH, WW = img.shape[:2]
    for im in imgs:
        on_top = [t for t in rest if t.kind == "text" and _inside(t.box, im.box, 0.9)]
        if im.w * im.h > 0.4 * WW * HH and len(on_top) >= 4:
            im.state = "pictorial"
            x1, y1, x2, y2 = im.box  # nền gần chạm mép màn: phủ tới mép (lưới ô dò hụt vài dp ở rìa)
            im.box = (0 if x1 < 0.08 * WW else x1, y1, WW if x2 > 0.92 * WW else x2, y2)
    walls_now = [im for im in imgs if im.state == "pictorial"]
    rest += walls_now
    imgs = [im for im in imgs if im.state != "pictorial"]

    def inside_image(e):
        return any(_overlap_frac(e.box, im.box) > 0.6 and im.w * im.h > 1.5 * e.w * e.h for im in imgs)

    # nút nhỏ đặt trên ảnh (đĩa "+" thêm món, nút yêu thích): khối/khung nhỏ chứa icon -> giữ icon bên trong
    buttons = [e for e in rest if e.kind in ("block", "outline") and 16 * unit <= max(e.w, e.h) <= 64 * unit]

    def on_button(e):  # icon trong một nút nhỏ hẳn so với ảnh chứa nó (< 25% diện tích): nút đặt trên ảnh
        return any(_inside(e.box, b.box, 0.8) and any(_inside(b.box, im.box, 0.8) and b.w * b.h < 0.25 * im.w * im.h
                                                      for im in imgs) for b in buttons)
    rest = [e for e in rest if not (e.kind == "icon" and not e.track and inside_image(e) and not on_button(e))]
    # bản đồ/tranh lớn: hình vẽ của chính tranh (nhãn vùng, ranh giới, mẩu ảnh) bỏ; chỉ giữ thứ nổi lên trên
    # (icon trong nút/chip/ô tìm kiếm, nút tròn đã nhận ra)
    walls = [e for e in rest if e.kind == "image" and e.state == "pictorial"]
    holders = [e.box for e in rest if e.kind in ("block", "outline") and (e.label or e.w * e.h < 0.2 * W_of(rest) ** 2)]

    def painted(e):
        return any(_inside(e.box, w.box, 0.8) for w in walls) and not any(_inside(e.box, hb, 0.8) for hb in holders)

    rest = [e for e in rest if not (e.kind == "icon" and not e.track and painted(e))]
    imgs = [e for e in imgs if not painted(e)]
    return rest + imgs


def W_of(els: list[El]) -> int:
    return max([e.box[2] for e in els] + [1])


def _indicator_bar(img, e: El, unit: float) -> bool:
    """Thanh đặc một màu, mảnh (<= 6 dp) và dài (>= 20 dp, gấp >= 5 lần bề mảnh): vạch chỉ mục đang chọn."""
    thin, long_ = min(e.w, e.h), max(e.w, e.h)
    if thin > 6 * unit or long_ < 20 * unit or long_ < 5 * max(1, thin):
        return False
    x1, y1, x2, y2 = (max(0, int(v)) for v in e.box)
    reg = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
    if len(reg) == 0:
        return False
    return float((np.linalg.norm(reg - np.median(reg, axis=0), axis=1) < 40).mean()) >= 0.8


def _merge_row_blocks(img, blocks: list[El], unit: float) -> list[El]:
    """Thanh nền chuyển sắc (banner ưu đãi, thanh khuyến mãi) bị bộ dò khối cắt thành nhiều khúc nằm cùng hàng:
    gộp các khối cùng hàng (đỉnh/đáy lệch <= 3 dp), màu gần nhau (< 60), khi chúng sát nhau (khe <= 3 dp) hoặc
    khe giữa chúng cùng màu nền (chữ nằm ở khe làm bộ dò cắt rời).
    Khe mang màu nền xung quanh hàng (chip xám nhạt trên nền trắng) là khoảng cách giữa hai chip: không gộp."""

    def gap_same(a, b):
        x1, x2 = a.box[2], b.box[0]
        y1, y2 = max(a.box[1], b.box[1]), min(a.box[3], b.box[3])
        if x2 - x1 <= 3 * unit:
            return True
        strip = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
        if strip.size == 0:
            return False
        med = np.median(strip, axis=0)
        if not (_dist(med, _bgr(a.color)) < 60 and _dist(med, _bgr(b.color)) < 60):
            return False
        around = _local_bg(img, (a.box[0], min(a.box[1], b.box[1]), b.box[2], max(a.box[3], b.box[3])))
        return _dist(med, around) > min(_dist(med, _bgr(a.color)), _dist(med, _bgr(b.color)))
    out = sorted(blocks, key=lambda b: b.box[0])
    merged = True
    while merged:
        merged = False
        for a in out:
            for b in out:
                if a is b or b.box[0] < a.box[0]:
                    continue
                same_row = abs(a.box[1] - b.box[1]) <= 3 * unit and abs(a.box[3] - b.box[3]) <= 3 * unit
                gap = b.box[0] - a.box[2]
                if same_row and any(c is not a and c is not b and a.box[2] <= c.cx <= b.box[0]
                                    and c.box[1] < a.box[3] and c.box[3] > a.box[1] for c in out):
                    continue  # chỉ gộp hai khối kề nhau: "khe" chứa khối khác ở giữa thì màu khe là màu khối đó
                if same_row and gap >= -0.5 * min(a.w, b.w) and a.color and b.color and a.state == b.state \
                        and _dist(_bgr(a.color), _bgr(b.color)) < 60 and gap_same(a, b):
                    a.box = (a.box[0], min(a.box[1], b.box[1]), max(a.box[2], b.box[2]), max(a.box[3], b.box[3]))
                    a.label = " ".join(x for x in (a.label, b.label) if x)
                    if a.i < 0:
                        a.i = b.i
                    out.remove(b)
                    merged = True
                    break
            if merged:
                break
    return out


def _text_tail(ic: El, texts: list[El], unit: float) -> bool:
    """"Icon" dẹt dài (rộng > 3 lần cao, > 40 dp) nằm cùng hàng sát một dòng chữ: là đuôi chữ OCR cắt thiếu
    (đơn vị tiền, chữ nhạt trên nền màu) hoặc vân nền chuyển sắc, không phải icon bấm được."""
    if ic.kind != "icon" or ic.track or ic.w <= 3 * ic.h or ic.w <= 40 * unit:
        return False
    for t in texts:
        vo = min(ic.box[3], t.box[3]) - max(ic.box[1], t.box[1])
        gap = max(ic.box[0], t.box[0]) - min(ic.box[2], t.box[2])
        if vo > 0.6 * min(ic.h, t.h) and gap < 8 * unit:
            return True
    return False


def _corner_wedge(box, blocks: list[El], W: int, unit: float) -> bool:
    """Mẩu "icon" nằm trọn trong ô vuông 20 dp ở góc của một khối rộng gần hết màn (vùng phủ mờ phía trên bottom
    sheet, header): đó là góc bo của sheet/khối lộ ra, không phải icon. Icon thật ở góc (nút back 24 dp, cách mép
    16 dp) luôn vượt ra ngoài ô này."""
    s = 20 * unit
    for b in blocks:
        if b.w < 0.8 * W:
            continue
        for cx, cy in ((b.box[0], b.box[1]), (b.box[2], b.box[1]), (b.box[0], b.box[3]), (b.box[2], b.box[3])):
            if (min(cx, cx - s if cx == b.box[2] else cx) - 1 <= box[0] and box[2] <= max(cx, cx + s if cx == b.box[0] else cx) + 1
                    and min(cy, cy - s if cy == b.box[3] else cy) - 1 <= box[1]
                    and box[3] <= max(cy, cy + s if cy == b.box[1] else cy) + 1):
                return True
    return False


def _in_rounded_corner(box, b: El, unit: float) -> bool:
    """Hộp "icon" nằm ở góc bị bo của một khối tròn / bo lớn (nút FAB tròn): đó là nền lộ ra giữa hình tròn và hộp
    bao vuông, không phải icon. Nhận ra vì nó chạm cả hai cạnh kề nhau của hộp bao khối."""
    if b.kind != "block" or b.radius < 0.3 * min(b.w, b.h) or not _inside(box, b.box, 0.8):
        return False
    tol = max(3 * unit, 0.08 * min(b.w, b.h))
    near_l, near_r = box[0] - b.box[0] <= tol, b.box[2] - box[2] <= tol
    near_t, near_b = box[1] - b.box[1] <= tol, b.box[3] - box[3] <= tol
    w, h = box[2] - box[0], box[3] - box[1]
    small = w <= 0.8 * b.w and h <= 0.8 * b.h and w * h <= 0.2 * b.w * b.h  # góc của nút viên thuốc cao ~nửa nút
    return small and (near_l or near_r) and (near_t or near_b)


def _icons_holding_text(els: list[El], img=None, unit: float = 0.0) -> list[El]:
    """Icon (đã vector hoá) chứa một dòng chữ đã đọc thì không phải ký hiệu: vẽ lại sẽ chồng lên chữ.
    Chữ phủ phần lớn icon -> là chip/nhãn (chip bị cắt ở mép màn): bỏ icon, giữ chữ.
    Chữ chỉ là một phần nhỏ -> là logo/ảnh có chữ (logo coupon): thành ảnh giữ chỗ, không vẽ nội dung."""
    texts = [e for e in els if e.kind == "text"]
    out = []
    for e in els:
        if e.kind == "icon" and e.paths:
            inter = [t.w * t.h * _overlap_frac(t.box, e.box) for t in texts]
            area = max(1, e.w * e.h)
            if any(a > 0.25 * t.w * t.h or a > 0.3 * area for a, t in zip(inter, texts)):
                cover = sum(inter) / area
                if cover >= 0.35:
                    continue
                tag = _tag_split(img, e, [t for a, t in zip(inter, texts) if a > 0], unit) if img is not None else None
                if tag is not None:  # tag có viền ("★ 4.9"): khung + icon nhỏ bên trái chữ, không phải ảnh
                    out += tag
                    continue
                e.kind, e.paths, e.path = "image", [], ""
        out.append(e)
    return out


def _tag_split(img, e: El, inner: list[El], unit: float):
    """Icon cỡ tag (cao <= 24 dp, rộng <= 80 dp) chứa chữ: viền tag dính liền icon nhỏ bên trong nên bị dò thành
    một hình. Tách thành khung viền + icon ở khoảng trống bên trái chữ. Trả về [khung, icon?] hoặc None."""
    if not inner:
        return None
    W = img.shape[1]
    x1, y1, x2, y2 = e.box
    left = min(t.box[0] for t in inner)
    if e.box[2] >= W - 2 or e.box[0] <= 1:
        # chip bị cắt ở mép màn (viền không khép nên dính với icon, bị nới vuông ra ngoài màn): dựng lại khung theo
        # dải chữ, mép trái ~ icon + đệm trước chữ
        th = max(t.h for t in inner)
        y1 = int(min(t.box[1] for t in inner) - 0.6 * th)
        y2 = int(max(t.box[3] for t in inner) + 0.6 * th)
        x1 = max(x1, int(left - 1.7 * th)) if e.box[0] > 1 else 0
        x2 = min(W, x2)
        e = El(e.kind, (x1, y1, x2, y2), color=e.color)
    elif e.h > 24 * unit or e.w > 80 * unit:
        return None
    frame = El("outline", e.box, color=e.color)
    out = [frame]
    pad = max(2, int(2 * unit))
    if left - x1 >= 0.6 * e.h:
        ib = (x1 + pad, y1 + pad, left - pad // 2, y2 - pad)
        paths = vectorize(img, ib, unit, k=3, grow=False)
        if paths:
            out.append(El("icon", ib, paths=paths))
    return out


def _read_captions(img, els: list[El], unit: float) -> list[El]:
    """Dòng chữ bị bỏ vì nằm trên ảnh nhưng đứng ngay dưới một icon (tên app trên hình nền): đọc lại và giữ."""
    from artemis.utils.local_ocr import local_ocr_settings, read_unread
    icons = [e for e in els if e.kind in ("icon", "image", "tile") and max(e.w, e.h) <= 80 * unit]
    caps = []
    for r in _DROPPED_LINES:
        x1, y1, x2, y2 = _box_of(r)
        cx = (x1 + x2) / 2
        if any(abs(cx - e.cx) < 0.6 * max(e.w, x2 - x1) and 0 <= y1 - e.box[3] <= 16 * unit for e in icons):
            caps.append(r)
    if not caps:
        return []
    read_unread(cv2.imencode(".jpg", img)[1].tobytes(), caps, local_ocr_settings())
    out = []
    for r in caps:
        t = (r.get("text") or "").strip()
        if t:
            out.append(El("text", _box_of(r), label=t))
    text_colors(img, out)
    return out


def _button_glyphs(img, els: list[El], unit: float) -> list[El]:
    """Nút/khối không có chữ hay icon nào bên trong (phím "=", nút chỉ có ký hiệu): vẽ hình bên trong."""
    out = []
    content = [e for e in els if e.kind in ("text", "icon", "glyph", "radio", "checkbox", "switch", "badge", "tile", "image")]
    for b in els:
        if b.kind != "block" or b.label or not (12 * unit <= b.h <= 90 * unit and b.w <= 200 * unit):
            continue
        if min(b.w, b.h) <= 6 * unit:
            continue  # thanh mảnh (vạch chỉ mục đang chọn): không có ký hiệu bên trong
        if any(_inside(c.box, b.box, 0.6) for c in content):
            continue
        sh = max(2, int(0.15 * min(b.w, b.h)))
        inner = (b.box[0] + sh, b.box[1] + sh, b.box[2] - sh, b.box[3] - sh)
        paths = vectorize(img, inner, unit, k=2, bg=_bgr(b.color) if b.color else None, pad_dp=0)
        if paths:
            out.append(El("icon", inner, color=paths[0][0], paths=paths))
    return out


def _icon_tile(img, o: El, unit: float):
    """Ô vuông màu đặc có hình sáng ở trong. Nếu hình đó khớp dấu tick -> checkbox thật (trả None);
    không khớp -> ô icon: trả (màu ô, màu hình, path hình)."""
    x1, y1, x2, y2 = o.box
    ins = max(1, int(0.12 * o.w))
    crop = img[y1 + ins:y2 - ins, x1 + ins:x2 - ins].astype(np.int16)
    if crop.size == 0:
        return None
    q = (crop // 16).reshape(-1, 3).astype(np.int32)
    code = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, cnt = np.unique(code, return_counts=True)
    fill = crop.reshape(-1, 3)[code == vals[cnt.argmax()]].mean(axis=0)
    glyph = (np.linalg.norm(crop - fill, axis=2) > 60).astype(np.uint8)
    if glyph.sum() < 0.03 * glyph.size:
        return None  # ô đặc không có hình: checkbox tick kiểu tô kín
    h, w = glyph.shape
    tmpl = np.zeros_like(glyph)
    pts = np.array([[0.12 * w, 0.5 * h], [0.4 * w, 0.78 * h], [0.9 * w, 0.2 * h]], np.int32)
    cv2.polylines(tmpl, [pts], False, 1, max(2, int(0.16 * w)))
    iou = (glyph & tmpl).sum() / max(1, (glyph | tmpl).sum())
    if iou >= 0.45:  # dấu tick thật ~0.55+, hình icon (khoá, chuông...) <= ~0.35
        return None
    gcol = crop[glyph.astype(bool)].mean(axis=0)
    return _hex(fill), _hex(gcol), _icon_path(glyph.astype(bool), x1 + ins, y1 + ins, unit / 2.5)


def _drawn_fill(els: list[El], x: float, y: float, page_bg) -> str:
    """Màu SVG sẽ vẽ ngay dưới điểm (x, y): khối/ảnh nhỏ nhất chứa điểm, không có thì nền trang."""
    under = [e for e in els if e.kind in ("block", "image") and e.color
             and e.box[0] <= x <= e.box[2] and e.box[1] <= y <= e.box[3]]
    return min(under, key=lambda e: e.w * e.h).color if under else _hex(page_bg)


def _rgb(hx: str):
    return np.array([int(hx[5:7], 16), int(hx[3:5], 16), int(hx[1:3], 16)], float)


def _text_patches(img, els: list[El], page_bg, unit: float) -> list[El]:
    """Chữ nằm trên nền mà SVG không vẽ lại (header chuyển sắc, banner, thanh trạng thái màu): thêm mảng nền
    đúng màu đo được phía sau chữ, gộp các mảng gần nhau cùng màu. Tránh chữ trắng trên nền trắng."""
    H, W = img.shape[:2]
    patches: list[El] = []
    top = int(26 * unit)  # thanh trạng thái: một dải theo màu thật
    band = np.median(img[:top].reshape(-1, 3), axis=0)
    if _dist(band, page_bg) > 30:
        patches.append(El("patch", (0, 0, W, top), color=_hex(band)))
    for t in els:
        if t.kind != "text" or not t.bg:
            continue
        x1, y1, x2, y2 = t.box
        ring = np.concatenate([img[max(0, y1 - 2), x1:x2], img[min(H - 1, y2 + 1), x1:x2]]).astype(float)
        if len(ring) and ring.std(axis=0).max() > 28:
            continue  # nền quanh chữ không đồng nhất (chữ trong icon có viền, chữ trên ảnh)
        under = _drawn_fill(els, t.cx, t.cy, page_bg)
        if _dist(_rgb(t.bg), _rgb(under)) <= 40:
            continue
        p = int(6 * unit)
        box = (max(0, t.box[0] - p), max(0, t.box[1] - p // 2), min(W, t.box[2] + p), min(H, t.box[3] + p // 2))
        patches.append(El("patch", box, color=t.bg))
    merged = True
    while merged:  # gộp mảng chạm nhau, màu gần nhau
        merged = False
        for a in range(len(patches)):
            for b in range(a + 1, len(patches)):
                A, B = patches[a], patches[b]
                g = 10 * unit
                touch = A.box[0] - g <= B.box[2] and B.box[0] - g <= A.box[2] and A.box[1] - g <= B.box[3] and B.box[1] - g <= A.box[3]
                if touch and _dist(_rgb(A.color), _rgb(B.color)) < 35 and not (A.box[1] == 0 and A.h <= 26 * unit + 1):
                    A.box = (min(A.box[0], B.box[0]), min(A.box[1], B.box[1]), max(A.box[2], B.box[2]), max(A.box[3], B.box[3]))
                    patches.pop(b)
                    merged = True
                    break
            if merged:
                break
    return patches


def write_html(out: Path, img_bytes: bytes, svg: str, extra_svg: str | None, title: str) -> None:
    b64 = base64.b64encode(img_bytes).decode()
    third = f'<figure><figcaption>SVG từ XML (để so sánh)</figcaption>{extra_svg}</figure>' if extra_svg else ""
    out.write_text(f"""<!doctype html><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:sans-serif;margin:12px;background:#fafafa}}.row{{display:flex;gap:12px;align-items:flex-start}}
figure{{margin:0;flex:1;max-width:420px}}figure img,figure svg{{width:100%;height:auto;border:1px solid #bbb;background:#fff}}
figcaption{{font-weight:bold;margin-bottom:4px}}</style><h3>{html.escape(title)}</h3><div class="row">
<figure><figcaption>Ảnh thật</figcaption><img src="data:image/jpeg;base64,{b64}"></figure>
<figure><figcaption>SVG từ ảnh (img_to_svg)</figcaption>{svg}</figure>{third}</div>""", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--image", type=Path)
    src.add_argument("--serial")
    ap.add_argument("--out", type=Path, required=True, help="đường dẫn không đuôi")
    ap.add_argument("--compare-svg", type=Path, help="SVG từ XML để đặt cạnh trong HTML")
    args = ap.parse_args(argv)
    if args.serial:
        img_bytes = subprocess.run(["adb", "-s", args.serial, "exec-out", "screencap", "-p"],
                                   check=True, capture_output=True).stdout
    else:
        img_bytes = args.image.read_bytes()
    res = convert(img_bytes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".svg").write_text(res["svg"], encoding="utf-8")
    args.out.with_suffix(".txt").write_text(res["listing"], encoding="utf-8")
    args.out.with_suffix(".json").write_text(json.dumps({k: v for k, v in res.items() if k != "svg"},
                                                        ensure_ascii=False, indent=1, default=int), encoding="utf-8")
    extra = args.compare_svg.read_text(encoding="utf-8") if args.compare_svg else None
    write_html(args.out.with_suffix(".html"), img_bytes, res["svg"], extra, args.out.name)
    print(json.dumps({"counts": res["counts"], "timing_s": res["timing_s"], "svg_kb": round(len(res["svg"]) / 1024, 1)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
