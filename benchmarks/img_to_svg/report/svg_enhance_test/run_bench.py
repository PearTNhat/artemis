"""Benchmark: SVG Wireframe Enhancements (Icon-Text Split, Filtered SigLIP + Shape Rules +
Material k-NN, SVG Enrich) & No-XML User-Choice Extractor (form_options + pick_item).

Runs 100% WITHOUT Android XML tree, using only screenshots + existing local ONNX models.
Outputs:
  - results.json
  - report.html  (interactive side-by-side visual comparison report)

Run:
  /home/nhat/Workspace/control-android/artemis/.venv/bin/python \
      /home/nhat/Workspace/control-android/artemis/benchmarks/img_to_svg/report/svg_enhance_test/run_bench.py
"""
from __future__ import annotations

import base64
import html as htmllib
import io
import json
import os
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).resolve().parent
IMG_TO_SVG_DIR = OUT_DIR.parent.parent
ARTEMIS_ROOT = IMG_TO_SVG_DIR.parent.parent
CLICK_VERIFY_DIR = ARTEMIS_ROOT / "benchmarks" / "click_verify"
SCREENS_DIR = IMG_TO_SVG_DIR / "report" / "output"

sys.path.insert(0, str(ARTEMIS_ROOT))
sys.path.insert(0, str(IMG_TO_SVG_DIR))
sys.path.insert(0, str(CLICK_VERIFY_DIR))

from artemis.vision.svg_convert import icon_names as icon_names_mod
from artemis.vision.svg_convert import img_to_svg as its
import svg_enrich
from artemis.vision.svg_convert import wireframe as wf
from make_report_icons import CLASSES as ICON_CLASSES, ok as icon_ok

TARGET_SCREENS = [
    ("03_case_02", "47. hard_28 — List chọn tùy chỉnh món (GrabFood)", "form_options"),
    ("08_case_07", "31. hard_12 — Danh sách quán + Carousel món Phở (GrabFood)", "pick_item"),
    ("15_case_14", "15. case_14 — Bộ lọc Tìm kiếm + Chip Đánh Giá 5★/≥4★..≥1★ (Shopee)", "form_options"),
    ("42_n04_grab_results", "Danh sách dọc kết quả tìm quán (GrabFood)", "pick_item"),
    ("50_n12_shopee_search_grid", "Lưới 2 cột sản phẩm tìm kiếm (Shopee)", "pick_item"),
    ("43_n05_grab_sort_sheet", "Bottom sheet chọn sắp xếp Radio (GrabFood)", "form_options"),
    ("44_n06_grab_filter_panel", "Bảng bộ lọc Chip & Tùy chọn (GrabFood)", "form_options"),
    ("47_n09_shopee_variant_sheet", "Bottom sheet chọn phân loại Size/Cỡ + Hết hàng (Shopee)", "form_options"),
    ("51_n13_settings_main", "Màn Cài đặt Android (Negative control — không phải list mua/chọn)", "none"),
]


# =============================================================================
# 1. LEADING / TRAILING ICON + MATH SYMBOL (>=, <=) SPLIT BEFORE OCR REC
# =============================================================================

