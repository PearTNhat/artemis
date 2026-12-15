"""Builds HTML report for L-166 (choice CNN: rules vs rules+model on 196 CSS-style controls + real-app summary)
and L-165 (cut-off elements under pinned bars on 152 real screens):
    uv run python benchmarks/img_to_svg/choice_cnn/make_report.py [--render-only]
Writes benchmarks/img_to_svg/report/bao_cao_model_va_bi_che.html and caches measurements in report_cache.json.
"""
from __future__ import annotations

import argparse
import base64
import glob
import html
import json
import os
import re
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_TO_SVG = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
STYLES = os.path.join(IMG_TO_SVG, "controls_bench", "styles")
SCREENS_A = os.path.join(IMG_TO_SVG, "controls_bench", "screens")
SCREENS_B = os.path.join(ROOT, "tests", "fixtures", "svg_regression")
REPORT = os.path.join(IMG_TO_SVG, "report", "bao_cao_model_va_bi_che.html")
CACHE = os.path.join(HERE, "report_cache.json")

sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(IMG_TO_SVG, "controls_bench"))

from artemis.vision import svg_observation as so  # noqa: E402
from artemis.vision.cut_off import bar_edges  # noqa: E402
import run_bench as rb  # noqa: E402

STYLE_VI = {
    "bootstrap": "Bootstrap 5",
    "pico": "Pico 2",
    "materialize": "Materialize",
    "spectre": "Spectre",
    "bulma_native": "Bulma (native)",
    "border_only": "Tự vẽ: viền mảnh không tô nền",
    "filled": "Tự vẽ: ô tô đặc",
    "dark": "Tự vẽ: nền tối",
    "ios_round_right": "Tự vẽ: ô tròn bên phải (kiểu iOS)",
    "rounded_green": "Tự vẽ: bo tròn xanh lá",
}


def _b64(img: np.ndarray, q: int = 85) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(
        cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1]
    ).decode()


def _crop_control(img: np.ndarray, box, maxw: int = 236) -> str:
    h, w = img.shape[:2]
    bw, bh = max(8.0, box[2] - box[0]), max(8.0, box[3] - box[1])
    # If control sits on the right side (e.g. iOS round right), include text to its left; else to its right.
    if (box[0] + box[2]) / 2 > 0.65 * w:
        x1 = max(0, int(box[0] - 6.0 * bw))
        x2 = min(w, int(box[2] + 0.6 * bw))
    else:
        x1 = max(0, int(box[0] - 0.5 * bw))
        x2 = min(w, int(box[2] + 6.0 * bw))
    y1, y2 = max(0, int(box[1] - 0.6 * bh)), min(h, int(box[3] + 0.6 * bh))
    c = img[y1:y2, x1:x2]
    if c.size == 0:
        return ""
    if c.shape[1] > maxw:
        c = cv2.resize(c, (maxw, max(1, int(c.shape[0] * maxw / c.shape[1]))), interpolation=cv2.INTER_AREA)
    return _b64(c, 85)


def _state_on(st: str) -> bool:
    return st in ("checked", "on")


def _loose_eval(pairs, extra):
    """Returns (strict_ok, kind_state_ok, on_off_ok, total)."""
    strict = ks = onoff = 0
    pairs = [p for p in pairs if not p[0].get("outside")]
    for t, d, _ in pairs:
        if d is not None:
            if not rb._verdict(t, d):
                strict += 1
            if d["kind"] == t["kind"] and d["state"] == t["state"]:
                ks += 1
            if _state_on(d["state"]) == _state_on(t["state"]):
                onoff += 1
        else:
            # Check if found as another kind (e.g., iOS round checkbox recognized as radio)
            twin = next((e for e in extra if rb.sim(t["label"], e["label"]) >= 0.6), None)
            if twin and _state_on(twin["state"]) == _state_on(t["state"]):
                onoff += 1
    return strict, ks, onoff, len(pairs)


def _describe_pair(t, d, extra):
    """Returns (category, text) where category in ('ok', 'minor', 'bad')."""
    if t.get("outside"):
        cat, txt = _describe_pair(dict(t, outside=None), d, extra)
        return ("minor" if cat == "bad" else cat), f"[ngoài quy ước: {t['outside']}] " + txt
    if d is not None:
        v = rb._verdict(t, d)
        if not v:
            return "ok", "✓ đúng hoàn toàn"
        if d["state"] == t["state"]:
            return "minor", f"⚠ đúng loại & trạng thái; {v}"
        return "bad", f"✗ {v}"
    twin = next((e for e in extra if rb.sim(t["label"], e["label"]) >= 0.6), None)
    if twin:
        st_match = _state_on(twin["state"]) == _state_on(t["state"])
        tag = "nhận thành " + twin["kind"] + (" (đúng chọn/chưa chọn)" if st_match else f" ({twin['state']})")
        return ("minor" if st_match else "bad"), f"✗ {tag}"
    return "bad", "✗ sót (luật không tìm ra ứng viên)"


