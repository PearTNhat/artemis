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

VARIANTS = [  # (folder in report/icon_ab, title, subtitle); first = default in Inspector and filters
    ("attach2", "★ Bản 2: gắn icon vào chữ + 3 chốt", "Tên icon từ ảnh thật, icon sát chữ ghi vào chữ, không ảnh, không XML"),
    ("compact", "SVG tên icon + rút gọn", "Icon có tên chỉ còn khung, không ảnh, không XML"),
    ("icon", "SVG có tên icon (giữ nét vẽ)", "Thêm data-icon, không ảnh, không XML"),
    ("noicon", "SVG chưa có tên icon", "Bản gốc trước khi nhận icon"),
    ("attach", "Gắn icon vào chữ, bản 1", "Chưa có 3 chốt"),
]

# cause group, what happened, can it be fixed / how  (read by hand from each miss of attach2)
FAIL_NOTES = {
    "case_12": ("Model hiểu sai yêu cầu",
                'Tên icon đúng (<code>close</code>), nhưng câu "close it to get back" làm model chọn mũi tên back của trang '
                "YouTube nằm phía dưới sheet. SVG không cho biết phần nào đang bị sheet che.",
                "Được: dò lớp phủ (nền tối mờ quanh sheet) và đánh dấu phần tử bị che <code>data-state=\"covered\"</code>."),
    "case_14": ("OCR đọc sai",
                'OCR đọc "≥4" thành "44" và "≥3" thành "33"; model chọn ô "33".',
                "Được: sửa OCR ký tự ≥ / ≤ (phần OCR bạn định sửa)."),
    "case_17": ("Ảnh không có nội dung",
                'Mọi ảnh chỉ là khung "IMG". Model chọn ảnh quảng cáo TikTok ở trên (có chữ "Sponsored") thay vì video ở dưới; '
                "tiêu đề video không nằm cùng nhóm với ảnh.",
                "Một phần: gộp ảnh + tiêu đề + nhãn \"Sponsored\" thành một thẻ."),
    "hard_03": ("Đếm thứ tự",
                '"Tab thứ tư" là Stopwatch, model chọn Bedtime (thứ năm). Trong SVG các phần tử không xếp trái → phải, '
                "model phải tự so toạ độ x để đếm.",
                "Được: code ghi <code>data-pos=\"4/5\"</code> cho các mục trên thanh dưới / thanh trên."),
    "hard_06": ("SVG thiếu phần tử",
                "Ảnh biến thể thứ 2 không được nhận là ảnh, chỉ còn vài chữ OCR đọc trong ảnh (\"Phone 11-17\", \"17P10\"). "
                "Model chọn ảnh thứ 3 vì đó là ảnh đầu tiên nó thấy trong hàng.",
                "Được: sửa dò ảnh trong img_to_svg (các ô cùng cỡ thẳng hàng đều là ảnh)."),
    "hard_07": ("SVG thiếu phần tử",
                "Như hard_06: ảnh biến thể cuối không được nhận là ảnh.", "Được: như hard_06."),
    "hard_09": ("Tên icon sai",
                'Nút chia sẻ bị SigLIP gọi là "text rotate up", giỏ hàng bên cạnh thành "bento box". Không có gì cho model '
                'nhận ra "share".',
                "Một phần: ngưỡng tin cậy cho SigLIP (không chắc thì để trống tên, giữ nét vẽ) hoặc model nhận icon tốt hơn."),
    "hard_20": ("Quan hệ trong thẻ",
                '"Món thứ hai trong thẻ Phở 24 (giá 86.000)": đích là vùng giá 86.000 của món 2; model chọn ảnh món 1.',
                "Một phần: gộp ảnh + tên + giá của từng món thành một nhóm."),
    "emu_08": ("SVG thiếu phần tử",
               "Nút gạt Dark theme nằm đúng chỗ thanh điều hướng hệ thống (y 1232–1280, có vạch vuốt): cửa sổ app chỉ tới "
               "y 1232, nửa dưới nút gạt nằm dưới thanh. Nút gạt không được nhận (chỉ còn một đường kẻ); model chọn chữ "
               "\"Dark theme\" nhưng tâm chữ (y 1241) cũng rơi vào thanh điều hướng.",
               "Được: nhận vạch vuốt → đánh dấu dải thanh điều hướng là của hệ thống, cắt khung bấm của phần tử về phía trên "
               "dải; dò nút gạt sát mép dưới. Lúc chạy thật: phần tử dưới thanh điều hướng thì cuộn lên trước rồi bấm."),
    "emu_09": ("Dao động / bài chấm",
               'Model chọn icon chuông bên trái hàng "Ring volume" (bị gọi sai là "headphones off"). Cùng SVG, lần chạy khác '
               "thì đúng.", "Icon này nằm dưới-trái chữ nên chưa được gắn vào chữ; có thể nới luật gắn."),
    "emu_26": ("Bài chấm quá chặt + OCR",
               'Model chọn nút gạt của hàng "Use location": bấm nút gạt chính là bật/tắt, đúng ý; bài chấm chỉ nhận vùng chữ. '
               'OCR còn đọc thành "Usellocation".',
               "Nên sửa bài chấm (nhận cả nút gạt cùng hàng); sửa OCR."),
    "emu_33": ("Tên icon sai",
               'Icon lịch "về hôm nay" bị gọi là "power outlet"; model chọn ảnh đại diện.', "Một phần: như hard_09."),
    "emu_37": ("SVG thiếu phần tử",
               'Ô đếm tab "15" của Chrome không có trong SVG.', "Được: dò ô vuông viền có số bên trong."),
    "emu_43": ("SVG thiếu phần tử",
               'OCR bỏ sót chữ nhãn thanh dưới của YouTube ("Shorts", "Subscriptions", "You"); icon Shorts bị gọi là '
               '"brand bilibili". Model không thể biết tab nào là Shorts.',
               "Được một phần: OCR chữ nhỏ ở thanh dưới; logo riêng của app thì khó."),
    "emu_45": ("Icon trong nút không có tên",
               "Nút tròn Layers là khối có icon bên trong, nhưng bước nhận icon chỉ chạy cho icon đứng riêng nên nút không "
               "có tên. Model chọn nút tròn khác.", "Được: nhận icon cho cả hình vẽ bên trong nút."),
}
FIX_GROUP = {  # cause -> where the fix lives
    "SVG thiếu phần tử": "img_to_svg", "Tên icon sai": "img_to_svg", "Icon trong nút không có tên": "img_to_svg",
    "OCR đọc sai": "img_to_svg", "Ảnh không có nội dung": "img_to_svg", "Quan hệ trong thẻ": "img_to_svg",
    "Đếm thứ tự": "img_to_svg", "Model hiểu sai yêu cầu": "img_to_svg",
    "Bài chấm quá chặt + OCR": "bài chấm", "Dao động / bài chấm": "dao động",
}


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


