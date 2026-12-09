"""Separate HTML report for `bench_verify.py --input svg`: the verifier reads the img_to_svg wireframe (text only)
instead of a screenshot. Compares every SVG run with the image baselines on the same 352 samples.

Usage (from artemis/):
  uv run python benchmarks/click_verify/make_report_svg.py
"""
from __future__ import annotations

import glob
import html
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_verify as bv  # noqa: E402
import make_report as mr  # noqa: E402  (CSS, vlm_stats, venus_cascade, load_jsonl)
import svg_input  # noqa: E402

OUT = os.path.join(HERE, "report_svg.html")
VENUS = "hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M__ground_venus__f40__"

EXTRA_CSS = """
.hero-badges{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.hero-pill{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.26);border-radius:999px;padding:3px 11px;font-size:.8rem;font-weight:600}
.table-wrap{overflow-x:auto;border-radius:12px;border:1px solid var(--line);background:var(--card);margin:10px 0}
.table-wrap table{margin:0;border:0;border-radius:0}
.src-scroll{max-height:380px;overflow:auto;border-radius:12px;border:1px solid var(--line);background:var(--card);margin-top:8px}
.src-scroll table{margin:0;border:0;border-radius:0}
.src-scroll thead th{position:sticky;top:0;z-index:2}
.src-preview{display:grid;grid-template-columns:240px 240px 1fr;gap:14px;border:1px solid var(--brand);border-radius:12px;padding:14px;margin-top:12px;background:#fff;box-shadow:0 4px 16px rgba(59,91,219,.08)}
.src-preview .spane{display:flex;flex-direction:column;gap:4px}
.src-preview .spane img{width:100%;display:block;border:1px solid var(--line);border-radius:8px;background:#fff;cursor:zoom-in}
.src-preview .spane span{font-size:.76rem;font-weight:600;color:var(--muted)}
.src-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px}
.case-stats{margin-left:auto;display:flex;gap:5px;flex-wrap:wrap}
.dual-panes{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.dual-panes.only-svg .pane-real{display:none}
.dual-panes.only-svg{grid-template-columns:1fr}
.dual-panes.only-real .pane-svg{display:none}
.dual-panes.only-real{grid-template-columns:1fr}
.pane{display:flex;flex-direction:column;gap:4px}
.imgbox{position:relative;border-radius:8px;overflow:hidden;border:1px solid var(--line);background:#fff;cursor:zoom-in;transition:border-color .15s,box-shadow .15s}
.imgbox:hover{border-color:var(--brand);box-shadow:0 2px 10px rgba(59,91,219,.14)}
.imgbox img{display:block;width:100%;height:auto;background:#fff}
.imgbox svg.ov{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.cap{font-size:.71rem;color:var(--muted);display:flex;justify-content:space-between;align-items:center;gap:4px}
.cap a{color:var(--brand);text-decoration:none}
.cap a:hover{text-decoration:underline}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.74rem}
.reply-pre{white-space:pre-wrap;font-size:.74rem;margin:6px 0 0;padding:7px 9px;max-height:110px}
pre.svgtxt{max-height:360px;overflow:auto;font-size:.71rem;background:#0f172a;color:#e2e8f0;padding:10px;border-radius:8px}
.vtile.status-ok{border-top:3px solid var(--ok)}
.vtile.status-bad{border-top:3px solid var(--bad);background:#fffafa}
.lightbox{position:fixed;inset:0;z-index:100;background:rgba(15,23,42,.82);backdrop-filter:blur(4px);display:none;align-items:center;justify-content:center;padding:20px}
.lightbox.open{display:flex}
.lb-card{background:#fff;border-radius:14px;max-width:1080px;width:100%;max-height:92vh;overflow:auto;padding:16px 18px;box-shadow:0 20px 60px rgba(0,0,0,.35)}
.lb-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px;border-bottom:1px solid var(--line);padding-bottom:10px}
.lb-close{border:1px solid var(--line);background:#f8f9fc;color:var(--ink);border-radius:8px;padding:4px 12px;font-size:.9rem;font-weight:700;cursor:pointer}
.lb-close:hover{background:#ffe3e3;color:var(--bad);border-color:#ffa8a8}
.lb-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.lb-pane{display:flex;flex-direction:column;gap:6px}
.lb-pane .imgbox{cursor:default;max-height:72vh}
.lb-pane .imgbox img{max-height:72vh;width:auto;max-width:100%;margin:0 auto}
.lb-pane .cap{font-size:.82rem;font-weight:700;color:var(--ink);justify-content:center}
@media (max-width:980px){.src-preview,.lb-grid{grid-template-columns:1fr}}
"""


def run_label(path: str) -> tuple[str, str]:
    name = os.path.basename(path)[: -len(".jsonl")]
    model, rest = name.split("__svg_", 1)
    pretty = {"hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M": "UI-Venus-1.5-2B",
              "Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf": "Qwen 35B-A3B (mốc model lớn)"}
    if model in pretty:
        return pretty[model], "svg_" + rest
    return model.replace("hf.co_", "").replace("_", ":", 1) if model.startswith("qwen") else model, "svg_" + rest


def summary_row(label: str, inp: str, st: dict | None, rows: list[dict], hi: bool = False) -> str:
    if not st:
        return ""
    c = st["cells"]

    def pair(v):
        parts = [c[f"{v}_{k}"].split("/") for k in ("text", "icon") if "/" in c.get(f"{v}_{k}", "")]
        return f"{sum(int(p[0]) for p in parts)}/{sum(int(p[1]) for p in parts)}" if parts else "-"

    unread = sum(r["pred"] is None for r in rows)
    trunc = sum(bool(r.get("truncated")) for r in rows)
    cls = ' class="hi"' if hi else ""
    return (
        f"<tr{cls}><td><b>{html.escape(label)}</b></td><td>{inp}</td><td>{st['n']}</td>"
        f"<td><b>{st['acc']:.1%}</b></td><td>{st['miss']}</td><td>{st['fb']}</td>"
        f"<td>{pair('pos')}</td><td>{pair('wrong')}</td><td>{pair('changed')}</td>"
        f"<td>{c['pos_icon']}</td><td>{unread}{f' (+{trunc} cắt ngữ cảnh)' if trunc else ''}</td>"
        f"<td>{st['med']:.2f}s</td><td>~{st['in_tok']}</td></tr>"
    )


