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
    ("attach12", "★ Bản 12: bản 11 + gom ảnh, nút trên ảnh, giá, tên thành một thẻ (card)",
     "Ảnh thumbnail trong hàng ảnh cùng cỡ + phần tử trên ảnh + chữ ngay dưới ảnh → <g data-kind=card>, thẻ viết trái → phải (card_group.py)"),
    ("attach11", "Bản 11: bản 10 + chữ in trên ảnh thumbnail không còn data-i riêng",
     "Chữ nằm gọn trong ảnh cỡ thumbnail có đánh số là nội dung ảnh: vẫn vẽ, bỏ data-i (image_text.py)"),
    ("attach10", "Bản 10: bản 9 + làm sạch icon nút tròn nổi trên ảnh trước khi đặt tên",
     "Nút tròn trong suốt trên ảnh: chỉ lấy nét icon trong đĩa, vẽ lại đen trên trắng rồi mới đặt tên (icon_clean.py)"),
    ("attach9", "Bản 9: bản 8, ô vuông có số chỉ ghi con số (bỏ tên icon)",
     "Ô số: data-label = con số, không ghi data-icon (tên icon làm 35B chọn nhầm icon khác)"),
    ("attach8", "Bản 8: bản 7 + ≥/★ trong chip, đánh số đủ hàng ảnh nhỏ",
     "OCR không có ≥ ★: tách ra trước khi đọc rồi ghép lại (ocr_symbols.py); ảnh tách từ một khung (ảnh biến thể) đều có data-i"),
    ("attach7", "Bản 7: bản 6 + ô vuông có số, bỏ gạch xoá giả",
     "Ô vuông cỡ icon có số bên trong (số tab, ngày hôm nay) vẽ thành khung + số; chữ ≤ 2 ký tự không bị coi là gạch xoá"),
    ("attach6", "Bản 6: bản 3 + data-pos chặt hơn, tab viết theo thứ tự trái → phải",
     "Mỗi tab một data-pos, các tab viết liền nhau trái → phải, bỏ các hàng nhận nhầm là thanh; không ảnh, không XML"),
    ("attach3", "Bản 3: + thanh điều hướng, lớp phủ, data-pos, ngưỡng SigLIP",
     "Bản 2 + che bởi sheet / thanh điều hướng, vị trí trên thanh, icon trong nút tròn; không ảnh, không XML"),
    ("attach2", "Bản 2: gắn icon vào chữ + 3 chốt", "Tên icon từ ảnh thật, icon sát chữ ghi vào chữ, không ảnh, không XML"),
    ("compact", "SVG tên icon + rút gọn", "Icon có tên chỉ còn khung, không ảnh, không XML"),
    ("icon", "SVG có tên icon (giữ nét vẽ)", "Thêm data-icon, không ảnh, không XML"),
    ("noicon", "SVG chưa có tên icon", "Bản gốc trước khi nhận icon"),
    ("attach", "Gắn icon vào chữ, bản 1", "Chưa có 3 chốt"),
]