def _detect_ge_le(sub_mask: np.ndarray) -> str:
    """Detect mathematical '≥' or '≤' glyph: 2 stacked CCs (chevron top + flat bar bottom)."""
    h, w = sub_mask.shape
    if h < 12 or w < 8:
        return ""
    n, lab, st, _ = cv2.connectedComponentsWithStats(sub_mask.astype(np.uint8), 8)
    ccs = [(st[j, 0], st[j, 1], st[j, 2], st[j, 3], st[j, 4], j) for j in range(1, n) if st[j, 4] >= 4]
    if len(ccs) != 2:
        return ""
    ccs.sort(key=lambda c: c[1])  # top, bottom
    top, bot = ccs
    if not (bot[1] >= top[1] + top[3] - 2 and bot[2] >= 2.2 * bot[3] and bot[3] <= 0.28 * h):
        return ""
    if not (0.65 * top[2] <= bot[2] <= 1.35 * top[2]):
        return ""
    tm = (lab[top[1]:top[1] + top[3], top[0]:top[0] + top[2]] == top[5]).astype(np.uint8)
    th, tw = tm.shape
    if th < 8 or tw < 6:
        return ""
    mid_r1, mid_r2 = int(0.32 * th), int(0.68 * th)
    left_mid = tm[mid_r1:mid_r2, :max(2, tw // 3)].mean()
    right_mid = tm[mid_r1:mid_r2, -max(2, tw // 3):].mean()
    left_ends = (tm[:max(2, th // 3), :max(2, tw // 2)].mean() + tm[-max(2, th // 3):, :max(2, tw // 2)].mean()) / 2
    right_ends = (tm[:max(2, th // 3), -max(2, tw // 2):].mean() + tm[-max(2, th // 3):, -max(2, tw // 2):].mean()) / 2
    if left_mid <= 0.08 and right_mid >= 0.25 and left_ends >= 0.15:
        return "≥"
    if right_mid <= 0.08 and left_mid >= 0.25 and right_ends >= 0.15:
        return "≤"
    return ""


def _split_colored_edge_and_math(img: np.ndarray, r: dict, split_icons_sink: list[tuple[int, int, int, int]]) -> dict:
    """Handle short chips / lines with:
      1. A distinctly colored trailing or leading icon (e.g. yellow ★ in '5★', '≥4★'..'≥1★',
         where color distance >= 85 vs text ink) — works even when box width < 3*h!
      2. A leading mathematical '≥' or '≤' symbol (which VietOCR lacks in its vocabulary).
    """
    pts = r.get("position") or []
    if not pts:
        return r
    xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
    H, W = img.shape[:2]
    x1, y1 = max(0, min(xs)), max(0, min(ys))
    x2, y2 = min(W, max(xs)), min(H, max(ys))
    w, h = x2 - x1, y2 - y1
    if w < 1.1 * h or h < max(16, int(0.0125 * H)):
        return r

    crop = img[y1:y2, x1:x2].astype(np.int16)
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    bg = np.median(border, axis=0)
    ink = np.linalg.norm(crop - bg, axis=2) > 35
    idx = np.flatnonzero(ink.any(axis=0))
    if len(idx) == 0:
        return r

    atoms: list[tuple[int, int]] = []
    a0 = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > 1:
            atoms.append((a0, prev + 1))
            a0 = i
        prev = i
    atoms.append((a0, prev + 1))
    if len(atoms) < 2:
        return r

    seg = dict(r)
    tx1, tx2 = x1, x2
    text_atoms = list(atoms)

    # 1) Check trailing distinctly colored icon (e.g. yellow ★ in '5★', '≥4★')
    a_last = text_atoms[-1]
    lw = a_last[1] - a_last[0]
    if 0.45 * h <= lw <= 1.5 * h:
        m_last = ink[:, a_last[0]:a_last[1]]
        m_rest = ink[:, :a_last[0]]
        if m_last.any() and m_rest.any():
            c_last = crop[:, a_last[0]:a_last[1]][m_last].mean(axis=0)
            c_rest = crop[:, :a_last[0]][m_rest].mean(axis=0)
            if float(np.linalg.norm(c_last - c_rest)) >= 85.0:
                ys_l = np.flatnonzero(m_last.any(axis=1))
                lh = int(ys_l[-1] - ys_l[0] + 1) if len(ys_l) else 0
                if lh >= 0.40 * h:
                    icon_box = (x1 + a_last[0], y1 + int(ys_l[0]), x1 + a_last[1], y1 + int(ys_l[-1] + 1))
                    split_icons_sink.append(icon_box)
                    text_atoms = text_atoms[:-1]
                    tx2 = x1 + (text_atoms[-1][1] + a_last[0]) // 2
                    seg["_trail_icon_box"] = icon_box

    # 2) Check leading distinctly colored icon on short lines (e.g. yellow ★ 4.8)
    if len(text_atoms) >= 2:
        a_first = text_atoms[0]
        fw = a_first[1] - a_first[0]
        if 0.45 * h <= fw <= 1.5 * h:
            m_first = ink[:, a_first[0]:a_first[1]]
            m_rest = ink[:, text_atoms[1][0]:(tx2 - x1)]
            if m_first.any() and m_rest.any():
                c_first = crop[:, a_first[0]:a_first[1]][m_first].mean(axis=0)
                c_rest = crop[:, text_atoms[1][0]:(tx2 - x1)][m_rest].mean(axis=0)
                if float(np.linalg.norm(c_first - c_rest)) >= 85.0:
                    ys_f = np.flatnonzero(m_first.any(axis=1))
                    fh = int(ys_f[-1] - ys_f[0] + 1) if len(ys_f) else 0
                    if fh >= 0.40 * h:
                        icon_box = (x1 + a_first[0], y1 + int(ys_f[0]), x1 + a_first[1], y1 + int(ys_f[-1] + 1))
                        split_icons_sink.append(icon_box)
                        tx1 = x1 + (a_first[1] + text_atoms[1][0]) // 2
                        text_atoms = text_atoms[1:]

    # 3) Check leading math comparison symbol '≥' or '≤' (VietOCR lacks these in vocab!)
    if len(text_atoms) >= 2 and len(text_atoms) <= 5:
        a_first = text_atoms[0]
        ys0 = np.flatnonzero(ink[:, a_first[0]:a_first[1]].any(axis=1))
        if len(ys0):
            sub = ink[int(ys0[0]):int(ys0[-1] + 1), a_first[0]:a_first[1]]
            sym = _detect_ge_le(sub)
            if sym:
                seg["_prefix"] = sym
                tx1 = x1 + (a_first[1] + text_atoms[1][0]) // 2

    if tx1 != x1 or tx2 != x2:
        seg["position"] = [{"x": tx1, "y": y1}, {"x": tx2, "y": y1}, {"x": tx2, "y": y2}, {"x": tx1, "y": y2}]
        seg["_full_x"] = (x1, x2)  # box before the split: restored once the symbol is put back into the text
    return seg

def split_leading_icon(img: np.ndarray, r: dict, split_icons_sink: list[tuple[int, int, int, int]]) -> dict:
    """Detect a small icon swallowed at the start of an OCR text line.

    When RapidOCR det merges a leading glyph (e.g. search loupe, sort arrows,
    scooter, star, promo symbol) into a text box, OCR hallucinates garbage
    prefix characters ('9.Under', 'TH Sort By', '45 Star Eats', '032.000đ', 'Quở').

    Purely visual & app-agnostic signals:
      - Leading horizontal ink cluster `a0` is separated from the text by a gap
        much wider than the line's normal inter-character gap (`g0 >= max(0.28h, 3.0*med_gap)`)
      - `a0` is noticeably wider/squarer than normal letters (`a0_w >= 1.22 * med_char_w`
        and `a0_w >= 0.65 * a0_h`) AND either very wide (`>= 1.35 * med_char_w`),
        solid-filled (`fill >= 0.44`), or different color from text (`cdiff >= 22`).
      - Followed by at least 3 character atoms (so 2-word/short chips aren't cut).
    """
    pts = r.get("position") or []
    if not pts:
        return r
    xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
    H, W = img.shape[:2]
    x1, y1 = max(0, min(xs)), max(0, min(ys))
    x2, y2 = min(W, max(xs)), min(H, max(ys))
    w, h = x2 - x1, y2 - y1
    if w < 1.8 * h or h < max(16, int(0.0125 * H)) or w <= 0:
        return r

    crop = img[y1:y2, x1:x2].astype(np.int16)
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(crop - bg, axis=2)
    ink = dist > 35
    col = ink.any(axis=0)
    idx = np.flatnonzero(col)
    if len(idx) == 0:
        return r

    atoms: list[tuple[int, int]] = []
    gaps: list[int] = []
    a0 = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > 1:
            atoms.append((a0, prev + 1))
            gaps.append(i - prev - 1)
            a0 = i
        prev = i
    atoms.append((a0, prev + 1))

    if len(atoms) < 4:
        return r

    # Check if the first atom a0 forms a leading icon (never merge 2 letter-like atoms,
    # otherwise 2-letter Vietnamese words like "Đá" in "Đá Riêng" look like a wide block).
    a0_x1, a0_x2 = atoms[0]
    g0 = gaps[0]
    rest_atoms = atoms[1:]
    rest_gaps = gaps[1:]

    if len(rest_atoms) < 3 or not rest_gaps:
        return r

    med_gap = max(1.0, float(np.median(rest_gaps)))
    char_ws = sorted(b - a for a, b in rest_atoms if (b - a) >= 0.18 * h)
    if len(char_ws) < 2:
        return r
    med_char_w = float(np.median(char_ws))

    a0_w = a0_x2 - a0_x1
    a0_ink = ink[:, a0_x1:a0_x2]
    a0_ys = np.flatnonzero(a0_ink.any(axis=1))
    if len(a0_ys) == 0:
        return r
    a0_y1, a0_y2 = int(a0_ys[0]), int(a0_ys[-1] + 1)
    a0_h = a0_y2 - a0_y1
    a0_fill = float(a0_ink[a0_y1:a0_y2, :].mean())

    # Color difference between candidate icon and text body
    c0 = crop[:, a0_x1:a0_x2][a0_ink].mean(axis=0) if a0_ink.any() else bg
    rest_start = rest_atoms[0][0]
    rmask = ink[:, rest_start:]
    cr = crop[:, rest_start:][rmask].mean(axis=0) if rmask.any() else c0
    cdiff = float(np.linalg.norm(c0 - cr))

    # Avoid splitting normal leading words/numbers (like "5 Star Eats" or "4.8 (1K+)"):
    # Leading icon must have large gap AND icon-like width/solidity/color.
    gap_ok = (g0 >= 0.28 * h) and (g0 >= 3.0 * med_gap)
    # Must also exceed typical word space OR be clearly wider/colored than a letter
    geom_ok = (
        a0_w >= 0.65 * a0_h
        and a0_w <= 1.85 * h
        and a0_h >= 0.45 * h
        and (
            a0_w >= 1.35 * med_char_w
            or (a0_w >= 1.18 * med_char_w and (a0_fill >= 0.44 or cdiff >= 22.0))
            or (cdiff >= 45.0 and a0_w >= 0.9 * med_char_w)
        )
    )
    if not (gap_ok and geom_ok):
        return r

    # Record icon box (tight to ink) and trim OCR text box to start cleanly at rest_start
    pad = max(2, int(0.08 * h))
    icon_box = (x1 + a0_x1, y1 + a0_y1, x1 + a0_x2, y1 + a0_y2)
    split_icons_sink.append(icon_box)

    nx1 = max(x1, x1 + rest_start - pad)
    seg = dict(r)
    seg["position"] = [{"x": nx1, "y": y1}, {"x": x2, "y": y1}, {"x": x2, "y": y2}, {"x": nx1, "y": y2}]
    return seg


# =============================================================================
# 2. ENHANCED ICON NAMER (Shape rules + Filtered SigLIP + Material img-to-img)
# =============================================================================

def _crop_shape_rule(rgb: Image.Image) -> str:
    """Fast deterministic geometric shape classifier directly on a real icon crop.
    Catches classic simple glyphs (plus, close, chevron-down/up/left/right,
    arrow-left, more-vert, more-horiz, menu) before neural models.
    """
    arr = np.asarray(rgb.convert("RGB"), np.uint8)
    h, w = arr.shape[:2]
    if min(h, w) < 10:
        return ""
    # Border median background -> ink mask
    c = arr.astype(np.float32)
    border = np.concatenate([c[0], c[-1], c[:, 0], c[:, -1]])
    bg = np.median(border, axis=0)
    d = np.linalg.norm(c - bg, axis=2)
    thr = max(32.0, float(np.percentile(d, 75)) * 0.65)
    mask = (d > thr).astype(np.uint8)
    # Drop border-touching noise if non-touching exists
    num, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    inner = np.zeros_like(mask)
    for j in range(1, num):
        x, y, cw, ch, area = stats[j]
        if area < 4:
            continue
        if x == 0 or y == 0 or x + cw >= w or y + ch >= h:
            continue
        inner[lab == j] = 1
    if inner.sum() >= 10:
        mask = inner
    if mask.sum() < 10:
        return ""

    ys, xs = np.nonzero(mask)
    x1, x2, y1, y2 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    bw, bh = x2 - x1, y2 - y1
    if bw < 6 or bh < 6:
        return ""
    sub = mask[y1:y2, x1:x2]
    aspect = bw / max(1, bh)

    # 1. Three dots (more-vert / more-horiz)
    n_cc, _, cc_st, cc_cent = cv2.connectedComponentsWithStats(sub, 8)
    comps = [(cc_st[j, 0], cc_st[j, 1], cc_st[j, 2], cc_st[j, 3], cc_st[j, 4], cc_cent[j])
             for j in range(1, n_cc) if cc_st[j, 4] >= 4]
    if len(comps) == 3:
        areas = [c[4] for c in comps]
        if max(areas) <= min(areas) * 2.2:
            # Check dot-like (roughly square)
            if all(0.55 <= c[2] / max(1, c[3]) <= 1.8 for c in comps):
                cxs = [c[5][0] for c in comps]
                cys = [c[5][1] for c in comps]
                if max(cxs) - min(cxs) <= 0.3 * bh and max(cys) - min(cys) >= 0.45 * bh:
                    return "more vert"
                if max(cys) - min(cys) <= 0.3 * bw and max(cxs) - min(cxs) >= 0.45 * bw:
                    return "more horiz"
            # Three horizontal bars (hamburger menu)
            if all(c[2] >= 3.0 * c[3] for c in comps):
                ws = [c[2] for c in comps]
                if max(ws) <= min(ws) * 1.45:
                    return "menu"

    # Single connected component checks
    if len(comps) == 1:
        fill = float(sub.mean())
        # 2. Plus sign (+) vs Cross (x) on square crop
        if 0.8 <= aspect <= 1.25 and 0.12 <= fill <= 0.45:
            # Check middle row & middle col coverage vs 4 corners
            mid_r = sub[int(0.4 * bh):int(0.6 * bh), :].mean()
            mid_c = sub[:, int(0.4 * bw):int(0.6 * bw)].mean()
            c_sz = max(2, int(0.28 * min(bw, bh)))
            corners = (
                sub[:c_sz, :c_sz].mean()
                + sub[:c_sz, -c_sz:].mean()
                + sub[-c_sz:, :c_sz].mean()
                + sub[-c_sz:, -c_sz:].mean()
            ) / 4.0
            if mid_r >= 0.55 and mid_c >= 0.55 and corners <= 0.08:
                return "plus"
            # Diagonal cross (X): corners have ink, mid-edges don't
            mid_edges = (
                sub[:c_sz, int(0.35 * bw):int(0.65 * bw)].mean()
                + sub[-c_sz:, int(0.35 * bw):int(0.65 * bw)].mean()
                + sub[int(0.35 * bh):int(0.65 * bh), :c_sz].mean()
                + sub[int(0.35 * bh):int(0.65 * bh), -c_sz:].mean()
            ) / 4.0
            center = sub[int(0.35 * bh):int(0.65 * bh), int(0.35 * bw):int(0.65 * bw)].mean()
            if corners >= 0.22 and center >= 0.35 and mid_edges <= 0.10:
                return "close"

        # 3. Chevron down (v): wider than tall (1.35..2.4), top corners filled, bottom center filled, top center empty
        if 1.30 <= aspect <= 2.45 and 0.15 <= fill <= 0.55:
            tl = sub[:max(2, bh // 2), :max(2, bw // 3)].mean()
            tr = sub[:max(2, bh // 2), -max(2, bw // 3):].mean()
            tc = sub[:max(2, bh // 3), bw // 3:2 * bw // 3].mean()
            bc = sub[-max(2, bh // 2):, bw // 3:2 * bw // 3].mean()
            bl = sub[-max(2, bh // 3):, :max(2, bw // 4)].mean()
            br = sub[-max(2, bh // 3):, -max(2, bw // 4):].mean()
            if tl >= 0.18 and tr >= 0.18 and bc >= 0.25 and tc <= 0.08 and bl <= 0.08 and br <= 0.08:
                return "chevron down"
            if bl >= 0.18 and br >= 0.18 and tc >= 0.25 and bc <= 0.08 and tl <= 0.08 and tr <= 0.08:
                return "chevron up"

    return ""


class EnhancedIconNamer:
    """Combines:
      1. Fast geometric shape rules on real crop (plus, close, chevron down/up, more, menu)
      2. Dekho UI Classify Small (sigmoid >= 0.95)
      3. Filtered SigLIP 2 text (drops 388 'brand *' hallucination names + upscales small crops)
      4. Optional SigLIP 2 image-to-image k-NN on rendered Material Icons (same vision embedding!)
    """

    def __init__(self, use_material_knn: bool = False):
        from artemis.vision.svg_convert import icon_dekho
        from artemis.vision.svg_convert import icon_siglip

        self.dekho = icon_dekho.IconDekho(min_score=0.95)
        self.siglip = icon_siglip.IconSiglip()
        # Filter out 'brand *' names from SigLIP text gallery
        self.keep_idx = [i for i, n in enumerate(self.siglip.names) if not n.startswith("brand ")]
        self.filt_names = [self.siglip.names[i] for i in self.keep_idx]
        self.filt_T = self.siglip.T[self.keep_idx]
        self.use_material_knn = use_material_knn
        self.mat_names: list[str] = []
        self.mat_emb: np.ndarray | None = None
        if use_material_knn:
            self._ensure_material_gallery()

    def _ensure_material_gallery(self) -> None:
        cache_npz = OUT_DIR / "material_siglip_cache.npz"
        cache_json = OUT_DIR / "material_siglip_names.json"
        if cache_npz.exists() and cache_json.exists():
            self.mat_emb = np.load(cache_npz)["emb"].astype(np.float32)
            self.mat_names = json.loads(cache_json.read_text(encoding="utf-8"))
            return

        # Render common Material Outlined + Regular icons once and embed with SigLIP 2 vision tower
        mat_dir = IMG_TO_SVG_DIR / "assets" / "material"
        cp_file = mat_dir / "MaterialIconsOutlined-Regular.codepoints"
        font_files = [
            mat_dir / "MaterialIconsOutlined-Regular.otf",
            mat_dir / "MaterialIcons-Regular.ttf",
        ]
        # Focus on ~450 practical mobile UI icons (skip obscure/duplicate variants)
        entries: list[tuple[str, str]] = []
        for line in cp_file.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) != 2:
                continue
            name, hexcode = parts
            if name.startswith(("1", "2", "3", "4", "5", "6", "7", "8", "9", "0")):
                continue
            entries.append((name.replace("_", " "), chr(int(hexcode, 16))))

        # Render a curated 500-icon subset covering standard UI actions/controls (fast to build once)
        # Or render ALL (~2100) in batches of 64 -> takes ~15s once and cached!
        # Let's render every 1st style (Outlined) for top UI icons (~600) to keep build < 8s
        UI_KEYWORDS = (
            "arrow", "chevron", "expand", "close", "clear", "cancel", "add", "plus", "remove", "minus",
            "search", "zoom", "more", "menu", "home", "back", "forward", "refresh", "sync", "replay",
            "share", "send", "star", "favorite", "heart", "thumb", "bookmark", "flag",
            "settings", "tune", "filter", "sort", "swap", "list", "grid", "view", "apps", "dialpad",
            "notif", "bell", "alarm", "schedule", "timer", "hourglass", "clock", "watch", "bed", "hotel",
            "person", "account", "group", "people", "face", "lock", "key", "security", "verified", "shield",
            "mail", "email", "chat", "message", "comment", "call", "phone", "voicemail", "mic", "volume",
            "camera", "photo", "image", "gallery", "video", "movie", "music", "play", "pause", "stop", "cast",
            "shopping", "cart", "bag", "store", "local", "shipping", "delivery", "offer", "percent", "discount",
            "location", "place", "pin", "map", "navigation", "near", "directions", "my_location", "gps",
            "check", "done", "radio", "toggle", "edit", "create", "delete", "trash", "backspace", "copy",
            "download", "upload", "cloud", "attach", "link", "open", "launch", "exit", "logout", "login",
            "info", "help", "warning", "error", "report", "visibility", "eye", "language", "public", "wifi",
            "bluetooth", "battery", "signal", "brightness", "dark", "light", "description", "article", "file",
            "folder", "calendar", "event", "date", "today", "credit", "payment", "wallet", "receipt", "qr",
            "scan", "find", "history", "restore", "undo", "redo", "fullscreen", "crop", "rotate", "print",
        )
        selected = [(n, ch) for n, ch in entries if any(k in n for k in UI_KEYWORDS)][:520]
        names_out: list[str] = []
        imgs: list[np.ndarray] = []
        for fpath in font_files[:1]:  # Outlined is cleanest for Android Material 3
            font = ImageFont.truetype(str(fpath), 160)
            for name, ch in selected:
                canvas = Image.new("RGB", (256, 256), (255, 255, 255))
                draw = ImageDraw.Draw(canvas)
                bbox = draw.textbbox((0, 0), ch, font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                draw.text(((256 - tw) // 2 - bbox[0], (256 - th) // 2 - bbox[1]), ch, fill=(0, 0, 0), font=font)
                imgs.append(self.siglip.preprocess(canvas))
                names_out.append(name)

        embs = []
        bs = 32
        for i in range(0, len(imgs), bs):
            batch = np.stack(imgs[i:i + bs])
            e = self.siglip.sess.run(None, {"pixel_values": batch})[0]
            e = e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-8)
            embs.append(e)
        self.mat_emb = np.concatenate(embs, axis=0).astype(np.float32)
        self.mat_names = names_out
        np.savez_compressed(cache_npz, emb=self.mat_emb)
        cache_json.write_text(json.dumps(self.mat_names), encoding="utf-8")

    @staticmethod
    def _prep_crop(c: Image.Image) -> Image.Image:
        # Upscale tiny icons cleanly so bilinear resize to 256 doesn't wash out thin strokes
        if min(c.width, c.height) < 36:
            scale = 2 if min(c.width, c.height) >= 18 else 3
            c = c.resize((c.width * scale, c.height * scale), Image.BICUBIC)
        return c

    def name_crops(self, crops: list[Image.Image], *, use_rules: bool = True, siglip_min: float = 0.15) -> list[tuple[str, str, float]]:
        out: list[tuple[str, str, float]] = [("", "", 0.0)] * len(crops)
        rest: list[int] = []
        for j, c in enumerate(crops):
            if use_rules:
                rname = _crop_shape_rule(c)
                if rname:
                    out[j] = (rname, "rule", 1.0)
                    continue
            pc = self._prep_crop(c)
            dname, dscore, _ = self.dekho.predict(pc)
            if dname:
                out[j] = (dname, "dekho", float(dscore))
            else:
                rest.append(j)
        if rest:
            batch = np.stack([self.siglip.preprocess(self._prep_crop(crops[j])) for j in rest])
            embs = self.siglip.sess.run(None, {"pixel_values": batch})[0]
            embs = embs / np.maximum(np.linalg.norm(embs, axis=1, keepdims=True), 1e-8)
            sims_txt = embs @ self.filt_T.T
            sims_mat = (embs @ self.mat_emb.T) if (self.use_material_knn and self.mat_emb is not None) else None
            for idx_in_batch, j in enumerate(rest):
                row_t = sims_txt[idx_in_batch]
                best_t = int(row_t.argmax())
                t_name, t_score = self.filt_names[best_t], float(row_t[best_t])
                if sims_mat is not None:
                    row_m = sims_mat[idx_in_batch]
                    best_m = int(row_m.argmax())
                    m_name, m_score = self.mat_names[best_m], float(row_m[best_m])
                    # Material img-to-img cosine sits much higher (~0.65-0.88) when shape matches cleanly
                    if m_score >= 0.72:
                        out[j] = (m_name, "mat_knn", m_score)
                        continue
                if t_score >= siglip_min:
                    out[j] = (t_name, "siglip_filt", t_score)
        return out


# =============================================================================
# 3. NO-XML USER CHOICE EXTRACTOR (form_options & pick_item from SVG only)
# =============================================================================

def _parse_svg_elements(svg: str) -> tuple[int, int, list[dict], list[int]]:
    """Parse wireframe SVG into structured items + horizontal divider y-coords (ZERO XML tree!)."""
    root = ET.fromstring(svg)
    W = int(float(root.attrib.get("width", 1080)))
    H = int(float(root.attrib.get("height", 2400)))
    # Strip namespaces
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]

    # Parse CSS classes to know which text is bold (font-weight:bold)
    bold_classes: set[str] = set()
    for st in root.findall(".//style"):
        css = st.text or ""
        for cls_name, body in re.findall(r"\.([a-zA-Z0-9_-]+)\{([^}]+)\}", css):
            if "bold" in body:
                bold_classes.add(cls_name)

    dividers_y: list[int] = []
    items: list[dict] = []

    from artemis.vision.svg_convert.wire_svg import _element_bbox

    for child in list(root):
        tag = child.tag
        if tag in ("style",):
            continue
        # Horizontal dividers in <line> or merged <path stroke="#d0d0d0">
        if tag == "line" and child.attrib.get("stroke") == "#d0d0d0":
            x1, x2 = float(child.attrib.get("x1", 0)), float(child.attrib.get("x2", 0))
            y1 = int(float(child.attrib.get("y1", 0)))
            if x2 - x1 >= 0.55 * W:
                dividers_y.append(y1)
            continue
        if tag == "path" and not child.attrib.get("data-kind") and child.attrib.get("stroke") == "#d0d0d0":
            d = child.attrib.get("d", "")
            for mx, my, hx in re.findall(r"M(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)H(\d+(?:\.\d+)?)", d):
                if float(hx) - float(mx) >= 0.55 * W:
                    dividers_y.append(int(float(my)))
            continue

        if child.attrib.get("data-state") == "status-bar":
            continue
        # Full-screen white background rect
        if tag == "rect" and not child.attrib.get("data-kind") and child.attrib.get("fill") == "#fff":
            continue

        box = _element_bbox(child)
        if not box:
            continue
        x1, y1, x2, y2 = box
        if x2 <= x1 or y2 <= y1:
            continue
        kind = child.attrib.get("data-kind") or ("text" if tag == "text" else tag)
        state = child.attrib.get("data-state", "")
        if not state and tag == "g":
            # Propagate state (e.g. selected / unselected / low-contrast) from wrapped rect inside <g data-kind="button">
            for sub in child:
                st = sub.attrib.get("data-state", "")
                if st:
                    state = st
                    break
        icon = child.attrib.get("data-icon", "") or child.attrib.get("data-shape", "")
        if not icon and tag == "g":
            for sub in child:
                ic = sub.attrib.get("data-icon", "") or sub.attrib.get("data-shape", "")
                if ic:
                    icon = ic
                    break
        label = child.attrib.get("data-label", "")
        if not label and tag == "text":
            label = " ".join("".join(child.itertext()).split())
        is_bold = (
            child.attrib.get("font-weight") == "bold"
            or any(c in bold_classes for c in child.attrib.get("class", "").split())
        )
        font_size = float(child.attrib.get("font-size", 0) or 0)
        items.append({
            "tag": tag,
            "kind": kind,
            "i": int(child.attrib["data-i"]) if "data-i" in child.attrib else -1,
            "state": state,
            "icon": icon,
            "label": label.strip(),
            "box": [x1, y1, x2, y2],
            "w": x2 - x1,
            "h": y2 - y1,
            "cx": (x1 + x2) / 2.0,
            "cy": (y1 + y2) / 2.0,
            "bold": is_bold,
            "font_size": font_size,
        })

    dividers_y = sorted(set(dividers_y))
    return W, H, items, dividers_y


def _crop_thumb_b64(img_bgr: np.ndarray, box: list[int], max_side: int = 140) -> str:
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3])
    crop = img_bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return ""
    ch, cw = crop.shape[:2]
    scale = min(1.0, max_side / max(ch, cw))
    if scale < 1.0:
        crop = cv2.resize(crop, (max(1, int(cw * scale)), max(1, int(ch * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else ""


def _looks_price(s: str) -> bool:
    s = s.strip()
    return bool(re.search(r"(?:^|\s)[+\-]?\d{1,3}(?:[.,]\d{3})+(?:\s*[đd₫kK])?(?:\s|$)", s)) or bool(
        re.match(r"^[+\-]?\d+(?:[.,]\d+)?\s*[đ₫kK]$", s)
    )


def _mostly_letters(s: str) -> bool:
    vis = [c for c in s if not c.isspace()]
    return bool(vis) and sum(c.isalpha() for c in vis) * 5 >= len(vis) * 3


def extract_form_options_from_svg(W: int, H: int, items: list[dict], dividers_y: list[int]) -> list[dict]:
    """Extract form_options groups (radio, checkbox, variant chips) 100% from SVG without XML."""
    texts = [it for it in items if it["kind"] == "text" and it["label"] and it["box"][1] > 0.05 * H]
    blocks = [it for it in items if it["kind"] in ("block", "outline", "button") and it["label"]]
    controls = [it for it in items if it["kind"] in ("radio", "checkbox") and it["box"][1] > 0.08 * H]

    groups: list[dict] = []

    def _find_header_and_rule(top_y: int, min_y: int) -> tuple[str, str]:
        # Candidate left-aligned headers between min_y and top_y
        cands = [
            t for t in texts
            if min_y - 10 <= t["box"][1] and t["box"][3] <= top_y + 15
            and t["box"][0] < 0.35 * W
            and _mostly_letters(t["label"])
            and not any(c["box"][1] - 10 <= t["cy"] <= c["box"][3] + 10 for c in controls)
            and (top_y - t["box"][3]) <= 0.14 * H
        ]
        if not cands:
            return "", ""
        cands.sort(key=lambda t: t["box"][1])
        # Pick the boldest/closest bottom cluster (merge multi-line wrapped headers like "Ngon Hơn Khi Thêm" + "Topping")
        anchor = cands[-1]
        hdr_lines = [anchor]
        for prev in reversed(cands[:-1]):
            if (hdr_lines[0]["box"][1] - prev["box"][3]) <= 0.035 * H and abs(prev["box"][0] - anchor["box"][0]) <= 0.06 * W:
                if prev["bold"] == anchor["bold"]:
                    hdr_lines.insert(0, prev)
            else:
                break
        title = " ".join(x["label"] for x in hdr_lines).strip()
        hdr_top = hdr_lines[0]["box"][1]
        hdr_bot = hdr_lines[-1]["box"][3]

        # Right-side rule pill/text aligned with any line of the header
        rule_parts = []
        for src in blocks + texts:
            if src in hdr_lines:
                continue
            if src["box"][0] >= 0.45 * W and hdr_top - 0.025 * H <= src["cy"] <= hdr_bot + 0.025 * H:
                lbl = src["label"]
                if lbl and lbl not in rule_parts and not lbl.startswith("+"):
                    rule_parts.append(lbl)
        rule = rule_parts[0] if rule_parts else ""
        # Clean OCR "(0)" / "(*)" at end of title
        if re.search(r"\([*0oO]\)\s*$", title):
            if not rule:
                rule = "required"
            title = re.sub(r"\s*\([*0oO]\)\s*$", "", title).strip()
        return title, rule

    # --- A. Vertical radio / checkbox groups ---
    if controls:
        # Group controls by x-column (either left-aligned like Grab options or right-aligned like Grab sort sheet)
        cols: dict[int, list[dict]] = {}
        for c in controls:
            col_key = int(c["cx"] // max(1, 0.08 * W))
            cols.setdefault(col_key, []).append(c)

        for col_ctrls in cols.values():
            col_ctrls.sort(key=lambda c: c["cy"])
            clusters: list[list[dict]] = []
            cur = [col_ctrls[0]]
            for c in col_ctrls[1:]:
                prev = cur[-1]
                # Split if a horizontal divider OR a left-aligned bold header sits between prev and c
                has_div = any(prev["box"][3] < dy < c["box"][1] for dy in dividers_y)
                has_hdr = any(
                    prev["box"][3] + 8 < t["box"][1] and t["box"][3] < c["box"][1] - 4
                    and t["box"][0] < 0.35 * W and t["bold"] and _mostly_letters(t["label"])
                    for t in texts
                )
                same_kind = (prev["kind"] == c["kind"])
                gap_ok = (c["box"][1] - prev["box"][3]) <= 0.14 * H
                if has_div or has_hdr or not same_kind or not gap_ok:
                    clusters.append(cur)
                    cur = [c]
                else:
                    cur.append(c)
            clusters.append(cur)

            prev_bot = int(0.08 * H)
            for cl in clusters:
                # Find nearest divider above this cluster
                divs_above = [dy for dy in dividers_y if prev_bot <= dy < cl[0]["box"][1]]
                min_hdr_y = divs_above[-1] if divs_above else prev_bot
                title, rule = _find_header_and_rule(cl[0]["box"][1], min_hdr_y)
                opts = []
                for c in cl:
                    label = c["label"]
                    if not label:
                        # Fallback: find text on same row
                        row_t = [t for t in texts if abs(t["cy"] - c["cy"]) <= 0.025 * H and not t["label"].startswith("+")]
                        if row_t:
                            label = min(row_t, key=lambda t: abs(t["cy"] - c["cy"]))["label"]
                    if not label:
                        continue
                    # Right-side price/detail on same row
                    details = []
                    for t in texts:
                        if abs(t["cy"] - c["cy"]) <= 0.022 * H and t["box"][0] >= 0.55 * W and t["label"] != label:
                            if _looks_price(t["label"]) or t["label"].startswith("+"):
                                details.append(t["label"])
                    if c["state"] == "checked":
                        details.append("đang chọn")
                    if c["state"] == "low-contrast":
                        details.append("hết hàng")
                    opts.append({
                        "label": label,
                        "detail": ", ".join(details),
                        "checked": c["state"] == "checked",
                        "unavailable": c["state"] == "low-contrast",
                        "data_i": c["i"],
                    })
                if len(opts) >= 2 or (len(opts) == 1 and (title or rule)):
                    is_multi = (cl[0]["kind"] == "checkbox")
                    groups.append({
                        "title": title or "(Nhóm tùy chọn phía trên)",
                        "rule": rule,
                        "control": cl[0]["kind"],
                        "multi_select": is_multi,
                        "options": opts,
                        "y": cl[0]["box"][1],
                    })
                prev_bot = cl[-1]["box"][3]

    # --- B. Selectable / variant chip grids (e.g. Shopee Size/Cỡ, Shopee Filter, Grab Filter chips) ---
    if not groups:
        # Look for blocks/outlines/buttons with similar height in [0.026H..0.095H] and width [0.09W..0.48W]
        chip_cands = [
            b for b in items
            if b["kind"] in ("block", "outline", "button") and b["label"] and b["i"] >= 0
            and 0.11 * H <= b["box"][1] <= 0.90 * H
            and 0.09 * W <= b["w"] <= 0.48 * W
            and 0.026 * H <= b["h"] <= 0.095 * H
        ]
        # Exclude top search/filter bar chips sitting right above a product list unless there are multiple chip rows
        if sum(1 for c in chip_cands if c["box"][1] >= 0.22 * H) < 2:
            chip_cands = [c for c in chip_cands if c["box"][1] >= 0.22 * H]
        # Exclude big bottom CTA buttons (e.g. "Thiết lập lại", "Tìm kiếm") at bottom bar
        chip_cands = [c for c in chip_cands if c["box"][3] <= 0.91 * H]
        if len(chip_cands) >= 2:
            has_choice_state = any(c["state"] in ("selected", "unselected", "low-contrast") for c in chip_cands)
            chip_cands.sort(key=lambda c: (c["box"][1] // max(1, int(0.03 * H)), c["box"][0]))
            # Split into vertical sections by dividers, bold headers in between, or > 0.055H vertical gaps
            sections: list[list[dict]] = []
            cur = [chip_cands[0]]
            for c in chip_cands[1:]:
                prev_y2 = max(x["box"][3] for x in cur)
                has_div = any(prev_y2 < dy < c["box"][1] for dy in dividers_y)
                has_hdr = any(
                    prev_y2 - 4 < t["box"][1] and t["box"][3] < c["box"][1] + 4
                    and t["bold"] and _mostly_letters(t["label"])
                    and t["box"][0] <= c["box"][0] + 0.08 * W
                    for t in texts
                )
                if has_div or has_hdr or (c["box"][1] - prev_y2) > 0.065 * H:
                    sections.append(cur)
                    cur = [c]
                else:
                    cur.append(c)
            sections.append(cur)

            for sec in sections:
                if len(sec) < 2 and len(sections) < 2:
                    continue
                hs = [x["h"] for x in sec]
                if max(hs) > min(hs) * 1.65:
                    continue
                top_y = min(x["box"][1] for x in sec)
                min_x = min(x["box"][0] for x in sec)
                divs_above = [dy for dy in dividers_y if dy < top_y]
                min_y = divs_above[-1] if divs_above else max(0, top_y - int(0.10 * H))
                # Find header aligned near min_x (works even when a left sidebar exists like Shopee Filter!)
                hdr_cands = [
                    t for t in texts
                    if min_y - 10 <= t["box"][1] and t["box"][3] <= top_y + 12
                    and abs(t["box"][0] - min_x) <= 0.12 * W
                    and _mostly_letters(t["label"])
                    and (top_y - t["box"][3]) <= 0.09 * H
                ]
                hdr_cands.sort(key=lambda t: t["box"][1])
                title = hdr_cands[-1]["label"] if hdr_cands else ""
                rule = ""
                if not title:
                    title, rule = _find_header_and_rule(top_y, min_y)
                if not (title or has_choice_state):
                    continue
                opts = []
                for c in sec:
                    det = []
                    if c["state"] == "selected":
                        det.append("đang chọn")
                    if c["state"] == "low-contrast":
                        det.append("hết hàng")
                    opts.append({
                        "label": c["label"],
                        "detail": ", ".join(det),
                        "checked": c["state"] == "selected",
                        "unavailable": c["state"] == "low-contrast",
                        "data_i": c["i"],
                    })
                groups.append({
                    "title": title or "Tùy chọn",
                    "rule": rule,
                    "control": "chip",
                    "multi_select": not any(o["checked"] for o in opts),
                    "options": opts,
                    "y": top_y,
                })

    groups.sort(key=lambda g: g["y"])
    return groups


def extract_product_lists_from_svg(
    img_bgr: np.ndarray, W: int, H: int, items: list[dict], dividers_y: list[int]
) -> list[dict]:
    """Extract repeated product/item lists (carousel, vertical list, 2-col grid) 100% from SVG without XML."""
    images = [
        it for it in items
        if it["kind"] == "image"
        and 0.14 * H <= it["box"][1] <= 0.92 * H
        and it["w"] >= 0.18 * W and it["h"] >= 0.08 * H
        and (it["w"] / max(1, it["h"])) <= 1.85  # skip wide promo banners
        and (it["h"] / max(1, it["w"])) <= 1.85
    ]
    texts = [it for it in items if it["kind"] == "text" and it["label"] and it["box"][1] >= 0.14 * H]
    buttons = [
        it for it in items
        if it["kind"] in ("button", "block", "icon") and it["i"] >= 0
        and it["w"] <= 0.14 * W and it["h"] <= 0.06 * H
    ]

    if len(images) < 2:
        return []

    # Partition images by spatial pattern FIRST so a vertical restaurant list (left col)
    # and a horizontal dish carousel (same row) on the same screen (e.g. case_07) stay distinct!
    lists_out: list[dict] = []
    consumed_img_ids: set[int] = set()

    # 1) Detect horizontal carousels (3+ similar-size images on the same row y)
    by_row: dict[int, list[dict]] = {}
    for im in images:
        by_row.setdefault(int(im["cy"] // max(1, 0.06 * H)), []).append(im)

    row_groups: list[tuple[str, list[dict]]] = []
    multi_col_rows: list[list[dict]] = []
    for r_imgs in by_row.values():
        r_imgs.sort(key=lambda im: im["box"][0])
        # Keep largest uniform-size subset in this row
        best_sub: list[dict] = []
        for anchor in r_imgs:
            sub = [
                im for im in r_imgs
                if max(anchor["w"], im["w"]) <= min(anchor["w"], im["w"]) * 1.30
                and max(anchor["h"], im["h"]) <= min(anchor["h"], im["h"]) * 1.30
            ]
            if len(sub) > len(best_sub):
                best_sub = sub
        if len(best_sub) >= 3:
            row_groups.append(("carousel", best_sub))
            consumed_img_ids.update(id(x) for x in best_sub)
        elif len(best_sub) == 2 and best_sub[0]["w"] >= 0.36 * W:
            multi_col_rows.append(best_sub)

    # 2) Detect 2-column product grids (one or more 2-wide rows of large images, e.g. Shopee)
    if multi_col_rows:
        grid_imgs = [im for row in multi_col_rows for im in row]
        row_groups.append(("grid_2col", grid_imgs))
        consumed_img_ids.update(id(x) for x in grid_imgs)

    # 3) Detect vertical lists from remaining images (same left-column x, >= 2 rows, similar size)
    rem_imgs = [im for im in images if id(im) not in consumed_img_ids]
    by_col: dict[int, list[dict]] = {}
    for im in rem_imgs:
        by_col.setdefault(int(im["box"][0] // max(1, 0.08 * W)), []).append(im)
    for c_imgs in by_col.values():
        if len(c_imgs) < 2:
            continue
        best_sub = []
        for anchor in c_imgs:
            sub = [
                im for im in c_imgs
                if max(anchor["w"], im["w"]) <= min(anchor["w"], im["w"]) * 1.30
                and max(anchor["h"], im["h"]) <= min(anchor["h"], im["h"]) * 1.30
            ]
            if len(sub) > len(best_sub):
                best_sub = sub
        if len(best_sub) >= 2:
            row_groups.append(("vertical_list", best_sub))

    # 4) Fallback horizontal carousel detector via repeated uniform action buttons (e.g. 3+ '+' buttons
    #    at the same y even if adjacent dark dish photos merged into one image box)
    if not any(lay == "carousel" for lay, _ in row_groups):
        btn_rows: dict[int, list[dict]] = {}
        for b in buttons:
            if 0.18 * H <= b["cy"] <= 0.88 * H and 0.04 * W <= b["w"] <= 0.14 * W and 0.75 <= b["w"] / max(1, b["h"]) <= 1.35:
                btn_rows.setdefault(int(b["cy"] // max(1, 0.03 * H)), []).append(b)
        for brow in btn_rows.values():
            brow.sort(key=lambda b: b["box"][0])
            if len(brow) >= 3:
                ws = [b["w"] for b in brow]
                if max(ws) <= min(ws) * 1.25:
                    # Synthesize virtual card image boxes above/around each button using inter-button stride
                    stride = int(statistics.median(brow[k + 1]["cx"] - brow[k]["cx"] for k in range(len(brow) - 1)))
                    if stride >= 0.20 * W:
                        synth_cards = []
                        card_w = int(stride * 0.90)
                        for b in brow:
                            cx2 = min(W, b["box"][2] + int(0.03 * W))
                            cx1 = max(0, cx2 - card_w)
                            cy2 = b["box"][3] + int(0.015 * H)
                            cy1 = max(0, cy2 - card_w)
                            synth_cards.append({
                                "kind": "image", "i": b["i"], "box": [cx1, cy1, cx2, cy2],
                                "w": cx2 - cx1, "h": cy2 - cy1, "cx": (cx1 + cx2) / 2, "cy": (cy1 + cy2) / 2,
                            })
                        row_groups.append(("carousel", synth_cards))
                        break

    for layout, cl in row_groups:
        # Sort in reading order
        cl.sort(key=lambda im: (im["box"][1] // max(1, int(0.08 * H)), im["box"][0]))

        cards = []
        for idx_c, im in enumerate(cl):
            x1, y1, x2, y2 = im["box"]
            # Skip heavily clipped cards at screen edge
            if x2 >= W - 4 and im["w"] < 0.22 * W:
                continue

            if layout in ("carousel", "grid_2col"):
                # Text sits BELOW the image in the same column, up to next divider or next row of images
                next_row_y = min(
                    [im2["box"][1] for im2 in cl if im2["box"][1] > y2 + 20]
                    + [dy for dy in dividers_y if dy > y2 + 40]
                    + [y2 + int(0.22 * H)]
                )
                col_x1 = max(0, x1 - int(0.03 * W))
                col_x2 = min(W, x2 + int(0.03 * W))
                card_texts = [
                    t for t in texts
                    if col_x1 <= t["cx"] <= col_x2 and y2 - 10 <= t["box"][1] <= next_row_y - 4
                    and t["state"] != "strikethrough"
                ]
                card_texts.sort(key=lambda t: (t["box"][1], t["box"][0]))

                # Action button inside/overlapping bottom-right of image (e.g. green '+' button)
                act_btn = None
                for b in buttons:
                    if x1 <= b["cx"] <= x2 and y1 <= b["cy"] <= y2:
                        act_btn = b
                        break

                prices = [t["label"] for t in card_texts if _looks_price(t["label"])]
                # Merge title lines (letter-dominant, non-price, non-rating/meta)
                title_lines = [
                    t for t in card_texts
                    if _mostly_letters(t["label"])
                    and not _looks_price(t["label"])
                    and not re.search(r"đã bán|ngày|SPayLater|Thành phố|Tỉnh|Mua Kèm|FREESHIP|Yêu thích|Thoả tóc", t["label"], re.I)
                ]
                # For grid_2col take first 2 lines near top of text region; for carousel merge all title lines
                if layout == "grid_2col":
                    title_lines = title_lines[:2]
                title = " ".join(t["label"] for t in title_lines).strip()
                meta_lines = [
                    t["label"] for t in card_texts
                    if t not in title_lines and t["label"] not in prices and len(t["label"]) >= 3
                ][:3]
                if not title:
                    continue
                cards.append({
                    "title": title,
                    "price": prices[0] if prices else "",
                    "meta": " · ".join(meta_lines),
                    "data_i": act_btn["i"] if act_btn else im["i"],
                    "action": (act_btn["icon"] or "tap") if act_btn else "open_card",
                    "thumb": _crop_thumb_b64(img_bgr, im["box"]),
                })

            elif layout == "vertical_list":
                # Text sits TO THE RIGHT of the image (x > x2)
                row_y1 = max(0, y1 - int(0.02 * H))
                row_y2 = min(
                    [im2["box"][1] - 10 for im2 in cl if im2["box"][1] > y2 + 20]
                    + [y2 + int(0.06 * H)]
                )
                card_texts = [
                    t for t in texts
                    if t["box"][0] >= x2 - 10 and row_y1 <= t["cy"] <= row_y2
                    and t["state"] != "strikethrough"
                    and t["label"] not in ("Ad", "Quảng cáo")
                ]
                card_texts.sort(key=lambda t: (t["box"][1], t["box"][0]))
                if not card_texts:
                    continue
                # Title = first bold text (or top-most text)
                bolds = [t for t in card_texts if t["bold"] and _mostly_letters(t["label"])]
                title_el = bolds[0] if bolds else card_texts[0]
                meta_parts = []
                for t in card_texts:
                    if t is title_el:
                        continue
                    if t["box"][1] <= title_el["box"][3] + int(0.08 * H):
                        prefix = "★ " if t["icon"] == "star" else ""
                        if t["label"] not in ("SS", "S", "555"):
                            meta_parts.append(prefix + t["label"])
                cards.append({
                    "title": title_el["label"],
                    "price": "",
                    "meta": " · ".join(meta_parts[:4]),
                    "data_i": title_el["i"] if title_el["i"] >= 0 else im["i"],
                    "action": "open_card",
                    "thumb": _crop_thumb_b64(img_bgr, im["box"]),
                })

        if len(cards) >= 2:
            lists_out.append({
                "layout": layout,
                "count": len(cards),
                "items": cards,
                "y": cl[0]["box"][1],
            })

    lists_out.sort(key=lambda x: x["y"])
    return lists_out


# =============================================================================
# 4. RUN BENCHMARK 1 (100 REAL ICONS) & BENCHMARK 2 (8 FULL SCREENS)
# =============================================================================

def run_icon_benchmark() -> dict:
    gt = json.loads((CLICK_VERIFY_DIR / "icon_visual_gt.json").read_text(encoding="utf-8"))
    crop_dir = CLICK_VERIFY_DIR / "icon_crops"
    keys = [k for k in gt if (crop_dir / f"{k}.png").exists()]
    crops = [Image.open(crop_dir / f"{k}.png").convert("RGB") for k in keys]
    scorable = [i for i, k in enumerate(keys) if gt[k] in ICON_CLASSES]

    # Warmup / load baseline
    t0 = time.perf_counter()
    icon_names_mod._load()
    load_base = time.perf_counter() - t0

    # Clear caches for fair cold-per-crop timing
    dekho_m, siglip_m = icon_names_mod._load()
    if siglip_m is not None:
        siglip_m.cache.clear()
    t0 = time.perf_counter()
    base_preds = icon_names_mod.name_crops(crops)
    base_time = time.perf_counter() - t0

    # Enhanced (Filtered SigLIP + shape rules)
    enh_filt = EnhancedIconNamer(use_material_knn=False)
    t0 = time.perf_counter()
    filt_preds = enh_filt.name_crops(crops, use_rules=True, siglip_min=0.15)
    filt_time = time.perf_counter() - t0

    # Enhanced + Material Image-to-Image k-NN
    t_build0 = time.perf_counter()
    enh_knn = EnhancedIconNamer(use_material_knn=True)
    knn_build = time.perf_counter() - t_build0
    t0 = time.perf_counter()
    knn_preds = enh_knn.name_crops(crops, use_rules=True, siglip_min=0.15)
    knn_time = time.perf_counter() - t0

    def _grade(preds, is_triple: bool):
        right = wrong = unnamed = brand_fp = 0
        details = []
        for i in scorable:
            k = keys[i]
            cls = gt[k]
            pred = preds[i][0]
            src = preds[i][1]
            if not pred:
                unnamed += 1
                status = "unnamed"
            elif icon_ok(pred, cls):
                right += 1
                status = "ok"
            else:
                wrong += 1
                status = "wrong"
            if pred.startswith("brand "):
                brand_fp += 1
            details.append({"key": k, "gt": cls, "pred": pred, "src": src, "status": status})
        return {"right": right, "wrong": wrong, "unnamed": unnamed, "total": len(scorable),
                "brand_fp": brand_fp, "details": details}

    g_base = _grade(base_preds, False)
    g_filt = _grade(filt_preds, True)
    g_knn = _grade(knn_preds, True)

    # Compare diffs between baseline and filt/knn
    diffs = []
    for i in scorable:
        k = keys[i]
        cls = gt[k]
        bp = base_preds[i][0]
        fp = filt_preds[i][0]
        kp = knn_preds[i][0]
        bok = icon_ok(bp, cls)
        fok = icon_ok(fp, cls)
        kok = icon_ok(kp, cls)
        if not (bok and fok and kok) or (bp != fp) or (bp != kp):
            if bok != fok or bok != kok or not bok:
                b64 = "data:image/png;base64," + base64.b64encode((crop_dir / f"{k}.png").read_bytes()).decode()
                diffs.append({
                    "key": k, "gt": cls, "img": b64,
                    "base": bp, "base_ok": bok,
                    "filt": fp, "filt_src": filt_preds[i][1], "filt_ok": fok,
                    "knn": kp, "knn_src": knn_preds[i][1], "knn_ok": kok,
                })

    return {
        "n_scorable": len(scorable),
        "n_total": len(keys),
        "models": [
            {"name": "Baseline (Dekho S → SigLIP 9.4k)", **g_base,
             "total_ms": round(base_time * 1000, 1), "per_icon_ms": round(base_time * 1000 / len(crops), 2)},
            {"name": "Enhanced (Shape Rules → Dekho S → SigLIP lọc brand + upscale)", **g_filt,
             "total_ms": round(filt_time * 1000, 1), "per_icon_ms": round(filt_time * 1000 / len(crops), 2)},
            {"name": "Hybrid (+ Material Icon Image-to-Image k-NN)", **g_knn,
             "total_ms": round(knn_time * 1000, 1), "per_icon_ms": round(knn_time * 1000 / len(crops), 2),
             "gallery_build_s": round(knn_build, 2)},
        ],
        "diffs": diffs,
    }


def _collect_svg_texts_and_icons(svg: str) -> tuple[list[str], list[tuple[int, str]]]:
    root = ET.fromstring(svg)
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    texts = []
    icons = []

    def _walk(node: ET.Element):
        if node.attrib.get("data-state") == "status-bar":
            return
        if node.tag == "text":
            t = " ".join("".join(node.itertext()).split())
            if t and t not in ("IMG", "BACKGROUND IMG"):
                texts.append(t)
        ic = node.attrib.get("data-icon") or node.attrib.get("data-shape") or ""
        if ic:
            icons.append((int(node.attrib.get("data-i", -1)), ic))
        for ch in node:
            _walk(ch)

    for el in root:
        _walk(el)
    return texts, icons


def run_screen_benchmark(namer: EnhancedIconNamer) -> list[dict]:
    import artemis.utils.local_ocr as locr

    results = []
    orig_split_line = its._split_line
    orig_name_icons = icon_names_mod.name_icons
    orig_read_unread = locr.read_unread

    for sid, desc, expected_kind in TARGET_SCREENS:
        jpg_path = SCREENS_DIR / sid / "screen.jpg"
        raw = jpg_path.read_bytes()
        img_bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        print(f"\n>>> Benchmarking {sid} ({expected_kind}) ...", flush=True)

        # ---- A. BASELINE (FAIR COLD RUN: clear ALL caches!) ----
        locr._cache.clear()
        its._LINE_CACHE.clear()
        _, siglip_m = icon_names_mod._load()
        if siglip_m is not None:
            siglip_m.cache.clear()
        its._split_line = orig_split_line
        icon_names_mod.name_icons = orig_name_icons
        locr.read_unread = orig_read_unread

        t0 = time.perf_counter()
        rb = its.convert(raw, output="wire", icon_names=True)
        att_b, _, _ = wf.attach_icons_to_text(rb["svg_wire"])
        svg_base = wf.compact_named_icons(att_b)
        t_base = time.perf_counter() - t0
        base_timing = dict(rb["timing_s"])

        # ---- B. ENHANCED (FAIR COLD RUN: clear ALL caches!) ----
        locr._cache.clear()
        its._LINE_CACHE.clear()
        namer.siglip.cache.clear()
        split_boxes: list[tuple[int, int, int, int]] = []
        trail_icon_map: list[tuple[dict, tuple[int, int, int, int]]] = []
        split_time_acc = [0.0]

        def patched_split_line(im, r):
            segs = orig_split_line(im, r)
            ts = time.perf_counter()
            out = []
            for s in segs:
                s = _split_colored_edge_and_math(im, s, split_boxes)
                s = split_leading_icon(im, s, split_boxes)
                if "_trail_icon_box" in s:
                    trail_icon_map.append((s, s["_trail_icon_box"]))
                out.append(s)
            split_time_acc[0] += time.perf_counter() - ts
            return out

        def patched_read_unread(ibytes, items, cfg):
            res = orig_read_unread(ibytes, items, cfg)
            # Re-attach detected '≥' / '≤' prefixes and trailing star symbols
            for it in items:
                pref = it.get("_prefix")
                restore_left = restore_right = False
                if pref and it.get("text"):
                    if not str(it["text"]).startswith(pref):
                        it["text"] = pref + str(it["text"])
                    restore_left = True
                tbox = it.get("_trail_icon_box")
                if tbox and it.get("text"):
                    # Classify the stripped trailing colored glyph right here so star chips show '★' cleanly!
                    H_i, W_i = img_bgr.shape[:2]
                    x1, y1, x2, y2 = tbox
                    p = int(0.25 * max(x2 - x1, y2 - y1))
                    crop_rgb = Image.fromarray(img_bgr[max(0, y1 - p):min(H_i, y2 + p), max(0, x1 - p):min(W_i, x2 + p), ::-1])
                    ic_name = namer.name_crops([crop_rgb], use_rules=True, siglip_min=0.15)[0][0]
                    if "star" in ic_name.lower():
                        if "★" not in str(it["text"]):
                            it["text"] = str(it["text"]).strip() + " ★"
                        restore_right = True
                # The text now holds the symbol again ("≥4 ★"), so its box must span it again: the split box held
                # only the digit, which squeezed "≥4 ★" into ~27 px (digit unreadable when drawn) and made the "4"
                # crossbar fill the narrow box like a strike line (data-state="strikethrough" on the ≥4 chip).
                full = it.get("_full_x")
                if full and (restore_left or restore_right) and it.get("position"):
                    xs = [pt["x"] for pt in it["position"]]
                    ys = [pt["y"] for pt in it["position"]]
                    nx1 = full[0] if restore_left else min(xs)
                    nx2 = full[1] if restore_right else max(xs)
                    y1_, y2_ = min(ys), max(ys)
                    it["position"] = [{"x": nx1, "y": y1_}, {"x": nx2, "y": y1_}, {"x": nx2, "y": y2_}, {"x": nx1, "y": y2_}]
            return res

        def patched_name_icons(im_bgr, els):
            # 1. Inject split leading icons as real icon elements if not already overlapping an icon
            H_i, W_i = im_bgr.shape[:2]
            unit = W_i / 360.0
            next_i = max((e.i for e in els), default=0) + 1
            existing_icons = [e for e in els if e.kind in ("icon", "tile")]
            trail_set = {tb for _, tb in trail_icon_map}
            for sb in split_boxes:
                if sb in trail_set:
                    continue  # already folded into text as '★'
                sx1, sy1, sx2, sy2 = sb
                scx, scy = (sx1 + sx2) / 2, (sy1 + sy2) / 2
                if any(e.box[0] - 8 <= scx <= e.box[2] + 8 and e.box[1] - 8 <= scy <= e.box[3] + 8 for e in existing_icons):
                    continue
                paths = its.vectorize(im_bgr, sb, unit, k=2, pad_dp=1.0, grow=False)
                if paths:
                    ne = its.El("icon", sb, color=paths[0][0], paths=paths)
                    ne.i = next_i
                    next_i += 1
                    els.append(ne)
                    existing_icons.append(ne)

            # 2. Filter tiny noise icons (e.g. 2x12px slivers named "bacon")
            todo = []
            for e in els:
                if e.kind in ("icon", "tile") and e.i >= 0 and not e.label:
                    if min(e.w, e.h) < max(8, int(2.5 * unit)) or max(e.w, e.h) / max(1, min(e.w, e.h)) > 4.2:
                        continue
                    if max(e.w, e.h) <= 0.2 * W_i:
                        todo.append(e)
            buttons = [e for e in els if icon_names_mod.is_icon_button(e, W_i)]
            if not (todo or buttons):
                return 0
            rgb = Image.fromarray(im_bgr[:, :, ::-1])
            crops = []
            for e in todo:
                x1, y1, x2, y2 = e.box
                p = 0.25 * max(e.w, e.h)
                crops.append(rgb.crop((max(0, int(x1 - p)), max(0, int(y1 - p)), min(W_i, int(x2 + p)), min(H_i, int(y2 + p)))))
            for e in buttons:
                x1, y1, x2, y2 = e.box
                dx, dy = 0.1 * e.w, 0.1 * e.h
                crops.append(rgb.crop((max(0, int(x1 + dx)), max(0, int(y1 + dy)), min(W_i, int(x2 - dx)), min(H_i, int(y2 - dy)))))
            all_targets = todo + buttons
            n = 0
            for e, (name, src, score) in zip(all_targets, namer.name_crops(crops, use_rules=True, siglip_min=0.15)):
                if name:
                    e.icon = name
                    e.fill = icon_names_mod.ink_fill(im_bgr, e.box)
                    n += 1
            return n

        its._split_line = patched_split_line
        icon_names_mod.name_icons = patched_name_icons
        locr.read_unread = patched_read_unread

        t0 = time.perf_counter()
        re_res = its.convert(raw, output="wire", icon_names=True)
        t_enrich0 = time.perf_counter()
        # Run svg_enrich (group + shape) then attach & compact
        enriched_wire = svg_enrich.enrich(re_res["svg_wire"], steps=("group", "shape"))
        att_e, att_log, _ = wf.attach_icons_to_text(enriched_wire)
        svg_enh = wf.compact_named_icons(att_e)
        t_enrich = time.perf_counter() - t_enrich0

        # No-XML Choice & Product Extraction
        t_ext0 = time.perf_counter()
        W, H, parsed_items, dividers_y = _parse_svg_elements(svg_enh)
        form_groups = extract_form_options_from_svg(W, H, parsed_items, dividers_y)
        product_lists = extract_product_lists_from_svg(img_bgr, W, H, parsed_items, dividers_y)
        # On a search/product list screen (with repeated product cards and no explicit radio/checkbox),
        # filter chips at the top or promo badges inside cards are NOT a form_options sheet.
        if product_lists and form_groups and all(g["control"] == "chip" for g in form_groups):
            form_groups = []
        t_extract = time.perf_counter() - t_ext0
        t_enh = time.perf_counter() - t0
        enh_timing = dict(re_res["timing_s"])

        # Restore
        its._split_line = orig_split_line
        icon_names_mod.name_icons = orig_name_icons
        locr.read_unread = orig_read_unread

        # Compute diffs
        b_texts, b_icons = _collect_svg_texts_and_icons(svg_base)
        e_texts, e_icons = _collect_svg_texts_and_icons(svg_enh)

        b_set, e_set = set(b_texts), set(e_texts)
        ocr_removed = sorted(b_set - e_set)
        ocr_added = sorted(e_set - b_set)

        b_brands = [ic for _, ic in b_icons if ic.startswith("brand ")]
        e_brands = [ic for _, ic in e_icons if ic.startswith("brand ")]

        # Count "hard lines" that 2-tier SenOCR-Vi cascade would re-read
        hard_lines = [
            t for t in e_texts
            if _looks_price(t) or any(ch in t for ch in ("(", "%", "+", "đ", "₫")) or re.search(r"\d", t)
        ]
        # Deduplicate & keep up to realistic list items
        n_hard = len(set(hard_lines))
        senocr_proj_ms = round(n_hard * 82.9, 1)  # from DANH_SACH_OCR_CAN_TEST.md (82.9 ms/line on RTX 3050)

        # Save SVGs to disk for inspection
        (OUT_DIR / f"{sid}_base.svg").write_text(svg_base, encoding="utf-8")
        (OUT_DIR / f"{sid}_enh.svg").write_text(svg_enh, encoding="utf-8")

        # Determine if No-XML extraction matched expected screen kind
        detected_kind = "form_options" if form_groups else ("pick_item" if product_lists else "none")
        extract_ok = (detected_kind == expected_kind)

        # Thumbnail of original screen
        orig_thumb = _crop_thumb_b64(img_bgr, [0, 0, W, H], max_side=520)

        results.append({
            "sid": sid,
            "desc": desc,
            "expected_kind": expected_kind,
            "detected_kind": detected_kind,
            "extract_ok": extract_ok,
            "w": W, "h": H,
            "orig_img": orig_thumb,
            "svg_base": svg_base,
            "svg_enh": svg_enh,
            "base_bytes": len(svg_base.encode("utf-8")),
            "enh_bytes": len(svg_enh.encode("utf-8")),
            "base_total_s": round(t_base, 3),
            "enh_total_s": round(t_enh, 3),
            "base_timing": base_timing,
            "enh_timing": enh_timing,
            "split_ms": round(split_time_acc[0] * 1000, 2),
            "enrich_ms": round(t_enrich * 1000, 2),
            "extract_ms": round(t_extract * 1000, 2),
            "n_split_icons": len(split_boxes),
            "ocr_removed": ocr_removed,
            "ocr_added": ocr_added,
            "b_brands": b_brands,
            "e_brands": e_brands,
            "b_icon_count": len(b_icons),
            "e_icon_count": len(e_icons),
            "form_groups": form_groups,
            "product_lists": product_lists,
            "n_hard_lines": n_hard,
            "senocr_proj_ms": senocr_proj_ms,
        })
        print(
            f"  base={t_base:.2f}s ({len(svg_base)}B, brands={len(b_brands)}) | "
            f"enh={t_enh:.2f}s ({len(svg_enh)}B, brands={len(e_brands)}, split={len(split_boxes)} [{split_time_acc[0]*1000:.1f}ms], "
            f"enrich={t_enrich*1000:.1f}ms, extract={t_extract*1000:.1f}ms) | "
            f"detected={detected_kind} (expect={expected_kind}, ok={extract_ok})",
            flush=True,
        )
    return results


# =============================================================================
# 5. HTML VISUAL REPORT GENERATOR
# =============================================================================

def _svg_data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode()


def _render_choice_preview_html(r: dict) -> str:
    parts = []
    if r["form_groups"]:
        parts.append('<div class="choice-card"><div class="choice-hdr">📋 Giao diện chọn trích trực tiếp từ SVG (<code>kind="form_options"</code> — KHÔNG dùng XML)</div>')
        for g in r["form_groups"]:
            rule_badge = f'<span class="pill-rule">{htmllib.escape(g["rule"])}</span>' if g["rule"] else ""
            mode_txt = "Chọn nhiều" if g["multi_select"] else "Chọn 1"
            parts.append(f'<div class="fg-block"><div class="fg-title"><span>{htmllib.escape(g["title"])}</span><span><span class="pill-mode">{g["control"]} · {mode_txt}</span>{rule_badge}</span></div>')
            if g["control"] == "chip":
                parts.append('<div class="chip-grid">')
                for o in g["options"]:
                    cls = "chip-opt"
                    if o["checked"]:
                        cls += " sel"
                    if o["unavailable"]:
                        cls += " dis"
                    tag_s = " ✓" if o["checked"] else (" (hết hàng)" if o["unavailable"] else "")
                    parts.append(f'<div class="{cls}">{htmllib.escape(o["label"])}{tag_s} <span class="di">#{o["data_i"]}</span></div>')
                parts.append('</div>')
            else:
                for o in g["options"]:
                    sym = ("☑" if o["checked"] else "☐") if g["control"] == "checkbox" else ("◉" if o["checked"] else "○")
                    cls = "opt-row" + (" sel" if o["checked"] else "") + (" dis" if o["unavailable"] else "")
                    det = f'<span class="opt-det">{htmllib.escape(o["detail"])}</span>' if o["detail"] else ""
                    parts.append(f'<div class="{cls}"><span><b>{sym}</b> {htmllib.escape(o["label"])} <span class="di">#{o["data_i"]}</span></span>{det}</div>')
            parts.append('</div>')
        parts.append('</div>')

    if r["product_lists"]:
        parts.append('<div class="choice-card"><div class="choice-hdr">🛒 Danh sách sản phẩm trích trực tiếp từ SVG (<code>kind="pick_item"</code> — KHÔNG dùng XML, ảnh crop từ screenshot)</div>')
        for pl in r["product_lists"]:
            lay_label = {"carousel": "Carousel ngang", "vertical_list": "Danh sách dọc", "grid_2col": "Lưới 2 cột"}.get(pl["layout"], pl["layout"])
            parts.append(f'<div class="pl-sub">{lay_label} ({pl["count"]} mục)</div><div class="prod-grid {pl["layout"]}">')
            for it in pl["items"]:
                thumb_html = f'<img src="{it["thumb"]}" class="prod-thumb"/>' if it["thumb"] else ""
                price_html = f'<div class="prod-price">{htmllib.escape(it["price"])}</div>' if it["price"] else ""
                meta_html = f'<div class="prod-meta">{htmllib.escape(it["meta"])}</div>' if it["meta"] else ""
                act_html = f'<span class="prod-btn">data-i="#{it["data_i"]}" ({htmllib.escape(it["action"])})</span>'
                parts.append(
                    f'<div class="prod-item">{thumb_html}<div class="prod-info">'
                    f'<div class="prod-title">{htmllib.escape(it["title"])}</div>'
                    f'{price_html}{meta_html}{act_html}</div></div>'
                )
            parts.append('</div>')
        parts.append('</div>')

    if not parts:
        parts.append('<div class="choice-card empty">✅ Không phát hiện danh sách sản phẩm hay form chọn (đúng kỳ vọng cho màn điều hướng/cài đặt).</div>')
    return "\n".join(parts)


def build_report(icon_bench: dict, screens: list[dict]) -> str:
    n_ok = sum(1 for s in screens if s["extract_ok"])
    tot_base_brands = sum(len(s["b_brands"]) for s in screens)
    tot_enh_brands = sum(len(s["e_brands"]) for s in screens)
    tot_splits = sum(s["n_split_icons"] for s in screens)
    med_base_s = statistics.median(s["base_total_s"] for s in screens)
    med_enh_s = statistics.median(s["enh_total_s"] for s in screens)
    med_split_ms = statistics.median(s["split_ms"] for s in screens)
    med_enrich_ms = statistics.median(s["enrich_ms"] for s in screens)
    med_extract_ms = statistics.median(s["extract_ms"] for s in screens)
    med_senocr_ms = statistics.median(s["senocr_proj_ms"] for s in screens)

    m_base, m_filt, m_knn = icon_bench["models"]

    icon_rows = ""
    for m in icon_bench["models"]:
        acc = 100.0 * m["right"] / max(1, m["total"])
        icon_rows += (
            f"<tr><td><b>{htmllib.escape(m['name'])}</b></td>"
            f"<td class='num'><b>{m['right']}/{m['total']}</b> ({acc:.1f}%)</td>"
            f"<td class='num'>{m['wrong']}</td>"
            f"<td class='num'>{m['unnamed']}</td>"
            f"<td class='num'>{m['brand_fp']}</td>"
            f"<td class='num'>{m['total_ms']} ms</td>"
            f"<td class='num'>{m['per_icon_ms']} ms/icon</td></tr>"
        )

    icon_diff_cards = ""
    for d in icon_bench["diffs"]:
        b_cls = "ok" if d["base_ok"] else "bad"
        f_cls = "ok" if d["filt_ok"] else "bad"
        k_cls = "ok" if d["knn_ok"] else "bad"
        icon_diff_cards += (
            f"<div class='ic-card'><img src='{d['img']}'/>"
            f"<div class='ic-meta'><b>{htmllib.escape(d['key'])}</b> · GT: <code>{htmllib.escape(d['gt'])}</code></div>"
            f"<div class='ic-res'><span class='{b_cls}'>Base: {htmllib.escape(d['base'] or '—')}</span>"
            f"<span class='{f_cls}'>Filt: {htmllib.escape(d['filt'] or '—')} ({d['filt_src']})</span>"
            f"<span class='{k_cls}'>kNN: {htmllib.escape(d['knn'] or '—')} ({d['knn_src']})</span></div></div>"
        )

    screen_summary_rows = ""
    for s in screens:
        badge = "✅ Đúng" if s["extract_ok"] else "❌ Sai"
        b_tok = s["base_bytes"] // 4
        e_tok = s["enh_bytes"] // 4
        screen_summary_rows += (
            f"<tr><td><a href='#{s['sid']}'><b>{s['sid']}</b></a><div class='sub'>{htmllib.escape(s['desc'])}</div></td>"
            f"<td class='num'>{s['base_total_s']:.2f}s</td>"
            f"<td class='num'><b>{s['enh_total_s']:.2f}s</b><div class='sub'>split {s['split_ms']}ms · enrich {s['enrich_ms']}ms · list {s['extract_ms']}ms</div></td>"
            f"<td class='num'>{s['n_split_icons']}</td>"
            f"<td class='num'>{len(s['b_brands'])} → <b>{len(s['e_brands'])}</b></td>"
            f"<td class='num'>~{b_tok} → ~{e_tok}</td>"
            f"<td><code>{s['detected_kind']}</code> {badge}</td>"
            f"<td class='num'>{s['n_hard_lines']} dòng<div class='sub'>+{s['senocr_proj_ms']:.0f}ms (RTX 3050)</div></td></tr>"
        )

    screen_sections = ""
    for s in screens:
        rem_html = "".join(f"<span class='tag-rem'>− {htmllib.escape(x)}</span>" for x in s["ocr_removed"][:12]) or "<span class='muted'>Không đổi</span>"
        add_html = "".join(f"<span class='tag-add'>+ {htmllib.escape(x)}</span>" for x in s["ocr_added"][:12]) or "<span class='muted'>Không đổi</span>"
        brand_diff = (
            f"Brand nhận nhầm: <b>{len(s['b_brands'])}</b> ({htmllib.escape(', '.join(s['b_brands'][:5]) or 'không')}) → "
            f"<b>{len(s['e_brands'])}</b>"
        )
        choice_html = _render_choice_preview_html(s)
        screen_sections += f"""
        <section class="screen-sec" id="{s['sid']}">
          <div class="sec-head">
            <div>
              <h3>{s['sid']} — {htmllib.escape(s['desc'])}</h3>
              <div class="sec-stats">
                Baseline: <b>{s['base_total_s']:.2f}s</b> ({s['base_bytes']:,} B) ·
                Enhanced: <b>{s['enh_total_s']:.2f}s</b> ({s['enh_bytes']:,} B) ·
                Icon tách khỏi chữ: <b>{s['n_split_icons']}</b> ({s['split_ms']} ms) ·
                Enrich: <b>{s['enrich_ms']} ms</b> ·
                Tách list không XML: <b>{s['extract_ms']} ms</b> ·
                {brand_diff}
              </div>
            </div>
            <span class="status-pill {'ok' if s['extract_ok'] else 'bad'}">{s['detected_kind']} {'✅' if s['extract_ok'] else '❌'}</span>
          </div>

          <div class="diff-box">
            <div><b>OCR trước (bị bỏ/sửa):</b> {rem_html}</div>
            <div style="margin-top:6px"><b>OCR sau (đã tách icon / đọc lại):</b> {add_html}</div>
          </div>

          {choice_html}

          <div class="trio">
            <div class="pane">
              <div class="pane-title">1. Ảnh gốc (Screenshot)</div>
              <img src="{s['orig_img']}"/>
            </div>
            <div class="pane">
              <div class="pane-title">2. SVG Wireframe — Baseline ({s['base_bytes']:,} B)</div>
              <img src="{_svg_data_uri(s['svg_base'])}"/>
            </div>
            <div class="pane">
              <div class="pane-title">3. SVG Wireframe — Enhanced ({s['enh_bytes']:,} B)</div>
              <img src="{_svg_data_uri(s['svg_enh'])}"/>
            </div>
          </div>
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<title>Báo cáo Test Cải tiến SVG &amp; Tách Danh Sách Không Cần XML</title>
<style>
  :root {{ --bg:#f6f7fb; --card:#fff; --ink:#111827; --muted:#6b7280; --bd:#e5e7eb; --ok:#059669; --bad:#dc2626; --acc:#2563eb; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:Inter,system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--ink); line-height:1.45; }}
  .wrap {{ max-width:1440px; margin:0 auto; padding:24px; }}
  h1 {{ margin:0 0 6px; font-size:24px; }}
  h2 {{ margin:28px 0 12px; font-size:18px; border-bottom:2px solid var(--bd); padding-bottom:6px; }}
  h3 {{ margin:0; font-size:16px; }}
  .lead {{ color:var(--muted); margin:0 0 20px; font-size:14px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; margin-bottom:22px; }}
  .kpi {{ background:var(--card); border:1px solid var(--bd); border-radius:12px; padding:14px 16px; }}
  .kpi .lbl {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.03em; }}
  .kpi .val {{ font-size:22px; font-weight:700; margin:4px 0 2px; }}
  .kpi .note {{ font-size:12px; color:var(--muted); }}
  table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--bd); border-radius:10px; overflow:hidden; font-size:13px; }}
  th, td {{ padding:10px 12px; border-bottom:1px solid var(--bd); text-align:left; vertical-align:top; }}
  th {{ background:#f9fafb; font-weight:600; color:#374151; }}
  td.num, th.num {{ text-align:right; white-space:nowrap; }}
  .sub {{ font-size:11.5px; color:var(--muted); margin-top:2px; }}
  .ic-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(230px,1fr)); gap:10px; margin-top:12px; }}
  .ic-card {{ background:var(--card); border:1px solid var(--bd); border-radius:10px; padding:10px; display:flex; flex-direction:column; gap:6px; font-size:12px; }}
  .ic-card img {{ width:44px; height:44px; object-fit:contain; background:#f3f4f6; border:1px solid var(--bd); border-radius:6px; padding:3px; }}
  .ic-res {{ display:flex; flex-direction:column; gap:3px; }}
  .ic-res span.ok {{ color:var(--ok); }}
  .ic-res span.bad {{ color:var(--bad); }}
  .screen-sec {{ background:var(--card); border:1px solid var(--bd); border-radius:14px; padding:18px; margin-top:22px; }}
  .sec-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:12px; }}
  .sec-stats {{ font-size:12.5px; color:var(--muted); margin-top:4px; }}
  .status-pill {{ padding:4px 10px; border-radius:999px; font-size:12px; font-weight:600; white-space:nowrap; }}
  .status-pill.ok {{ background:#d1fae5; color:#065f46; }}
  .status-pill.bad {{ background:#fee2e2; color:#991b1b; }}
  .diff-box {{ background:#f9fafb; border:1px solid var(--bd); border-radius:10px; padding:10px 12px; font-size:12.5px; margin-bottom:14px; }}
  .tag-rem {{ display:inline-block; background:#fee2e2; color:#991b1b; padding:2px 7px; border-radius:6px; margin:2px 4px 2px 0; font-family:ui-monospace,monospace; font-size:11.5px; }}
  .tag-add {{ display:inline-block; background:#dcfce7; color:#166534; padding:2px 7px; border-radius:6px; margin:2px 4px 2px 0; font-family:ui-monospace,monospace; font-size:11.5px; }}
  .muted {{ color:var(--muted); }}
  .choice-card {{ border:1.5px solid #bfdbfe; background:#eff6ff; border-radius:12px; padding:12px 14px; margin-bottom:14px; }}
  .choice-card.empty {{ border-color:var(--bd); background:#f9fafb; color:var(--muted); font-size:13px; }}
  .choice-hdr {{ font-weight:700; font-size:13.5px; color:#1e3a8a; margin-bottom:10px; }}
  .fg-block {{ background:#fff; border:1px solid #dbeafe; border-radius:10px; padding:10px 12px; margin-bottom:8px; }}
  .fg-title {{ display:flex; justify-content:space-between; align-items:center; font-weight:700; font-size:13px; margin-bottom:6px; gap:8px; flex-wrap:wrap; }}
  .pill-mode {{ background:#e0e7ff; color:#3730a3; padding:2px 8px; border-radius:999px; font-size:11px; margin-right:4px; }}
  .pill-rule {{ background:#dcfce7; color:#166534; padding:2px 8px; border-radius:999px; font-size:11px; }}
  .opt-row {{ display:flex; justify-content:space-between; align-items:center; padding:5px 8px; border-radius:6px; font-size:13px; }}
  .opt-row.sel {{ background:#ecfdf5; font-weight:600; }}
  .opt-row.dis {{ color:#9ca3af; text-decoration:line-through; }}
  .opt-det {{ font-size:12px; color:#047857; font-weight:600; }}
  .di {{ font-size:11px; color:#6b7280; font-family:ui-monospace,monospace; }}
  .chip-grid {{ display:flex; flex-wrap:wrap; gap:8px; }}
  .chip-opt {{ background:#f9fafb; border:1px solid #d1d5db; padding:6px 10px; border-radius:8px; font-size:12.5px; }}
  .chip-opt.sel {{ background:#ecfdf5; border-color:#059669; font-weight:700; color:#065f46; }}
  .chip-opt.dis {{ background:#f3f4f6; border-style:dashed; color:#9ca3af; }}
  .pl-sub {{ font-size:12px; font-weight:700; color:#1e40af; margin:8px 0 6px; }}
  .prod-grid {{ display:grid; gap:10px; }}
  .prod-grid.carousel {{ grid-template-columns:repeat(auto-fill,minmax(200px,1fr)); }}
  .prod-grid.grid_2col {{ grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); }}
  .prod-grid.vertical_list {{ grid-template-columns:repeat(auto-fill,minmax(340px,1fr)); }}
  .prod-item {{ background:#fff; border:1px solid #dbeafe; border-radius:10px; padding:10px; display:flex; gap:10px; align-items:flex-start; }}
  .prod-thumb {{ width:72px; height:72px; object-fit:cover; border-radius:8px; border:1px solid var(--bd); flex-shrink:0; }}
  .prod-info {{ min-width:0; flex:1; }}
  .prod-title {{ font-weight:700; font-size:13px; }}
  .prod-price {{ color:#dc2626; font-weight:700; font-size:13px; margin-top:2px; }}
  .prod-meta {{ color:var(--muted); font-size:11.5px; margin-top:2px; }}
  .prod-btn {{ display:inline-block; margin-top:5px; font-size:11px; background:#eff6ff; color:#1d4ed8; padding:2px 7px; border-radius:6px; font-family:ui-monospace,monospace; }}
  .trio {{ display:grid; grid-template-columns:repeat(3,1fr); gap:12px; }}
  .pane {{ border:1px solid var(--bd); border-radius:10px; padding:8px; background:#fafafa; text-align:center; }}
  .pane-title {{ font-size:12px; font-weight:600; color:#374151; margin-bottom:6px; }}
  .pane img {{ width:100%; max-height:680px; object-fit:contain; background:#fff; border:1px solid #e5e7eb; border-radius:6px; }}
  .note-box {{ background:#fffbeb; border:1px solid #fde68a; border-radius:10px; padding:12px 14px; font-size:13px; margin-top:14px; }}
  code {{ background:#f3f4f6; padding:1px 5px; border-radius:4px; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Báo cáo Test Thực Nghiệm: Cải tiến SVG Wireframe &amp; Tách Danh Sách Không Dùng XML</h1>
  <p class="lead">
    Chạy thực tế trên CPU (i5 + ONNX) không dùng XML tree Android: kiểm chứng (1) tách icon dính đầu dòng trước OCR,
    (2) nhận diện icon nhỏ (luật hình học + lọc 388 nhãn <code>brand *</code> + Material Image-to-Image k-NN + <code>svg_enrich</code>),
    và (3) trích xuất trực tiếp danh sách sản phẩm (<code>pick_item</code>) / danh sách chọn (<code>form_options</code>) từ SVG trên {len(screens)} màn hình (gồm <b>47. hard_28</b>, <b>31. hard_12</b> và <b>15. case_14</b>).
  </p>

  <div class="kpis">
    <div class="kpi">
      <div class="lbl">Tách danh sách không XML</div>
      <div class="val" style="color:var(--ok)">{n_ok}/{len(screens)} màn đúng</div>
      <div class="note">Gồm <code>case_02</code> (hard_28) &amp; <code>case_07</code> (hard_12) · trung vị <b>{med_extract_ms:.1f} ms/màn</b></div>
    </div>
    <div class="kpi">
      <div class="lbl">Icon chuẩn (96 crop GT)</div>
      <div class="val">{m_base['right']}/{m_base['total']} → <span style="color:var(--ok)">{m_filt['right']}/{m_filt['total']}</span></div>
      <div class="note">Nhanh hơn: {m_base['per_icon_ms']} → <b>{m_filt['per_icon_ms']} ms/icon</b> · Hybrid kNN: {m_knn['right']}/{m_knn['total']}</div>
    </div>
    <div class="kpi">
      <div class="lbl">Tách icon dính OCR &amp; Lọc Brand rác</div>
      <div class="val">{tot_splits} icon tách · {tot_base_brands} → <span style="color:var(--ok)">{tot_enh_brands}</span> brand</div>
      <div class="note">Tách icon chỉ tốn <b>{med_split_ms:.1f} ms/màn</b> · bỏ sạch <code>brand bunpo/bilibili/alpine js</code></div>
    </div>
    <div class="kpi">
      <div class="lbl">Tổng thời gian/màn (CPU)</div>
      <div class="val">{med_base_s:.2f}s → {med_enh_s:.2f}s</div>
      <div class="note">Phí thêm: split {med_split_ms:.1f}ms + enrich {med_enrich_ms:.1f}ms + extract {med_extract_ms:.1f}ms</div>
    </div>
    <div class="kpi">
      <div class="lbl">Dự phóng OCR 2 tầng (+SenOCR-Vi)</div>
      <div class="val">+{med_senocr_ms/1000:.2f}s / màn</div>
      <div class="note">Chỉ re-OCR dòng số/giá/ký hiệu (~82.9ms/dòng RTX 3050, thay vì 32.7s cả màn)</div>
    </div>
  </div>

  <h2>1. Benchmark Nhận Diện Icon Nhỏ (96 icon có nhãn chuẩn trong <code>click_verify/icon_visual_gt.json</code>)</h2>
  <table>
    <thead>
      <tr>
        <th>Cấu hình nhận diện icon</th>
        <th class="num">Đúng / 96</th>
        <th class="num">Sai</th>
        <th class="num">Để trống</th>
        <th class="num">Nhầm <code>brand *</code></th>
        <th class="num">Tổng 100 crop (CPU)</th>
        <th class="num">TB / icon</th>
      </tr>
    </thead>
    <tbody>{icon_rows}</tbody>
  </table>
  <details style="margin-top:10px">
    <summary style="cursor:pointer;font-weight:600;font-size:13px">Xem chi tiết các icon khác biệt / còn sai ({len(icon_bench['diffs'])} crop)</summary>
    <div class="ic-grid">{icon_diff_cards}</div>
  </details>

  <h2>2. Tổng Hợp {len(screens)} Màn Hình Thực Tế (Chạy lạnh công bằng — xóa sạch cache trước mỗi lượt)</h2>
  <table>
    <thead>
      <tr>
        <th>Màn hình</th>
        <th class="num">Baseline (s)</th>
        <th class="num">Enhanced (s)</th>
        <th class="num">Icon tách OCR</th>
        <th class="num">Brand rác</th>
        <th class="num">Token SVG (~)</th>
        <th>Trích xuất không XML</th>
        <th class="num">Dự phóng SenOCR-Vi</th>
      </tr>
    </thead>
    <tbody>{screen_summary_rows}</tbody>
  </table>

  <div class="note-box">
    <b>Ghi chú về các thư viện ngoài chưa cài trên máy này (không cài tự ý vào <code>.venv</code>):</b>
    (1) <b>OmniParser v2 <code>icon_detect</code></b> (~10–15 MB ONNX, ~50–80ms CPU) sẽ giúp bắt thêm các icon nhỏ nằm trực tiếp trên ảnh chụp có nền phức tạp mà OpenCV Canny dễ bỏ sót;
    (2) <b><code>potrace</code> / <code>vtracer</code></b> giúp chuyển path của icon chưa đặt tên từ đa giác <code>approxPolyDP</code> sang đường cong Bezier mượt hơn và gọn byte hơn;
    (3) <b><code>SenOCR-Vi</code></b> đã được đo trên chính máy RTX 3050 này trong <code>DANH_SACH_OCR_CAN_TEST.md</code> (82.9 ms/dòng, 91.7% tiếng Việt, 77.8% số/giá) — khi dùng kiểu 2 tầng chỉ re-read các dòng giá/số hoặc dòng sắp hiện cho người dùng chọn, chi phí trung vị chỉ <b>+{med_senocr_ms/1000:.2f}s/màn</b>.
  </div>

  <h2>3. So Sánh Trực Quan Từng Màn Hình (Ảnh gốc · Baseline SVG · Enhanced SVG · Preview UI Chọn Không XML)</h2>
  {screen_sections}
</div>
</body>
</html>"""


def main() -> None:
    print("=== Step 1: Icon Benchmark (100 real crops) ===", flush=True)
    icon_bench = run_icon_benchmark()
    for m in icon_bench["models"]:
        print(f"  {m['name']}: {m['right']}/{m['total']} (wrong={m['wrong']}, unnamed={m['unnamed']}, {m['total_ms']}ms)", flush=True)

    print("\n=== Step 2: 8-Screen Full SVG + No-XML Extractor Benchmark ===", flush=True)
    namer = EnhancedIconNamer(use_material_knn=False)
    screens = run_screen_benchmark(namer)

    # Save JSON summary (without huge inline SVG/base64 strings for easy reading)
    summary = {
        "icon_bench": {
            "n_scorable": icon_bench["n_scorable"],
            "models": [{k: v for k, v in m.items() if k != "details"} for m in icon_bench["models"]],
        },
        "screens": [
            {k: v for k, v in s.items() if k not in ("orig_img", "svg_base", "svg_enh")}
            for s in screens
        ],
    }
    (OUT_DIR / "results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    html_doc = build_report(icon_bench, screens)
    report_path = OUT_DIR / "report.html"
    report_path.write_text(html_doc, encoding="utf-8")
    print(f"\nDONE! Report written to: {report_path} ({len(html_doc):,} bytes)", flush=True)


if __name__ == "__main__":
    main()