def overlay(W, H, pt, box, color="#1971c2") -> str:
    sw = max(3, round(W * 0.006))
    shapes = [
        f'<circle cx="{pt[0]:.0f}" cy="{pt[1]:.0f}" r="{W * 0.035:.0f}" fill="none" stroke="#ff2a2a" stroke-width="{sw}"/>',
        f'<circle cx="{pt[0]:.0f}" cy="{pt[1]:.0f}" r="{max(3, round(W * 0.007))}" fill="#ff2a2a"/>',
    ]
    if box:
        shapes.append(
            f'<rect x="{box[0]:.0f}" y="{box[1]:.0f}" width="{box[2] - box[0]:.0f}" height="{box[3] - box[1]:.0f}" '
            f'fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="{sw}"/>'
        )
    return f'<svg class="ov" viewBox="0 0 {W} {H}" preserveAspectRatio="none">{"".join(shapes)}</svg>'


STEP_TXT = {"group": "gộp nhóm", "shape": "tên hình icon", "role": "vai trò bố cục"}


def run_desc(rs: list[dict]) -> str:
    r = rs[0]
    en = r.get("svg_enrich") or []
    steps = " + ".join(STEP_TXT.get(x, x) for x in en) or "SVG gốc"
    ask = {"yesno": "hỏi có/không về phần tử dưới điểm bấm", "card": "hỏi có/không bằng câu mô tả phần tử dưới điểm bấm", "element": "hỏi có/không, gửi đúng dòng SVG của phần tử dưới điểm bấm", "snippet": "hỏi có/không, gửi đoạn SVG cắt quanh điểm bấm + toạ độ"}.get(r.get("svg_ask"), "hỏi chọn data-i")
    return f"{steps} · {ask}"


YES_THRESHOLD = 0.3  # chosen on the base set (88.0%), checked on the extra set (80.5% -> 83.1%)

KEEP_RUNS = [
    # best: UI-Venus-1.5-2B, short card, clear target descriptions (desc_clear.json), icon names: rules -> Dekho (screenshot crop) -> tiny CNN
    "hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M__svg_trim__e-group-shape-role-icondekho__card__h3__pre__ocr__v2__clear.jsonl",
    # best small model: UI-Venus-1.5-2B, short text card + code text check, 48dp icon touch targets
    "hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M__svg_trim__e-group-shape-role__card__h3__pre__ocr__v2.jsonl",
    # same pipeline, but the model gets the raw SVG line of the tapped element instead of an English sentence
    "hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M__svg_full__e-group-shape-role__elem__h3__pre__ocr__v2.jsonl",
    # large-model reference (35B-A3B on the whole enriched SVG)
    "Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf__svg_trim__e-group-shape-role__yesno__ocr__v2.jsonl",
]


