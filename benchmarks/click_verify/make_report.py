"""Generate an interactive HTML viewer for benchmarks/click_verify.

Shows only the approaches worth keeping (everything else tried is recorded in README.md):
  - UI-Venus-1.5-2B ground_venus: crop, full, and full -> retry crop+instruction on refusal
  - OpenCV template matching, context patch, threshold 0.9 (+ 8-level scroll stress)

Usage (from artemis/):
  uv run python benchmarks/click_verify/make_report.py
"""
from __future__ import annotations

import base64
import html
import io
import json
import os
import sys
from collections import Counter, defaultdict

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_verify as bv  # noqa: E402

RES = os.path.join(HERE, "results")
OUT = os.path.join(HERE, "report.html")


def load_jsonl(name: str) -> list[dict]:
    p = os.path.join(RES, name)
    if not os.path.exists(p):
        return []
    rows = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                rows.append(json.loads(s))
            except json.JSONDecodeError:
                continue
    return rows


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows}


def patch_box(mode: str, box: tuple[float, ...], pt: tuple[float, float], W: int, H: int) -> tuple[float, float, float, float]:
    if mode == "square":
        h = 0.05 * W
        b = (pt[0] - h, pt[1] - h, pt[0] + h, pt[1] + h)
    else:
        pad = (0.01 if mode == "bounds" else 0.05) * W
        b = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
    return (max(0.0, b[0]), max(0.0, b[1]), min(float(W), b[2]), min(float(H), b[3]))


_screen_gray_cache: dict[str, tuple[Image.Image, float]] = {}


