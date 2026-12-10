"""Overview page for the icon A/B test of Qwen 35B on 110 grounding cases: report/icon_ab/index.html.

Reads report/icon_ab/results_35b_<variant>.jsonl for every variant present and the per-variant detail reports
(report_35b_<variant>.html, written by test_wire_llm.py). Shows accuracy (all / text targets / icon targets),
input tokens, time per call, then one row per case with ok / wrong per variant.
    uv run python benchmarks/img_to_svg/make_icon_ab_report.py
"""

from __future__ import annotations

import base64
import html
import json
import statistics as st
from pathlib import Path

HERE = Path(__file__).resolve().parent
AB = HERE / "report" / "icon_ab"
CASES = HERE.parent / "payload_grounding" / "cases.jsonl"

VARIANTS = [  # file suffix, title, what was sent
    ("noicon", "Chưa có tên icon", "Wireframe như trước: icon chỉ là hình vẽ (chuỗi toạ độ path)."),
    ("icon", "Có tên icon", "Thêm data-icon=\"tên\" (Dekho S ≥ 0.95 → SigLIP 2, nhận trên ảnh thật); vẫn giữ hình vẽ."),
    ("compact", "Tên icon + rút gọn", "Icon đã có tên chỉ còn khung <rect data-icon=...>, bỏ chuỗi toạ độ."),
    ("attach", "Gắn icon vào chữ (bản 1)",
     "Như rút gọn, và icon sát ngay trên / ngay trước chữ được ghi thành data-icon của chính dòng chữ đó."),
    ("attach2", "★ Bản 2: gắn icon vào chữ + 3 chốt (đề xuất dùng)",
     "Như bản 1, thêm: bấm vào tâm khung gộp icon + chữ; chỉ gộp icon cùng tên và cùng độ đặc (sao đầy / rỗng); "
     "chỉ gộp trong cùng khung chứa."),
]


def load(v: str) -> dict | None:
    p = AB / f"results_35b_{v}.jsonl"
    if not p.exists():
        return None
    return {r["step"]: r for r in map(json.loads, p.read_text(encoding="utf-8").splitlines()) if r.get("step")}


def _trim(svg: str) -> str:
    """Same light trim as test_wire_llm.trim_wire_svg (what the model receives)."""
    import re
    out = []
    for ln in svg.splitlines():
        if 'data-state="status-bar"' in ln or re.fullmatch(r'<rect width="\d+" height="\d+" fill="#fff"/>', ln.strip()):
            continue
        ln = re.sub(r' (?:xmlns|font-family|textLength)="[^"]*"| lengthAdjust="spacingAndGlyphs"', "", ln)
        if ln.strip():
            out.append(ln)
    return "\n".join(out)


def example_html() -> str:
    """Before / after lines of one tab on the first screen that has an attachment."""
    log = json.loads((AB / "attach_log2.json").read_text(encoding="utf-8"))
    for sid, items in sorted(log.items()):
        it = next((x for x in items if x["how"] == "above"), None)
        if not it:
            continue
        before = (AB / "compact" / sid / "screen_wire.svg").read_text(encoding="utf-8").splitlines()
        after = (AB / "attach2" / sid / "screen_wire.svg").read_text(encoding="utf-8").splitlines()
        pick = lambda L, i: [ln.strip() for ln in L if f'data-i="{i}"' in ln]
        b = pick(before, it["icon_i"]) + pick(before, it["text_i"])
        a = pick(after, it["text_i"])
        esc = lambda L: html.escape("\n".join(_trim(x) for x in L))
        return (f'<div style="margin-top:8px">Ví dụ màn <code>{sid}</code>, tab "{html.escape(it["text"])}":'
                f'<pre class="code">Trước (rút gọn): 2 phần tử\n{esc(b)}</pre>'
                f'<pre class="code">Bản 2: 1 phần tử\n{esc(a)}</pre></div>')
    return ""