def ablation_section(runs, by_id: dict, excluded: dict) -> str:
    """All SVG runs scored on the same samples: the OCR-clean set every --ocr-clean run covers."""
    clean = [r for _, mode, r, _ in runs if "__ocr" in mode]
    if not clean:
        return ""
    common = set.intersection(*[{x["id"] for x in rs} for rs in clean])
    rows = []
    order = sorted(runs, key=lambda t: ("__ocr" in t[1], t[2][0].get("svg_ask") or "", len(t[2][0].get("svg_enrich") or [])))
    for model, mode, rs, _ in order:
        sub = [r for r in rs if r["id"] in common]
        if len(sub) < len(common):
            continue
        def cnt(var, want, kind=None):
            xs = [r for r in sub if by_id[r["id"]]["variant"] == var and (kind is None or by_id[r["id"]]["kind"] == kind)]
            return f"{sum(r['pred'] is want for r in xs)}/{len(xs)}"
        acc = sum(r["ok"] for r in sub) / len(sub)
        tok = sorted(r.get("in_tok", 0) for r in sub)[len(sub) // 2]
        unread = sum(r["pred"] is None for r in sub)
        base = "__ocr" not in mode
        rows.append(
            f'<tr{"" if base else " class=hi"}><td><b>{html.escape(run_desc(rs))}</b>'
            f'{"<br><small>(lượt cũ, lọc lại cùng mẫu)</small>" if base else ""}</td><td>{html.escape(model)}</td>'
            f"<td><b>{acc:.1%}</b></td><td>{cnt('pos', True)}</td><td>{cnt('pos', True, 'text')}</td><td>{cnt('pos', True, 'icon')}</td>"
            f"<td>{cnt('wrong', False)}</td><td>{cnt('changed', False)}</td><td>{unread}</td><td>~{tok}</td></tr>"
        )
    ex = ", ".join(f"{k} ({'OCR đọc sai' if v == 'misread' else 'OCR bỏ sót'})" for k, v in sorted(excluded.items()))
    return f"""
  <section id="ablation">
    <h2>2. Làm giàu SVG từng bước (cùng {len(common)} mẫu, đã bỏ ca OCR sai)</h2>
    <div class="table-wrap"><table>
      <thead><tr><th>Cách</th><th>Model</th><th>Đúng</th><th>pos cho qua</th><th>pos có chữ</th><th>pos icon</th>
      <th>wrong chặn</th><th>changed chặn</th><th>Không đọc được</th><th>Token vào</th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>
    <div class="note">
      <b>Chỉ dùng ảnh, không XML.</b> Các bước làm trên chính <code>screen_wire.svg</code> (<code>img_to_svg/svg_enrich.py</code>):
      <b>gộp nhóm</b> = khối nút bọc icon/chữ nằm trong nó, icon + nhãn chữ bên dưới thành một tab;
      <b>tên hình icon</b> = <code>data-shape</code> (plus, close, arrow-left, search, more-vert, chevron-down…) từ luật hình học trên đường vẽ;
      <b>vai trò bố cục</b> = <code>data-role</code> (top-bar, bottom-nav, floating-button).
      <b>Hỏi có/không</b>: code tìm phần tử SVG dưới điểm bấm, model chỉ trả lời nó có phải đích không.
      Ca bị loại vì chữ của đích bị OCR sai (sửa sau trong img_to_svg): {html.escape(ex) or "không có"}.
    </div>
  </section>"""


def kpi_card(title: str, big: str, sub: str) -> str:
    return f"<div><span>{html.escape(title)}</span><b>{html.escape(big)}</b><span>{html.escape(sub)}</span></div>"


def main():
    items, screens = bv.build_items()
    by_id = {it["id"]: it for it in items}
    cases_raw = {
        c["id"]: c
        for c in (json.loads(l) for l in open(os.path.join(bv.SRC, "cases.jsonl"), encoding="utf-8") if l.strip())
    }
    # only the configurations worth showing; every run tried is listed with its numbers in README.md
    svg_runs = [os.path.join(bv.RES, f) for f in KEEP_RUNS if os.path.exists(os.path.join(bv.RES, f))]
    ex_path = os.path.join(HERE, "svg_ocr_excluded.json")
    excluded = json.load(open(ex_path)) if os.path.exists(ex_path) else {}

    # image baselines on the same samples
    v_full = mr.load_jsonl(VENUS + "full__v2.jsonl")
    v_crop_instr = mr.load_jsonl(VENUS + "crop__v2__instr.jsonl")
    v_best = mr.venus_cascade(mr.by_id(v_full), mr.by_id(v_crop_instr)) if v_full and v_crop_instr else []
    q_ground = mr.load_jsonl("qwen3-vl_2b-instruct__ground__f40__crop__v2.jsonl")

    s_vbest = mr.vlm_stats(v_best)
    s_vfull = mr.vlm_stats(v_full)
    s_qimg = mr.vlm_stats(q_ground)

    rows_html = [
        summary_row("UI-Venus-1.5-2B full → hỏi lại khi từ chối", "ảnh", s_vbest, v_best),
        summary_row("UI-Venus-1.5-2B full", "ảnh", s_vfull, v_full),
    ]
    runs = []
    enrich_of: dict[str, tuple] = {}
    best_svg_st = None
    best_svg_name = ""
    for p in svg_runs:
        rs = mr.load_jsonl(os.path.basename(p))
        if not rs:
            continue
        model, mode = run_label(p)
        st = mr.vlm_stats(rs)
        runs.append((model, mode, rs, st))
        enrich_of[f"{model} {mode}"] = tuple(rs[0].get("svg_enrich") or ())
        rows_html.append(summary_row(f"{model} ({mode})", "SVG", st, rs, hi=True))
        if st and best_svg_st is None:  # KEEP_RUNS[0] is the recommended small-model setup
            best_svg_st = st
            best_svg_name = f"{model} ({mode})"

    # one data-URI per screen wireframe, referenced by the cards
    svg_txt, src_rows = {}, []
    for sid in sorted({it["screen"] for it in items}):
        s = svg_input.load_svg(sid, screens[sid]["img"])
        rel = os.path.relpath(s["path"], HERE)
        svg_txt[sid] = dict(trim=s["trim"], full=s["full"], path=rel, real=f"../payload_grounding/data/{sid}/screen.jpg")
        n_used = sum(1 for it in items if it["screen"] == sid)
        src_rows.append(
            f'<tr><td><b>{html.escape(sid)}</b></td><td>{html.escape(s["source"])}</td>'
            f'<td><a href="{html.escape(rel)}" target="_blank"><code>{html.escape(rel)}</code></a></td>'
            f'<td>{len(s["full"]):,}</td><td>{len(s["trim"]):,}</td><td>{len(s["els"])}</td><td>{n_used}</td>'
            f'<td><button type="button" class="view-btn" onclick="showSrc(\'{sid}\')">Xem</button></td></tr>'
        )

    # enriched SVGs actually sent by each run (key "<screen>|<steps>"; plain screen id = original screen_wire.svg)
    def svg_key(sid, enrich):
        return sid if not enrich else f"{sid}|{'-'.join(enrich)}"

    for en in sorted(set(enrich_of.values())):
        if not en:
            continue
        for sid in sorted({it["screen"] for it in items}):
            s = svg_input.load_svg(sid, screens[sid]["img"], en)
            svg_txt[svg_key(sid, en)] = dict(trim=s["trim"], full=s["full"], path=svg_txt[sid]["path"],
                                             real=svg_txt[sid]["real"])

    def svg_summary(r):
        ask = r.get("svg_ask")
        n = r.get("svg_bytes", 0)
        if ask == "card":
            return f"SVG cả màn mà code đọc để viết câu mô tả ({n} bytes) — KHÔNG gửi cho model"
        if ask in ("element", "box"):
            return f"SVG cả màn mà code đọc ({n} bytes) — model chỉ nhận phần cắt ở khung prompt bên dưới"
        return f"Nguyên văn SVG đã gửi model ({n} bytes)"

    def sent_prompt_html(r, it, S, run_key):
        """Exact text sent to the model for this sample (rebuilt with the same builder), or the code decision."""
        ask = r.get("svg_ask")
        if ask not in ("card", "element", "snippet", "yesno", "box"):
            return ""
        if (r.get("reply") or "").startswith("precheck"):
            body = f"Không gọi model: code so chữ tự quyết ({r['reply']})."
        else:
            sv = svg_input.load_svg(it["screen"], S["img"], tuple(r.get("svg_enrich") or ()))
            mode = (r.get("prompt") or "svg_trim").replace("svg_", "") or "trim"
            desc = (it.get("desc_clear") or it["desc"]) if r.get("desc_mode") == "clear" else it["instruction"] if r.get("desc_mode") == "instruction" else it["desc"]
            if ask == "card":
                body = svg_input.build_card_prompt(sv, mode, S, it["pt"], desc)[0]
            elif ask == "element":
                body = svg_input.build_element_prompt(sv, mode, S, it["pt"], desc)[0]
            elif ask == "box":
                body = svg_input.build_box_prompt(sv, mode, S, it["pt"], desc)[0]
            elif ask == "snippet":
                body = svg_input.build_snippet_prompt(sv, mode, S, it["pt"], desc)[0]
            else:
                body = svg_input.build_yesno_prompt(sv, mode, S, it["pt"], desc)[0]
                body = "… (SVG ở trên) …\n" + body[-600:]
            if r.get("p_yes") is not None:
                body += f"\n\n→ model trả: {(r.get('reply') or '').strip()} · P(yes) = {r['p_yes']:.2f}"
        return (f'<details open><summary>Prompt đã gửi model</summary><pre class="svgtxt">{html.escape(body)}</pre></details>')

    # Group cards by (run_key, case_id) so pos / wrong / changed sit side-by-side like report.html
    case_cards = []
    total_cases_by_run: dict[str, int] = {}
    for model, mode, rs, _ in runs:
        run_key = f"{model} {mode}"
        by_case: dict[str, dict[str, tuple[dict, dict]]] = defaultdict(dict)
        case_order: list[str] = []
        for r in rs:
            it = by_id.get(r["id"])
            if not it:
                continue
            cid = it["case"]
            if cid not in by_case:
                case_order.append(cid)
            by_case[cid][it["variant"]] = (r, it)
        total_cases_by_run[run_key] = len(case_order)

        for cid in case_order:
            vmap = by_case[cid]
            _, sample_it = next(iter(vmap.values()))
            craw = cases_raw.get(cid, {})
            kind = sample_it["kind"]
            desc = sample_it["desc"]
            instr = craw.get("instruction", "")
            accept = craw.get("accept") or []
            source = craw.get("source", "")

            tiles_html = []
            var_badges = []
            fail_vars = []
            ok_vars = []
            search_parts = [cid, kind, desc, instr, source, " ".join(accept)]

            for v in ("pos", "wrong", "changed"):
                pair = vmap.get(v)
                if not pair:
                    tiles_html.append(
                        f'<div class="vtile empty" data-variant="{v}" data-ok="1">'
                        f'<div class="vhead"><span class="vname {v}">{v}</span></div>'
                        f'<div class="rsub">Biến thể {v} bị lọc do occluded ở v2</div></div>'
                    )
                    continue
                r, it = pair
                S = screens[it["screen"]]
                W, H = S["w"], S["h"]
                skey = svg_key(it["screen"], enrich_of.get(run_key, ()))
                yesno = r.get("svg_ask") in ("yesno", "card", "element", "snippet", "box")
                ov = overlay(W, H, it["pt"], r.get("hit_box") if yesno else r.get("picked_box"))
                mode_key = r.get("prompt", "svg_trim").replace("svg_", "") or "trim"
                is_ok = bool(r["ok"])
                if is_ok:
                    ok_vars.append(v)
                else:
                    fail_vars.append(v)
                var_badges.append(
                    f'<span class="badge {"ok" if is_ok else "bad"}">{v}: {"OK" if is_ok else "SAI"}</span>'
                )
                verdict = (
                    (f'trúng data-i={r.get("hit_idx")} "{r.get("hit_label", "")}" → match={r["pred"]}'
                     if r.get("hit_idx") is not None else f"trúng vùng trống → match={r['pred']}")
                    if yesno
                    else "REFUSED (null)"
                    if bv.refused(r.get("reply"))
                    else (
                        f'data-i={r.get("picked_idx")} "{r.get("picked_label", "")}"'
                        if r.get("picked_box")
                        else "không đọc được / index sai"
                    )
                )
                search_parts.extend([
                    r["id"],
                    it["screen"],
                    verdict,
                    r.get("reply") or "",
                    it.get("neg_label") or "",
                ])
                real_src = f"../payload_grounding/data/{it['screen']}/screen.jpg"
                svg_rel = svg_txt[it["screen"]]["path"]
                expect_lbl = "YES" if r["expect"] else "NO"
                neg_txt = f" · neg={it['neg_label']!r}" if it.get("neg_label") else ""
                tile_title = f"{r['id']} ({kind}, expect {expect_lbl})"

                tiles_html.append(
                    f'<div class="vtile {"status-ok" if is_ok else "status-bad"}" data-variant="{v}" data-ok="{int(is_ok)}">'
                    f'<div class="vhead">'
                    f'<span><span class="vname {v}">{v}</span> <span class="tag">expect: {expect_lbl}</span></span>'
                    f'{mr.fmt_badge(is_ok)}'
                    f'</div>'
                    f'<div class="dual-panes">'
                    f'<div class="pane pane-real">'
                    f'<div class="imgbox" onclick="openZoom(this)" data-title="{html.escape(tile_title)}" data-verdict="{html.escape(verdict)}">'
                    f'<img loading="lazy" src="{html.escape(real_src)}" alt="{html.escape(r["id"])} real">{ov}</div>'
                    f'<div class="cap"><span>Ảnh thật</span></div>'
                    f'</div>'
                    f'<div class="pane pane-svg">'
                    f'<div class="imgbox" onclick="openZoom(this)" data-title="{html.escape(tile_title)}" data-verdict="{html.escape(verdict)}">'
                    f'<img loading="lazy" data-svg="{html.escape(skey)}" data-mode="{html.escape(mode_key)}" alt="{html.escape(r["id"])} svg">{ov}</div>'
                    f'<div class="cap"><span>SVG (wire_{html.escape(mode_key)})</span>'
                    f'<a href="{html.escape(svg_rel)}" target="_blank">mở .svg</a></div>'
                    f'</div>'
                    f'</div>'
                    f'<div class="rsub">screen={html.escape(it["screen"])} · pt=({it["pt"][0]:.0f}, {it["pt"][1]:.0f}){html.escape(neg_txt)}</div>'
                    f'<div class="rrow {"ok" if is_ok else "bad"}">'
                    f'<div class="rtop"><span>{html.escape(verdict)}</span><span>pred={r["pred"]}</span></div>'
                    f'<div class="rsub mono">{r["wall"]:.2f}s · {r.get("in_tok", 0)} tok · {r.get("svg_bytes", 0)}B</div>'
                    f'<pre class="reply-pre">{html.escape((r.get("reply") or "").strip())}</pre>'
                    f'</div>'
                    f'<details ontoggle="fillSvg(this)" data-svg="{html.escape(skey)}" data-mode="{html.escape(mode_key)}">'
                    f'<summary>{svg_summary(r)}</summary>'
                    f'<pre class="svgtxt"></pre></details>'
                    f'{sent_prompt_html(r, it, S, run_key)}'
                    f'</div>'
                )

            case_status = "0" if fail_vars else "1"
            case_cards.append(
                f'<div class="case-card" data-run="{html.escape(run_key)}" data-kind="{kind}" '
                f'data-ok="{case_status}" data-failvars="{" ".join(fail_vars)}" data-okvars="{" ".join(ok_vars)}" '
                f'data-search="{html.escape(" ".join(search_parts).lower())}">'
                f'<div class="case-head">'
                f'<span class="case-id">{html.escape(cid)}</span>'
                f'<span class="tag {kind}">{kind}</span>'
                f'{f"<span class=\"tag\">{html.escape(source)}</span>" if source else ""}'
                f'<div class="case-stats">{"".join(var_badges)}</div>'
                f'</div>'
                f'<div class="desc-box">'
                f'<b>Đích ({html.escape(kind)}):</b> <code>{html.escape(desc)}</code>'
                f'{f" &nbsp;|&nbsp; <b>accept:</b> <code>{html.escape(json.dumps(accept, ensure_ascii=False))}</code>" if accept else ""}'
                f'{f"<br><span style=\"color:var(--muted)\"><b>Instruction:</b> {html.escape(instr)}</span>" if instr else ""}'
                f'</div>'
                f'<div class="variants">{"".join(tiles_html)}</div>'
                f'</div>'
            )

    run_opts = "".join(
        f'<option value="{html.escape(m + " " + mo)}">{html.escape(m)} ({mo})</option>' for m, mo, _, _ in runs
    )
    sample_prompt = ""
    if items:
        it0 = items[0]
        s0 = svg_input.load_svg(it0["screen"], screens[it0["screen"]]["img"])
        s0 = svg_input.load_svg(it0["screen"], screens[it0["screen"]]["img"], ("group", "shape", "role"))
        sample_prompt = svg_input.build_card_prompt(s0, "trim", screens[it0["screen"]], it0["pt"], it0["desc"])[0]

    kpi_cards = []
    if best_svg_st:
        kpi_cards.append(
            kpi_card(
                f"SVG, model nhỏ đề xuất: {best_svg_name.split(' (')[0]}",
                f"{best_svg_st['acc']:.1%} ({best_svg_st['ok']}/{best_svg_st['n']})",
                f"Lọt sai {best_svg_st['miss']} · Chặn nhầm {best_svg_st['fb']} · {best_svg_st['med']:.2f}s",
            )
        )
        kpi_cards.append(
            kpi_card(
                "SVG: pos icon & token",
                f"{best_svg_st['cells']['pos_icon']} icon",
                f"~{best_svg_st['in_tok']} token/lần · chỉ gửi 1 dòng chữ mô tả phần tử dưới điểm bấm",
            )
        )
    if s_vbest:
        kpi_cards.append(
            kpi_card(
                "Baseline ảnh tốt nhất (UI-Venus cascade)",
                f"{s_vbest['acc']:.1%} ({s_vbest['ok']}/{s_vbest['n']})",
                f"Lọt sai {s_vbest['miss']} · Chặn nhầm {s_vbest['fb']} · {s_vbest['med']:.2f}s",
            )
        )

    def thr_rows(br, xr, cell, t=YES_THRESHOLD):
        """Same runs, deciding by P(yes) >= t (Ollama logprobs) instead of the literal yes/no."""
        if not all(r.get("p_yes") is not None or r["reply"].startswith("precheck") for r in br + xr):
            return ""
        def re_ok(rs):
            out = []
            for r in rs:
                pred = r["pred"] if r["reply"].startswith("precheck") else r["p_yes"] >= t
                out.append(dict(r, ok=pred == r["expect"]))
            return out
        b2, x2 = re_ok(br), re_ok(xr)
        a2 = b2 + x2
        return (f"<tr class='hi'><td><b>Bộ cũ, quyết theo xác suất yes ≥ {t}</b></td><td>{len(b2)}</td><td><b>{sum(r['ok'] for r in b2)/len(b2):.1%}</b></td>"
                f"<td>{cell(b2, 'pos')}</td><td>{cell(b2, 'wrong')}</td><td>{cell(b2, 'changed')}</td></tr>"
                f"<tr class='hi'><td><b>Bộ bổ sung, quyết theo xác suất yes ≥ {t}</b></td><td>{len(x2)}</td><td><b>{sum(r['ok'] for r in x2)/len(x2):.1%}</b></td>"
                f"<td>{cell(x2, 'pos_off')}</td><td>{cell(x2, 'wrong_near')}</td><td>{cell(x2, 'changed_same')}</td></tr>"
                f"<tr class='hi'><td><b>Gộp, ngưỡng {t}</b> (ngưỡng chọn trên bộ cũ)</td><td>{len(a2)}</td><td><b>{sum(r['ok'] for r in a2)/len(a2):.1%}</b></td><td></td><td></td><td></td></tr>")

    # recommended setup on the harder extra set (extra_items.py): same pipeline, results file with the __x suffix
    extra_html = ""
    if KEEP_RUNS:
        xp = os.path.join(bv.RES, KEEP_RUNS[0].replace(".jsonl", "__x.jsonl"))
        if os.path.exists(xp):
            xr = [json.loads(l) for l in open(xp) if l.strip()]
            br = mr.load_jsonl(KEEP_RUNS[0])
            def cell(rs, v):
                xs = [r for r in rs if r["variant"] == v]
                return f"{sum(r['ok'] for r in xs)}/{len(xs)}"
            allr = br + xr
            extra_html = f"""
    <div class="box" style="margin-top:14px">
      <b>Cấu hình đề xuất:</b> UI-Venus-1.5-2B (2B, file 1.7GB, ~2.2GB VRAM) · SVG làm giàu bằng code · code tìm phần tử dưới điểm bấm
      (icon nới vùng chạm 48dp) · code so chữ trước · model chỉ trả yes/no trên 1 dòng mô tả (~60 token, ~0.05s).
      <div class="table-wrap" style="margin-top:8px"><table>
        <thead><tr><th>Bộ test</th><th>N</th><th>Đúng</th><th>Cú bấm đúng được cho qua</th><th>Cú bấm sai bị chặn</th><th>Màn đổi bị chặn</th></tr></thead>
        <tbody>
          <tr><td>Bộ cũ (bấm đúng tâm, bấm sai cách xa, màn của app khác)</td><td>{len(br)}</td><td><b>{sum(r['ok'] for r in br)/len(br):.1%}</b></td>
              <td>{cell(br, 'pos')}</td><td>{cell(br, 'wrong')}</td><td>{cell(br, 'changed')}</td></tr>
          <tr><td>Bộ bổ sung (bấm lệch tâm, bấm sai sát bên, màn đổi trong cùng app)</td><td>{len(xr)}</td><td><b>{sum(r['ok'] for r in xr)/len(xr):.1%}</b></td>
              <td>{cell(xr, 'pos_off')}</td><td>{cell(xr, 'wrong_near')}</td><td>{cell(xr, 'changed_same')}</td></tr>
          <tr><td><b>Gộp</b></td><td>{len(allr)}</td><td><b>{sum(r['ok'] for r in allr)/len(allr):.1%}</b></td><td></td><td></td><td></td></tr>
          {thr_rows(br, xr, cell)}
        </tbody></table></div>
      <div style="margin-top:6px;color:#555">Các model và cách hỏi khác đã thử (qwen3-vl:2b, qwen3:1.7b, qwen3.5, gemma, granite, llama, gửi cả SVG…) chỉ ghi số liệu trong README.md.</div>
    </div>"""

    doc = f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Click-Verify: SVG wireframe thay cho ảnh</title>
<style>{mr.CSS}{EXTRA_CSS}</style>
</head>
<body>
<header class="hero">
  <div class="wrap">
    <h1>Click-Verify: gửi SVG wireframe thay cho ảnh</h1>
    <p>Cùng {len(items)} mẫu với báo cáo chính (<code>report.html</code>). AI <b>không nhận ảnh</b>, chỉ nhận mã SVG wireframe do <code>benchmarks/img_to_svg</code> tạo từ ảnh chụp (OCR + OpenCV, không dùng cây XML). Mỗi phần tử bấm được gắn số <code>data-i</code>.</p>
    <div class="hero-badges">
      <span class="hero-pill">{len(src_rows)} màn hình SVG</span>
      <span class="hero-pill">{len(items)} mẫu (pos / wrong / changed)</span>
      <span class="hero-pill">{len(runs)} lần chạy SVG</span>
    </div>
  </div>
</header>
<nav class="toc">
  <div class="wrap">
    <a href="#summary">1. Tóm tắt &amp; So sánh</a>
    <a href="#ablation">2. Làm giàu SVG</a>
    <a href="#how">3. Cách chạy</a>
    <a href="#sources">4. Nguồn SVG ({len(src_rows)} màn)</a>
    <a href="#cases">5. Duyệt từng case</a>
  </div>
</nav>
<main class="wrap">
  <section id="summary">
    <h2>1. Tóm tắt &amp; So sánh với gửi ảnh ({len(items)} mẫu)</h2>
    <div class="kpi">{"".join(kpi_cards)}</div>
    {extra_html}
    <div class="table-wrap">
      <table>
        <thead><tr><th>Model / cách</th><th>Đầu vào</th><th>N</th><th>Đúng</th><th>Để lọt cú bấm sai</th><th>Chặn nhầm cú bấm đúng</th>
        <th>pos (cho qua)</th><th>wrong (chặn)</th><th>changed (chặn)</th><th>pos icon</th><th>Không đọc được</th><th>Trung vị</th><th>Token vào</th></tr></thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
    <div class="note">
      <b>Ghi chú đọc bảng:</b> Hàng tô xanh là kết quả chạy bằng <b>SVG (text-only)</b>; hai hàng đầu là UI-Venus chạy bằng <b>ảnh</b> từ báo cáo chính (<code>report.html</code>), để so.
      Thời gian trung vị của SVG thấp (~0.30s) vì 3 mẫu cùng màn hình dùng lại prompt cache của Ollama; lần gọi đầu cho một màn mới mất khoảng 1–3s trên laptop.
    </div>
  </section>

{ablation_section(runs, by_id, excluded)}
  <section id="how">
    <h2>3. Cách chạy &amp; Luật chấm</h2>
    <div class="box">
      <ol style="margin:0 0 10px;padding-left:20px">
        <li>Lấy SVG của màn hình lúc bấm (<code>screen_wire.svg</code>, bản rút gọn <code>wire_trim</code>).</li>
        <li>Làm giàu SVG chỉ bằng code (<code>svg_enrich.py</code>): gộp icon/chữ vào nút, đặt tên hình icon (+, X, ba chấm, mũi tên…), vai trò (thanh trên/dưới, nút nổi).</li>
        <li>Code tìm phần tử SVG dưới điểm bấm. Icon được nới vùng chạm thành ô 48dp (chuẩn Android) nếu nó là phần tử gần điểm bấm nhất.</li>
        <li>Code so chữ trước (<code>--precheck</code>): chữ trên phần tử bị bấm trùng chữ đích → đúng; chữ khác và chữ đích nằm ở chỗ khác → sai; hình icon trái nghĩa mô tả → sai. Không gọi model.</li>
        <li>Còn lại: code viết phần tử đó thành 1 dòng chữ, model nhỏ chỉ trả <b>yes / no</b>. Model không chọn toạ độ, không đọc cả SVG.</li>
        <li>Hàng 35B là mốc so sánh: model lớn đọc cả SVG đã làm giàu và hỏi có/không.</li>
      </ol>
      <pre>uv run python benchmarks/click_verify/bench_verify.py --input svg --ocr-clean --svg-enrich group,shape,role --svg-ask card --precheck --model hf.co/mradermacher/UI-Venus-1.5-2B-GGUF:Q4_K_M [--extra]</pre>
      <details><summary>Xem nguyên văn prompt mẫu ({html.escape(items[0]["id"]) if items else ""})</summary><pre>{html.escape(sample_prompt)}</pre></details>
    </div>
  </section>

  <section id="sources">
    <h2>4. Nguồn SVG đang test ({len(src_rows)} màn hình)</h2>
    <div class="box">
      <p style="margin-top:0">Gửi cho AI bản <b>wire_trim</b> = <code>screen_wire.svg</code> bỏ thanh trạng thái, nền trắng, <code>xmlns</code>,
      <code>font-family</code>, <code>textLength</code> (<code>img_to_svg/test_wire_llm.py::trim_wire_svg</code>).
      <code>img_to_svg/report/output</code> = bộ wireframe có sẵn; <code>generated</code> = màn chưa có nên tạo mới bằng cùng lời gọi <code>convert()</code>.</p>
      <details>
        <summary>Mở bảng chi tiết {len(src_rows)} màn hình SVG (bytes, số data-i, số mẫu) — bấm "Xem" ở từng dòng để xem trước</summary>
        <div class="src-scroll">
          <table>
            <thead><tr><th>Màn</th><th>Nguồn</th><th>File</th><th>Bytes (đầy đủ)</th><th>Bytes (gửi AI)</th><th>Số data-i</th><th>Số mẫu dùng</th><th></th></tr></thead>
            <tbody>{"".join(src_rows)}</tbody>
          </table>
        </div>
      </details>
      <div id="src-view" class="src-preview" style="display:none">
        <div class="spane">
          <span>Ảnh thật</span>
          <img id="src-real" onclick="openSimpleZoom(this.src, document.getElementById('src-name').textContent + ' — Ảnh thật')">
        </div>
        <div class="spane">
          <span>SVG wireframe (wire_trim)</span>
          <img id="src-img" onclick="openSimpleZoom(this.src, document.getElementById('src-name').textContent + ' — SVG')">
        </div>
        <div>
          <div class="src-head">
            <b id="src-name"></b>
            <button type="button" class="lb-close" onclick="document.getElementById('src-view').style.display='none'">Đóng</button>
          </div>
          <pre class="svgtxt" id="src-txt" style="max-height:460px;overflow:auto;margin:0"></pre>
        </div>
      </div>
    </div>
  </section>

  <section id="cases">
    <h2>5. Duyệt từng case (gom 3 biến thể pos / wrong / changed)</h2>
    <div class="filters">
      <label>Lần chạy: <select id="f-run">{run_opts}</select></label>
      <label>Hiển thị:
        <select id="f-media">
          <option value="both">Song song (Ảnh thật + SVG)</option>
          <option value="svg">Chỉ SVG đã gửi AI</option>
          <option value="real">Chỉ Ảnh thật</option>
        </select>
      </label>
      <label>Kết quả:
        <select id="f-ok">
          <option value="0">Chỉ case có ca sai</option>
          <option value="all">Tất cả</option>
          <option value="1">Chỉ case đúng cả 3</option>
        </select>
      </label>
      <label>Biến thể:
        <select id="f-var">
          <option value="all">Cả 3 (pos / wrong / changed)</option>
          <option value="pos">Tập trung pos</option>
          <option value="wrong">Tập trung wrong</option>
          <option value="changed">Tập trung changed</option>
        </select>
      </label>
      <label>Loại:
        <select id="f-kind">
          <option value="all">text + icon</option>
          <option value="text">Chỉ text</option>
          <option value="icon">Chỉ icon</option>
        </select>
      </label>
      <input id="f-q" type="search" placeholder="Tìm case_id, nhãn, instruction, data-i, reply...">
      <span class="count-pill" id="f-count"></span>
    </div>
    <div class="legend" style="margin:-4px 0 12px;font-size:.82rem">
      <span><i class="dot-leg" style="background:#ff2a2a"></i><b>Vòng/chấm đỏ:</b> điểm sắp bấm (Tap)</span>
      <span><i class="dot-leg" style="background:#1971c2;border-radius:2px"></i><b>Khung xanh:</b> phần tử model chọn (<code>data-i</code>)</span>
      <span style="color:var(--muted)">· Bấm vào ảnh hoặc SVG để phóng to song song.</span>
    </div>
    <div id="list">{"".join(case_cards)}</div>
  </section>
</main>

<div id="lightbox" class="lightbox" onclick="if(event.target===this)closeZoom()">
  <div class="lb-card">
    <div class="lb-head">
      <div>
        <b id="lb-title" style="font-size:1.05rem;color:var(--brand)"></b>
        <div id="lb-sub" class="rsub" style="font-size:.84rem;margin-top:2px"></div>
      </div>
      <button type="button" class="lb-close" onclick="closeZoom()">Đóng (Esc)</button>
    </div>
    <div id="lb-grid" class="lb-grid"></div>
  </div>
</div>

<script>
const SVGTXT = {json.dumps(svg_txt, ensure_ascii=False)};
const TOTAL_CASES = {json.dumps(total_cases_by_run, ensure_ascii=False)};

function svgUri(sid, mode) {{
  let t = SVGTXT[sid][mode];
  if (!/xmlns=/.test(t.slice(0, 300))) t = t.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"');
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(t);
}}

function fillSvg(d) {{
  const pre = d.querySelector('pre.svgtxt');
  if (d.open && !pre.textContent) pre.textContent = SVGTXT[d.dataset.svg][d.dataset.mode];
}}

function showSrc(sid) {{
  const v = document.getElementById('src-view');
  v.style.display = 'grid';
  document.getElementById('src-real').src = SVGTXT[sid].real;
  document.getElementById('src-img').src = svgUri(sid, 'trim');
  document.getElementById('src-name').textContent = sid + ' · ' + SVGTXT[sid].path + ' · bản gửi AI (wire_trim)';
  document.getElementById('src-txt').textContent = SVGTXT[sid].trim;
  v.scrollIntoView({{behavior: 'smooth', block: 'nearest'}});
}}

function openZoom(box) {{
  const tile = box.closest('.vtile');
  const panes = [...tile.querySelectorAll('.pane .imgbox')];
  const grid = document.getElementById('lb-grid');
  grid.className = 'lb-grid';
  grid.innerHTML = '';
  for (const p of panes) {{
    const clone = p.cloneNode(true);
    clone.removeAttribute('onclick');
    const im = clone.querySelector('img[data-svg]');
    if (im && !im.src) im.src = svgUri(im.dataset.svg, im.dataset.mode);
    const wrap = document.createElement('div');
    wrap.className = 'lb-pane';
    const cap = document.createElement('div');
    cap.className = 'cap';
    cap.textContent = p.closest('.pane-real') ? 'Ảnh thật (chỉ để xem)' : 'SVG wireframe (đã gửi AI)';
    wrap.appendChild(cap);
    wrap.appendChild(clone);
    grid.appendChild(wrap);
  }}
  document.getElementById('lb-title').textContent = box.dataset.title || '';
  document.getElementById('lb-sub').textContent = 'Model chọn: ' + (box.dataset.verdict || '');
  document.getElementById('lightbox').classList.add('open');
}}

function openSimpleZoom(src, title) {{
  const grid = document.getElementById('lb-grid');
  grid.className = 'lb-grid';
  grid.style.gridTemplateColumns = '1fr';
  grid.innerHTML = '';
  const pane = document.createElement('div');
  pane.className = 'lb-pane';
  const box = document.createElement('div');
  box.className = 'imgbox';
  const img = document.createElement('img');
  img.src = src;
  box.appendChild(img);
  pane.appendChild(box);
  grid.appendChild(pane);
  document.getElementById('lb-title').textContent = title;
  document.getElementById('lb-sub').textContent = '';
  document.getElementById('lightbox').classList.add('open');
}}

function closeZoom() {{
  document.getElementById('lightbox').classList.remove('open');
  document.getElementById('lb-grid').style.gridTemplateColumns = '';
}}
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeZoom(); }});