MAIN, PREV = "attach12", "attach11"  # version whose misses are explained below, and the one it is compared with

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
    <h2>Phân tích: bản 12 so với bản 11, và vì sao bản 12 còn sai</h2>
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
    <div class="exec-summary"><b>Bản 11: chữ in trên ảnh thumbnail không còn data-i riêng</b><div>
    OCR đọc chữ in trên ảnh sản phẩm / biến thể / poster ("Phone 11-17", "17Pro", "COMBO TÚI", logo) và mỗi dòng có data-i
    riêng bên cạnh data-i của ảnh: 3-4 số cho một ô, bấm đều trúng một chỗ. <code>image_text.py</code>: dòng chữ ≥ 3 ký tự
    nằm gọn trong ảnh có đánh số, ảnh không quá nửa bề ngang và 30% chiều cao màn → bỏ data-i, vẫn vẽ chữ. Chữ 1-2 ký tự
    giữ số (lần thử đầu bỏ cả "1" là nút "+" bị OCR đọc thành chữ, nút đó sẽ mất số). 23 dòng trên 6 màn, đều là chữ in
    trên ảnh (soát bằng mắt); case_04 bớt 72 token. Chạy lại 18 ca trên 6 màn: không đổi, trừ hard_11 (sát ngưỡng từ
    trước, xem bảng dưới).</div></div>
    <div class="exec-summary"><b>Bản 10: làm sạch icon trên nút tròn nổi trên ảnh (hard_09)</b><div>
    Nút share / ⋮ / "+" / ✕ là đĩa trong suốt nổi trên ảnh; crop đưa vào bộ đặt tên lẫn cả ảnh và chữ in trên ảnh, nên tên
    ra sai hoặc không có (share → không tên, ⋮ → "brand opera"). <code>icon_clean.py</code>: chỉ khi vòng quanh icon là ảnh
    (ít điểm cùng màu), tìm đĩa tròn (Hough), kiểm mép thật (trong/ngoài mép khác nhau, ngoài mép không một màu — loại vòng
    tròn vẽ trên ô icon app), lấy nét không bão hoà tương phản với màu đĩa, vẽ lại đen trên trắng sát mép đĩa rồi đặt tên.
    Trên 58 màn có 11 icon được làm sạch, đều là nút nổi thật: share, more options, add ×6, close, play, open in new (chỉ share
    của case_09 vẫn sai). Chỉ 5 màn đổi; các ca trên 5 màn đó chạy lại: hard_09 đúng, không ca nào hỏng.</div></div>
    <div class="exec-summary"><b>Bản 9: ô số chỉ ghi con số; panel "SVG gốc" đúng bản; emu_13</b><div>
    Ô vuông có số (lịch "4", số tab "15") giờ là <code>&lt;g data-kind="icon" data-label="4"&gt;</code> vẽ khung + số, không còn
    <code>data-icon</code>. Thử tách từng phần trên emu_33/emu_37: tên "square with number" → emu_33 sai; tên "number box" +
    chú giải → emu_37 sai (3/3 lần, chọn icon "four"); chỉ con số → cả hai đúng. Chỉ 3 màn đổi so với bản 8; các ca trên 3 màn
    đó được chạy lại, các ca khác SVG và prompt giống hệt bản 8 nên dùng lại kết quả bản 8.
    Panel "SVG gốc (vẽ đầy đủ nét icon)" trước luôn lấy SVG của lần chạy đầu (nên case_14 vẫn hiện "44"); giờ mỗi bản ghi
    <code>screen_full.svg</code> (SVG trước khi rút gọn, còn nét icon) và panel dùng file đó.
    emu_13: dòng phụ "View usage since last full charge" cũng là nút bấm được (XML) mở cùng trang → bài chấm nhận cả hai dòng;
    các bản cũ chấm lại theo toạ độ đã lưu.</div></div>
    <div class="exec-summary"><b>Bản 8: ≥ / ★ trong chip, hàng ảnh nhỏ, đề case_17</b><div>
    <code>ocr_symbols.py</code>: VietOCR không có "≥", "≤", "★" nên chip lọc "≥4★" đọc thành "44". Trước khi đọc: nhận dấu ≥/≤ bằng
    hình (gạch chéo trên + gạch ngang dưới) và ★ màu khác hẳn chữ ở cuối dòng ngắn (xác nhận bằng bộ đặt tên icon), cắt
    ra; sau khi đọc: ghép lại và trả khung chữ về đủ rộng. Ký tự màu ở cuối mà không phải ★ thì để nguyên trong dòng.
    So với bản nền cùng seed: chỉ case_14 đổi (5 chip). <code>img_to_svg.py</code>: khung ảnh tách thành nhiều ô (hàng ảnh biến
    thể) trước chỉ ô đầu giữ data-i → ô 2 và 4 không chọn được (hard_06/07); giờ mọi ô đều đánh số (chỉ case_04 đổi).
    <code>icon_vector.py</code>: cố định seed k-means, nét icon không còn lệch nhẹ giữa các lần sinh.
    Đề case_17 đổi (tiêu đề video nằm dưới mép màn, chỉ XML mới biết) → nút ⋮ của quảng cáo TikTok; chạy lại ở mọi bản
    và ARTEMIS (đều đúng; kết quả cũ trong <code>report/icon_ab/old_case17/</code>).</div></div>
    <div class="exec-summary"><b>Bản 7: ô vuông có số, gạch xoá giả, text-anchor</b><div>
    <code>number_box.py</code>: ô vuông cỡ icon có số bên trong (số tab Chrome "15", ô lịch "4", "2") thành
    <code>&lt;g data-kind="icon" data-icon="square with number"&gt;</code> có khung + số (trước: chữ "1" không data-i / "power
    outlet"); nhận đúng 3 ô trên 58 màn, không nhận nhầm. emu_37 đúng. <code>img_to_svg.py</code>: chữ ≤ 2 ký tự không bị coi là
    gạch xoá (bỏ 6 gạch xoá giả: mũi tên "→" đọc thành "1", icon xe máy đọc thành "3", "52"). <code>svg_compact.py</code>: không gom
    <code>text-anchor</code> vào class (bộ đọc khung chữ chỉ đọc thuộc tính trên thẻ; trong class thì chữ căn giữa bị đọc lệch nửa
    bề rộng). So theo nghĩa với bản 6: chỉ 8 màn đổi, đúng các chỗ trên; khung bấm và lớp phủ giữ nguyên.</div></div>
    <div class="exec-summary"><b>Bản 4, 5, 6: thứ tự trên thanh (hard_03)</b><div>
    Bản 3 ghi <code>data-pos</code> cho cả khối nền tab đang chọn lẫn chữ của tab (hai phần tử cùng <code>1/5</code>).
    <b>Bản 4</b> (100/110) chỉ ghi cho chữ của tab, 35B vẫn trả "fourth tab" = Timer. Thử trực tiếp 7 câu hỏi thứ tự trên thanh
    dưới của Clock: SVG bản 4 đúng 6/7 (sai đúng câu "fourth"); viết các tab liền nhau trái → phải đúng 7/7.
    <b>Bản 5</b> (98/110) làm vậy: hard_03 đúng, nhưng lộ ra luật nhận thanh còn nhận nhầm (hàng "icon + thanh trượt" của
    emu_s04 thành <code>1/3 … 3/3</code>, dòng banner Shopee, logo + "Min. spend" của Grab). <b>Bản 6</b> siết luật: bỏ điều
    khiển (slider, switch...), mọi ô trừ tối đa một phải có icon, chữ / icon đại diện các ô thẳng hàng, hàng trên chỉ nhận nhãn
    có chữ cái, không có số. Kết quả bản 4 / 5 vẫn giữ ở <code>report/icon_ab/results_35b_attach4/5.jsonl</code>.</div></div>
    <div class="exec-summary"><b>Kết quả</b><div>
    Chỉ gửi SVG (không ảnh, không XML), bản 12 đúng <b>{n_ok}/{n}</b>; bản 11 106/110, bản 10 107/110, bản 9 106/110, bản 4 100/110, bản 5 98/110, bản 2 96/110 (chấm lại sau
    khi sửa đề emu_46 và bài chấm emu_26 / emu_08); ARTEMIS (XML + OCR + ảnh thật) {art_ok}. So với bản 3: <b>hết sai</b> {fx};
    <b>mới sai</b> {bk}. Cùng một SVG chạy 2 lần chênh ~3 ca. Bản 3 so với bản 2: case_12 (lớp phủ) và emu_08 (thanh điều hướng)
    hết sai nhờ bản 3; hard_20, emu_09, emu_43 hết sai do dao động.</div></div>
    <div class="exec-summary" style="margin-top:8px"><b>Bản 3 thêm gì (đều chỉ từ ảnh)</b><div>
    <code>overlays.py</code>: thanh điều hướng cử chỉ (phần tử nằm hẳn dưới thanh bỏ data-i; nằm một phần thì
    <code>data-state="under-nav-bar"</code>, khung bấm cắt về phía trên thanh) và lớp nền tối của sheet (phần tử phía sau
    <code>data-state="covered"</code>, bỏ data-i). <code>bar_pos.py</code>: <code>data-pos="k/n"</code> cho thanh dưới / hàng tab trên.
    <code>icon_names.py</code>: bỏ tên SigLIP dưới 0.15; đặt tên icon cho nút tròn không chữ. <code>wireframe.py</code>: luật icon hành
    động chỉ chặn icon đứng trước chữ (tab Clock gắn được "clock edit"). Prompt chỉ thêm dòng giải thích khi SVG có thuộc tính mới.</div></div>
    <h3 style="margin:14px 0 6px">Nguyên nhân các ca sai của bản 12</h3>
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
    for v, t, sub in VARIANTS:
        R = load(v)
        if not R:
            continue
        m = f"wire_{v}"
        results += R
        stores[m] = w.load_wire_svgs(sorted({c["screen"] for c in cases}), AB / v, False)
        titles[m] = (t, sub)
        prep[m] = prep_times(v)
    # Compact / attach SVGs drop the icon drawing (only the name is sent), so the preview would show empty boxes or
    # no icon at all. data-i numbering is shared by all versions, so draw the preview from the full "icon" SVG.
    full = stores.get("wire_icon")
    if full:
        for m in stores:
            if m != "wire_icon":
                for sid, sc in stores[m].items():
                    if sid in full:
                        # keep this version's nav bar / scrim bands so the preview shows what is covered
                        bands = [ln for ln in sc["wire_full"].splitlines()
                                 if 'data-kind="nav-bar"' in ln or 'data-kind="scrim"' in ln]
                        own = AB / m[len("wire_"):] / sid / "screen_full.svg"  # this version's own full drawing
                        disp = own.read_text(encoding="utf-8") if own.exists() else full[sid]["wire_full"]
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
    Rprev = {r["step"]: r for r in results if r["mode"] == f"wire_{PREV}"}
    fixed = [c["id"] for c in active if c["id"] in R2 and c["id"] in Rprev and R2[c["id"]]["ok"] and not Rprev[c["id"]]["ok"]]
    broke = [c["id"] for c in active if c["id"] in R2 and c["id"] in Rprev and not R2[c["id"]]["ok"] and Rprev[c["id"]]["ok"]]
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
        extra_html=analysis_html(cases, R2, causes, fail_rows, n_ok, n, n_conv, art_ok, fixed, broke) + clean_review_html(),
    )
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB); {MAIN} {n_ok}/{n}; fixed {fixed} broke {broke}; ARTEMIS 35B {art_ok}; causes:",
          {k: len(v) for k, v in causes.items()})


if __name__ == "__main__":
    main()