def screen_viewer() -> str:
    """Per screen: real screenshot | SVG without icon names | compact | version 2 with tap boxes drawn."""
    import re
    from PIL import Image
    log = json.loads((AB / "attach_log2.json").read_text(encoding="utf-8"))
    screens, opts = [], []
    for d in sorted((AB / "attach2").iterdir()):
        if not d.is_dir():
            continue
        sid = d.name
        jpg = HERE / "report" / "output" / sid / "screen.jpg"
        im = Image.open(jpg).convert("RGB")
        im.thumbnail((360, 800))
        import io
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=70)
        img = base64.b64encode(buf.getvalue()).decode()
        svgs = {v: (AB / v / sid / "screen_wire.svg").read_text(encoding="utf-8") for v in ("noicon", "compact", "attach2")}
        vb = re.search(r'viewBox="([^"]+)"', svgs["attach2"]).group(1)
        tap = json.loads((d / "tap_boxes.json").read_text()) if (d / "tap_boxes.json").exists() else {}
        items = log.get(sid, [])
        names = {}
        for x in items:
            names.setdefault(x["text_i"], []).append(x["icon"])
        fs = max(14, int(float(re.search(r'width="(\d+)"', svgs["attach2"]).group(1)) / 45))
        over = "".join(f'<rect x="{b[0]}" y="{b[1]}" width="{b[2]-b[0]}" height="{b[3]-b[1]}" fill="#40c05722" stroke="#2b8a3e" stroke-width="3"/>'
                       f'<circle cx="{(b[0]+b[2])/2}" cy="{(b[1]+b[3])/2}" r="{fs/2.5:.0f}" fill="#e03131"/>'
                       f'<text x="{b[0]+3}" y="{b[1]+fs}" font-size="{fs}" fill="#1c7c33" font-family="sans-serif" font-weight="bold">'
                       f'{html.escape(", ".join(names.get(i, [])))}</text>' for i, b in tap.items())
        uri = {v: "data:image/svg+xml;base64," + base64.b64encode(t.encode()).decode() for v, t in svgs.items()}
        lst = "".join(f'<li><b>{html.escape(x["icon"])}</b> → "{html.escape(x["text"][:40])}" <span class="sub">({x["how"]}, data-i={x["text_i"]})</span></li>' for x in items)
        ntok = {v: len(_trim(s)) for v, s in svgs.items()}
        screens.append(f'''<div class="scr" data-sid="{sid}" style="display:none">
<div class="sub">Độ dài SVG gửi model (ký tự): chưa tên icon {ntok["noicon"]} · rút gọn {ntok["compact"]} · bản 2 {ntok["attach2"]} ·
{len(items)} icon gắn vào chữ</div>
<div class="grid4">
<figure><figcaption>Ảnh thật</figcaption><img src="data:image/jpeg;base64,{img}"></figure>
<figure><figcaption>SVG chưa có tên icon</figcaption><div class="svgbox"><img src="{uri["noicon"]}"></div></figure>
<figure><figcaption>Tên icon + rút gọn <span class="sub">(khung nét đứt = icon đã có tên)</span></figcaption><div class="svgbox"><img src="{uri["compact"]}"></div></figure>
<figure><figcaption>★ Bản 2</figcaption><div class="sub">Icon gắn vào chữ không còn vẽ riêng; chữ xanh = tên icon ghi trong
data-icon của dòng chữ, khung xanh = vùng bấm gộp, chấm đỏ = điểm bấm.</div>
<div class="svgbox"><img src="{uri["attach2"]}"><svg class="overlay" viewBox="{vb}">{over}</svg></div></figure>
</div>
<ul class="att">{lst or "<li class=sub>Màn này không có icon nào gắn vào chữ.</li>"}</ul>
<details><summary>SVG bản 2 gửi model (nguyên văn)</summary><pre class="code">{html.escape(_trim(svgs["attach2"]))}</pre></details>
</div>''')
        opts.append(f'<option value="{sid}">{sid} ({len(items)} icon gắn)</option>')
    return ('<h2>Xem SVG từng màn</h2><select id="scrsel">' + "".join(opts) + "</select>" + "".join(screens)
            + """<script>const sel=document.getElementById('scrsel');function showScr(){document.querySelectorAll('.scr').forEach(d=>
d.style.display=d.dataset.sid===sel.value?'':'none');}sel.onchange=showScr;showScr();</script>""")


