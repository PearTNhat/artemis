"""Report v3: Qwen 35B picks the element to tap from an image-only SVG (no phone XML).

Writes report/bao_cao_wire_llm_35b_v3.html with the same layout as test_wire_llm's report (summary, Inspector with
SVG + real screenshot + prompt + data-i list, per-tag table, filterable case cards with SVG and screenshot), one mode
per SVG version in report/icon_ab, plus ARTEMIS (XML + OCR + image) for reference. Adds a section answering
"does SVG help" and a table of every miss of version 2 with its cause and fix; the cause also shows on the case card.
Causes were assigned by reading each miss (FAIL_NOTES below); rerun after a new test and update the notes.
    uv run python benchmarks/img_to_svg/make_report_v3.py
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_wire_llm as w  # noqa: E402

bench = w.bench
AB = HERE / "report" / "icon_ab"
OUT = HERE / "report" / "bao_cao_wire_llm_35b_v3.html"
ARTEMIS_35B = HERE.parent / "payload_grounding" / "results" / "qwen4-35b-v2-wire110.jsonl"

VARIANTS = [  # (results key, folder in report/icon_ab, title, subtitle); older versions removed, history in README.md
    ("attach12", "attach12", "★ Bản 12: gom ảnh, nút trên ảnh, giá, tên thành một thẻ (card)",
     "Chỉ SVG từ ảnh, không XML: tên icon từ ảnh thật, icon gắn vào chữ, thanh điều hướng / lớp phủ, data-pos, ô số, ≥/★, thẻ món (card_group.py)"),
    ("attach13_r1", "attach13", "Bản 13 gộp icon (lần 1)", "Bản 12 + sửa L-133 / L-137 của bộ chuyển; icon gắn vào chữ"),
    ("sep13_r1", "sep13", "Bản 13 tách icon (lần 1)", "Như bản 13 gộp nhưng không chạy attach_icons_to_text: icon là phần tử riêng"),
    ("btn13_r1", "btn13", "Bản 13 chỉ gửi nút (lần 1)", "Bản 13 gộp, bỏ mọi phần tử không có data-i (chữ thường, đường kẻ, nền)"),
    ("list13_r1", "attach13", "Bản 13 danh sách rút gọn (lần 1)",
     "Không gửi SVG: danh sách [N] loại \"nhãn\" icon= state= (x1,y1,x2,y2) + dòng chữ thường; Inspector hiện SVG bản 13 gộp cho dễ xem"),
]
COMPARE = [  # (title, results keys of the repeated runs, folder)
    ("Gộp icon (bản 13, như đang chạy thật)", ["attach13_r1", "attach13_r2"], "attach13"),
    ("Tách icon", ["sep13_r1", "sep13_r2"], "sep13"),
    ("Chỉ gửi nút (SVG chỉ còn phần tử có data-i)", ["btn13_r1", "btn13_r2"], "btn13"),
    ("Danh sách rút gọn (không SVG)", ["list13_r1", "list13_r2"], "attach13"),
]

MAIN = "attach12"  # version whose misses are explained below

# cause group, what happened, can it be fixed / how  (read by hand from each miss of MAIN)
FAIL_NOTES = {
    "emu_33": ("Đề cần quy ước riêng của app",
               'Đề "Jump back to today\'s date using the calendar-day icon": chỉ nhìn ảnh thì không biết ô có số "4" là nút '
               '"về hôm nay", đó là quy ước của app lịch. SVG đã ghi đúng ô số <code>data-label="4"</code>; chạy riêng ca này '
               'đúng 5/5 lần, chạy cả lô thì model chọn ảnh đại diện.', "Để vậy: không sửa bằng SVG được."),
    "emu_45": ("Tên icon sai",
               'Bản 3 đã nhận icon cho nút tròn, nhưng Layers của Maps ra "code variable plus" (SigLIP không có tên nào gần, top-8 '
               'toàn "... plus"); nút vị trí bên cạnh ra "target off". Model chọn nút vị trí.',
               "Khó: icon riêng của app; cần model nhận icon khác hoặc mô tả hình (\"stacked layers\")."),
    "emu_13": ("Dao động / bài chấm (chấp nhận)",
               'Model chọn dòng phụ "View usage since last full charge" ngay dưới "Battery usage" (cùng một hàng bấm được). '
               "SVG giống bản 3 (đúng) trừ màu thanh điều hướng.", "Nên sửa bài chấm (nhận cả hàng); còn lại là dao động."),
    "emu_43": ("Dao động / tên icon",
               'Thanh dưới YouTube chỉ có 4 icon không chữ; icon Shorts bị gọi là "brand bilibili". Model lúc chọn đúng (bản 3, 4) '
               'lúc chọn nút "+" bên cạnh.', "Một phần: tên icon tốt hơn cho logo riêng của app."),
}
FIX_GROUP = {  # cause -> where the fix lives
    "SVG thiếu phần tử": "img_to_svg", "Tên icon sai": "img_to_svg", "Icon trong nút không có tên": "img_to_svg",
    "OCR đọc sai": "img_to_svg", "Ảnh không có nội dung": "img_to_svg", "Quan hệ trong thẻ": "img_to_svg",
    "Đếm thứ tự": "img_to_svg", "Tên icon chưa đủ nghĩa": "img_to_svg", "Dao động / tên icon": "dao động", "Dao động / bài chấm (chấp nhận)": "dao động", "Dao động (sát ngưỡng)": "dao động", "Đề cần quy ước riêng của app": "đề", "Model hiểu sai yêu cầu": "img_to_svg",
    "Bài chấm quá chặt + OCR": "bài chấm", "Dao động / bài chấm": "dao động",
}


def prep_times(v):
    v = FOLDER.get(v, v)
    """CPU seconds image -> SVG per screen for one version (timing<suffix>.json written by make_icon_ab_svgs).
    timing.json (first run) holds {"noicon", "icon"} per screen; later runs hold the step split with "total"."""
    suffix = re.sub(r"^[a-z]+", "", v)
    p = AB / f"timing{suffix}.json"
    if not p.exists():
        return {}
    out = {}
    for d, t in json.loads(p.read_text(encoding="utf-8")).items():
        sid = re.sub(r"^\d+_", "", d)
        val = t.get("total", t.get("noicon" if v == "noicon" else "icon"))
        if val is not None:
            out[sid] = float(val)
    return out


FOLDER = {k: f for k, f, *_ in VARIANTS}


def compare_html() -> str:
    """Section: the 4 forms of the same screens (bản 13), 2 runs each: score, tokens, time, cases that differ."""
    import statistics
    rows, per = [], {}
    for title, keys, _ in COMPARE:
        runs = [load(k) for k in keys]
        runs = [r for r in runs if r]
        if not runs:
            continue
        oks = [sum(x["ok"] for x in r) for r in runs]
        toks = [x["in_tok"] for r in runs for x in r if x.get("in_tok")]
        walls = [x["wall"] for r in runs for x in r if x.get("wall")]
        per[title] = [{x["step"]: x["ok"] for x in r} for r in runs]
        rows.append(f'<tr><td>{html.escape(title)}</td>' + "".join(f'<td class="num">{o}/{len(r)}</td>' for o, r in zip(oks, runs))
                    + "".join('<td class="num">-</td>' for _ in range(2 - len(runs)))
                    + f'<td class="num">{statistics.mean(toks):.0f}</td><td class="num">{statistics.median(walls):.2f}s</td></tr>')
    # a case is "always right" in a form when every run got it right, "always wrong" when no run did
    base = next(iter(per), None)
    diff = []
    if base:
        steps = sorted({s for v in per.values() for r in v for s in r})
        for st in steps:
            cell = {t: sum(r.get(st, False) for r in v) for t, v in per.items()}
            if len(set(cell.values())) > 1:
                diff.append(f'<tr><td><code>{st}</code></td>' + "".join(
                    f'<td class="num" style="background:{"#e6f4ea" if c == len(per[t]) else "#fde8e8" if c == 0 else "#fff8e1"}">'
                    f'{c}/{len(per[t])}</td>' for t, c in cell.items()) + "</tr>")
    head = "".join(f"<th>{html.escape(t)}</th>" for t in per)
    ex = ""
    exf = AB / "list13_example.txt"
    if exf.exists():
        ex = f'<h3 style="margin:14px 0 6px">Ví dụ danh sách rút gọn gửi cho AI (case_02, trà sữa)</h3><pre style="white-space:pre-wrap;font-size:12px">{html.escape(exf.read_text(encoding="utf-8"))}</pre>'
    return f"""<section class="panel">
    <h2>Bản 13: gộp icon / tách icon / chỉ gửi nút / danh sách rút gọn (mỗi cách 2 lần)</h2>
    <div class="exec-summary"><b>Cách đo</b><div>Cả 4 cách dùng cùng một lần chuyển ảnh → SVG (bộ chuyển hiện tại), cùng 110 ca,
    cùng model 35B không thinking, cùng cách chấm (khung bấm của phần tử được chọn có trúng đích không). Model chênh ~±3 ca giữa
    hai lần chạy cùng dữ liệu, nên mỗi cách chạy 2 lần và so theo từng ca.</div></div>
    <table><thead><tr><th>Cách gửi</th><th class="num">Lần 1</th><th class="num">Lần 2</th><th class="num">Token vào TB</th>
    <th class="num">Thời gian (trung vị)</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
    <h3 style="margin:14px 0 6px">Các ca kết quả khác nhau giữa các cách (số lần đúng / số lần chạy)</h3>
    <table><thead><tr><th>Ca</th>{head}</tr></thead><tbody>{"".join(diff)}</tbody></table>{ex}
  </section>"""


def load(v):
    p = AB / f"results_35b_{v}.jsonl"
    if not p.exists():
        return []
    return [{**r, "mode": f"wire_{v}"} for r in map(json.loads, p.read_text(encoding="utf-8").splitlines()) if r.get("step")]


def label_icons(svg: str, width: int) -> str:
    """Add a small green <text> with the data-icon name next to every element that has one (display only)."""
    fs = max(14, round(width / 30))
    labels = []
    for ln in svg.splitlines():
        m = re.search(r'data-icon="([^"]+)"', ln)
        if not m:
            continue
        xy = re.search(r'\bx="(-?[\d.]+)"[^>]*?\by="(-?[\d.]+)"', ln) or re.search(r'\bd="M\s*(-?[\d.]+)[ ,](-?[\d.]+)', ln)
        if not xy:
            continue
        x, y = float(xy.group(1)), float(xy.group(2))
        if ln.lstrip().startswith("<text"):  # y is the baseline: put the name above the words
            fsz = re.search(r'font-size="([\d.]+)"', ln)
            y -= float(fsz.group(1)) if fsz else fs
        labels.append(f'<text x="{x:.0f}" y="{max(fs, y - 3):.0f}" font-size="{fs}" fill="#2b8a3e" '
                      f'stroke="#fff" stroke-width="3" paint-order="stroke" font-family="sans-serif">'
                      f'{html.escape(m.group(1))}</text>')
    return svg.replace("</svg>", "\n".join(labels) + "\n</svg>") if labels else svg


def analysis_html(cases, R2, causes, fail_rows, n_ok, n, n_conv, art_ok, fixed=(), broke=()) -> str:
    cause_tbl = "".join(f'<tr><td>{html.escape(cs)}</td><td class="num">{len(v)}</td><td>{FIX_GROUP.get(cs, "")}</td>'
                        f'<td>{" ".join(f"<code>{x}</code>" for x in v)}</td></tr>'
                        for cs, v in sorted(causes.items(), key=lambda x: -len(x[1])))
    fx = " ".join(f"<code>{x}</code>" for x in fixed) or "không có"
    bk = " ".join(f"<code>{x}</code>" for x in broke) or "không có"
    return f"""<section class="panel">
    <h2>Bản 12: kết quả và vì sao còn sai</h2>
    <div class="exec-summary"><b>Bản 12: gom mỗi món thành một thẻ (hard_11)</b><div>
    Lưới món / sản phẩm: ảnh, nút "+" ở góc dưới phải ảnh, giá và tên bên dưới. SVG cũ xếp theo loại (3 ảnh, rồi 3 nút "+",
    rồi 3 giá, rồi 3 tên), model phải tự ghép nút với tên bằng toạ độ x; nút "+" của món giữa nằm sát mép trái món bên phải nên
    "PHỞ TÁI NẠM" hay bị ghép với nút của "PHỞ TÁI BÒ". <code>card_group.py</code>: ảnh thumbnail có data-i, có ít nhất một ảnh
    cùng cỡ cùng hàng (lưới / băng chuyền, không phải ảnh lẻ) → <code>&lt;g data-kind="card"&gt;</code> gồm ảnh, phần tử nằm trên
    ảnh, phần tử ngay dưới ảnh trong cùng cột (tới 0.6 chiều cao ảnh hoặc tới ảnh kế bên dưới), thẻ viết theo thứ tự đọc
    (trên → dưới, trái → phải). Chỉ đổi thứ tự và lồng nhóm: data-i, khung, khung bấm giữ nguyên (đã kiểm: bỏ dòng mở/đóng thẻ
    thì tập dòng SVG trùng bản 11 trên cả 58 màn). Prompt thêm 1 dòng giải thích card khi SVG có card. 8 màn có thẻ (lưới món
    Grab, ảnh biến thể, lưới Shopee, icon app ở màn hình chính...). Lần thử đầu giữ thẻ ở chỗ ảnh cũ: thẻ món thứ ba đứng đầu
    nên hard_13 ("món thứ ba") sai → sửa thành viết theo thứ tự đọc. Chạy lại 19 ca trên 8 màn: 19/19 đúng. Chạy riêng 3 lần:
    hard_11 bản 11 đúng 2/3, bản 12 đúng 3/3; hard_13 cả hai 3/3. Token +66…88 trên các màn có thẻ.</div></div>
    <div class="exec-summary"><b>Kết quả</b><div>
    Chỉ gửi SVG (không ảnh, không XML), bản 12 đúng <b>{n_ok}/{n}</b>; ARTEMIS (XML + OCR + ảnh thật) {art_ok}.
    Cùng một SVG chạy 2 lần chênh ~3 ca. Các bản trước (chưa tên icon … bản 11) đã xoá khỏi báo cáo;
    điểm và thay đổi của từng bản ghi trong <code>benchmarks/img_to_svg/README.md</code>, mục "Tên icon trong SVG".</div></div>
    <table><thead><tr><th>Nguyên nhân</th><th class="num">Số ca</th><th>Sửa ở đâu</th><th>Ca</th></tr></thead><tbody>{cause_tbl}</tbody></table>
    <h3 style="margin:14px 0 6px">Từng ca sai (bấm "Xem ở Inspector" trong mục chi tiết để xem SVG + ảnh)</h3>
    <table><thead><tr><th>Ca</th><th>Nguyên nhân</th><th>Chuyện gì xảy ra</th><th>Sửa được không / cách sửa</th></tr></thead>
    <tbody>{"".join(fail_rows)}</tbody></table>
  </section>"""


def clean_review_html() -> str:
    """Section showing what icon_clean.py did: each cleaned icon (crop the namer saw before / after) and its cost."""
    f = AB / "icon_clean_review.json"
    if not f.exists():
        return ""
    import statistics
    d = json.loads(f.read_text(encoding="utf-8"))
    sc = d["screens"]
    ms = [x["ms"] for x in sc]
    rows = []
    for it in d["icons"]:
        same = it["before"] == it["after"]
        rows.append(
            f'<tr><td>{html.escape(it["screen"])}<br><span class="muted">{it["box"]}</span></td>'
            f'<td><img src="data:image/png;base64,{it["raw"]}" style="height:84px;border:1px solid #ccc"></td>'
            f'<td><img src="data:image/png;base64,{it["clean"]}" style="height:84px;border:1px solid #ccc"></td>'
            f'<td>{html.escape(it["before"] or "(không tên)")} <span class="muted">{it["before_src"]}</span></td>'
            f'<td><b>{html.escape(it["after"] or "(không tên)")}</b> <span class="muted">{it["after_src"]}</span>'
            f'{"" if not same else " (không đổi)"}</td></tr>')
    return f"""
  <section class="card" id="icon-clean">
    <h2>Làm sạch icon trên nút tròn nổi trên ảnh (<code>icon_clean.py</code>, từ bản 10)</h2>
    <div class="exec-summary"><b>Cách làm</b><div>
    Với mỗi icon sắp đặt tên: (1) vòng quanh icon có ít điểm cùng một màu (&lt; 60%) → icon nằm trên ảnh, không thì bỏ qua;
    (2) tìm đĩa tròn bằng Hough, bán kính 0.3–0.6 cạnh khung; (3) kiểm mép thật: trong và ngoài mép khác màu ở ≥ 75% hướng,
    và ngoài mép không một màu (loại vòng tròn vẽ trên ô icon app); (4) trong 85% bán kính, nét icon = điểm không bão hoà
    (S &lt; 60) và sáng/tối khác màu đĩa &gt; 60; (5) vẽ lại nét đen trên nền trắng, cắt sát mép đĩa, đưa vào Dekho → SigLIP
    như cũ. Không qua được bước nào thì dùng crop cũ.</div></div>
    <div class="exec-summary"><b>Thời gian (CPU)</b><div>
    {sum(x["checked"] for x in sc)} icon được xét trên {len(sc)} màn, {len(d["icons"])} icon được làm sạch trên
    {sum(x["cleaned"] > 0 for x in sc)} màn. Thời gian icon_clean mỗi màn: trung vị {statistics.median(ms):.1f} ms,
    lớn nhất {max(ms):.1f} ms (cả bước đặt tên icon: trung vị {statistics.median(x["icons_s"] for x in sc) * 1000:.0f} ms).</div></div>
    <table><thead><tr><th>Màn / khung</th><th>Crop trước (bộ đặt tên thấy)</th><th>Sau khi làm sạch</th>
    <th>Tên trước</th><th>Tên sau</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
  </section>"""


def main():
    cases = bench.load_cases(None)
    results, stores, titles, prep = [], {}, {}, {}
    for v, _f, t, sub in VARIANTS:
        R = load(v)
        if not R:
            continue
        m = f"wire_{v}"
        results += R
        stores[m] = w.load_wire_svgs(sorted({c["screen"] for c in cases}), AB / FOLDER[v], False)
        titles[m] = (t, sub)
        prep[m] = prep_times(v)
    # The sent SVG drops the drawing of named icons (only the name is sent); preview each version's own full drawing,
    # keeping its nav bar / scrim bands so the preview shows what is covered.
    for m in stores:
        for sid, sc in stores[m].items():
            own = AB / FOLDER[m[len("wire_"):]] / sid / "screen_full.svg"
            if not own.exists():
                continue
            disp = own.read_text(encoding="utf-8")
            bands = [ln for ln in sc["wire_full"].splitlines()
                     if 'data-kind="nav-bar"' in ln or 'data-kind="scrim"' in ln]
            if bands:
                k = disp.rfind("</svg>")
                disp = disp[:k] + "\n".join(bands) + "\n" + disp[k:]
            sc["wire_display"] = disp
    # Third Inspector panel: the SVG exactly as this version sends it, with each data-icon name written in green
    # next to its element so the icon names the model reads are visible (labels are display-only).
    for m in stores:
        for sc in stores[m].values():
            sc["sent_display"] = label_icons(sc["wire_full"], sc["w"])
    modes = list(stores)
    first = stores[modes[0]]
    active = [c for c in cases if all(c["screen"] in st_ for st_ in stores.values())]

    R2 = {r["step"]: r for r in results if r["mode"] == f"wire_{MAIN}"}
    fixed, broke = [], []
    causes, fail_rows, notes = {}, [], {}
    for c in active:
        r = R2.get(c["id"])
        if not r or r["ok"]:
            continue
        cause, what, fix = FAIL_NOTES.get(c["id"], ("Chưa phân loại", "", ""))
        causes.setdefault(cause, []).append(c["id"])
        fail_rows.append(f"<tr><td><code>{c['id']}</code></td><td>{html.escape(cause)}</td><td>{what}</td><td>{fix}</td></tr>")
        notes[c["id"]] = f"<b>Nguyên nhân: {html.escape(cause)}.</b> {what}<br><b>Sửa:</b> {fix}"
    n = sum(1 for c in active if c["id"] in R2)
    n_ok = sum(R2[c["id"]]["ok"] for c in active if c["id"] in R2)
    n_conv = sum(len(v) for cs, v in causes.items() if FIX_GROUP.get(cs) == "img_to_svg")

    art = []
    if ARTEMIS_35B.exists():
        art = [json.loads(l) for l in ARTEMIS_35B.read_text(encoding="utf-8").splitlines() if l.strip()]
        art = [r for r in art if r.get("mode") == "gapfill_somU2"]
    art_ok = f"{sum(r.get('ok', 0) for r in art)}/{len(art)}" if art else "?"

    w.build_html_report(
        cases=active, screen_store=first, results=results, modes=modes,
        model_name="Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf (không thinking)", ollama_url="server 35B (OpenAI API)",
        dry_run=False, out_html=OUT, artemis_results=art,
        mode_stores=stores, mode_titles=titles, case_notes=notes, mode_prep=prep,
        extra_html=compare_html() + analysis_html(cases, R2, causes, fail_rows, n_ok, n, n_conv, art_ok, fixed, broke) + clean_review_html(),
    )
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB); {MAIN} {n_ok}/{n}; fixed {fixed} broke {broke}; ARTEMIS 35B {art_ok}; causes:",
          {k: len(v) for k, v in causes.items()})


if __name__ == "__main__":
    main()
