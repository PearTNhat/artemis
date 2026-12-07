"""Generate an interactive HTML viewer for benchmarks/click_verify.

Shows how click_verify tests small VLMs and image-only guards (pos / wrong / changed),
summary metrics across all result files, and a filterable gallery of every test case
with its 448x448 crop (red tap ring), exact prompt, ground truth, and predictions.

Usage (from artemis/):
  uv run python benchmarks/click_verify/make_report.py
"""
from __future__ import annotations

import base64
import html
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_verify as bv  # noqa: E402

RES = os.path.join(HERE, "results")
OUT = os.path.join(HERE, "report.html")


def load_jsonl(name: str) -> list[dict]:
    p = os.path.join(RES, name)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows}


def vlm_stats(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    pos = [r for r in rows if r["expect"]]
    neg = [r for r in rows if not r["expect"]]
    miss = sum(r["pred"] is not False for r in neg)
    fb = sum(r["pred"] is not True for r in pos)
    walls = sorted(r["wall"] for r in rows)
    ok = sum(r["ok"] for r in rows)
    cells = {}
    for v in ("pos", "wrong", "changed"):
        for k in ("text", "icon"):
            s = [r for r in rows if r["variant"] == v and r["kind"] == k]
            cells[f"{v}_{k}"] = f"{sum(r['ok'] for r in s)}/{len(s)}" if s else "-"
    return dict(
        n=len(rows),
        ok=ok,
        acc=ok / len(rows),
        med=walls[len(walls) // 2],
        p90=walls[int(len(walls) * 0.9)],
        miss=f"{miss}/{len(neg)} ({miss / max(1, len(neg)):.1%})",
        fb=f"{fb}/{len(pos)} ({fb / max(1, len(pos)):.1%})",
        cells=cells,
    )


def ocr_stats(rows: list[dict], key: str = "ocr_hit") -> dict | None:
    tx = [r for r in rows if r["kind"] == "text"]
    if not tx:
        return None
    pos = [r for r in tx if r["expect"]]
    neg = [r for r in tx if not r["expect"]]
    ok = sum(r[key] == r["expect"] for r in tx)
    miss = sum(bool(r[key]) for r in neg)
    fb = sum(not r[key] for r in pos)
    ts = sorted(r["ocr_s"] for r in tx if "ocr_s" in r)
    cells = {}
    for v in ("pos", "wrong", "changed"):
        s = [r for r in tx if r["variant"] == v]
        cells[f"{v}_text"] = f"{sum(r[key] == r['expect'] for r in s)}/{len(s)}" if s else "-"
        cells[f"{v}_icon"] = "-"
    return dict(
        n=len(tx),
        ok=ok,
        acc=ok / len(tx),
        med=ts[len(ts) // 2] if ts else 0.0,
        p90=ts[int(len(ts) * 0.9)] if ts else 0.0,
        miss=f"{miss}/{len(neg)} ({miss / max(1, len(neg)):.1%})",
        fb=f"{fb}/{len(pos)} ({fb / max(1, len(pos)):.1%})",
        cells=cells,
    )


def map_guard_stats(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    pos = [r for r in rows if r["variant"] == "pos"]
    wrong = [r for r in rows if r["variant"] == "wrong"]
    changed = [r for r in rows if r["variant"] == "changed"]
    vis_pos = [r for r in pos if r.get("visible", True)]
    vis_wrong = [r for r in wrong if r.get("visible", True)]
    fx = [r["fix_ok"] for r in wrong if r["verdict"] == "BLOCK" and r["fix_ok"] is not None]
    return dict(
        n=len(rows),
        pos_allow=f"{sum(r['verdict'] == 'ALLOW' for r in pos)}/{len(pos)}",
        pos_block=f"{sum(r['verdict'] == 'BLOCK' for r in pos)}/{len(pos)}",
        wrong_block=f"{sum(r['verdict'] == 'BLOCK' for r in wrong)}/{len(wrong)}",
        vis_pos_allow=f"{sum(r['verdict'] == 'ALLOW' for r in vis_pos)}/{len(vis_pos)}" if vis_pos else "-",
        vis_wrong_block=f"{sum(r['verdict'] == 'BLOCK' for r in vis_wrong)}/{len(vis_wrong)}" if vis_wrong else "-",
        changed_allow=f"{sum(r['verdict'] == 'ALLOW' for r in changed)}/{len(changed)}" if changed else "-",
        fix_ok=f"{sum(bool(x) for x in fx)}/{len(fx)}" if fx else "-",
    )


CSS = """
:root{--bg:#f4f6fb;--card:#fff;--ink:#1c2333;--muted:#5b6577;--line:#e3e7ef;--brand:#3b5bdb;--brand2:#7048e8;
--ok:#2b8a3e;--okbg:#ebfbee;--bad:#c92a2a;--badbg:#fff5f5;--warn:#e67700;--warnbg:#fff4e6;--chip:#eef1f8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 "Inter","Segoe UI",system-ui,sans-serif}
.hero{background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;padding:28px 0 22px}
.wrap{max-width:1380px;margin:0 auto;padding:0 20px}
.hero h1{margin:0 0 6px;font-size:1.75rem}
.hero p{margin:0;opacity:.92;max-width:960px}
.toc{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.95);backdrop-filter:blur(6px);border-bottom:1px solid var(--line)}
.toc .wrap{display:flex;gap:16px;padding:10px 20px;flex-wrap:wrap;align-items:center}
.toc a{color:var(--muted);text-decoration:none;font-weight:600;font-size:.9rem}
.toc a:hover{color:var(--brand)}
h2{font-size:1.25rem;margin:28px 0 12px;padding-left:10px;border-left:4px solid var(--brand)}
code{background:var(--chip);padding:1px 6px;border-radius:5px;font-size:.85em}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:14px 0}
.kpi div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;border-top:4px solid var(--brand);box-shadow:0 1px 3px rgba(20,30,60,.05)}
.kpi div:nth-child(2){border-top-color:#1098ad}.kpi div:nth-child(3){border-top-color:#2b8a3e}
.kpi div:nth-child(4){border-top-color:#e67700}.kpi div:nth-child(5){border-top-color:#7048e8}
.kpi b{display:block;font-size:1.45rem;color:var(--ink)}
.kpi span{color:var(--muted);font-size:.82rem}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;box-shadow:0 1px 3px rgba(20,30,60,.05)}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
table{border-collapse:separate;border-spacing:0;width:100%;margin:10px 0;font-size:.86rem;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--chip);font-weight:700;color:#38415a}
tr:last-child td{border-bottom:0}
.filters{position:sticky;top:41px;z-index:15;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:14px 0;display:flex;flex-wrap:wrap;gap:10px;align-items:center;box-shadow:0 2px 8px rgba(20,30,60,.06)}
.filters label{font-size:.82rem;font-weight:600;color:var(--muted);display:flex;align-items:center;gap:6px}
.filters select,.filters input{border:1px solid var(--line);border-radius:8px;padding:5px 9px;font-size:.85rem;background:#fff;color:var(--ink)}
.filters input{min-width:240px;flex:1}
.count-pill{margin-left:auto;background:var(--chip);color:var(--ink);font-weight:700;padding:4px 10px;border-radius:999px;font-size:.82rem}
.case-card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin:16px 0;box-shadow:0 1px 5px rgba(20,30,60,.05)}
.case-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
.case-id{font-weight:800;font-size:1.05rem;color:var(--brand)}
.tag{font-size:.74rem;font-weight:700;background:var(--chip);color:#47506a;border-radius:999px;padding:2px 9px}
.tag.text{background:#e7f5ff;color:#1864ab}.tag.icon{background:#f3f0ff;color:#5f3dc4}
.desc-box{background:#f8f9fc;border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-bottom:10px;font-size:.86rem}
.variants{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.vtile{border:1px solid var(--line);border-radius:10px;padding:10px;background:#fcfdff;display:flex;flex-direction:column;gap:7px}
.vtile.hidden-tile{opacity:.28}
.vhead{display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap}
.vname{font-weight:800;font-size:.84rem;text-transform:uppercase;letter-spacing:.03em}
.vname.pos{color:var(--ok)}.vname.wrong{color:var(--bad)}.vname.changed{color:var(--warn)}
.imgwrap{position:relative;border-radius:8px;overflow:hidden;border:1px solid var(--line);background:#111}
.imgwrap img{display:block;width:100%;height:auto}
.res-list{display:flex;flex-direction:column;gap:5px;font-size:.8rem}
.rrow{border:1px solid var(--line);border-radius:7px;padding:5px 7px;background:#fff}
.rrow.ok{border-left:4px solid var(--ok);background:#f7fcf8}
.rrow.bad{border-left:4px solid var(--bad);background:#fff8f8}
.rrow.neutral{border-left:4px solid #868e96}
.rtop{display:flex;justify-content:space-between;gap:6px;font-weight:700}
.badge{font-size:.72rem;font-weight:700;border-radius:999px;padding:1px 7px}
.badge.ok{background:var(--okbg);color:var(--ok)}.badge.bad{background:var(--badbg);color:var(--bad)}.badge.warn{background:var(--warnbg);color:var(--warn)}
.rsub{color:var(--muted);font-size:.77rem;margin-top:2px;word-break:break-word}
details{margin-top:6px}
details summary{cursor:pointer;font-size:.8rem;font-weight:600;color:var(--brand)}
pre{background:#0f172a;color:#e2e8f0;border-radius:8px;padding:10px;white-space:pre-wrap;font-size:.76rem;margin:6px 0 0;max-height:260px;overflow:auto}
@media (max-width:980px){.variants{grid-template-columns:1fr}}
"""


def fmt_badge(ok: bool | None, label_ok="OK", label_bad="SAI") -> str:
    if ok is None:
        return '<span class="badge warn">N/A</span>'
    return f'<span class="badge {"ok" if ok else "bad"}">{label_ok if ok else label_bad}</span>'


def main():
    items, screens = bv.build_items()
    cases_raw = {
        c["id"]: c
        for c in (json.loads(l) for l in open(os.path.join(bv.SRC, "cases.jsonl"), encoding="utf-8") if l.strip())
    }

    r_seen = load_jsonl("qwen3-vl_2b-instruct__seen__f40.jsonl")
    r_yesno = load_jsonl("qwen3-vl_2b-instruct__yesno__f40.jsonl")
    r_4b = load_jsonl("qwen3-vl_4b-instruct__yesno__f40.jsonl")
    r_ocr = load_jsonl("ocr_pixel.jsonl")
    r_mg = load_jsonl("map_guard.jsonl")
    r_mg_dup = load_jsonl("map_guard_dup.jsonl")
    r_mg_dm = load_jsonl("map_guard_dup_merge.jsonl")
    r_holdout = load_jsonl("holdout_map_guard.jsonl")

    m_seen = by_id(r_seen)
    m_yesno = by_id(r_yesno)
    m_4b = by_id(r_4b)
    m_ocr = by_id(r_ocr)
    m_mg_dm = by_id(r_mg_dm)

    # Group items by case preserving order
    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    case_order: list[str] = []
    for it in items:
        if it["case"] not in by_case:
            case_order.append(it["case"])
        by_case[it["case"]][it["variant"]] = it

    # Summary rows
    s_seen = vlm_stats(r_seen)
    s_yesno = vlm_stats(r_yesno)
    s_4b = vlm_stats(r_4b)
    s_ocr_hit = ocr_stats(r_ocr, "ocr_hit")
    s_ocr_any = ocr_stats(r_ocr, "ocr_any")

    mg_rows = [
        ("map_guard (base)", map_guard_stats(r_mg)),
        ("map_guard --dup", map_guard_stats(r_mg_dup)),
        ("map_guard --dup --merge", map_guard_stats(r_mg_dm)),
        ("holdout_map_guard (unseen traces)", map_guard_stats(r_holdout)),
    ]

    vlm_table_rows = []
    for label, st, note in [
        ("qwen3-vl:2b-instruct (prompt=seen)", s_seen, "Mô tả phần tử dưới vòng đỏ trước → match JSON"),
        ("qwen3-vl:2b-instruct (prompt=yesno)", s_yesno, "Chỉ trả lời 1 từ YES / NO"),
        ("qwen3-vl:4b-instruct (prompt=yesno, 10 mẫu)", s_4b, "Chạy thử 10 item đầu"),
        ("OCR crop (ocr_hit: dòng gần nhất)", s_ocr_hit, "Chỉ chấm 227 item kind=text (không LLM)"),
        ("OCR crop (ocr_any: dòng bất kỳ <=8%w)", s_ocr_any, "Chỉ chấm 227 item kind=text (không LLM)"),
    ]:
        if not st:
            continue
        c = st["cells"]
        vlm_table_rows.append(
            f"<tr><td><b>{html.escape(label)}</b><br><span style='color:var(--muted);font-size:.78rem'>{html.escape(note)}</span></td>"
            f"<td>{st['n']}</td><td><b>{st['acc']:.1%}</b> ({st['ok']}/{st['n']})</td>"
            f"<td>{st['miss']}</td><td>{st['fb']}</td>"
            f"<td>{st['med']:.2f}s / {st['p90']:.2f}s</td>"
            f"<td>{c.get('pos_text','-')}</td><td>{c.get('pos_icon','-')}</td>"
            f"<td>{c.get('wrong_text','-')}</td><td>{c.get('wrong_icon','-')}</td>"
            f"<td>{c.get('changed_text','-')}</td><td>{c.get('changed_icon','-')}</td></tr>"
        )

    mg_table_rows = []
    for label, st in mg_rows:
        if not st:
            continue
        mg_table_rows.append(
            f"<tr><td><b>{html.escape(label)}</b></td><td>{st['n']}</td>"
            f"<td>{st['pos_allow']}</td><td>{st['pos_block']}</td>"
            f"<td>{st['wrong_block']}</td><td>{st['vis_pos_allow']}</td>"
            f"<td>{st['vis_wrong_block']}</td><td>{st['changed_allow']}</td>"
            f"<td>{st['fix_ok']}</td></tr>"
        )

    # Render case cards
    case_cards = []
    for cid in case_order:
        vmap = by_case[cid]
        sample = next(iter(vmap.values()))
        craw = cases_raw.get(cid, {})
        kind = sample["kind"]
        desc = sample["desc"]
        instr = craw.get("instruction", "")
        accept = craw.get("accept") or []
        source = craw.get("source", "")

        tiles_html = []
        flags = set()
        for v in ("pos", "wrong", "changed"):
            it = vmap.get(v)
            if not it:
                tiles_html.append(f'<div class="vtile empty"><div class="vhead"><span class="vname {v}">{v}</span></div><div class="rsub">Không tạo được biến thể {v} cho case này</div></div>')
                continue
            iid = it["id"]
            crop_rel = f"crops/{iid.replace(':', '_')}_f40.jpg"
            rs_seen = m_seen.get(iid)
            rs_yesno = m_yesno.get(iid)
            rs_4b = m_4b.get(iid)
            rs_ocr = m_ocr.get(iid)
            rs_mg = m_mg_dm.get(iid)

            if rs_seen and not rs_seen["ok"]:
                flags.add("seen_err")
            if rs_yesno and not rs_yesno["ok"]:
                flags.add("yesno_err")
            if rs_seen and rs_yesno and rs_seen["ok"] != rs_yesno["ok"]:
                flags.add("disagree")
            if rs_ocr and kind == "text" and (rs_ocr["ocr_hit"] != rs_ocr["expect"]):
                flags.add("ocr_err")
            if rs_mg:
                mg_ok = (rs_mg["verdict"] == "ALLOW") if v == "pos" else ((rs_mg["verdict"] == "BLOCK") if v == "wrong" else True)
                if not mg_ok:
                    flags.add("mg_err")

            expect_lbl = "YES (true)" if it["expect"] else "NO (false)"
            meta_line = f"screen={it['screen']} · pt=({it['pt'][0]:.0f}, {it['pt'][1]:.0f})"
            if it.get("neg_label"):
                meta_line += f" · neg={it['neg_label']!r}"

            rows_html = []
            if rs_seen:
                cls = "ok" if rs_seen["ok"] else "bad"
                try:
                    parsed = json.loads(rs_seen["reply"].strip().strip("`").removeprefix("json").strip())
                    under = parsed.get("under_circle", rs_seen["reply"])
                except Exception:
                    under = rs_seen["reply"]
                rows_html.append(
                    f'<div class="rrow {cls}"><div class="rtop"><span>2b seen ({rs_seen["wall"]:.2f}s)</span>{fmt_badge(rs_seen["ok"])}</div>'
                    f'<div class="rsub">pred={rs_seen["pred"]} · under: {html.escape(str(under))}</div></div>'
                )
            if rs_yesno:
                cls = "ok" if rs_yesno["ok"] else "bad"
                rows_html.append(
                    f'<div class="rrow {cls}"><div class="rtop"><span>2b yesno ({rs_yesno["wall"]:.2f}s)</span>{fmt_badge(rs_yesno["ok"])}</div>'
                    f'<div class="rsub">reply={html.escape(str(rs_yesno["reply"]))}</div></div>'
                )
            if rs_4b:
                cls = "ok" if rs_4b["ok"] else "bad"
                rows_html.append(
                    f'<div class="rrow {cls}"><div class="rtop"><span>4b yesno ({rs_4b["wall"]:.2f}s)</span>{fmt_badge(rs_4b["ok"])}</div>'
                    f'<div class="rsub">reply={html.escape(str(rs_4b["reply"]))}</div></div>'
                )
            if rs_ocr:
                if kind == "text":
                    ocr_ok = rs_ocr["ocr_hit"] == rs_ocr["expect"]
                    cls = "ok" if ocr_ok else "bad"
                    rows_html.append(
                        f'<div class="rrow {cls}"><div class="rtop"><span>OCR crop ({rs_ocr.get("ocr_s", 0):.2f}s)</span>{fmt_badge(ocr_ok)}</div>'
                        f'<div class="rsub">pix={rs_ocr["pix"]} · nearest={html.escape(repr(rs_ocr.get("ocr_nearest", "")))}</div></div>'
                    )
                else:
                    rows_html.append(
                        f'<div class="rrow neutral"><div class="rtop"><span>Pixel diff</span><span class="badge warn">icon</span></div>'
                        f'<div class="rsub">pix={rs_ocr["pix"]} (OCR bỏ qua icon)</div></div>'
                    )
            if rs_mg:
                if v == "changed":
                    mg_cls, mg_badge = "neutral", '<span class="badge warn">skip</span>'
                else:
                    mg_ok = (rs_mg["verdict"] == "ALLOW") if v == "pos" else (rs_mg["verdict"] == "BLOCK")
                    mg_cls = "ok" if mg_ok else "bad"
                    mg_badge = fmt_badge(mg_ok, rs_mg["verdict"], rs_mg["verdict"])
                fx = f" · fix_ok={rs_mg['fix_ok']}" if rs_mg.get("fix_ok") is not None else ""
                rows_html.append(
                    f'<div class="rrow {mg_cls}"><div class="rtop"><span>MapGuard dup+merge</span>{mg_badge}</div>'
                    f'<div class="rsub">{html.escape(rs_mg["why"])}{fx}</div></div>'
                )

            tiles_html.append(
                f'<div class="vtile" data-variant="{v}">'
                f'<div class="vhead"><span class="vname {v}">{v}</span><span class="tag">expect: {expect_lbl}</span></div>'
                f'<div class="imgwrap"><img src="{html.escape(crop_rel)}" loading="lazy" alt="{html.escape(iid)}"></div>'
                f'<div class="rsub">{html.escape(meta_line)}</div>'
                f'<div class="res-list">{"".join(rows_html)}</div>'
                f'</div>'
            )

        prompt_seen = bv.PROMPTS["seen"].format(desc=desc)
        prompt_yesno = bv.PROMPTS["yesno"].format(desc=desc)
        search_blob = f"{cid} {kind} {desc} {instr} {' '.join(accept)} {source}".lower()
        for v in ("pos", "wrong", "changed"):
            it = vmap.get(v)
            if it:
                iid = it["id"]
                if iid in m_seen:
                    search_blob += " " + str(m_seen[iid]["reply"]).lower()
                if iid in m_ocr:
                    search_blob += " " + str(m_ocr[iid].get("ocr_nearest", "")).lower()
                if iid in m_mg_dm:
                    search_blob += " " + str(m_mg_dm[iid].get("why", "")).lower()

        case_cards.append(
            f'<div class="case-card" data-kind="{kind}" data-flags="{" ".join(sorted(flags))}" '
            f'data-search="{html.escape(search_blob)}">'
            f'<div class="case-head">'
            f'<span class="case-id">{html.escape(cid)}</span>'
            f'<span class="tag {kind}">{kind}</span>'
            f'<span class="tag">{html.escape(source)}</span>'
            f'</div>'
            f'<div class="desc-box"><b>Target ({html.escape(kind)}):</b> <code>{html.escape(desc)}</code>'
            f'{f" &nbsp;|&nbsp; <b>accept:</b> <code>{html.escape(json.dumps(accept, ensure_ascii=False))}</code>" if accept else ""}'
            f'<br><span style="color:var(--muted)"><b>Instruction:</b> {html.escape(instr)}</span></div>'
            f'<div class="variants">{"".join(tiles_html)}</div>'
            f'<details><summary>Xem prompt gửi cho model nhỏ (seen & yesno)</summary>'
            f'<pre><b>[seen]</b>\n{html.escape(prompt_seen)}\n\n<b>[yesno]</b>\n{html.escape(prompt_yesno)}</pre></details>'
            f'</div>'
        )

    # Holdout errors table
    holdout_rows = []
    for r in r_holdout:
        is_err = (r["variant"] == "pos" and r["verdict"] == "BLOCK") or (r["variant"] == "wrong" and r["verdict"] == "ALLOW")
        if is_err:
            holdout_rows.append(
                f"<tr><td><code>{html.escape(r['id'])}</code></td><td>{r['variant']}</td>"
                f"<td>{html.escape(r['label'])}</td><td><span class='badge bad'>{r['verdict']}</span></td>"
                f"<td>{html.escape(r['why'])}</td></tr>"
            )

    doc = f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Click-Verify Benchmark — Giao diện kiểm tra & kết quả</title>
<style>{CSS}</style>
</head>
<body>
<header class="hero">
  <div class="wrap">
    <h1>Click-Verify Benchmark</h1>
    <p>Đánh giá các phương pháp nhẹ (VLM nhỏ 2B/4B, RapidOCR trên crop, Pixel Diff, và MapGuard OCR toàn màn hình — đều <b>không dùng XML</b> lúc chạy) để xác nhận model lớn có sắp bấm đúng phần tử mục tiêu hay không.</p>
  </div>
</header>
<nav class="toc">
  <div class="wrap">
    <a href="#how">1. Cách test</a>
    <a href="#summary">2. Bảng kết quả</a>
    <a href="#cases">3. Duyệt 118 bài test ({len(items)} crops)</a>
    <a href="#holdout">4. Holdout ({len(r_holdout)} taps thật)</a>
  </div>
</nav>
<main class="wrap">
  <section id="how">
    <h2>1. Benchmark này đang test như thế nào?</h2>
    <div class="kpi">
      <div><span>Tổng số case gốc</span><b>{len(case_order)}</b><span>76 text + 42 icon (từ payload_grounding)</span></div>
      <div><span>Tổng item kiểm thử</span><b>{len(items)}</b><span>Mỗi case sinh 3 biến thể: pos / wrong / changed</span></div>
      <div><span>Ảnh đầu vào VLM nhỏ</span><b>448 × 448 px</b><span>Crop vuông 40% chiều rộng + vòng tròn đỏ tại điểm bấm</span></div>
      <div><span>2b seen vs yesno</span><b>{s_seen['acc']:.1%} / {s_yesno['acc']:.1%}</b><span>seen để lọt {s_seen['miss'].split()[0]}, yesno chặn nhầm {s_yesno['fb'].split()[0]}</span></div>
      <div><span>MapGuard (dup+merge)</span><b>46/75 wrong</b><span>Chỉ chặn nhầm 3/76 pos; holdout: 96/108 wrong</span></div>
    </div>
    <div class="grid2">
      <div class="box">
        <b>A. Bộ test chính (<code>bench_verify.py</code>) — 3 biến thể cho mỗi tap:</b>
        <ul>
          <li><b style="color:var(--ok)">pos (expect = YES):</b> Tâm thật của phần tử mục tiêu (lấy từ XML trong <code>payload_grounding/cases.jsonl</code>).</li>
          <li><b style="color:var(--bad)">wrong (expect = NO):</b> Hard negative — phần tử khác gần mục tiêu nhất trên <i>cùng màn hình</i> (cách &ge; 6% chiều rộng, không đè hộp mục tiêu).</li>
          <li><b style="color:var(--warn)">changed (expect = NO):</b> Giả lập màn hình bị chuyển trước lúc tap — lấy cùng tọa độ tương đối <code>(x/W, y/H)</code> đặt lên một màn hình khác trace.</li>
        </ul>
      </div>
      <div class="box">
        <b>B. 4 hướng verify đang được so sánh:</b>
        <ul>
          <li><b>VLM nhỏ (<code>bench_verify.py</code>):</b> Cắt crop 40% quanh điểm bấm, vẽ vòng tròn đỏ, gửi Ollama (<code>qwen3-vl:2b/4b</code>) với prompt <code>yesno</code> hoặc <code>seen</code> (mô tả dưới vòng đỏ trước rồi xuất JSON).</li>
          <li><b>Pixel + OCR crop (<code>bench_ocr_pixel.py</code>):</b> Ảnh xám 64×64 đo lệch màn hình (bỏ 5% status bar) + RapidOCR trên crop 40% tìm dòng gần điểm tap (&le; 8% chiều rộng).</li>
          <li><b>MapGuard (<code>bench_map_guard.py</code>):</b> OCR toàn màn hình 1 lần (không XML). Nếu text mục tiêu xuất hiện trên màn và điểm tap gần dòng khác hơn → <code>BLOCK</code> + gợi ý tọa độ đúng.</li>
          <li><b>Holdout (<code>bench_holdout.py</code>):</b> Test MapGuard + Pixel Diff trên {len(r_holdout)} tap thật từ <code>traces/replay/data</code> chưa từng dùng để tune rule.</li>
        </ul>
      </div>
    </div>
  </section>

  <section id="summary">
    <h2>2. Tổng hợp kết quả các bài chạy trong <code>results/</code></h2>
    <table>
      <thead>
        <tr>
          <th>Phương pháp / Model</th><th>N</th><th>Accuracy</th>
          <th>Để lọt tap sai<br><small>(miss block)</small></th>
          <th>Chặn nhầm tap đúng<br><small>(false block)</small></th>
          <th>Latency<br><small>(med / p90)</small></th>
          <th>pos text</th><th>pos icon</th>
          <th>wrong text</th><th>wrong icon</th>
          <th>changed text</th><th>changed icon</th>
        </tr>
      </thead>
      <tbody>{"".join(vlm_table_rows)}</tbody>
    </table>

    <table>
      <thead>
        <tr>
          <th>MapGuard (full-screen OCR, không XML)</th><th>N</th>
          <th>pos ALLOW (đúng)</th><th>pos BLOCK (chặn nhầm)</th>
          <th>wrong BLOCK (bắt đúng)</th><th>visible pos ALLOW</th>
          <th>visible wrong BLOCK</th><th>changed ALLOW</th>
          <th>Gợi ý trỏ đúng mục tiêu</th>
        </tr>
      </thead>
      <tbody>{"".join(mg_table_rows)}</tbody>
    </table>
  </section>

  <section id="cases">
    <h2>3. Duyệt chi tiết từng bài test ({len(case_order)} cases · {len(items)} crops)</h2>
    <div class="filters">
      <label>Loại:
        <select id="f-kind">
          <option value="all">Tất cả (text + icon)</option>
          <option value="text">Chỉ text (76)</option>
          <option value="icon">Chỉ icon (42)</option>
        </select>
      </label>
      <label>Biến thể:
        <select id="f-var">
          <option value="all">Cả 3 (pos / wrong / changed)</option>
          <option value="pos">Highlight pos</option>
          <option value="wrong">Highlight wrong</option>
          <option value="changed">Highlight changed</option>
        </select>
      </label>
      <label>Lọc lỗi:
        <select id="f-err">
          <option value="all">Tất cả</option>
          <option value="seen_err">2b seen sai</option>
          <option value="yesno_err">2b yesno sai</option>
          <option value="disagree">2b seen ≠ yesno</option>
          <option value="ocr_err">OCR crop sai</option>
          <option value="mg_err">MapGuard sai</option>
        </select>
      </label>
      <input id="f-q" type="search" placeholder="Tìm theo case_id, nhãn, instruction, under_circle, OCR...">
      <span class="count-pill" id="f-count">{len(case_order)} cases</span>
    </div>
    <div id="case-list">{"".join(case_cards)}</div>
  </section>

  <section id="holdout">
    <h2>4. Holdout trên tap thật của model lớn (<code>holdout_map_guard.jsonl</code>)</h2>
    <p style="color:var(--muted)">216 mẫu (108 <code>pos</code> là tọa độ model lớn đã tap thật + 108 <code>wrong</code> là phần tử chữ gần nhất trên cùng màn hình). Dưới đây là {len(holdout_rows)} ca MapGuard xử lý sai (10 chặn nhầm <code>pos</code> + 12 bỏ lọt <code>wrong</code>):</p>
    <table>
      <thead><tr><th>Step ID</th><th>Variant</th><th>Label mục tiêu</th><th>Verdict</th><th>Lý do (why)</th></tr></thead>
      <tbody>{"".join(holdout_rows)}</tbody>
    </table>
  </section>
</main>
<script>
const fKind = document.getElementById('f-kind');
const fVar = document.getElementById('f-var');
const fErr = document.getElementById('f-err');
const fQ = document.getElementById('f-q');
const fCount = document.getElementById('f-count');
const cards = [...document.querySelectorAll('.case-card')];

function applyFilters() {{
  const k = fKind.value;
  const v = fVar.value;
  const e = fErr.value;
  const q = fQ.value.trim().toLowerCase();
  let shown = 0;
  for (const c of cards) {{
    const okK = k === 'all' || c.dataset.kind === k;
    const okE = e === 'all' || c.dataset.flags.split(' ').includes(e);
    const okQ = !q || c.dataset.search.includes(q);
    const show = okK && okE && okQ;
    c.style.display = show ? '' : 'none';
    if (show) shown++;
    for (const t of c.querySelectorAll('.vtile[data-variant]')) {{
      t.classList.toggle('hidden-tile', v !== 'all' && t.dataset.variant !== v);
    }}
  }}
  fCount.textContent = `${{shown}} / ${{cards.length}} cases`;
}}
[fKind, fVar, fErr].forEach(el => el.addEventListener('change', applyFilters));
fQ.addEventListener('input', applyFilters);
</script>
</body>
</html>
"""
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(doc)
    print(f"Wrote {OUT} ({os.path.getsize(OUT) / 1024:.1f} KB, {len(case_order)} cases, {len(items)} items)")


if __name__ == "__main__":
    main()