def main():
    cases = {c["id"]: c for c in map(json.loads, CASES.read_text(encoding="utf-8").splitlines())}
    runs = [(v, t, d, R) for v, t, d in VARIANTS if (R := load(v))]
    ids = sorted(set.intersection(*(set(R) for *_, R in runs)))

    def grp(k):
        return "icon" if any("icon" in t for t in cases[k].get("tags", [])) else "text"

    n_icon = sum(grp(k) == "icon" for k in ids)
    summ = []
    for v, t, d, R in runs:
        ok = sum(R[k]["ok"] for k in ids)
        oki = sum(R[k]["ok"] for k in ids if grp(k) == "icon")
        tok = st.median(R[k]["in_tok"] for k in ids)
        wm, wa = st.median(R[k]["wall"] for k in ids), st.mean(R[k]["wall"] for k in ids)
        link = f'report_35b_{v}.html'
        summ.append(f'<tr><td><b>{html.escape(t)}</b><div class="sub">{html.escape(d)}</div></td>'
                    f'<td class="n"><b>{ok}</b>/{len(ids)}</td><td class="n">{ok - oki}/{len(ids) - n_icon}</td>'
                    f'<td class="n">{oki}/{n_icon}</td><td class="n">{tok:.0f}</td><td class="n">{wm:.2f}s / {wa:.2f}s</td>'
                    f'<td><a href="{link}">chi tiết</a></td></tr>')

    rows = []
    for k in ids:
        marks = "".join(f'<td class="{"ok" if R[k]["ok"] else "bad"}">{"✓" if R[k]["ok"] else "✗"}'
                        f'<div class="sub">#{R[k].get("idx")}</div></td>' for *_, R in runs)
        diff = len({R[k]["ok"] for *_, R in runs}) > 1
        rows.append(f'<tr data-diff="{int(diff)}" data-g="{grp(k)}"><td><code>{k}</code> <span class="sub">{grp(k)}</span></td>'
                    f'<td>{html.escape(cases[k]["instruction"][:110])}</td>{marks}</tr>')
    head = "".join(f"<th>{html.escape(t)}</th>" for _, t, *_ in runs)

    viewer = screen_viewer()
    review = AB / "attach_review.png"
    review_html = ""
    if review.exists():
        b64 = base64.b64encode(review.read_bytes()).decode()
        review_html = (f'<h2>Các icon được gắn vào chữ (bản 1, xem bằng mắt)</h2><p class="sub">Mỗi ô: ảnh thật quanh icon, '
                       f'tên icon, "above"/"before" + dòng chữ được gắn.</p><img class="sheet" src="data:image/png;base64,{b64}">')

    doc = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Qwen 35B chọn phần tử: tên icon trong SVG</title>