def patch_data_uri(img_path: str, S_w: int, box_ui: tuple[float, float, float, float]) -> str:
    if img_path not in _screen_gray_cache:
        im = Image.open(img_path).convert("L")
        k = 640 / im.width
        im_r = im.resize((640, int(round(im.height * k))), Image.Resampling.BILINEAR)
        _screen_gray_cache[img_path] = (im_r, 640 / S_w)
    im_r, k = _screen_gray_cache[img_path]
    x0, y0, x1, y1 = (int(round(v * k)) for v in box_ui)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(im_r.width, max(x0 + 6, x1)), min(im_r.height, max(y0 + 6, y1))
    cr = im_r.crop((x0, y0, x1, y1))
    buf = io.BytesIO()
    cr.save(buf, format="JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def vlm_stats(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    pos = [r for r in rows if r["expect"]]
    neg = [r for r in rows if not r["expect"]]
    miss = sum(r["pred"] is not False for r in neg)
    fb = sum(r["pred"] is not True for r in pos)
    walls = sorted(r["wall"] for r in rows)
    toks = sorted(r.get("in_tok", 0) for r in rows)
    ok = sum(r["ok"] for r in rows)
    pw = [r for r in rows if r["variant"] in ("pos", "wrong")]
    pw_acc = sum(r["ok"] for r in pw) / len(pw) if pw else 0.0
    ref_pos = sum(1 for r in pos if bv.refused(r.get("reply", "")))
    ref_neg = sum(1 for r in neg if bv.refused(r.get("reply", "")))
    cells = {}
    for v in ("pos", "wrong", "changed"):
        for k in ("text", "icon"):
            s = [r for r in rows if r["variant"] == v and r["kind"] == k]
            cells[f"{v}_{k}"] = f"{sum(r['ok'] for r in s)}/{len(s)}" if s else "-"
    return dict(
        n=len(rows),
        ok=ok,
        acc=ok / len(rows),
        pw_acc=pw_acc,
        med=walls[len(walls) // 2],
        p90=walls[int(len(walls) * 0.9)],
        in_tok=toks[len(toks) // 2],
        ref_pos=ref_pos,
        ref_neg=ref_neg,
        miss=f"{miss}/{len(neg)} ({miss / max(1, len(neg)):.1%})" if neg else "-",
        fb=f"{fb}/{len(pos)} ({fb / max(1, len(pos)):.1%})" if pos else "-",
        cells=cells,
    )


CSS = """
:root{--bg:#f4f6fb;--card:#fff;--ink:#1c2333;--muted:#5b6577;--line:#e3e7ef;--brand:#3b5bdb;--brand2:#7048e8;
--ok:#2b8a3e;--okbg:#ebfbee;--bad:#c92a2a;--badbg:#fff5f5;--warn:#e67700;--warnbg:#fff4e6;--chip:#eef1f8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 "Inter","Segoe UI",system-ui,sans-serif}
.hero{background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;padding:28px 0 22px}
.wrap{max-width:1420px;margin:0 auto;padding:0 20px}
.hero h1{margin:0 0 6px;font-size:1.75rem}
.hero p{margin:0;opacity:.92;max-width:980px}
.toc{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.95);backdrop-filter:blur(6px);border-bottom:1px solid var(--line)}
.toc .wrap{display:flex;gap:16px;padding:10px 20px;flex-wrap:wrap;align-items:center}
.toc a{color:var(--muted);text-decoration:none;font-weight:600;font-size:.9rem}
.toc a:hover{color:var(--brand)}
h2{font-size:1.25rem;margin:28px 0 12px;padding-left:10px;border-left:4px solid var(--brand)}
code{background:var(--chip);padding:1px 6px;border-radius:5px;font-size:.85em}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:14px 0}
.kpi div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;border-top:4px solid var(--brand);box-shadow:0 1px 3px rgba(20,30,60,.05)}
.kpi div:nth-child(2){border-top-color:#1098ad}.kpi div:nth-child(3){border-top-color:#2b8a3e}
.kpi div:nth-child(4){border-top-color:#e67700}.kpi div:nth-child(5){border-top-color:#7048e8}
.kpi b{display:block;font-size:1.4rem;color:var(--ink)}
.kpi span{color:var(--muted);font-size:.82rem}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;box-shadow:0 1px 3px rgba(20,30,60,.05)}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
table{border-collapse:separate;border-spacing:0;width:100%;margin:10px 0;font-size:.85rem;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--chip);font-weight:700;color:#38415a}
tr.hi td{background:#f4f7ff}
.note{background:#fff8e6;border-left:4px solid #e0a800;padding:10px 14px;margin:12px 0;border-radius:4px;line-height:1.5}
tr:last-child td{border-bottom:0}
.filters{position:sticky;top:41px;z-index:15;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:14px 0;display:flex;flex-wrap:wrap;gap:10px;align-items:center;box-shadow:0 2px 8px rgba(20,30,60,.06)}
.filters label{font-size:.82rem;font-weight:600;color:var(--muted);display:flex;align-items:center;gap:6px}
.filters select,.filters input{border:1px solid var(--line);border-radius:8px;padding:5px 9px;font-size:.85rem;background:#fff;color:var(--ink)}
.filters input{min-width:220px;flex:1}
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
.view-btn{border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:6px;padding:2px 8px;font-size:.74rem;font-weight:600;cursor:pointer}
.view-btn:hover{border-color:var(--brand);color:var(--brand)}
.imgwrap{position:relative;border-radius:8px;overflow:hidden;border:1px solid var(--line);background:#111}
.imgwrap img{display:block;width:100%;height:auto}
.imgwrap.full-view svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.legend{font-size:.72rem;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.dot-leg{display:inline-block;width:9px;height:9px;border-radius:50%;vertical-align:middle;margin-right:3px}
.res-list{display:flex;flex-direction:column;gap:4px;font-size:.79rem}
.rrow{border:1px solid var(--line);border-radius:7px;padding:4px 7px;background:#fff}
.rrow.ok{border-left:4px solid var(--ok);background:#f7fcf8}
.rrow.bad{border-left:4px solid var(--bad);background:#fff8f8}
.rrow.neutral{border-left:4px solid #868e96}
.rtop{display:flex;justify-content:space-between;gap:6px;font-weight:700}
.badge{font-size:.71rem;font-weight:700;border-radius:999px;padding:1px 7px}
.badge.ok{background:var(--okbg);color:var(--ok)}.badge.bad{background:var(--badbg);color:var(--bad)}.badge.warn{background:var(--warnbg);color:var(--warn)}
.rsub{color:var(--muted);font-size:.76rem;margin-top:2px;word-break:break-word}
.tpl-box{margin-top:12px;border:1px solid var(--line);border-radius:10px;background:#f8faff;padding:10px 12px}
.tpl-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;font-size:.86rem}
.tpl-grid{display:grid;grid-template-columns:300px 1fr;gap:12px;align-items:start}
.tpl-patches{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
.tpl-patch{background:#fff;border:1px solid var(--line);border-radius:8px;padding:5px;text-align:center}
.tpl-patch b{display:block;font-size:.74rem;color:var(--ink)}
.tpl-patch span{display:block;font-size:.69rem;color:var(--muted);margin-bottom:4px}
.tpl-patch img{max-width:100%;max-height:76px;object-fit:contain;border-radius:4px;border:1px solid #dee2e6;background:#777}
.tpl-table{margin:0;font-size:.77rem;border-radius:8px}
.tpl-table th,.tpl-table td{padding:4px 7px}
.stress-row{margin-top:6px;display:flex;flex-wrap:wrap;gap:5px;align-items:center;font-size:.74rem}
.schip{border-radius:6px;padding:1px 6px;border:1px solid var(--line);background:#fff;font-weight:600}
.schip.ok{background:var(--okbg);color:var(--ok);border-color:#b2f2bb}
.schip.safe{background:var(--warnbg);color:var(--warn);border-color:#ffd8a8}
.schip.danger{background:var(--badbg);color:var(--bad);border-color:#ffa8a8;font-weight:800}
.scroll-sim{display:grid;grid-template-columns:220px 220px;gap:12px;margin-top:8px}
.sim-frame{position:relative;overflow:hidden;border-radius:8px;border:1px solid var(--line);background:#808080}
.sim-frame img{display:block;width:100%;height:auto}
.sim-pin{position:absolute;transform:translate(-50%,-50%);border:2px solid #f08c00;background:rgba(240,140,0,.18);pointer-events:none}
.sim-old{position:absolute;transform:translate(-50%,-50%);border:2px dashed #ff2a2a;border-radius:50%;pointer-events:none}
details{margin-top:6px}
details summary{cursor:pointer;font-size:.8rem;font-weight:600;color:var(--brand)}
pre{background:#0f172a;color:#e2e8f0;border-radius:8px;padding:10px;white-space:pre-wrap;font-size:.76rem;margin:6px 0 0;max-height:260px;overflow:auto}
@media (max-width:980px){.variants,.tpl-grid{grid-template-columns:1fr}}
"""


def fmt_badge(ok: bool | None, label_ok="OK", label_bad="SAI") -> str:
    if ok is None:
        return '<span class="badge warn">N/A</span>'
    return f'<span class="badge {"ok" if ok else "bad"}">{label_ok if ok else label_bad}</span>'


def opencv_section(r_tpl, r_stress) -> str:
    """Section 3: model-free template matching, only the configuration kept (context patch, threshold 0.9)."""
    rs = [r for r in r_tpl if r["mode"] == "context" and r["thr"] == 0.9]
    c = Counter((r["variant"], r["outcome"]) for r in rs)
    n = Counter(r["variant"] for r in rs)
    ms = sorted(r["ms"] for r in rs)[len(rs) // 2] if rs else 0.0
    st = [r for r in r_stress if r["mode"] == "context"]
    cs = Counter(r["outcome"] for r in st)
    return f"""
  <section id="opencv">
    <h2>2. OpenCV tìm mảnh ghép (<code>bench_template.py</code>, không gọi model) — phát hiện màn đã đổi / đã cuộn</h2>
    <p>Lúc AI quyết định: cắt ảnh nút (khung phần tử + 5% xung quanh, <code>context</code>) từ ảnh màn đã có. Ngay trước khi bấm:
    chụp ảnh mới và tìm mảnh đó bằng <code>cv2.matchTemplate</code> (ảnh rộng 640px, ngưỡng 0.9).
    Không có đỉnh ≥ ngưỡng → <b>BLOCK</b>; đỉnh gần điểm bấm (≤ 3% bề ngang) → <b>ALLOW</b>;
    đúng 1 đỉnh ở chỗ khác → <b>RETARGET</b> (bấm chỗ mới, vd. user đã cuộn); nhiều đỉnh ở chỗ khác → <b>BLOCK</b>.
    Màn lúc bấm được <b>giả lập</b>: <code>same</code> = cùng ảnh nén lại JPEG; <code>scroll</code> = dịch 15% chiều cao; <code>changed</code> = màn của trace khác.</p>
    <table>
      <thead><tr><th>same: cho bấm</th><th>scroll 15%: bấm đúng chỗ mới</th><th>scroll: chặn (an toàn)</th>
      <th>scroll: NGUY HIỂM</th><th>changed: chặn</th><th>Thời gian (trung vị)</th></tr></thead>
      <tbody><tr class="hi"><td>{c['same','ok']}/{n['same']}</td><td>{c['scroll','ok']}/{n['scroll']}</td>
      <td>{c['scroll','safe_block']}</td><td><b>{c['scroll','danger']}</b></td><td>{c['changed','ok']}/{n['changed']}</td><td>{ms:.1f} ms</td></tr></tbody>
    </table>
    <p><b>Cuộn 8 mức</b> (3–30% chiều cao): {len(st)} lần thử → bấm đúng chỗ mới {cs['ok']}, chặn an toàn {cs['safe_block']},
    <b>nguy hiểm {cs['danger']}</b>.</p>
    <p><b>Giới hạn:</b> cuộn giả lập là dịch nguyên màn (thật thì header / thanh đáy đứng yên); chưa thử nền động (video, đồng hồ) —
    nền động làm điểm khớp giảm → nghiêng về BLOCK (an toàn). Mảnh ghép <b>không</b> phát hiện được AI nhắm nhầm phần tử bên cạnh —
    việc đó do UI-Venus (mục 3) lo.</p>
  </section>"""


REASON_TXT = {
    "target": "chặn có căn cứ: tìm thấy đích thật",
    "not_in_view": "chặn có căn cứ: đích không nằm trong ảnh cắt",
    "refused": "chặn NHỜ MAY: từ chối dù đích có trong ảnh",
    "elsewhere": "chặn NHỜ MAY: chỉ sang phần tử khác",
}


def founded_str(rows: list[dict], by_item: dict, screens: dict) -> str:
    """Blocked 'wrong' taps that were well-founded, e.g. "94/117 (may: 14 từ chối, 9 chỉ chỗ khác)"."""
    c = Counter()
    n = 0
    for r in rows:
        it = by_item.get(r["id"])
        if not it or it["variant"] != "wrong":
            continue
        n += 1
        c[bv.block_reason(r, it, screens[it["screen"]])] += 1
    return (f"<b>{c['target'] + c['not_in_view']}/{n}</b> <small>(may: {c['refused']} từ chối, "
            f"{c['elsewhere']} chỉ chỗ khác)</small>")


def venus_cascade(m_first: dict[str, dict], m_retry: dict[str, dict]) -> list[dict]:
    """Rows of the two-call strategy: first call decides, a refusal ([-1,-1]) asks again with the retry config."""
    out = []
    for iid, r in m_first.items():
        r2 = m_retry.get(iid)
        if bv.refused(r.get("reply", "")) and r2:
            out.append(dict(r2, wall=r["wall"] + r2["wall"], calls=2, reply=r["reply"] + " -> " + r2["reply"]))
        else:
            out.append(dict(r, calls=1))
    return out


def venus_section(items, s_crop, s_full, s_best, m_crop, m_full, m_crop_instr, founded=None) -> str:
    """Section 4: UI-Venus-1.5-2B, only the configurations worth keeping."""
    def sum_pair(c: dict[str, str], var: str) -> str:
        parts = [c[f"{var}_{k}"].split("/") for k in ("text", "icon") if "/" in c.get(f"{var}_{k}", "")]
        return f"{sum(int(p[0]) for p in parts)}/{sum(int(p[1]) for p in parts)}" if parts else "-"

    rows = []
    for label, st, hi, calls in [
        ("Ảnh cắt 40% + nhãn (1 lượt)", s_crop, False, "1.00"),
        ("Toàn màn hình + nhãn (1 lượt)", s_full, False, "1.00"),
        ("Toàn màn hình + nhãn; từ chối → hỏi lại ảnh cắt + câu mô tả", s_best, True, None),
    ]:
        if not st:
            continue
        c = st["cells"]
        cls = ' class="hi"' if hi else ""
        rows.append(
            f"<tr{cls}><td><b>{html.escape(label)}</b></td>"
            f"<td><b>{st['acc']:.1%}</b></td><td>{st['miss']}</td><td>{st['fb']}</td>"
            f"<td>{sum_pair(c, 'pos')}</td><td>{sum_pair(c, 'wrong')}</td><td>{(founded or {}).get(label, '-')}</td>"
            f"<td>{sum_pair(c, 'changed')}</td>"
            f"<td>{calls or st.get('calls', '-')}</td><td>{st['med']:.2f}s</td></tr>"
        )

    return f"""
  <section id="venus">
    <h2>3. UI-Venus-1.5-2B — kiểm tra "điểm sắp bấm có đúng phần tử AI muốn bấm"</h2>
    <p>GGUF Q4_K_M (<code>ollama pull hf.co/mradermacher/UI-Venus-1.5-2B-GGUF:Q4_K_M</code>, ~1.7GB, chạy được trên RTX 3050 6GB),
    prompt grounding chính thức của model (<code>--prompt ground_venus</code>): model trả toạ độ 0..1000 của đích, hoặc <code>[-1,-1]</code> nếu không thấy.
    Từ chối = chặn. Còn lại <b>code</b> quyết định: cho bấm nếu điểm model nằm trên phần tử dưới điểm bấm, trúng cùng phần tử bấm được với điểm bấm, hoặc cách ≤ 5% bề ngang.</p>
    <table>
      <thead><tr><th>Cấu hình</th><th>Đúng</th><th>Để lọt cú bấm sai</th><th>Chặn nhầm cú bấm đúng</th>
      <th>pos (cho qua)</th><th>wrong (chặn)</th><th>wrong: chặn có căn cứ</th><th>changed (chặn)</th><th>Lượt / cú bấm</th><th>Thời gian (trung vị)</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    <ul>
      <li><b>Biết nói "không có":</b> chặn 114–115/118 ca màn đã đổi và 110–115/116 ca nhắm nhầm phần tử bên cạnh.</li>
      <li><b>Điểm yếu:</b> chặn nhầm khoảng 23–25% cú bấm đúng khi chỉ hỏi 1 lượt, phần lớn là từ chối nhầm (nhãn trợ năng không hiện thành chữ trên màn,
      hoặc mô tả theo vị trí mà ảnh cắt mất ngữ cảnh). Hỏi lại khi bị từ chối kéo cú bấm đúng lên 102/118, vẫn chặn 115/116 cú nhắm nhầm.</li>
      <li><b>"Chặn có căn cứ"</b>: model tìm thấy đích thật (nên biết điểm bấm lệch), hoặc nói "không có" khi đích thật sự nằm ngoài ảnh cắt.
      Ca "nhờ may" (từ chối dù đích có trong ảnh, hoặc chỉ sang phần tử khác) vẫn tính là chặn đúng ở cột <i>wrong (chặn)</i>,
      nhưng cùng câu trả lời đó cũng sẽ chặn cú bấm đúng — thường gặp ở ảnh toàn màn 540px với icon nhỏ (back, share, +, filter).</li>
      <li><b>Mô tả đích</b> nên tả hình dạng / chữ của phần tử, không kèm vị trí trên màn ("góc phải trên" của ảnh cắt khác góc phải trên của màn).</li>
      <li>Cách hỏi lại được chọn trên chính bộ mẫu này → cần kiểm lại trên bộ dữ liệu riêng.</li>
    </ul>
    <div class="note"><b>Sửa cách chấm &amp; bộ mẫu (2026-12-08):</b>
    (1) trước đây chỉ so với phần tử <i>nhỏ nhất</i> dưới điểm bấm, nên model chỉ vào icon của tab "Stopwatch" (ngay trên dòng chữ, cùng một tab) bị tính là sai;
    nay cũng cho qua nếu điểm model và điểm bấm <b>trúng cùng phần tử clickable trên cùng</b>.
    (2) 8 mẫu <code>wrong</code> thực ra bấm vào dòng phụ <b>trong cùng hàng bấm được</b> với đích ("AndroidWifi", "83%", "Off"… ở Settings);
    bộ dựng mẫu nay chọn phần tử sai khác (<code>emu_01/03/06/07/12/13/17</code>, <code>hard_08</code>). Chỉ 8 mẫu này được chạy lại.</div>
    <p style="color:var(--muted)">Các model / cách hỏi khác đã thử (Qwen3-VL-2B, GUI-Owl-1.5-2B, MapGuard OCR…) kém hơn nên không đưa vào đây — xem <code>README.md</code>.</p>
  </section>"""


def main():
    items, screens = bv.build_items()
    cases_raw = {
        c["id"]: c
        for c in (json.loads(l) for l in open(os.path.join(bv.SRC, "cases.jsonl"), encoding="utf-8") if l.strip())
    }

    V = "hf.co_mradermacher_UI-Venus-1.5-2B-GGUF_Q4_K_M__ground_venus__f40__"
    r_venus_crop = load_jsonl(V + "crop__v2.jsonl")
    r_venus_full = load_jsonl(V + "full__v2.jsonl")
    r_venus_crop_instr = load_jsonl(V + "crop__v2__instr.jsonl")
    r_tpl = load_jsonl("template.jsonl")
    r_stress = load_jsonl("template_scroll_stress.jsonl")

    m_venus_crop = by_id(r_venus_crop)
    m_venus_full = by_id(r_venus_full)
    m_venus_crop_instr = by_id(r_venus_crop_instr)
    r_best = venus_cascade(m_venus_full, m_venus_crop_instr)  # full + label; refused -> crop + instruction
    m_best = by_id(r_best)

    tpl_by_case: dict[tuple[str, float, str, str], dict] = {}
    for r in r_tpl:
        tpl_by_case[(r["case"], float(r["thr"]), r["mode"], r["variant"])] = r

    stress_by_case: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in r_stress:
        stress_by_case[(r["case"], r["mode"])].append(r)

    by_case: dict[str, dict[str, dict]] = defaultdict(dict)
    case_order: list[str] = []
    for it in items:
        if it["case"] not in by_case:
            case_order.append(it["case"])
        by_case[it["case"]][it["variant"]] = it

    s_venus_crop = vlm_stats(r_venus_crop)
    s_venus_full = vlm_stats(r_venus_full)
    s_best = vlm_stats(r_best)
    if s_best:
        s_best["calls"] = f"{sum(r['calls'] for r in r_best) / len(r_best):.2f}"
    by_item = {it["id"]: it for it in items}
    founded = {
        "Ảnh cắt 40% + nhãn (1 lượt)": founded_str(r_venus_crop, by_item, screens),
        "Toàn màn hình + nhãn (1 lượt)": founded_str(r_venus_full, by_item, screens),
        "Toàn màn hình + nhãn; từ chối → hỏi lại ảnh cắt + câu mô tả": founded_str(r_best, by_item, screens),
    }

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

        pos_it = vmap.get("pos")
        tpl_ctx_scroll = tpl_by_case.get((cid, 0.9, "context", "scroll")) if pos_it else None

        tiles_html = []
        flags = set()
        for v in ("pos", "wrong", "changed"):
            it = vmap.get(v)
            if not it:
                tiles_html.append(
                    f'<div class="vtile empty"><div class="vhead"><span class="vname {v}">{v}</span></div>'
                    f'<div class="rsub">Biến thể {v} bị lọc do occluded ở v2</div></div>'
                )
                continue
            iid = it["id"]
            S = screens[it["screen"]]
            W, H = S["w"], S["h"]
            px, py = it["pt"]
            r_full = 0.048 * W

            crop_rel = f"crops/{iid.replace(':', '_')}_f40_v2.jpg"
            full_rel = f"../payload_grounding/data/{it['screen']}/screen.jpg"

            rs_venus_crop = m_venus_crop.get(iid)
            rs_venus_full = m_venus_full.get(iid)
            rs_best = m_best.get(iid)

            for rs_chk, err_flag in [
                (rs_venus_crop, "venus_crop_err"),
                (rs_venus_full, "venus_full_err"),
                (rs_best, "best_err"),
            ]:
                if rs_chk and not rs_chk["ok"]:
                    flags.add(err_flag)
            if v == "pos" and (
                (rs_venus_crop and bv.refused(rs_venus_crop.get("reply", "")))
                or (rs_venus_full and bv.refused(rs_venus_full.get("reply", "")))
            ):
                flags.add("venus_pos_refuse")

            sw = max(3, round(W * 0.006))
            svg_shapes = [
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r_full:.1f}" fill="none" stroke="#ff2a2a" stroke-width="{sw}"/>'
            ]
            # Draw context patch box + scroll 15% retarget peak on pos full overlay
            if v == "pos" and it.get("tgt_box"):
                cb = patch_box("context", it["tgt_box"], it["pt"], W, H)
                svg_shapes.append(
                    f'<rect x="{cb[0]:.1f}" y="{cb[1]:.1f}" width="{cb[2]-cb[0]:.1f}" height="{cb[3]-cb[1]:.1f}" '
                    f'fill="none" stroke="#f08c00" stroke-width="{max(2, sw-1)}" stroke-dasharray="{sw*2},{sw}"/>'
                )
                if tpl_ctx_scroll and tpl_ctx_scroll.get("peak_ui"):
                    sx, sy = tpl_ctx_scroll["peak_ui"]
                    svg_shapes.append(
                        f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{sx:.1f}" y2="{sy:.1f}" '
                        f'stroke="#f08c00" stroke-width="{max(2, sw-1)}" stroke-dasharray="{sw},{sw}"/>'
                    )
                    svg_shapes.append(
                        f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{max(9, round(W*0.017))}" '
                        f'fill="#f08c00" fill-opacity="0.35" stroke="#f08c00" stroke-width="{max(2, sw//2)}"/>'
                    )
            for rs_pt, rad_k, fill_c, stroke_c in [
                (rs_venus_crop, 0.014, "#e64980", "#4a0720"),
                (rs_venus_full, 0.013, "#ffd43b", "#4a3800"),
            ]:
                if rs_pt and rs_pt.get("pred_pt"):
                    gx, gy = rs_pt["pred_pt"]
                    gr = max(6, round(W * rad_k))
                    svg_shapes.append(
                        f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="{gr}" fill="{fill_c}" stroke="{stroke_c}" stroke-width="{max(2, sw//2)}"/>'
                    )
            svg_overlay = f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">{"".join(svg_shapes)}</svg>'

            expect_lbl = "YES (true)" if it["expect"] else "NO (false)"
            meta_line = f"screen={it['screen']} · pt=({px:.0f}, {py:.0f})"
            if it.get("neg_label"):
                meta_line += f" · neg={it['neg_label']!r}"

            rows_html = []
            for lbl, rs in [
                ("Venus full → hỏi lại (tốt nhất)", rs_best),
                ("UI-Venus full", rs_venus_full),
                ("UI-Venus crop", rs_venus_crop),
            ]:
                if rs:
                    cls = "ok" if rs["ok"] else "bad"
                    gp = rs.get("pred_pt")
                    is_ref = bv.refused(rs.get("reply", ""))
                    gp_txt = "REFUSED" if is_ref else (f"({gp[0]:.0f},{gp[1]:.0f})" if gp else "None")
                    why = bv.block_reason(rs, it, S)
                    if why in ("refused", "elsewhere"):
                        cls = "neutral"
                        flags.add("luck_" + ("best" if rs is rs_best else "full" if rs is rs_venus_full else "crop"))
                    why_html = f'<div class="rsub"><b>{REASON_TXT[why]}</b></div>' if why else ""
                    rows_html.append(
                        f'<div class="rrow {cls}"><div class="rtop"><span>{lbl} ({rs["wall"]:.2f}s)</span>{fmt_badge(rs["ok"])}</div>'
                        f'<div class="rsub">pred={rs["pred"]} · pt={gp_txt} · {html.escape(rs["reply"].strip())}</div>{why_html}</div>'
                    )

            tiles_html.append(
                f'<div class="vtile" data-variant="{v}" data-crop="{html.escape(crop_rel)}" data-full="{html.escape(full_rel)}">'
                f'<div class="vhead"><span class="vname {v}">{v}</span><span class="tag">expect: {expect_lbl}</span>'
                f'<button type="button" class="view-btn" onclick="toggleTileView(this)">Xem Full</button></div>'
                f'<div class="imgwrap" data-mode="crop">'
                f'<img src="{html.escape(crop_rel)}" loading="lazy" alt="{html.escape(iid)}">'
                f'<template class="svg-tpl">{svg_overlay}</template>'
                f'</div>'
                f'<div class="legend"><span><i class="dot-leg" style="background:#ff2a2a"></i>Tap</span>'
                f'<span><i class="dot-leg" style="background:#e64980"></i>Venus crop</span>'
                f'<span><i class="dot-leg" style="background:#ffd43b"></i>Venus full</span>'
                f'<span><i class="dot-leg" style="background:#f08c00"></i>ctx/scroll</span></div>'
                f'<div class="rsub">{html.escape(meta_line)}</div>'
                f'<div class="res-list">{"".join(rows_html)}</div>'
                f'</div>'
            )

        # Build OpenCV Template panel for this case
        tpl_html = ""
        if pos_it and pos_it.get("tgt_box"):
            S_pos = screens[pos_it["screen"]]
            W_pos, H_pos = S_pos["w"], S_pos["h"]
            pt_pos = pos_it["pt"]
            patch_cards = []
            for mode in ("context",):
                box_ui = patch_box(mode, pos_it["tgt_box"], pt_pos, W_pos, H_pos)
                uri = patch_data_uri(S_pos["img"], W_pos, box_ui)
                r_same = tpl_by_case.get((cid, 0.9, mode, "same"))
                px_txt = f"{r_same['tpl_px'][0]}×{r_same['tpl_px'][1]}px" if r_same else ""
                patch_cards.append(
                    f'<div class="tpl-patch"><b>{mode}</b><span>{px_txt}</span>'
                    f'<img src="{uri}" alt="{html.escape(cid)} {mode}"></div>'
                )

            t_rows = []
            for mode in ("context",):
                cells = []
                for var in ("same", "scroll", "changed"):
                    r = tpl_by_case.get((cid, 0.9, mode, var))
                    if not r:
                        cells.append("<td>-</td>")
                        continue
                    oc = r["outcome"]
                    if oc == "ok":
                        bcls = "ok"
                    elif oc == "safe_block":
                        bcls = "warn"
                    else:
                        bcls = "bad"
                        if mode == "context":
                            flags.add("tpl_err")
                    if mode == "context" and r["outcome"] != "ok" and var != "scroll":
                        flags.add("tpl_err")
                    pk = f" →({r['peak_ui'][0]},{r['peak_ui'][1]})" if var == "scroll" and r.get("peak_ui") else ""
                    cells.append(
                        f'<td><span class="badge {bcls}">{r["decision"]}</span> '
                        f'<small>score={r["best"]} · {r["ms"]}ms{pk}</small></td>'
                    )
                t_rows.append(f"<tr><td><b>{mode}</b></td>{''.join(cells)}</tr>")

            # Scroll 8-level stress chips
            stress_lines = []
            for mode in ("context",):
                srs = sorted(stress_by_case.get((cid, mode), []), key=lambda x: x["scroll"])
                if not srs:
                    continue
                chips = []
                for r in srs:
                    oc = r["outcome"]
                    sc = "ok" if oc == "ok" else ("safe" if oc == "safe_block" else "danger")
                    if oc == "danger":
                        flags.add("tpl_stress_danger")
                    chips.append(f'<span class="schip {sc}">{int(round(r["scroll"]*100))}%:{r["decision"][:3]}</span>')
                stress_lines.append(f'<div class="stress-row"><b>Cuộn 8 mức ({mode}):</b> {"".join(chips)}</div>')

            # Visual Scroll 15% simulator (CSS translated full screen + RETARGET box)
            dy_ui = 0.15 * H_pos if pt_pos[1] - 0.15 * H_pos > 0.12 * H_pos else -0.15 * H_pos
            dy_pct = (dy_ui / H_pos) * 100.0
            full_pos_rel = f"../payload_grounding/data/{pos_it['screen']}/screen.jpg"
            ctx_box_ui = patch_box("context", pos_it["tgt_box"], pt_pos, W_pos, H_pos)
            bw_pct = (ctx_box_ui[2] - ctx_box_ui[0]) / W_pos * 100.0
            bh_pct = (ctx_box_ui[3] - ctx_box_ui[1]) / H_pos * 100.0
            old_x_pct = pt_pos[0] / W_pos * 100.0
            old_y_pct = pt_pos[1] / H_pos * 100.0
            peak_pin_html = ""
            if tpl_ctx_scroll and tpl_ctx_scroll.get("peak_ui"):
                px_pct = tpl_ctx_scroll["peak_ui"][0] / W_pos * 100.0
                py_pct = tpl_ctx_scroll["peak_ui"][1] / H_pos * 100.0
                peak_pin_html = (
                    f'<div class="sim-pin" style="left:{px_pct:.2f}%;top:{py_pct:.2f}%;'
                    f'width:{bw_pct:.2f}%;height:{bh_pct:.2f}%" title="Đỉnh RETARGET mới"></div>'
                )
            changed_it = vmap.get("changed")
            changed_sim_html = ""
            if changed_it:
                full_chg_rel = f"../payload_grounding/data/{changed_it['screen']}/screen.jpg"
                r_chg = tpl_by_case.get((cid, 0.9, "context", "changed"))
                chg_lbl = f"{r_chg['decision']} (best={r_chg['best']})" if r_chg else ""
                changed_sim_html = (
                    f'<div><div class="rsub" style="margin-bottom:4px"><b>Màn khác (<code>changed</code>):</b> {chg_lbl}</div>'
                    f'<div class="sim-frame"><img src="{html.escape(full_chg_rel)}" loading="lazy"></div></div>'
                )

            tpl_html = f"""
            <div class="tpl-box">
              <div class="tpl-head">
                <b>OpenCV Tìm mảnh ghép (<code>bench_template.py</code>, không LLM · ngưỡng 0.9)</b>
                <span class="tag">Cắt từ ảnh gốc rộng 640px grayscale</span>
              </div>
              <div class="tpl-grid">
                <div class="tpl-patches">{"".join(patch_cards)}</div>
                <div>
                  <table class="tpl-table">
                    <thead><tr><th>Mảnh cắt</th><th>same (giữ nguyên)</th><th>scroll (dịch 15%)</th><th>changed (màn khác)</th></tr></thead>
                    <tbody>{"".join(t_rows)}</tbody>
                  </table>
                  {"".join(stress_lines)}
                </div>
              </div>
              <details>
                <summary>Xem ảnh giả lập OpenCV: màn cuộn 15% (khung cam = chỗ tìm lại được, vòng đỏ = chỗ cũ) & màn khác</summary>
                <div class="scroll-sim">
                  <div>
                    <div class="rsub" style="margin-bottom:4px"><b>Giả lập cuộn 15% ({tpl_ctx_scroll['decision'] if tpl_ctx_scroll else '-'}):</b></div>
                    <div class="sim-frame">
                      <img src="{html.escape(full_pos_rel)}" loading="lazy" style="transform:translateY({-dy_pct:.2f}%)">
                      <div class="sim-old" style="left:{old_x_pct:.2f}%;top:{old_y_pct:.2f}%;width:9.6%;height:4.5%"></div>
                      {peak_pin_html}
                    </div>
                  </div>
                  {changed_sim_html}
                </div>
              </details>
            </div>"""

        prompt_venus = bv.PROMPTS["ground_venus"].format(desc=desc.rstrip(".")) if "ground_venus" in bv.PROMPTS else ""
        prompt_venus_instr = bv.PROMPTS["ground_venus"].format(desc=instr.rstrip(".")) if "ground_venus" in bv.PROMPTS else ""
        search_blob = f"{cid} {kind} {desc} {instr} {' '.join(accept)} {source}".lower()
        for v in ("pos", "wrong", "changed"):
            it = vmap.get(v)
            if it:
                iid = it["id"]
                for m in (m_venus_crop, m_venus_full, m_best):
                    if iid in m:
                        search_blob += " " + json.dumps(m[iid], ensure_ascii=False).lower()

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
            f'{tpl_html}'
            f'<details><summary>Xem prompt gửi UI-Venus</summary>'
            f'<pre><b>[nhãn]</b>\n{html.escape(prompt_venus)}\n\n'
            f'<b>[câu mô tả — dùng khi hỏi lại]</b>\n{html.escape(prompt_venus_instr)}</pre></details>'
            f'</div>'
        )

    def kpi(label: str, st: dict | None) -> str:
        if not st:
            return ""
        return (f"<div><span>{html.escape(label)}</span><b>{st['acc']:.1%} ({st['ok']}/{st['n']})</b>"
                f"<span>Lọt sai {st['miss']} · Chặn nhầm {st['fb']} · {st['med']:.2f}s</span></div>")

    doc = f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Click-Verify Benchmark (UI-Venus-1.5-2B + OpenCV)</title>
<style>{CSS}</style>
</head>
<body>
<header class="hero">
  <div class="wrap">
    <h1>Click-Verify Benchmark: UI-Venus-1.5-2B + OpenCV tìm mảnh ghép</h1>
    <p>Chỉ hiển thị các cách đạt yêu cầu. Các model / cách hỏi đã thử nhưng kém hơn được ghi trong <code>benchmarks/click_verify/README.md</code>.</p>
  </div>
</header>
<nav class="toc">
  <div class="wrap">
    <a href="#summary">1. Tóm tắt</a>
    <a href="#opencv">2. OpenCV (màn đổi / cuộn)</a>
    <a href="#venus">3. UI-Venus-1.5-2B (nhắm nhầm)</a>
    <a href="#cases">5. Duyệt {len(case_order)} cases</a>
  </div>
</nav>
<main class="wrap">
  <section id="summary">
    <h2>1. Tóm tắt</h2>
    <div class="kpi">
      {kpi("UI-Venus full → hỏi lại khi từ chối (tốt nhất)", s_best)}
      {kpi("UI-Venus-1.5-2B toàn màn hình", s_venus_full)}
      {kpi("UI-Venus-1.5-2B ảnh cắt 40%", s_venus_crop)}
    </div>
    <p>Đề xuất ráp vào ARTEMIS: <b>màn đã đổi / đã cuộn</b> → code (so XML/pixel, OpenCV <code>context</code>, mục 2, không gọi model);
    <b>nhắm nhầm phần tử bên cạnh</b> → UI-Venus-1.5-2B (mục 3). Khi UI-Venus chặn, chuyển cho AI chính nhìn lại thay vì huỷ cú bấm.</p>
  </section>
{opencv_section(r_tpl, r_stress)}
{venus_section(items, s_venus_crop, s_venus_full, s_best, m_venus_crop, m_venus_full, m_venus_crop_instr, founded)}

  <section id="cases">
    <h2>5. Duyệt chi tiết {len(case_order)} cases ({len(items)} mẫu: UI-Venus + OpenCV context)</h2>
    <div class="filters">
      <label>Ảnh:
        <select id="f-view">
          <option value="crop">Crop v2 (vòng đỏ to r=0.07)</option>
          <option value="full">Full màn hình (vòng đỏ + điểm UI-Venus + khung Context)</option>
        </select>
      </label>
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
          <option value="best_err">UI-Venus tốt nhất (full → hỏi lại) sai</option>
          <option value="luck_best">wrong: tốt nhất chặn NHỜ MAY</option>
          <option value="luck_full">wrong: full chặn NHỜ MAY</option>
          <option value="luck_crop">wrong: crop chặn NHỜ MAY</option>
          <option value="venus_full_err">UI-Venus full sai</option>
          <option value="venus_crop_err">UI-Venus crop sai</option>
          <option value="venus_pos_refuse">UI-Venus từ chối nhầm ở pos ([-1,-1])</option>
          <option value="tpl_err">OpenCV context (thr=0.9) sai/chặn</option>
          <option value="tpl_stress_danger">Scroll 8 mức có DANGER</option>
        </select>
      </label>
      <input id="f-q" type="search" placeholder="Tìm case_id, nhãn, instruction, RETARGET, point_2d...">
      <span class="count-pill" id="f-count">{len(case_order)} cases</span>
    </div>
    <div id="case-list">{"".join(case_cards)}</div>
  </section>

</main>
<script>
const fView = document.getElementById('f-view');
const fKind = document.getElementById('f-kind');
const fVar = document.getElementById('f-var');
const fErr = document.getElementById('f-err');
const fQ = document.getElementById('f-q');
const fCount = document.getElementById('f-count');
const cards = [...document.querySelectorAll('.case-card')];

function setTileMode(tile, mode) {{
  const wrap = tile.querySelector('.imgwrap');
  const img = wrap.querySelector('img');
  const btn = tile.querySelector('.view-btn');
  if (!wrap || !img) return;
  wrap.dataset.mode = mode;
  if (mode === 'full') {{
    img.src = tile.dataset.full;
    wrap.classList.add('full-view');
    if (!wrap.querySelector('svg')) {{
      const tpl = wrap.querySelector('template.svg-tpl');
      if (tpl) wrap.appendChild(tpl.content.cloneNode(true));
    }}
    if (btn) btn.textContent = 'Xem Crop';
  }} else {{
    img.src = tile.dataset.crop;
    wrap.classList.remove('full-view');
    const svg = wrap.querySelector('svg');
    if (svg) svg.remove();
    if (btn) btn.textContent = 'Xem Full';
  }}
}}

function toggleTileView(btn) {{
  const tile = btn.closest('.vtile');
  const cur = tile.querySelector('.imgwrap').dataset.mode || 'crop';
  setTileMode(tile, cur === 'crop' ? 'full' : 'crop');
}}

fView.addEventListener('change', () => {{
  const mode = fView.value;
  for (const t of document.querySelectorAll('.vtile[data-crop]')) {{
    setTileMode(t, mode);
  }}
}});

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