def analysis_html(cases, R2, causes, fail_rows, n_ok, n, n_conv, art_ok) -> str:
    cause_tbl = "".join(f'<tr><td>{html.escape(cs)}</td><td class="num">{len(v)}</td><td>{FIX_GROUP.get(cs, "")}</td>'
                        f'<td>{" ".join(f"<code>{x}</code>" for x in v)}</td></tr>'
                        for cs, v in sorted(causes.items(), key=lambda x: -len(x[1])))
    return f"""<section class="panel">
    <h2>Phân tích: SVG có tác dụng không, và vì sao bản 2 sai</h2>
    <div class="exec-summary"><b>SVG gửi lên có tác dụng không?</b><div>
    Có. Chỉ gửi SVG (không ảnh, không XML), 35B chọn đúng <b>{n_ok}/{n}</b>; cách ARTEMIS hiện tại (XML + OCR + ảnh thật) được {art_ok}.
    Trong {n - n_ok} ca sai, <b>{n_conv} ca</b> do SVG thiếu hoặc sai thông tin (dò sót phần tử, OCR đọc sai / bỏ sót chữ, icon sai tên
    hoặc không có tên, chưa gộp nhóm thẻ): sửa ở bước ảnh → SVG (<code>img_to_svg</code>). Còn lại: bài chấm quá chặt, dao động của
    model, một nút bị che hẳn. Cùng một SVG chạy 2 lần chênh 3 ca, nên chênh ±3 giữa các bản là dao động.</div></div>
    <div class="exec-summary" style="margin-top:8px"><b>Icon nằm gần chữ mà model không hiểu chữ à?</b><div>
    Không phải. Ở bản 2 icon sát chữ đã ghi vào chính dòng chữ (<code>&lt;text data-icon="bed single"&gt;Bedtime&lt;/text&gt;</code>).
    Không ca sai nào có đủ chữ trong SVG mà model lại bỏ qua: sai vì chữ <b>không có trong SVG</b> (emu_43: OCR bỏ sót "Shorts"),
    chữ <b>bị đọc sai</b> (case_14: "≥4" thành "44"), hoặc yêu cầu theo <b>thứ tự / quan hệ</b> mà SVG không ghi sẵn
    (hard_03 "tab thứ tư", hard_20 "món thứ hai").</div></div>
    <h3 style="margin:14px 0 6px">Nguyên nhân các ca sai của bản 2</h3>
    <table><thead><tr><th>Nguyên nhân</th><th class="num">Số ca</th><th>Sửa ở đâu</th><th>Ca</th></tr></thead><tbody>{cause_tbl}</tbody></table>
    <h3 style="margin:14px 0 6px">Từng ca sai (bấm "Xem ở Inspector" trong mục chi tiết để xem SVG + ảnh)</h3>
    <table><thead><tr><th>Ca</th><th>Nguyên nhân</th><th>Chuyện gì xảy ra</th><th>Sửa được không / cách sửa</th></tr></thead>
    <tbody>{"".join(fail_rows)}</tbody></table>
  </section>"""