<style>
body{{margin:0;background:#f4f6fb;color:#1c2333;font:14px/1.5 system-ui,"Segoe UI",sans-serif}}
.wrap{{max-width:1400px;margin:0 auto;padding:0 18px 40px}}
.hero{{background:linear-gradient(135deg,#2b4c7e,#5f3dc4);color:#fff;padding:20px 0}} .hero h1{{margin:0 0 6px;font-size:1.45rem}}
.hero p{{margin:3px 0;max-width:1100px;opacity:.93}} h2{{margin:22px 0 8px;font-size:1.1rem}}
table{{border-collapse:collapse;background:#fff;width:100%}} th,td{{border:1px solid #e3e7ef;padding:6px 8px;vertical-align:top;text-align:left}}
th{{background:#eef1f8;position:sticky;top:0}} td.n{{white-space:nowrap}} .sub{{color:#5b6577;font-size:12px}}
td.ok{{background:#ebfbee;color:#2b8a3e;text-align:center}} td.bad{{background:#fff5f5;color:#c92a2a;text-align:center}}
.note{{background:#fff8e6;border:1px solid #f0d58a;border-radius:8px;padding:8px 12px;margin:10px 0}}
.filters button{{margin:0 6px 8px 0;padding:4px 10px;border:1px solid #c5cbe0;border-radius:6px;background:#fff;cursor:pointer}}
.filters button.on{{background:#3b5bdb;color:#fff}} img.sheet{{max-width:100%;border:1px solid #e3e7ef}}
pre.code{{background:#1e2230;color:#e6e9f2;padding:8px 10px;border-radius:6px;white-space:pre-wrap;font-size:12px;max-height:420px;overflow:auto}}
.grid4{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}} figure{{margin:0;background:#fff;border:1px solid #e3e7ef;padding:6px}}
figcaption{{font-weight:600;margin-bottom:4px}} figure img{{width:100%;height:auto;display:block;border:1px solid #eee}}
.svgbox{{position:relative}} .svgbox svg.overlay{{position:absolute;left:0;top:0;width:100%;height:100%}}
#scrsel{{padding:5px;font-size:14px;margin-bottom:8px}} ul.att{{margin:8px 0 0 18px}}
</style></head><body>
<div class="hero"><div class="wrap"><h1>Qwen 35B chọn phần tử trên SVG: có tên icon và không</h1>
<p>{len(ids)} ca (benchmarks/payload_grounding/cases.jsonl), model Qwen4-35B-A3B qua server, chỉ gửi SVG (không ảnh), không thinking.
Mọi bản SVG sinh từ cùng một lần chuyển ảnh → SVG (make_icon_ab_svgs.py). Chỉ có ảnh, không dùng XML của điện thoại.</p></div></div>
<div class="wrap">
<div class="note" style="background:#f3f0ff;border-color:#b197fc"><b>"Bản 2" là gì?</b> Là SVG gửi 35B ở dòng cuối bảng
(thư mục <code>attach2/</code>). Từ bản "tên icon + rút gọn", thêm 4 việc:
<ol style="margin:6px 0 0 18px;padding:0">
<li><b>Gắn icon vào chữ đi kèm:</b> icon sát ngay trên chữ (tab, ô lưới app) hoặc sát ngay trước chữ (hàng menu, ★ 4.8, 🚚 3-5 ngày)
không còn là phần tử riêng; tên icon thành <code>data-icon</code> của dòng chữ. Icon sau chữ và icon hành động (back, close, more,
like, share, checkbox, nút gạt…) luôn giữ riêng.</li>
<li><b>Bấm vào tâm khung gộp icon + chữ</b> (<code>tap_boxes.json</code>, không gửi cho model) thay vì tâm dòng chữ (sát mép dưới tab).</li>
<li><b>Chỉ gộp icon lặp</b> (★★★ → <code>star x3</code>) khi cùng tên <b>và</b> cùng độ đặc (sao đầy / sao rỗng, đo trên ảnh thật).</li>
<li><b>Chỉ gộp trong cùng khung chứa</b> (không gắn icon của thẻ này vào chữ của thẻ bên cạnh).</li></ol>
{example_html()}
Xem từng màn ở mục "Xem SVG từng màn" bên dưới.</div>
<h2>Tổng kết</h2>
<table><tr><th>SVG gửi 35B</th><th>Đúng</th><th>Đích có chữ</th><th>Đích là icon</th><th>Token vào (trung vị)</th><th>Thời gian/lần (trung vị / TB)</th><th></th></tr>
{"".join(summ)}</table>
<div class="note">Cùng một bản SVG chạy hai lần (chỉ khác một dòng CSS vẽ khung) đã chênh 3 ca (92 và 95): chênh lệch
khoảng ±3 ca là dao động của model, không phải khác biệt thật. Số token và thời gian thì ổn định hơn.</div>
<h2>Từng ca</h2>
<div class="filters"><button class="on" data-f="all">Tất cả</button><button data-f="diff">Chỉ ca các bản khác nhau</button>
<button data-f="icon">Đích là icon</button></div>
<table><thead><tr><th>Ca</th><th>Yêu cầu</th>{head}</tr></thead><tbody id="tb">{"".join(rows)}</tbody></table>
{viewer}
{review_html}
</div>
<script>
document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{{
 document.querySelectorAll('.filters button').forEach(x=>x.classList.remove('on'));b.classList.add('on');const f=b.dataset.f;
 document.querySelectorAll('#tb tr').forEach(tr=>tr.style.display=(f==='all'||(f==='diff'&&tr.dataset.diff==='1')||(f==='icon'&&tr.dataset.g==='icon'))?'':'none');}});
</script></body></html>"""
    out = AB / "index.html"
    out.write_text(doc, encoding="utf-8")
    print(f"Wrote {out}")
    for v, t, _, R in runs:
        print(f"  {t:36s} {sum(R[k]['ok'] for k in ids)}/{len(ids)}")


if __name__ == "__main__":
    main()