const cards = [...document.querySelectorAll('.case-card')];
const f = id => document.getElementById(id);

function apply() {{
  const run = f('f-run').value;
  const media = f('f-media').value;
  const okMode = f('f-ok').value;
  const varMode = f('f-var').value;
  const kind = f('f-kind').value;
  const q = f('f-q').value.trim().toLowerCase();

  let shownCases = 0;
  let shownTiles = 0;
  for (const c of cards) {{
    const okRun = c.dataset.run === run;
    const okKind = kind === 'all' || c.dataset.kind === kind;
    const okQ = !q || c.dataset.search.includes(q);
    let okMatch = true;
    if (varMode === 'all') {{
      if (okMode === '0') okMatch = c.dataset.ok === '0';
      else if (okMode === '1') okMatch = c.dataset.ok === '1';
    }} else {{
      const fails = c.dataset.failvars.split(' ').filter(Boolean);
      const oks = c.dataset.okvars.split(' ').filter(Boolean);
      if (okMode === '0') okMatch = fails.includes(varMode);
      else if (okMode === '1') okMatch = oks.includes(varMode);
    }}

    const show = okRun && okKind && okQ && okMatch;
    c.style.display = show ? '' : 'none';
    if (!show) continue;
    shownCases++;

    for (const dp of c.querySelectorAll('.dual-panes')) {{
      dp.classList.toggle('only-svg', media === 'svg');
      dp.classList.toggle('only-real', media === 'real');
    }}
    for (const t of c.querySelectorAll('.vtile[data-variant]')) {{
      const matchVar = varMode === 'all' || t.dataset.variant === varMode;
      t.classList.toggle('hidden-tile', !matchVar);
      if (matchVar) shownTiles++;
      const im = t.querySelector('img[data-svg]');
      if (im && !im.src) im.src = svgUri(im.dataset.svg, im.dataset.mode);
    }}
  }}
  const totalC = TOTAL_CASES[run] || cards.length;
  f('f-count').textContent = `${{shownCases}} / ${{totalC}} cases (${{shownTiles}} mẫu)`;
}}

['f-run', 'f-media', 'f-ok', 'f-var', 'f-kind'].forEach(id => f(id).addEventListener('change', apply));
f('f-q').addEventListener('input', apply);
apply();
</script>
</body>
</html>
"""
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(doc)
    print(f"Wrote {OUT} ({os.path.getsize(OUT) / 1024:.1f} KB, {len(runs)} SVG runs, {len(case_cards)} case cards)")


if __name__ == "__main__":
    main()