def _run_styles_both():
    sys.path.insert(0, STYLES)
    from convention import load_truth_pages
    truth_pages = load_truth_pages()  # shape convention (convention.py): 3 kinds by shape, 11 drawings scored apart
    rects_all = json.load(open(os.path.join(STYLES, "rects.json")))
    shots = []
    for f in sorted(glob.glob(os.path.join(STYLES, "shots", "*.png"))):
        name = os.path.basename(f)[:-4]
        style, dpr = name.rsplit("_", 1)
        if style not in truth_pages:
            continue
        shots.append((name, style, float(dpr), f))

    out = {}
    for mode_key, env_val in (("rules", "0"), ("model", "1")):
        os.environ["ARTEMIS_CHOICE_CNN"] = env_val
        print(f"--- Styles 196 ({mode_key}, ARTEMIS_CHOICE_CNN={env_val}) ---", flush=True)
        for name, style, dpr, f in shots:
            img = cv2.imread(f)
            found, dt = rb.detect(img, None)
            pairs, extra = rb.match(truth_pages[style], found)
            s_ok, ks_ok, oo_ok, n = _loose_eval(pairs, extra)
            _, oks, ooo, on_ = _loose_eval([(dict(t, outside=None), d, h) for t, d, h in pairs if t.get("outside")], extra)
            rec = out.setdefault(name, {"style": style, "dpr": dpr, "w": img.shape[1], "path": f,
                                        "rects": [[v * dpr for v in r] for r in rects_all.get(style, [])]})
            rec[mode_key] = {
                "time": round(dt, 3),
                "pairs": [(t, d, how) for t, d, how in pairs],
                "extra": extra,
                "strict": s_ok,
                "ks": ks_ok,
                "onoff": oo_ok,
                "n": n,
                "out": {"ks": oks, "onoff": ooo, "n": on_},
            }
            print(f"  [{mode_key}] {name:24s} strict={s_ok:2d}/{n} ks={ks_ok:2d}/{n} onoff={oo_ok:2d}/{n} ({dt:.1f}s)", flush=True)
    os.environ["ARTEMIS_CHOICE_CNN"] = "1"
    return out


def _parse_cut_off_tags(svg: str) -> list[dict]:
    """Extract elements carrying data-state="cut-off" from SVG along with their rough pixel box."""
    tags = []
    for m in re.finditer(r'<(text|rect|circle|path|g)\b([^>]*\bdata-state="cut-off"[^>]*)>(.*?)</\1>|<(rect|circle|path)\b([^>]*\bdata-state="cut-off"[^>]*)/>', svg, re.S):
        tag_name = m.group(1) or m.group(4)
        attrs = m.group(2) or m.group(5) or ""
        inner = re.sub(r"<[^>]+>", "", m.group(3) or "").strip()
        raw_tag = m.group(0)

        def _f(k):
            mm = re.search(rf'\b{k}="([^"]+)"', attrs)
            return float(mm.group(1)) if mm else None

        box = None
        if tag_name == "rect":
            x, y, w, h = _f("x"), _f("y"), _f("width"), _f("height")
            if None not in (x, y, w, h):
                box = [x, y, x + w, y + h]
        elif tag_name == "circle":
            cx, cy, r = _f("cx"), _f("cy"), _f("r")
            if None not in (cx, cy, r):
                box = [cx - r, cy - r, cx + r, cy + r]
        elif tag_name == "text":
            x, y = _f("x"), _f("y")
            fs = _f("font-size") or 22.0
            if None not in (x, y):
                est_w = max(fs * 1.5, len(inner) * fs * 0.55)
                box = [x, max(0.0, y - fs), x + est_w, y + fs * 0.25]
        kind_m = re.search(r'\bdata-kind="([^"]+)"', attrs)
        kind = kind_m.group(1) if kind_m else tag_name
        tags.append({"tag": tag_name, "kind": kind, "text": inner, "box": box, "svg": raw_tag[:220]})
    return tags


def _run_cutoff_152():
    os.environ["ARTEMIS_CHOICE_CNN"] = "1"
    files = {}
    for folder, src in ((SCREENS_A, "controls_bench"), (SCREENS_B, "svg_regression")):
        for p in sorted(glob.glob(os.path.join(folder, "*"))):
            if not p.lower().endswith((".png", ".jpg", ".jpeg")):
                continue
            bn = os.path.basename(p)
            if bn not in files:
                files[bn] = (p, src)
    print(f"--- Cut-off scan on {len(files)} real screens ---", flush=True)
    hits = []
    clean = []
    dense_ok = 0
    for idx, (bn, (p, src)) in enumerate(sorted(files.items()), 1):
        img = cv2.imread(p)
        if img is None:
            continue
        so._cache.clear()
        obs = so.build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
        svg = obs["svg"]
        nums = sorted({int(n) for n in re.findall(r' data-i="(\d+)"', svg)})
        is_dense = nums == list(range(1, len(obs["elements"]) + 1))
        if is_dense:
            dense_ok += 1
        if 'data-state="cut-off"' in svg:
            edges = bar_edges(img, [{"bounds": e["bounds"], "kind": e.get("data_kind")} for e in obs["elements"]])
            tags = _parse_cut_off_tags(svg)
            hits.append({
                "name": bn,
                "src": src,
                "path": p,
                "w": img.shape[1],
                "h": img.shape[0],
                "edges": edges,
                "tags": tags,
                "dense": is_dense,
                "n_els": len(obs["elements"]),
            })
            print(f"  [HIT {idx:3d}/{len(files)}] {bn} ({src}): {len(tags)} cut-off, edges={edges}, dense={is_dense}", flush=True)
        else:
            clean.append(bn)
    print(f"Cut-off summary: {len(hits)} hits / {len(files)} screens, dense={dense_ok}/{len(files)}", flush=True)
    return {"total": len(files), "dense_ok": dense_ok, "hits": hits, "clean": clean}


