"""Radio / checkbox / switch recognition benchmark against a human-checked answer key.

    uv run python benchmarks/img_to_svg/controls_bench/run_bench.py [--widths native,540,720,1080,1440] [--only NAME]

truth.json: {screen file: [{"kind", "state": checked|unchecked|on|off, "disabled": bool, "label", "bounds"?}]}
(bounds = native pixels, when known). Each screen is run through the runtime converter
(artemis.vision.svg_observation.build_svg_observation) at its own size and resized to the other widths (JPEG q90).
A detected control matches an answer of the same kind by label (fuzzy), else by position. Writes results.json and
the HTML report benchmarks/img_to_svg/report/bao_cao_nhan_dien_o_chon.html.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import html
import json
import os
import statistics
import sys
import time
import unicodedata

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)

from artemis.vision import svg_observation as so  # noqa: E402

KINDS = ("radio", "checkbox", "switch")
REPORT = os.path.join(ROOT, "benchmarks", "img_to_svg", "report", "bao_cao_nhan_dien_o_chon.html")


def fold(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").casefold()
    return "".join(c for c in s if c.isalnum())


def sim(a: str, b: str) -> float:
    a, b = fold(a), fold(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.9 if min(len(a), len(b)) >= 3 else 0.5
    return difflib.SequenceMatcher(None, a, b).ratio()


def iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u else 0.0


def detect(img, width: int | None):
    h, w = img.shape[:2]
    f = 1.0
    if width and abs(width - w) >= 10:
        f = width / w
        img = cv2.resize(img, (width, int(round(h * f))), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
        raw = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    else:
        raw = cv2.imencode(".png", img)[1].tobytes()
    so._cache.clear() if hasattr(so, "_cache") else None
    t = time.time()
    obs = so.build_svg_observation(raw)
    dt = time.time() - t
    out = []
    for e in obs["elements"]:
        if e.get("data_kind") not in KINDS:
            continue
        toks = (e.get("data_state") or "").split()
        state = next((s for s in toks if s in ("checked", "unchecked", "on", "off")), "")
        out.append({"kind": e["data_kind"], "state": state, "disabled": "disabled" in toks,
                    "label": e.get("text") or "", "bounds": [v / f for v in e["bounds"]]})
    return out, dt


def match(truth: list, found: list) -> tuple[list, list]:
    """Returns [(truth item, found item | None, how)] and the unmatched found items."""
    used, pairs = set(), []
    order = sorted(range(len(truth)), key=lambda i: (truth[i].get("bounds") or [0, i])[1])
    for i in order:
        t = truth[i]
        best, bs = None, 0.0
        for j, d in enumerate(found):
            if j in used or d["kind"] != t["kind"]:
                continue
            s = sim(t["label"], d["label"])
            if t.get("bounds") and iou(t["bounds"], d["bounds"]) > 0.3:
                s += 0.5
            if s > bs:
                best, bs = j, s
        if best is not None and bs >= 0.6:
            used.add(best)
            pairs.append((t, found[best], "label" if sim(t["label"], found[best]["label"]) >= 0.6 else "pos"))
        else:
            pairs.append((t, None, ""))
    return pairs, [d for j, d in enumerate(found) if j not in used]


def crop_b64(img, b, maxw=230):
    h, w = img.shape[:2]
    bw, bh = b[2] - b[0], b[3] - b[1]
    x1, y1 = max(0, int(b[0] - 0.4 * bw)), max(0, int(b[1] - 0.5 * bh))
    x2, y2 = min(w, int(b[2] + 5 * bw)), min(h, int(b[3] + 0.5 * bh))
    c = img[y1:y2, x1:x2]
    if c.shape[1] > maxw:
        c = cv2.resize(c, (maxw, int(c.shape[0] * maxw / c.shape[1])), interpolation=cv2.INTER_AREA)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--widths", default="native,540,720,1080,1440")
    ap.add_argument("--only", default="")
    ap.add_argument("--rematch", action="store_true", help="re-score results.json against an edited truth.json (no detection)")
    args = ap.parse_args()
    truth_all = json.load(open(os.path.join(HERE, "truth.json")))
    widths = [None if w == "native" else int(w) for w in args.widths.split(",")]
    if args.rematch:
        res = json.load(open(os.path.join(HERE, "results.json")))
        for name, r in res.items():
            for key, p in r["per"].items():
                found = [d for _, d, _ in p["pairs"] if d] + p["extra"]
                pairs, extra = match(truth_all.get(name, []), found)
                p["pairs"], p["extra"] = [(t, d, how) for t, d, how in pairs], extra
        json.dump(res, open(os.path.join(HERE, "results.json"), "w"), ensure_ascii=False)
        write_report(res, truth_all, widths)
        return
    res = {}
    for name, truth in sorted(truth_all.items()):
        if args.only and args.only not in name:
            continue
        img = cv2.imread(os.path.join(HERE, "screens", name))
        per = {}
        for W in widths:
            found, dt = detect(img, W)
            pairs, extra = match(truth, found)
            per[str(W or "native")] = {"time": dt, "pairs": [(t, d, how) for t, d, how in pairs], "extra": extra}
        res[name] = {"w": img.shape[1], "per": per}
        n = per[str(widths[0] or "native")]
        ok = sum(1 for t, d, _ in n["pairs"] if d and d["state"] == t["state"] and d["disabled"] == bool(t.get("disabled")))
        print(f"{name}: {ok}/{len(truth)} ok, extra {len(n['extra'])}, {n['time']:.2f}s", flush=True)
    json.dump(res, open(os.path.join(HERE, "results.json"), "w"), ensure_ascii=False)
    write_report(res, truth_all, widths)


def _verdict(t, d):
    if d is None:
        return "sót"
    errs = []
    if d["state"] != t["state"]:
        errs.append(f"trạng thái {d['state'] or '?'} (đúng: {t['state']})")
    if d["disabled"] != bool(t.get("disabled")):
        errs.append("mờ: " + ("có" if d["disabled"] else "không") + " (đúng: " + ("có" if t.get("disabled") else "không") + ")")
    if sim(t["label"], d["label"]) < 0.6:
        errs.append(f"nhãn '{d['label'][:24]}'")
    return "; ".join(errs)


def _reasons(p) -> tuple[int, int, list]:
    """(correct, total, reasons) of one screen at one width. A missed option whose label shows up as an extra of
    another kind is reported as "taken for <kind>" instead of a miss plus an extra."""
    extra = list(p["extra"])
    ok, out = 0, []
    for t, d, _ in p["pairs"]:
        v = _verdict(t, d)
        if not v:
            ok += 1
            continue
        lab = t["label"][:22]
        if d is None:
            twin = next((e for e in extra if sim(t["label"], e["label"]) >= 0.6), None)
            if twin:
                extra.remove(twin)
                out.append(f"'{lab}' ({t['kind']}{', mờ' if t.get('disabled') else ''}) bị nhận thành {twin['kind']}")
            else:
                out.append(f"'{lab}' ({t['kind']}{', mờ' if t.get('disabled') else ''}) bị sót")
        else:
            out.append(f"'{lab}': {v}")
    out += [f"thừa {e['kind']} '{e['label'][:18]}'" for e in extra]
    return ok, len(p["pairs"]), out


def write_report(res, truth_all, widths):
    keys = [str(w or "native") for w in widths]
    tot = {k: dict(n=0, found=0, ok=0, state=0, dis_t=0, dis_ok=0, label=0, extra=0, times=[]) for k in keys}
    for name, r in res.items():
        for k in keys:
            p = r["per"][k]
            T = tot[k]
            T["times"].append(p["time"])
            T["extra"] += len(p["extra"])
            for t, d, _ in p["pairs"]:
                T["n"] += 1
                T["dis_t"] += bool(t.get("disabled"))
                if d:
                    T["found"] += 1
                    T["state"] += d["state"] == t["state"]
                    T["label"] += sim(t["label"], d["label"]) >= 0.6
                    if t.get("disabled"):
                        T["dis_ok"] += d["disabled"]
                    if not _verdict(t, d):
                        T["ok"] += 1
    def pct(a, b):
        return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "–"
    rows = ""
    for k in keys:
        T = tot[k]
        ts = sorted(T["times"])
        rows += (f"<tr><td>{'gốc' if k == 'native' else k + ' px'}</td><td><b>{pct(T['ok'], T['n'])}</b></td>"
                 f"<td>{pct(T['found'], T['n'])}</td><td>{pct(T['state'], T['found'])}</td>"
                 f"<td>{pct(T['label'], T['found'])}</td><td>{pct(T['dis_ok'], T['dis_t'])}</td><td>{T['extra']}</td>"
                 f"<td>{statistics.median(ts):.2f}s</td><td>{ts[int(0.9 * (len(ts) - 1))]:.2f}s</td><td>{ts[-1]:.2f}s</td></tr>")

    empty = [n for n, r in res.items() if not r["per"][keys[0]]["pairs"] and not r["per"][keys[0]]["extra"]]
    info = json.load(open(os.path.join(HERE, "screen_info.json"))) if os.path.exists(os.path.join(HERE, "screen_info.json")) else {}
    groups: dict[str, list] = {}
    for name in sorted(res):
        groups.setdefault(info.get(name, ["Khác", ""])[0], []).append(name)
    ordered_groups = sorted(groups, key=lambda g: (g.startswith("Không"), g))
    head = "".join(f"<th>{'gốc' if k == 'native' else k + ' px'}</th>" for k in keys)

    gtab = ""
    for g in ordered_groups:
        cells = ""
        for k in keys:
            ok = n = ex = 0
            for name in groups[g]:
                a, b, _ = _reasons(res[name]["per"][k])
                ok, n, ex = ok + a, n + b, ex + len(res[name]["per"][k]["extra"])
            cells += f"<td>{ok}/{n}" + (f" · thừa {ex}" if ex else "") + "</td>"
        gtab += (f"<tr class='gclick' data-group='{html.escape(g)}'>"
                 f"<td style='text-align:left'><b>{html.escape(g)}</b></td><td>{len(groups[g])}</td>{cells}</tr>")

    ncols = 5 + len(keys)
    stab = ""
    cnt_bad_nat = cnt_bad_any = cnt_ctrl = 0
    for g in ordered_groups:
        stab += (f"<tr class='ghead' data-group='{html.escape(g)}'>"
                 f"<th colspan='{ncols}' style='text-align:left'>{html.escape(g)}</th></tr>")
        for name in groups[g]:
            r = res[name]
            nat = r["per"][keys[0]]
            cells, why, allok = "", [], True
            nat_bad = False
            for idx_k, k in enumerate(keys):
                a, b, rs = _reasons(r["per"][k])
                good = a == b and not r["per"][k]["extra"]
                if idx_k == 0 and not good:
                    nat_bad = True
                allok &= good
                cls_td = "c-ok" if good else "c-bad"
                cells += f"<td class='{cls_td}'>" + (f"{a}/{b}" if b else "–") + ("" if good else " ✗") + "</td>"
                if rs:
                    why.append(f"<b>{'gốc' if k == 'native' else k + ' px'}</b>: " + html.escape("; ".join(rs)))
            has_ctrl = bool(nat["pairs"] or nat["extra"])
            if has_ctrl:
                cnt_ctrl += 1
            if nat_bad:
                cnt_bad_nat += 1
            if not allok:
                cnt_bad_any += 1

            # Build inline sample cards (native pairs + scale verdicts + native/scale extras)
            cards = ""
            n_cards = 0
            n_bad_cards = 0
            need_img = has_ctrl or not allok
            img = cv2.imread(os.path.join(HERE, "screens", name)) if need_img else None
            if img is not None:
                for idx_p, (t, d, _) in enumerate(nat["pairs"]):
                    v_nat = _verdict(t, d)
                    scale_errs = []
                    for k in keys[1:]:
                        pk_pairs = r["per"][k]["pairs"]
                        if idx_p < len(pk_pairs):
                            tk, dk, _ = pk_pairs[idx_p]
                            vk = _verdict(tk, dk)
                            if vk:
                                scale_errs.append(f"{k}px: {vk}")
                    b = (d or t).get("bounds")
                    pic = f'<img loading="lazy" src="{crop_b64(img, b)}">' if b else ""
                    st = t["state"] + (" · mờ" if t.get("disabled") else "")
                    if v_nat:
                        cls, ctype = "bad", "native"
                        status_txt = f"<span class='err'>✗ gốc: {html.escape(v_nat)}</span>"
                        if scale_errs:
                            status_txt += f"<br><span class='warn'>⚠ {html.escape('; '.join(scale_errs))}</span>"
                        n_bad_cards += 1
                    elif scale_errs:
                        cls, ctype = "warn", "scale"
                        status_txt = f"<span class='ok-t'>✓ gốc</span> · <span class='warn'>⚠ {html.escape('; '.join(scale_errs))}</span>"
                        n_bad_cards += 1
                    else:
                        cls, ctype = "ok", "ok"
                        status_txt = "<span class='ok-t'>✓ đúng mọi độ rộng</span>"
                    cards += (f'<figure class="{cls}" data-ctype="{ctype}">{pic}<figcaption>'
                              f'<b>{t["kind"]}</b> {html.escape(st)}<br>{html.escape(t["label"][:34])}<br>'
                              f'{status_txt}</figcaption></figure>')
                    n_cards += 1
                for d in nat["extra"]:
                    cards += (f'<figure class="bad" data-ctype="native"><img loading="lazy" src="{crop_b64(img, d["bounds"])}">'
                              f'<figcaption><b>{d["kind"]}</b> {html.escape(d["state"])}<br>{html.escape(d["label"][:34])}<br>'
                              f'<span class="err">✗ gốc: nhận thừa</span></figcaption></figure>')
                    n_cards += 1
                    n_bad_cards += 1
                for k in keys[1:]:
                    for d in r["per"][k]["extra"]:
                        cards += (f'<figure class="warn" data-ctype="scale"><img loading="lazy" src="{crop_b64(img, d["bounds"])}">'
                                  f'<figcaption><b>{d["kind"]}</b> {html.escape(d["state"])}<br>{html.escape(d["label"][:34])}<br>'
                                  f'<span class="warn">⚠ {k}px: nhận thừa</span></figcaption></figure>')
                        n_cards += 1
                        n_bad_cards += 1

            desc = info.get(name, ["", ""])[1]
            row_cls = "srow " + ("r-bad-nat" if nat_bad else ("r-bad-any" if not allok else "r-ok"))
            search_txt = f"{name} {desc} {g} {' '.join(why)}".lower()
            btn = (f"<button type='button' class='tbtn' data-target='d-{html.escape(name)}'>"
                   f"Xem mẫu ({n_cards})</button>") if n_cards else "<span class='muted'>—</span>"
            stab += (f"<tr class='{row_cls}' data-name='{html.escape(name)}' data-group='{html.escape(g)}' "
                     f"data-nat-bad='{'1' if nat_bad else '0'}' data-any-bad='{'1' if not allok else '0'}' "
                     f"data-has-ctrl='{'1' if has_ctrl else '0'}' data-search='{html.escape(search_txt)}'>"
                     f"<td style='text-align:left;white-space:nowrap'><span class='sname'>{html.escape(name)}</span>"
                     f"<div class='meta'>{r['w']}px · {nat['time']:.2f}s</div></td>"
                     f"<td style='text-align:left'>{html.escape(desc)}</td>"
                     f"<td>{len(nat['pairs'])}</td>{cells}"
                     f"<td style='text-align:left;font-size:12px'>{'<span class=\"ok-t\">✓ đúng hết</span>' if allok else '<br>'.join(why)}</td>"
                     f"<td>{btn}</td></tr>")
            if n_cards:
                stab += (f"<tr class='drow' id='d-{html.escape(name)}' data-parent='{html.escape(name)}' "
                         f"data-bad-cards='{n_bad_cards}' hidden><td colspan='{ncols}'>"
                         f"<div class='drawer'><div class='dbar'>"
                         f"<span><b>{html.escape(name)}</b> · {r['w']}px · {len(nat['pairs'])} ô · "
                         f"{nat['time']:.2f}s"
                         + (f" · <b class='err'>{n_bad_cards} mẫu lỗi</b>" if n_bad_cards else " · <span class='ok-t'>không có lỗi</span>")
                         + "</span>"
                         f"<button type='button' class='sbtn-all' data-drawer='d-{html.escape(name)}'>Hiện đủ {n_cards} ô của màn này</button>"
                         f"</div><div class='grid'>{cards}</div></div></td></tr>")

    gopts = "".join(f"<option value='{html.escape(g)}'>{html.escape(g)} ({len(groups[g])})</option>" for g in ordered_groups)
    doc = f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Nhận diện radio / checkbox / công tắc</title>
<style>
*{{box-sizing:border-box}}
body{{font:14px/1.5 system-ui,-apple-system,sans-serif;max-width:1360px;margin:20px auto;padding:0 16px 48px;color:#1d1d1f;background:#fff}}
h1{{margin:0 0 8px;font-size:24px}}h2{{margin:22px 0 8px;font-size:18px}}
table{{border-collapse:collapse;margin:8px 0;width:100%}}
td,th{{border:1px solid #e2e4e8;padding:6px 8px;text-align:center;vertical-align:top}}
th{{background:#f7f8fa;font-weight:600}}
.note{{background:#f5f5f7;padding:10px 14px;border-radius:8px;margin:8px 0}}
.gclick{{cursor:pointer}}.gclick:hover{{background:#f0f6ff}}
.ghead th{{background:#eef1f6;color:#2c3545;font-size:13px;padding:6px 10px}}
.toolbar{{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.96);backdrop-filter:blur(6px);
  border:1px solid #dcdfe6;border-radius:10px;padding:10px 12px;margin:12px 0;
  display:flex;flex-wrap:wrap;gap:8px;align-items:center;box-shadow:0 2px 10px rgba(0,0,0,.06)}}
.pills{{display:flex;flex-wrap:wrap;gap:6px}}
.pill{{border:1px solid #cbd2dc;background:#fff;color:#1d1d1f;border-radius:999px;padding:5px 12px;cursor:pointer;font:inherit;font-size:13px}}
.pill:hover{{background:#f3f5f8}}
.pill.active{{background:#1d1d1f;color:#fff;border-color:#1d1d1f}}
.pill.active.bad-pill{{background:#b3261e;border-color:#b3261e}}
.toolbar select,.toolbar input[type=search]{{border:1px solid #cbd2dc;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px}}
.toolbar input[type=search]{{min-width:210px;flex:1 1 210px}}
.chk{{display:inline-flex;align-items:center;gap:5px;font-size:13px;cursor:pointer;user-select:none;padding:4px 8px;border-radius:6px;background:#f5f5f7}}
.actbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:5px 10px;cursor:pointer;font:inherit;font-size:12px}}
.actbtn:hover{{background:#f3f5f8}}
.srow{{cursor:pointer}}.srow:hover{{background:#f7faff}}
.srow.r-bad-nat{{background:#fff7f7}}.srow.r-bad-nat:hover{{background:#ffecec}}
.srow.r-bad-any{{background:#fffdf5}}.srow.r-bad-any:hover{{background:#fff7de}}
.srow.open{{outline:2px solid #2563eb;outline-offset:-2px}}
.sname{{font-weight:600;color:#0b57d0}}.meta{{font-size:11px;color:#667085}}
.c-ok{{color:#146c2e;font-weight:500}}.c-bad{{color:#b3261e;font-weight:700;background:#fff0f0}}
.ok-t{{color:#146c2e;font-weight:500}}.err{{color:#b3261e;font-weight:600}}.warn{{color:#9a5b00;font-weight:600}}.muted{{color:#98a2b3}}
.tbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:4px 8px;cursor:pointer;font-size:12px;white-space:nowrap}}
.tbtn:hover{{background:#eef4ff;border-color:#93b4f5}}
.drow td{{background:#fafbfc;padding:10px 12px;text-align:left}}
.dbar{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;font-size:13px}}
.sbtn-all{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:3px 9px;cursor:pointer;font-size:12px;display:none}}
.grid{{display:flex;flex-wrap:wrap;gap:8px}}
figure{{margin:0;border:2px solid #cfe8d4;border-radius:8px;padding:5px;width:238px;background:#fff}}
figure.bad{{border-color:#e57373;background:#fff5f5}}
figure.warn{{border-color:#f0b429;background:#fffbeb}}
figure img{{max-width:224px;display:block;border-radius:4px;margin-bottom:4px}}
figcaption{{font-size:12px;line-height:1.4;word-break:break-word}}
body.only-bad-cards .drow:not(.show-all) figure[data-ctype="ok"]{{display:none}}
body.only-bad-cards .drow:not(.show-all) .sbtn-all{{display:inline-block}}
.stat-line{{font-size:13px;color:#475467;margin-left:auto}}
</style>
</head><body class="only-bad-cards">
<h1>Nhận diện radio / checkbox / công tắc từ ảnh</h1>
<p>{time.strftime('%d/%m/%Y')}. Bộ chuyển ảnh → SVG đang chạy thật (luật hình học, không model, không XML). {len(res)} màn
({len(res) - len(empty)} màn có ô chọn), {tot[keys[0]]['n']} ô chọn trong đáp án, trong đó {tot[keys[0]]['dis_t']} ô bị mờ (không chọn được).</p>
<div class="note"><b>Đáp án</b> do người xem từng ảnh và ghi tay (loại, trạng thái, có bị mờ không, nhãn) — không lấy từ XML,
không lấy từ chính bộ nhận diện. <b>Đúng</b> = đúng loại, đúng trạng thái, đúng mờ/không mờ, và nhãn khớp. Các độ rộng khác
là ảnh gốc thu phóng (nén JPEG 90), gần đúng chứ không giống hệt chụp trên máy có độ phân giải đó.
<b>Thời gian</b> = cả bước ảnh → SVG của một màn (OCR + dò hình + nhận icon), trên CPU máy này.</div>

<h2>Tổng</h2>
<table><tr><th>Độ rộng</th><th>Đúng hoàn toàn</th><th>Tìm thấy</th><th>Trạng thái đúng<br>(trong số tìm thấy)</th>
<th>Nhãn đúng</th><th>Ô mờ nhận ra</th><th>Nhận thừa</th><th>Thời gian / màn<br>trung vị</th><th>90%</th><th>chậm nhất</th></tr>{rows}</table>

<details class="note"><summary style="cursor:pointer;font-weight:600">Vì sao đo cả màn nhỏ và màn lớn? (bấm để xem)</summary>
<p style="margin:6px 0 0">Điện thoại thật có độ rộng màn rất khác nhau: máy rẻ 540–720 px, máy tầm trung 1080 px, máy cao cấp 1440 px;
ảnh trong bộ đo lại chỉ chụp ở 720 px (máy ảo) và 1080–1280 px (máy thật). Cùng một ô chọn, ở màn 540 px chỉ còn khoảng
13–15 px, viền mảnh bị nhoè; ở 1440 px thì nét icon to ra, dễ bị tưởng là ô chọn. Vì vậy mỗi ảnh được thu phóng sang
540 / 720 / 1080 / 1440 px rồi nhận diện lại, để biết luật có đứng vững trên các máy khác không. Cột <b>gốc</b> là kết quả
trên ảnh thật như chụp; các cột còn lại là mô phỏng.</p></details>

<h2>Theo nhóm màn <small style="font-weight:400;color:#667085">(bấm vào một nhóm để lọc nhanh)</small></h2>
<table><tr><th>Nhóm</th><th>Số màn</th>{head}</tr>{gtab}</table>

<h2>Từng màn &amp; mẫu ảnh test tại chỗ</h2>
<div class="toolbar">
  <div class="pills">
    <button type="button" class="pill bad-pill active" data-mode="bad-any">Chỉ màn sai ({cnt_bad_any})</button>
    <button type="button" class="pill bad-pill" data-mode="bad-nat">Sai ở gốc ({cnt_bad_nat})</button>
    <button type="button" class="pill" data-mode="ctrl">Có ô chọn ({cnt_ctrl})</button>
    <button type="button" class="pill" data-mode="all">Tất cả ({len(res)})</button>
  </div>
  <label class="chk" title="Trong phần mẫu ảnh của từng màn, chỉ hiện các ô bị lỗi (đỏ: lỗi ở gốc, vàng: lỗi khi thu phóng)">
    <input type="checkbox" id="onlyBadCards" checked> Chỉ hiện ô sai
  </label>
  <select id="groupSel"><option value="">Tất cả nhóm</option>{gopts}</select>
  <input type="search" id="q" placeholder="Tìm tên màn, mô tả, lý do sai...">
  <button type="button" class="actbtn" id="expandVis">Mở hết mẫu</button>
  <button type="button" class="actbtn" id="collapseVis">Thu gọn hết</button>
  <span class="stat-line" id="statLine"></span>
</div>

<table id="mainTab">
<thead><tr><th>Màn</th><th>Mô tả</th><th>Số ô</th>{head}<th>Lý do sai</th><th>Mẫu test</th></tr></thead>
<tbody>{stab}</tbody>
</table>

<p class="muted" style="font-size:13px">Màn không có ô chọn và không nhận thừa ô nào ở kích thước gốc ({len(empty)}): {html.escape(', '.join(sorted(empty)))}</p>

<script>
(() => {{
  let mode = 'bad-any';
  const rows = [...document.querySelectorAll('tr.srow')];
  const gheads = [...document.querySelectorAll('tr.ghead')];
  const groupSel = document.getElementById('groupSel');
  const qEl = document.getElementById('q');
  const onlyBad = document.getElementById('onlyBadCards');
  const statLine = document.getElementById('statLine');

  function setDrawer(srow, open) {{
    const d = document.getElementById('d-' + srow.dataset.name);
    if (!d) return;
    d.hidden = !open;
    srow.classList.toggle('open', open);
    const btn = srow.querySelector('.tbtn');
    if (btn) btn.textContent = open ? 'Ẩn mẫu' : 'Xem mẫu (' + d.querySelectorAll('figure').length + ')';
    // Nếu màn không có ô sai nào mà người dùng mở tay thì hiện đủ ô của màn đó
    if (open && d.dataset.badCards === '0') d.classList.add('show-all');
  }}

  function applyFilter(autoOpen) {{
    const g = groupSel.value;
    const q = qEl.value.trim().toLowerCase();
    let vis = 0;
    const visGroups = new Set();
    for (const r of rows) {{
      let ok = true;
      if (mode === 'bad-any') ok = r.dataset.anyBad === '1';
      else if (mode === 'bad-nat') ok = r.dataset.natBad === '1';
      else if (mode === 'ctrl') ok = r.dataset.hasCtrl === '1';
      if (ok && g) ok = r.dataset.group === g;
      if (ok && q) ok = r.dataset.search.includes(q);
      r.hidden = !ok;
      const d = document.getElementById('d-' + r.dataset.name);
      if (ok) {{
        vis++;
        visGroups.add(r.dataset.group);
        if (autoOpen) setDrawer(r, mode === 'bad-any' || mode === 'bad-nat');
      }} else if (d) {{
        d.hidden = true;
        r.classList.remove('open');
      }}
    }}
    for (const gh of gheads) gh.hidden = !visGroups.has(gh.dataset.group);
    statLine.textContent = 'Đang hiện ' + vis + ' / ' + rows.length + ' màn';
  }}

  document.querySelectorAll('.pill').forEach(p => p.addEventListener('click', () => {{
    document.querySelectorAll('.pill').forEach(x => x.classList.remove('active'));
    p.classList.add('active');
    mode = p.dataset.mode;
    onlyBad.checked = (mode === 'bad-any' || mode === 'bad-nat');
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
    applyFilter(true);
  }}));

  onlyBad.addEventListener('change', () => {{
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
  }});
  groupSel.addEventListener('change', () => applyFilter(false));
  qEl.addEventListener('input', () => applyFilter(false));

  document.getElementById('expandVis').addEventListener('click', () => {{
    rows.filter(r => !r.hidden).forEach(r => setDrawer(r, true));
  }});
  document.getElementById('collapseVis').addEventListener('click', () => {{
    rows.forEach(r => setDrawer(r, false));
  }});

  rows.forEach(r => r.addEventListener('click', e => {{
    const d = document.getElementById('d-' + r.dataset.name);
    if (!d) return;
    setDrawer(r, d.hidden);
  }}));

  document.querySelectorAll('.sbtn-all').forEach(b => b.addEventListener('click', e => {{
    e.stopPropagation();
    const d = document.getElementById(b.dataset.drawer);
    if (d) d.classList.toggle('show-all');
  }}));

  document.querySelectorAll('tr.gclick').forEach(tr => tr.addEventListener('click', () => {{
    groupSel.value = tr.dataset.group;
    applyFilter(true);
    document.querySelector('.toolbar').scrollIntoView({{behavior: 'smooth', block: 'start'}});
  }}));

  applyFilter(true);
}})();
</script>
</body></html>"""
    open(REPORT, "w").write(doc)
    print("report:", REPORT)
    for k in keys:
        T = tot[k]
        print(k, "ok", T["ok"], "/", T["n"], "found", T["found"], "state", T["state"], "label", T["label"],
              "dis", T["dis_ok"], "/", T["dis_t"], "extra", T["extra"], "median", round(statistics.median(T["times"]), 2))


if __name__ == "__main__":
    main()