def main():
    cases = bench.load_cases(None)
    results, stores, titles = [], {}, {}
    for v, t, sub in VARIANTS:
        R = load(v)
        if not R:
            continue
        m = f"wire_{v}"
        results += R
        stores[m] = w.load_wire_svgs(sorted({c["screen"] for c in cases}), AB / v, False)
        titles[m] = (t, sub)
    # Compact / attach SVGs drop the icon drawing (only the name is sent), so the preview would show empty boxes or
    # no icon at all. data-i numbering is shared by all versions, so draw the preview from the full "icon" SVG.
    full = stores.get("wire_icon")
    if full:
        for m in stores:
            if m != "wire_icon":
                for sid, sc in stores[m].items():
                    if sid in full:
                        sc["wire_display"] = full[sid]["wire_full"]
    # Third Inspector panel: the SVG exactly as this version sends it, with each data-icon name written in green
    # next to its element so the icon names the model reads are visible (labels are display-only).
    for m in stores:
        for sc in stores[m].values():
            sc["sent_display"] = label_icons(sc["wire_full"], sc["w"])
    modes = list(stores)
    first = stores[modes[0]]
    active = [c for c in cases if all(c["screen"] in st_ for st_ in stores.values())]

    R2 = {r["step"]: r for r in results if r["mode"] == "wire_attach2"}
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
        mode_stores=stores, mode_titles=titles, case_notes=notes,
        extra_html=analysis_html(cases, R2, causes, fail_rows, n_ok, n, n_conv, art_ok),
    )
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB); bản 2 {n_ok}/{n}; ARTEMIS 35B {art_ok}; causes:",
          {k: len(v) for k, v in causes.items()})


if __name__ == "__main__":
    main()