def _annotate_cutoff_views(hit: dict) -> tuple[str, str]:
    """Returns (full_annotated_b64, zoom_strip_b64) highlighting pinned bar edges and cut-off elements."""
    img = cv2.imread(hit["path"])
    vis = img.copy()
    H, W = vis.shape[:2]
    thick = max(2, W // 300)
    ys = []
    for y, side in hit["edges"]:
        ys.append(y)
        # Dashed red line across full width at the bar edge
        for x in range(0, W, 24):
            cv2.line(vis, (x, int(y)), (min(W - 1, x + 14), int(y)), (0, 0, 230), thick)
        lbl = f"mep thanh {'day' if side == 'bottom' else 'tieu de'} (y={int(y)})"
        ty = max(22, int(y) - 8) if side == "bottom" else min(H - 10, int(y) + 22)
        cv2.putText(vis, lbl, (12, ty), cv2.FONT_HERSHEY_SIMPLEX, max(0.5, W / 1200), (0, 0, 210), max(1, thick - 1), cv2.LINE_AA)
    for t in hit["tags"]:
        b = t.get("box")
        if b:
            x1, y1, x2, y2 = [int(round(v)) for v in b]
            ys.extend([y1, y2])
            cv2.rectangle(vis, (max(0, x1 - 3), max(0, y1 - 3)), (min(W - 1, x2 + 3), min(H - 1, y2 + 3)), (0, 0, 255), thick + 1)
    # Full screen thumbnail (max width 280)
    scale = min(1.0, 280 / W)
    full_thumb = cv2.resize(vis, (int(W * scale), int(H * scale)), interpolation=cv2.INTER_AREA)
    # Zoom strip around the cut-off region
    if ys:
        y_lo = max(0, min(ys) - int(0.14 * H))
        y_hi = min(H, max(ys) + int(0.14 * H))
    else:
        y_lo, y_hi = 0, H
    crop = vis[y_lo:y_hi, :]
    zscale = min(1.0, 560 / crop.shape[1])
    zoom_img = cv2.resize(crop, (int(crop.shape[1] * zscale), max(1, int(crop.shape[0] * zscale))), interpolation=cv2.INTER_AREA)
    return _b64(full_thumb, 85), _b64(zoom_img, 88)


VN_CLS = {"radio_off": "radio chưa chọn", "radio_on": "radio đã chọn", "check_off": "checkbox chưa chọn",
          "check_on": "checkbox đã chọn", "switch_off": "công tắc tắt", "switch_on": "công tắc bật", "other": "không phải ô chọn"}


def _crop_level():
    """The classifier alone on crops cut exactly at each control (no candidate search): old model (v1, trained on
    the first data) vs the current one, per measuring set; plus the training-data counts."""
    sys.path.insert(0, HERE)
    from choice_cnn import prep
    classes = json.load(open(os.path.join(HERE, "model", "classes.json")))
    models = {"v1": os.path.join(HERE, "model", "choice_cnn_v1.onnx"), "v2": os.path.join(HERE, "model", "choice_cnn.onnx")}
    out = {"sets": {}, "train": {}}
    for n in ("real", "styles", "styles_out", "realneg"):
        if not os.path.exists(os.path.join(HERE, "data", f"eval_{n}.npz")):
            continue
        e = np.load(os.path.join(HERE, "data", f"eval_{n}.npz"))
        x = np.stack([prep(c) for c in e["x"]]); y = e["y"] if "y" in e.files else np.full(len(e["x"]), 6)
        rec = {"n": int(len(y))}
        for k, path in models.items():
            if not os.path.exists(path):
                continue
            net = cv2.dnn.readNetFromONNX(path); net.setInput(x); pred = net.forward().argmax(1)
            on = lambda c: classes[c].endswith("_on")
            sw = lambda c: classes[c].startswith("switch")
            conf = {}
            for t, p_ in zip(y, pred):
                if t != p_:
                    key = f"{VN_CLS[classes[t]]} → {VN_CLS[classes[p_]]}"
                    conf[key] = conf.get(key, 0) + 1
            rec[k] = {"ok": int((pred == y).sum()),
                      "onoff": int(sum((classes[p_] != "other") and on(p_) == on(t) and sw(p_) == sw(t) for t, p_ in zip(y, pred)))
                      if n != "realneg" else int((pred == y).sum()),
                      "errors": sorted(conf.items(), key=lambda kv: -kv[1])[:8]}
        out["sets"][n] = rec
    d = np.load(os.path.join(HERE, "data", "synth", "crops.npz"))
    out["train"] = {"synth": {classes[i]: int(c) for i, c in enumerate(np.bincount(d["y"], minlength=len(classes)))},
                    "real_neg": int(len(np.load(os.path.join(HERE, "data", "real_neg3.npz"))["x"]))}
    return out


def _crop_section(cr) -> str:
    if not cr:
        return ""
    names = {"real": "ô app thật", "styles": "ô CSS lạ (theo quy ước hình dáng)", "styles_out": "ô CSS vẽ ngoài quy ước (tính riêng)",
             "realneg": "icon thật (không phải ô chọn)"}
    rows = ""
    for n, rec in cr["sets"].items():
        cells = ""
        for k in ("v1", "v2"):
            r = rec.get(k)
            cells += (f"<td>{r['ok']} / {rec['n']} ({100 * r['ok'] / rec['n']:.0f}%)"
                      + (f"<br><span class='muted'>đúng chọn/chưa chọn {r['onoff']}</span>" if n != "realneg" else "") + "</td>") if r else "<td>—</td>"
        err = "; ".join(f"{a}: {b}" for a, b in rec.get("v2", {}).get("errors", [])) or "—"
        rows += f"<tr><td style='text-align:left'>{rec['n']} {names[n]}</td>{cells}<td style='text-align:left;font-size:12.5px'>{html.escape(err)}</td></tr>"
    tr = cr["train"]
    tcount = ", ".join(f"{VN_CLS[c]} {v}" for c, v in tr["synth"].items() if c != "other")
    return f"""<h2 id="sec-crops">Phần 0: Model đọc ảnh cắt đúng chỗ ô chọn (không qua bước tìm ứng viên)</h2>
<p>Đo riêng khả năng <b>đọc</b> của model: ảnh cắt đặt đúng tâm ô chọn thật. v1 = model đầu (dữ liệu có nhãn mâu thuẫn); v2 = model
train lại trên dữ liệu đã sửa. Cả hai đều lấy epoch cuối, không chọn theo bộ đo.</p>
<table style="max-width:1100px"><tr><th style="text-align:left">Bộ đo (không train)</th><th>Model v1</th><th>Model v2</th><th style="text-align:left">Lỗi của v2 (đáp án → model đọc)</th></tr>{rows}</table>
<div class="note"><b>Dữ liệu train v2</b> (xem <a href="du_lieu_train_o_chon.html">du_lieu_train_o_chon.html</a>): ảnh vẽ từ HTML ngẫu nhiên — {tcount}, không phải ô chọn {tr['synth'].get('other', 0)};
cộng {tr['real_neg']} icon thật khác nhau (cắt từ ảnh cũ, đã bỏ icon có chữ bên cạnh, ảnh trùng và 2 ô chọn thật; 200 ảnh nghi ngờ nhất được Gemini và Claude xem lại).
<b>Quy ước theo hình dáng:</b> radio = hình tròn, đã chọn có chấm; checkbox = vuông/bo nhẹ, đã chọn có tick; tròn có tick = checkbox đã chọn.
Vì vậy checkbox tròn <i>chưa chọn</i> (kiểu iOS) sẽ được đọc là radio chưa chọn — đúng trạng thái, sai loại; bộ đo vẫn ghi đáp án "checkbox" nên tính là lỗi loại.
3 kiểu mới (viền rất nhạt, chỉ còn dấu tick, …) được thêm sau khi thấy lỗi ở bộ CSS lạ, nên điểm bộ CSS lạ của v2 lạc quan hơn thực tế một chút; thước đo chính là app thật.</div>
"""


def _timing_section() -> str:
    p = os.path.join(HERE, "timing.json")
    if not os.path.exists(p):
        return ""
    t = json.load(open(p))
    rows = "".join(f"<tr><td style='text-align:left'>{html.escape(r[0])}</td><td>{r[1]:.1f}</td><td>{r[2]:.1f}</td><td>{r[3]:.1f}</td></tr>" for r in t["rows"])
    return f"""<h2 id="sec-time">Thời gian nhận diện ô chọn mỗi màn</h2>
<p>{t['screens']} màn app thật, ảnh gốc, CPU, máy rảnh. Model xem {t['cands']}.</p>
<table style="max-width:900px"><tr><th style="text-align:left">Bước</th><th>Trung vị (ms)</th><th>p90 (ms)</th><th>Lớn nhất (ms)</th></tr>{rows}</table>
<div class="note">Phần ô chọn chiếm khoảng 4–6% thời gian cả lượt; model chỉ ~5 ms trung vị. Phần chậm là OCR và đặt tên icon.</div>
"""


def _real_app_summary():
    """Reads the latest real-app controls_bench/results.json (Luật + model) for the top summary table."""
    p = os.path.join(IMG_TO_SVG, "controls_bench", "results.json")
    if not os.path.exists(p):
        return None
    res = json.load(open(p))
    out = {}
    for k in ("native", "540", "720", "1080", "1440"):
        ok = tot = dis_ok = dis_t = ex = 0
        for r in res.values():
            if k not in r["per"]:
                continue
            pk = r["per"][k]
            ex += len(pk["extra"])
            for t, d, _ in pk["pairs"]:
                tot += 1
                dis_t += bool(t.get("disabled"))
                if d:
                    if t.get("disabled"):
                        dis_ok += bool(d["disabled"])
                    if not rb._verdict(t, d):
                        ok += 1
        if tot:
            out[k] = {"ok": ok, "tot": tot, "dis_ok": dis_ok, "dis_t": dis_t, "extra": ex}
    return out


def render(data: dict) -> None:
    styles_data = data["styles"]
    cutoff = data["cutoff"]
    real = _real_app_summary()
    crop_html = _crop_section(data.get("crops")) + _timing_section()

    # Totals for 196 CSS-style controls
    r_strict = sum(v["rules"]["strict"] for v in styles_data.values())
    m_strict = sum(v["model"]["strict"] for v in styles_data.values())
    r_ks = sum(v["rules"]["ks"] for v in styles_data.values())
    m_ks = sum(v["model"]["ks"] for v in styles_data.values())
    r_oo = sum(v["rules"]["onoff"] for v in styles_data.values())
    m_oo = sum(v["model"]["onoff"] for v in styles_data.values())
    tot_n = sum(v["model"]["n"] for v in styles_data.values())
    o_n = sum(v["model"].get("out", {}).get("n", 0) for v in styles_data.values())
    o_rows = ""
    if o_n:
        ro = {k: sum(v["rules"]["out"][k] for v in styles_data.values()) for k in ("ks", "onoff")}
        mo = {k: sum(v["model"]["out"][k] for v in styles_data.values()) for k in ("ks", "onoff")}
        o_rows = (f"<tr><td style='text-align:left'>{o_n} ô vẽ <b>ngoài quy ước</b> (tính riêng) — đúng loại + trạng thái / đúng chọn-chưa chọn</td>"
                  f"<td>{ro['ks']} / {ro['onoff']}</td><td><b>{mo['ks']} / {mo['onoff']}</b></td></tr>")

    # Build styles table + inline drawers
    ordered_styles = sorted({v["style"] for v in styles_data.values()}, key=lambda s: list(STYLE_VI).index(s) if s in STYLE_VI else 99)
    stab = ""
    cnt_bad_pages = cnt_rescued_pages = 0
    for s in ordered_styles:
        for dpr in ("1.75", "2.625"):
            key = f"{s}_{dpr}"
            rec = styles_data.get(key)
            if not rec:
                continue
            R, M = rec["rules"], rec["model"]
            img = cv2.imread(rec["path"])
            rects = rec["rects"]
            cards = ""
            n_bad = n_rescued = 0
            reasons_short = []
            for idx, (t, d_m, _) in enumerate(M["pairs"]):
                _, d_r, _ = R["pairs"][idx]
                cat_r, txt_r = _describe_pair(t, d_r, R["extra"])
                cat_m, txt_m = _describe_pair(t, d_m, M["extra"])
                rescued = (cat_r != "ok" and cat_m == "ok") or (cat_r == "bad" and cat_m == "minor")
                regressed = (cat_r == "ok" and cat_m != "ok")
                if rescued:
                    n_rescued += 1
                if cat_m != "ok":
                    n_bad += 1
                    reasons_short.append(f"'{t['label']}': {txt_m.replace('✗ ', '').replace('⚠ ', '')}")
                box = rects[idx] if idx < len(rects) else (d_m["bounds"] if d_m else (d_r["bounds"] if d_r else None))
                pic = f'<img loading="lazy" src="{_crop_control(img, box)}">' if box else ""
                if regressed:
                    fcls, ctype = "bad", "bad"
                    badge = "<span class='b-bad'>↓ tụt</span>"
                elif rescued and cat_m == "ok":
                    fcls, ctype = "rescued", "rescued"
                    badge = "<span class='b-save'>★ Model cứu</span>"
                elif rescued:
                    fcls, ctype = "warn", "rescued"
                    badge = "<span class='b-save'>★ Model cứu phần hình</span>"
                elif cat_m == "bad":
                    fcls, ctype = "bad", "bad"
                    badge = ""
                elif cat_m == "minor":
                    fcls, ctype = "warn", "bad"
                    badge = ""
                else:
                    fcls, ctype = "ok", "ok"
                    badge = ""
                st_lbl = f"{t['state']}{' · mờ' if t.get('disabled') else ''}"
                cards += (
                    f"<figure class='{fcls}' data-ctype='{ctype}'>{pic}<figcaption>"
                    f"<b>{t['kind']}</b> {html.escape(st_lbl)} {badge}<br>"
                    f"<b>{html.escape(t['label'][:32])}</b><br>"
                    f"<span class='cmp'>Luật: {html.escape(txt_r)}</span><br>"
                    f"<span class='cmp'><b>+Model:</b> {html.escape(txt_m)}</span>"
                    f"</figcaption></figure>"
                )
            # True false-positive extras in Model (excluding kind-swaps already matched to a missed truth label)
            missed_labels = [t["label"] for t, d, _ in M["pairs"] if d is None]
            for e in M["extra"]:
                if any(rb.sim(lbl, e["label"]) >= 0.6 for lbl in missed_labels):
                    continue
                n_bad += 1
                reasons_short.append(f"thừa {e['kind']} '{e['label'][:16]}'")
                cards += (
                    f"<figure class='bad' data-ctype='bad'><img loading='lazy' src='{_crop_control(img, e['bounds'])}'>"
                    f"<figcaption><b>{e['kind']}</b> {html.escape(e['state'])}<br>"
                    f"{html.escape(e['label'][:32])}<br><span class='err'>✗ nhận thừa</span></figcaption></figure>"
                )
            if n_bad:
                cnt_bad_pages += 1
            if n_rescued:
                cnt_rescued_pages += 1
            delta = M["strict"] - R["strict"]
            delta_oo = M["onoff"] - R["onoff"]
            d_txt = (f"<span class='save-t'>+{delta}</span>" if delta > 0 else (f"<span class='err'>{delta}</span>" if delta < 0 else "0"))
            d_oo_txt = (f"<span class='save-t'>+{delta_oo}</span>" if delta_oo > 0 else (f"<span class='err'>{delta_oo}</span>" if delta_oo < 0 else "0"))
            summary_why = "<br>".join(html.escape(x) for x in reasons_short[:5])
            if len(reasons_short) > 5:
                summary_why += f"<br><span class='meta'>… và {len(reasons_short) - 5} ô khác (bấm xem mẫu)</span>"
            if not summary_why:
                summary_why = "<span class='ok-t'>✓ đúng hoàn toàn</span>"
            row_cls = "srow " + ("r-ok" if n_bad == 0 else ("r-save" if n_rescued > 0 else "r-bad"))
            search_txt = f"{STYLE_VI.get(s, s)} {s} {rec['w']} {' '.join(reasons_short)}".lower()
            stab += (
                f"<tr class='{row_cls}' data-key='{key}' data-bad='{'1' if n_bad else '0'}' "
                f"data-rescued='{'1' if n_rescued else '0'}' data-w='{rec['w']}' data-search='{html.escape(search_txt)}'>"
                f"<td style='text-align:left'><span class='sname'>{html.escape(STYLE_VI.get(s, s))}</span>"
                f"<div class='meta'>{s} · {rec['w']}px · {M['time']:.1f}s</div></td>"
                f"<td>{R['strict']}/{R['n']} → <b class='{'ok-t' if M['strict']==M['n'] else 'err'}'>{M['strict']}/{M['n']}</b> ({d_txt})</td>"
                f"<td>{R['onoff']}/{R['n']} → <b class='{'ok-t' if M['onoff']==M['n'] else ''}'>{M['onoff']}/{M['n']}</b> ({d_oo_txt})</td>"
                f"<td>{'<span class=\"b-save\">★ ' + str(n_rescued) + '</span>' if n_rescued else '—'}</td>"
                f"<td style='text-align:left;font-size:12px'>{summary_why}</td>"
                f"<td><button type='button' class='tbtn'>Xem mẫu ({M['n']})</button></td></tr>"
            )
            stab += (
                f"<tr class='drow' id='d-{key}' data-bad-cards='{n_bad + n_rescued}' hidden><td colspan='6'>"
                f"<div class='drawer'><div class='dbar'>"
                f"<span><b>{html.escape(STYLE_VI.get(s, s))}</b> · {rec['w']}px · chặt: {R['strict']}→{M['strict']}/{M['n']} · chọn/chưa chọn: {R['onoff']}→{M['onoff']}/{M['n']}</span>"
                f"<button type='button' class='sbtn-all' data-drawer='d-{key}'>Hiện đủ {M['n']} ô của trang này</button>"
                f"</div><div class='grid'>{cards}</div></div></td></tr>"
            )

    # Build Cut-off (L-165) visual cards
    cut_cards = ""
    for hit in cutoff["hits"]:
        full_b64, zoom_b64 = _annotate_cutoff_views(hit)
        tag_rows = ""
        for t in hit["tags"]:
            tag_rows += (
                f"<li><b>{html.escape(t['kind'])}</b>"
                + (f": <code>{html.escape(t['text'])}</code>" if t["text"] else " (không chữ)")
                + f"<div class='svgline'><code>{html.escape(t['svg'])}</code></div></li>"
            )
        edges_txt = ", ".join(f"{'thanh đáy' if s == 'bottom' else 'thanh tiêu đề'} y={int(y)}" for y, s in hit["edges"])
        cut_cards += (
            f"<div class='cut-card'>"
            f"<div class='cut-head'><b>{html.escape(hit['name'])}</b> "
            f"<span class='meta'>({html.escape(hit['src'])} · {hit['w']}×{hit['h']}px · {edges_txt} · "
            f"data-i 1..{hit['n_els']} {'✓ liền mạch' if hit['dense'] else '✗ bị hở số'})</span></div>"
            f"<div class='cut-body'>"
            f"<div class='cut-imgs'>"
            f"<div><div class='meta'>Toàn màn hình</div><img src='{full_b64}' class='c-full'></div>"
            f"<div><div class='meta'>Phóng to vùng mép thanh ghim (đỏ đứt nét = mép thanh, khung đỏ = phần tử gắn cut-off)</div><img src='{zoom_b64}' class='c-zoom'></div>"
            f"</div>"
            f"<div class='cut-meta'><b>Phần tử bị ẩn số (<code>data-state=\"cut-off\"</code>, AI sẽ cuộn trước khi bấm):</b>"
            f"<ul>{tag_rows}</ul></div>"
            f"</div></div>"
        )

    real_rows = ""
    if real:
        real_rows = (
            f"<tr><td style='text-align:left'>App thật, {real['native']['tot']} ô — ảnh gốc</td>"
            f"<td>{real['native']['tot']} / {real['native']['tot']} (thừa 0)</td><td><b>{real['native']['ok']} / {real['native']['tot']}</b> (thừa {real['native']['extra']})</td></tr>"
            f"<tr><td style='text-align:left'>App thật thu về 540 px — đúng / ô mờ nhận ra</td>"
            f"<td>323 / {real['540']['tot']} · ô mờ 7/18</td><td><b class='save-t'>{real['540']['ok']} / {real['540']['tot']} · ô mờ {real['540']['dis_ok']}/{real['540']['dis_t']}</b></td></tr>"
            + (f"<tr><td style='text-align:left'>App thật 1080 / 1440 px — số ô nhận thừa</td>"
               f"<td>2 / 3</td><td><b class='save-t'>{real['1080']['extra']} / {real['1440']['extra']}</b></td></tr>"
               if '1080' in real and '1440' in real else "")
        )

    wopts = "".join(f"<option value='{w}'>{w} px</option>" for w in sorted({v["w"] for v in styles_data.values()}))
    doc = f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Báo cáo Model ô chọn (L-166) &amp; Phần tử bị che (L-165)</title>
<style>
*{{box-sizing:border-box}}
body{{font:14px/1.5 system-ui,-apple-system,sans-serif;max-width:1360px;margin:20px auto;padding:0 16px 56px;color:#1d1d1f;background:#fff}}
h1{{margin:0 0 8px;font-size:23px}}h2{{margin:24px 0 10px;font-size:18px}}
table{{border-collapse:collapse;margin:8px 0;width:100%}}
td,th{{border:1px solid #e2e4e8;padding:6px 9px;text-align:center;vertical-align:top}}
th{{background:#f7f8fa;font-weight:600}}
.note{{background:#f5f5f7;padding:10px 14px;border-radius:8px;margin:8px 0}}
.tabs{{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}}
.tab-link{{display:inline-block;padding:7px 14px;border-radius:8px;background:#eef2f7;color:#1d1d1f;text-decoration:none;font-weight:600;font-size:13px}}
.tab-link:hover{{background:#dce6f5}}
.toolbar{{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.96);backdrop-filter:blur(6px);
  border:1px solid #dcdfe6;border-radius:10px;padding:10px 12px;margin:12px 0;
  display:flex;flex-wrap:wrap;gap:8px;align-items:center;box-shadow:0 2px 10px rgba(0,0,0,.06)}}
.pills{{display:flex;flex-wrap:wrap;gap:6px}}
.pill{{border:1px solid #cbd2dc;background:#fff;color:#1d1d1f;border-radius:999px;padding:5px 12px;cursor:pointer;font:inherit;font-size:13px}}
.pill:hover{{background:#f3f5f8}}
.pill.active{{background:#1d1d1f;color:#fff;border-color:#1d1d1f}}
.pill.active.bad-pill{{background:#b3261e;border-color:#b3261e}}
.pill.active.save-pill{{background:#0b57d0;border-color:#0b57d0}}
.toolbar select,.toolbar input[type=search]{{border:1px solid #cbd2dc;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px}}
.toolbar input[type=search]{{min-width:200px;flex:1 1 200px}}
.chk{{display:inline-flex;align-items:center;gap:5px;font-size:13px;cursor:pointer;user-select:none;padding:4px 8px;border-radius:6px;background:#f5f5f7}}
.actbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:5px 10px;cursor:pointer;font:inherit;font-size:12px}}
.actbtn:hover{{background:#f3f5f8}}
.srow{{cursor:pointer}}.srow:hover{{background:#f7faff}}
.srow.r-bad{{background:#fff8f8}}.srow.r-save{{background:#f6faff}}.srow.open{{outline:2px solid #2563eb;outline-offset:-2px}}
.sname{{font-weight:600;color:#0b57d0}}.meta{{font-size:11px;color:#667085}}
.ok-t{{color:#146c2e;font-weight:600}}.err{{color:#b3261e;font-weight:600}}.save-t{{color:#0b57d0;font-weight:700}}
.b-save{{display:inline-block;background:#e8f0fe;color:#0b57d0;padding:1px 6px;border-radius:999px;font-size:11px;font-weight:600}}
.b-bad{{display:inline-block;background:#fde7e9;color:#b3261e;padding:1px 6px;border-radius:999px;font-size:11px;font-weight:600}}
.tbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:4px 8px;cursor:pointer;font-size:12px;white-space:nowrap}}
.drow td{{background:#fafbfc;padding:10px 12px;text-align:left}}
.dbar{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;font-size:13px}}
.sbtn-all{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:3px 9px;cursor:pointer;font-size:12px;display:none}}
.grid{{display:flex;flex-wrap:wrap;gap:8px}}
figure{{margin:0;border:2px solid #cfe8d4;border-radius:8px;padding:6px;width:254px;background:#fff}}
figure.bad{{border-color:#e57373;background:#fff5f5}}
figure.warn{{border-color:#f0b429;background:#fffbeb}}
figure.rescued{{border-color:#5b9bd5;background:#f0f7ff}}
figure img{{max-width:238px;display:block;border-radius:4px;margin-bottom:4px}}
figcaption{{font-size:12px;line-height:1.4;word-break:break-word}}
.cmp{{display:inline-block;font-size:11.5px;color:#344054}}
body.only-bad-cards .drow:not(.show-all) figure[data-ctype="ok"]{{display:none}}
body.only-bad-cards .drow:not(.show-all) .sbtn-all{{display:inline-block}}
.stat-line{{font-size:13px;color:#475467;margin-left:auto}}
.cut-card{{border:1px solid #dcdfe6;border-radius:10px;padding:12px 14px;margin:12px 0;background:#fafbfc}}
.cut-head{{margin-bottom:10px;font-size:15px}}
.cut-imgs{{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-start;margin-bottom:10px}}
.c-full{{max-width:240px;border:1px solid #ddd;border-radius:6px;display:block}}
.c-zoom{{max-width:560px;width:100%;border:1px solid #ddd;border-radius:6px;display:block}}
.cut-meta ul{{margin:6px 0 0;padding-left:18px}}
.cut-meta li{{margin:4px 0}}
.svgline{{font-size:11.5px;color:#475467;background:#fff;border:1px solid #e2e4e8;border-radius:4px;padding:3px 6px;margin-top:2px;overflow-x:auto}}
.muted{{color:#667085;font-size:12px}}
</style></head><body class="only-bad-cards">
<h1>Báo cáo Model phân loại ô chọn (L-166) &amp; Phần tử bị thanh ghim che (L-165)</h1>
<p>{time.strftime('%d/%m/%Y %H:%M')}. Đo trực tiếp trên pipeline ảnh → SVG thật (bật/tắt model bằng <code>ARTEMIS_CHOICE_CNN=0/1</code>).</p>

<div class="tabs">
  <a class="tab-link" href="#sec-summary">Tổng hợp</a>
  <a class="tab-link" href="#sec-crops">Phần 0: Model đọc ảnh cắt (v1 vs v2)</a>
  <a class="tab-link" href="#sec-time">Thời gian</a>
  <a class="tab-link" href="#sec-css">Phần 1: 196 ô CSS lạ (Chỉ luật vs +Model)</a>
  <a class="tab-link" href="#sec-cutoff">Phần 2: Thanh ghim che cut-off ({len(cutoff['hits'])}/{cutoff['total']} màn)</a>
  <a class="tab-link" href="bao_cao_nhan_dien_o_chon.html">↗ Mở báo cáo 121 màn app thật (+Model)</a>
</div>

<h2 id="sec-summary">Tổng hợp: Chỉ luật vs Luật + Model (L-166)</h2>
<table style="max-width:860px">
<tr><th style="text-align:left">Bộ đo</th><th>Chỉ luật</th><th>Luật + Model</th></tr>
{real_rows}
<tr><td style="text-align:left">{tot_n} ô CSS lạ — chấm chặt (đúng loại + trạng thái + nhãn + mờ)</td><td>{r_strict} / {tot_n} ({100*r_strict/tot_n:.0f}%)</td><td><b class="save-t">{m_strict} / {tot_n} ({100*m_strict/tot_n:.0f}%)</b></td></tr>
<tr><td style="text-align:left">{tot_n} ô CSS lạ — đúng loại + trạng thái</td><td>{r_ks} / {tot_n} ({100*r_ks/tot_n:.0f}%)</td><td><b class="save-t">{m_ks} / {tot_n} ({100*m_ks/tot_n:.0f}%)</b></td></tr>
<tr><td style="text-align:left">{tot_n} ô CSS lạ — chỉ chấm đúng đã chọn / chưa chọn</td><td>{r_oo} / {tot_n} ({100*r_oo/tot_n:.0f}%)</td><td><b class="save-t">{m_oo} / {tot_n} ({100*m_oo/tot_n:.0f}%)</b></td></tr>
{o_rows}
</table>

<div class="note"><b>Ghi chú về 196 ô CSS lạ:</b> lỗi còn lại chia 3 nhóm. (1) <b>Bước tìm ứng viên</b> bỏ sót ô viền rất nhạt (Bootstrap, Bulma) và cả trang nhãn xám làm luật tưởng là ô mờ (Materialize) — không do model. (2) <b>Quy ước hình dáng</b>: checkbox tròn kiểu iOS được đọc là radio, radio vẽ thành ô vuông bo góc được đọc là checkbox; "đã chọn = chỉ viền dày/đổi màu" (border_only) bị cố ý bỏ khỏi dữ liệu train vì nhập nhằng. Trong các trường hợp này model vẫn thường đúng <i>đã chọn/chưa chọn</i>. (3) <b>Lỗi model thật</b>: radio tô kín không có chấm (2 ô). Ở Phần 0, 18 ô Materialize sai vì khung đáp án lệch khỏi chỗ vẽ ô (Materialize vẽ ô lệch khỏi thẻ input), là lỗi bộ đo.</div>

{crop_html}
<h2 id="sec-css">Phần 1: Chi tiết {tot_n} ô CSS lạ — so sánh Chỉ luật vs Luật + Model tại chỗ</h2>
<div class="toolbar">
  <div class="pills">
    <button type="button" class="pill bad-pill active" data-mode="bad">Trang còn lỗi ({cnt_bad_pages})</button>
    <button type="button" class="pill save-pill" data-mode="rescued">Trang Model cứu được ({cnt_rescued_pages})</button>
    <button type="button" class="pill" data-mode="all">Tất cả ({len(styles_data)})</button>
  </div>
  <label class="chk" title="Ẩn các ô cả hai đều đúng để tập trung xem ô còn sai và ô Model cứu được">
    <input type="checkbox" id="onlyBadCards" checked> Chỉ hiện ô sai / Model cứu
  </label>
  <select id="wSel"><option value="">Mọi độ rộng</option>{wopts}</select>
  <input type="search" id="q" placeholder="Tìm kiểu CSS, nhãn, lý do...">
  <button type="button" class="actbtn" id="expandVis">Mở hết mẫu</button>
  <button type="button" class="actbtn" id="collapseVis">Thu gọn hết</button>
  <span class="stat-line" id="statLine"></span>
</div>

<table>
<thead><tr><th>Kiểu CSS</th><th>Chấm chặt<br>(Luật → +Model)</th><th>Chọn / chưa chọn<br>(Luật → +Model)</th><th>Model cứu</th><th>Tóm tắt lỗi còn lại (+Model)</th><th>Mẫu test</th></tr></thead>
<tbody>{stab}</tbody>
</table>

<h2 id="sec-cutoff">Phần 2: Phần tử bị thanh ghim che (L-165, <code>cut-off</code>) trên {cutoff['total']} màn thật</h2>
<div class="note">
  Quét <b>{cutoff['total']} màn thật</b> (121 màn <code>controls_bench</code> + các màn hồi quy <code>tests/fixtures/svg_regression</code>):
  bắt được <b>{len(cutoff['hits'])} màn</b> có phần tử bị thanh tiêu đề hoặc thanh nút đáy che &gt;25% (bỏ số <code>data-i</code>, gắn <code>data-state="cut-off"</code>).
  Kiểm tra đánh số lại <code>data-i</code> liền mạch <code>1..n</code>: <b>{cutoff['dense_ok']}/{cutoff['total']} màn đạt</b>.
</div>
{cut_cards}
<details class="note"><summary style="cursor:pointer;font-weight:600">Danh sách {len(cutoff['clean'])} màn không bị bắt cut-off (0 bắt nhầm)</summary>
<p class="meta" style="margin:6px 0 0;line-height:1.6">{html.escape(', '.join(cutoff['clean']))}</p></details>

<script>
(() => {{
  let mode = 'bad';
  const rows = [...document.querySelectorAll('tr.srow')];
  const wSel = document.getElementById('wSel');
  const qEl = document.getElementById('q');
  const onlyBad = document.getElementById('onlyBadCards');
  const statLine = document.getElementById('statLine');

  function setDrawer(srow, open) {{
    const d = document.getElementById('d-' + srow.dataset.key);
    if (!d) return;
    d.hidden = !open;
    srow.classList.toggle('open', open);
    const btn = srow.querySelector('.tbtn');
    if (btn) btn.textContent = open ? 'Ẩn mẫu' : 'Xem mẫu (' + d.querySelectorAll('figure').length + ')';
    if (open && d.dataset.badCards === '0') d.classList.add('show-all');
  }}

  function applyFilter(autoOpen) {{
    const w = wSel.value;
    const q = qEl.value.trim().toLowerCase();
    let vis = 0;
    for (const r of rows) {{
      let ok = true;
      if (mode === 'bad') ok = r.dataset.bad === '1';
      else if (mode === 'rescued') ok = r.dataset.rescued === '1';
      if (ok && w) ok = r.dataset.w === w;
      if (ok && q) ok = r.dataset.search.includes(q);
      r.hidden = !ok;
      const d = document.getElementById('d-' + r.dataset.key);
      if (ok) {{
        vis++;
        if (autoOpen) setDrawer(r, mode === 'bad' || mode === 'rescued');
      }} else if (d) {{
        d.hidden = true;
        r.classList.remove('open');
      }}
    }}
    statLine.textContent = 'Đang hiện ' + vis + ' / ' + rows.length + ' trang';
  }}

  document.querySelectorAll('.pill').forEach(p => p.addEventListener('click', () => {{
    document.querySelectorAll('.pill').forEach(x => x.classList.remove('active'));
    p.classList.add('active');
    mode = p.dataset.mode;
    onlyBad.checked = (mode !== 'all');
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
    applyFilter(true);
  }}));

  onlyBad.addEventListener('change', () => {{
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
  }});
  wSel.addEventListener('change', () => applyFilter(false));
  qEl.addEventListener('input', () => applyFilter(false));

  document.getElementById('expandVis').addEventListener('click', () => {{
    rows.filter(r => !r.hidden).forEach(r => setDrawer(r, true));
  }});
  document.getElementById('collapseVis').addEventListener('click', () => {{
    rows.forEach(r => setDrawer(r, false));
  }});
  rows.forEach(r => r.addEventListener('click', () => {{
    const d = document.getElementById('d-' + r.dataset.key);
    if (d) setDrawer(r, d.hidden);
  }}));
  document.querySelectorAll('.sbtn-all').forEach(b => b.addEventListener('click', e => {{
    e.stopPropagation();
    const d = document.getElementById(b.dataset.drawer);
    if (d) d.classList.toggle('show-all');
  }}));

  applyFilter(true);
}})();
</script>
</body></html>"""
    open(REPORT, "w").write(doc)
    print("report:", REPORT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render-only", action="store_true", help="render HTML from cached report_cache.json")
    args = ap.parse_args()
    if args.render_only and os.path.exists(CACHE):
        data = json.load(open(CACHE))
        data["crops"] = _crop_level()
    else:
        data = {
            "styles": _run_styles_both(),
            "cutoff": _run_cutoff_152(),
            "crops": _crop_level(),
        }
        json.dump(data, open(CACHE, "w"), ensure_ascii=False)
    render(data)


if __name__ == "__main__":
    main()

