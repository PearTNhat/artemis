"""Dựng báo cáo HTML (một file, tự chứa) cho img_to_svg trên toàn bộ màn hình của benchmarks/payload_grounding.

Mỗi màn: ảnh thật | SVG từ ảnh | wireframe đen trắng (khung + chữ + icon, không màu). Chỉ dùng ảnh, không dùng XML.
SVG được nhúng trực tiếp: rê chuột lên phần tử để xem loại / nhãn / trạng thái.

  uv run python benchmarks/img_to_svg/make_report.py [--out benchmarks/img_to_svg/report/bao_cao_img_to_svg.html]
"""

from __future__ import annotations

import argparse
import re
import base64
import shutil
import html
import io
import json
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert.img_to_svg import convert  # noqa: E402
from artemis.vision.svg_convert.svg_compact import scope_classes  # noqa: E402

DATA = ROOT / "benchmarks/payload_grounding"

CSS = """
:root{--bg:#f4f6fb;--card:#fff;--ink:#1c2333;--muted:#5b6577;--line:#e3e7ef;--brand:#3b5bdb;--brand2:#7048e8;
--ok:#2b8a3e;--okbg:#ebfbee;--mid:#e67700;--midbg:#fff4e6;--bad:#c92a2a;--badbg:#fff5f5}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Inter","Segoe UI",system-ui,sans-serif}
.hero{background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;padding:36px 0 28px}
.hero .wrap{padding-top:0}.hero h1{margin:0 0 6px;font-size:1.9rem;letter-spacing:-.01em}
.hero p{margin:0;opacity:.9}.hero code{background:rgba(255,255,255,.18);color:#fff}
.wrap{max-width:1280px;margin:0 auto;padding:0 24px}
.toc{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.92);backdrop-filter:blur(6px);border-bottom:1px solid var(--line)}
.toc .wrap{display:flex;gap:18px;padding:10px 24px;font-size:.9rem;flex-wrap:wrap}
.toc a{color:var(--muted);text-decoration:none;font-weight:600}.toc a:hover{color:var(--brand)}
h2{font-size:1.35rem;margin:38px 0 14px;padding-left:12px;border-left:4px solid var(--brand)}
a{color:var(--brand)}
code{background:#eef1f8;padding:1px 6px;border-radius:5px;font-size:.88em}
.box{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 20px;box-shadow:0 1px 3px rgba(20,30,60,.06)}
.box ul{margin:6px 0 6px 18px;padding:0}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:18px 0}
.kpi div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;color:var(--muted);font-size:.86rem;
box-shadow:0 1px 3px rgba(20,30,60,.06);border-top:4px solid var(--brand)}
.kpi div:nth-child(2){border-top-color:#1098ad}.kpi div:nth-child(3){border-top-color:#f08c00}
.kpi div:nth-child(4){border-top-color:#7048e8}.kpi div:nth-child(5){border-top-color:#d6336c}.kpi div:nth-child(6){border-top-color:#2b8a3e}
.kpi b{display:block;font-size:1.55rem;color:var(--ink);margin:2px 0}
table{border-collapse:separate;border-spacing:0;width:100%;margin:12px 0;font-size:.9rem;background:var(--card);
border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:9px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}
th{background:#eef1f8;font-weight:700;color:#38415a}tr:nth-child(even) td{background:#fafbfd}tr:last-child td{border-bottom:0}
ul li{margin:3px 0}
pre{background:#0f172a;color:#e2e8f0;border-radius:10px;padding:12px 14px;white-space:pre-wrap;font-size:.8rem;max-height:380px;overflow:auto}
.screen{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px;margin:22px 0;
box-shadow:0 2px 8px rgba(20,30,60,.07);scroll-margin-top:60px}
.screen h3{margin:0;font-size:1.15rem;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tag{font-size:.72rem;font-weight:600;background:#eef1f8;color:#47506a;border-radius:999px;padding:2px 9px}
.instr{color:var(--muted);font-size:.88rem;margin:8px 0}
.badges{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 12px}
.b{font-size:.8rem;font-weight:600;border-radius:999px;padding:3px 10px;background:#eef1f8;color:#38415a}
.b.ok{background:var(--okbg);color:var(--ok)}.b.mid{background:var(--midbg);color:var(--mid)}.b.bad{background:var(--badbg);color:var(--bad)}
.cols{display:grid;grid-template-columns:1fr 1fr 1fr;gap:18px;max-width:1300px}.cols figure{margin:0}
.cols img,.cols svg{width:100%;height:auto;display:block;border-radius:10px;border:1px solid var(--line);background:#fff;
box-shadow:0 1px 4px rgba(20,30,60,.08)}
figcaption{font-weight:700;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin-bottom:6px}
.jump{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.jump a{font-size:.78rem;text-decoration:none;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:3px 8px;color:#38415a}
.jump a.miss{border-color:var(--bad);color:var(--bad)}.jump a:hover{border-color:var(--brand);color:var(--brand)}
details{margin-top:10px}details summary{cursor:pointer;font-size:.85rem;font-weight:600;color:var(--brand)}
footer{color:var(--muted);font-size:.8rem;text-align:center;padding:30px 0}
@media (max-width:900px){.cols{grid-template-columns:1fr}}
"""


def thumb(path: Path, w=420) -> str:
    im = Image.open(path).convert("RGB")
    im = im.resize((w, round(im.height * w / im.width)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=75)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


NEW = HERE / "data"            # màn chụp thêm từ điện thoại thật (Grab, Shopee, Cài đặt...)
EXCLUDE = {"grab_s01", "grab_s03", "grab_s04", "emu_s19"}  # màn đã thay bằng màn khó hơn


def timing_table() -> str:
    """Bảng đo riêng ảnh -> SVG màu và ảnh -> wireframe (từ bench_time.py)."""
    f = HERE / "report/evidence/timing.json"
    if not f.exists():
        return "<p><i>Chưa có số đo riêng (chạy bench_time.py).</i></p>"
    d = json.loads(f.read_text(encoding="utf-8"))
    c, w = d["color"], d["wire"]

    def row(name, a, b):
        return f"<tr><td>{name}</td><td>{a}</td><td>{b}</td></tr>"
    return (f"<p>Đo riêng từng đầu ra trên {d['screens']} màn, mỗi loại một lượt chạy riêng, CPU, model OCR đã nạp sẵn "
            "(lần đầu thêm khoảng 2 s). Nguồn: <code>report/evidence/timing.json</code>.</p>"
            "<table><tr><th></th><th>Ảnh → SVG màu</th><th>Ảnh → wireframe đen trắng</th></tr>"
            + row("<b>Tổng trung bình / màn</b>", f"<b>{c['total']['mean']} s</b>", f"<b>{w['total']['mean']} s</b>")
            + row("Trung vị / lâu nhất", f"{c['total']['median']} s / {c['total']['max']} s", f"{w['total']['median']} s / {w['total']['max']} s")
            + row("Màn 720 px / 1280 px", f"{c['total_720px']} s / {c['total_1280px']} s", f"{w['total_720px']} s / {w['total_1280px']} s")
            + row("OCR (đọc chữ)", f"{c['ocr']['mean']} s", f"{w['ocr']['mean']} s")
            + row("Nhận hình (khối, icon, điều khiển)", f"{c['shapes']['mean']} s", f"{w['shapes']['mean']} s")
            + row("Vẽ ra SVG", f"{c['render_ms']['mean']:.1f} ms", f"{w['render_ms']['mean']:.1f} ms")
            + row("Dung lượng trung bình", f"{c['kb']} KB", f"{w['kb']} KB")
            + "</table>")


def image_path(sid: str) -> Path:
    p = NEW / sid / "screen.jpg"
    return p if p.exists() else DATA / "data" / sid / "screen.jpg"


def screen_block(sid: str, res: dict, seq: int | None = None) -> str:
    n_click = sum(1 for e in res["elements"] if e.get("i", -1) >= 0)
    counts = ", ".join(f"{k} {v}" for k, v in sorted(res["counts"].items()))
    t = res["timing_s"]
    img_kb = round(image_path(sid).stat().st_size / 1024, 1)
    svg_kb = round(len(res["svg"].encode()) / 1024, 1)
    wire_kb = round(len(res["svg_wire"].encode()) / 1024, 1)
    key = re.sub(r"\W", "_", sid) + "_"  # nhiều SVG nhúng chung một trang: class của mỗi SVG phải riêng
    title = f"{seq}. {sid}" if seq is not None else sid
    return f"""<section class="screen" id="{sid}"><h3>{title}</h3>
<div class="badges"><span class="b ok">{n_click} phần tử bấm được</span><span class="b">⏱ ảnh → SVG + wireframe {t['total']} s (OCR {t['ocr']} · hình {t['shapes']} · vẽ wireframe {t.get('wire', 0) * 1000:.0f} ms)</span>
<span class="b">Ảnh gốc {img_kb} KB ({res['size'][0]}×{res['size'][1]})</span><span class="b ok">SVG {svg_kb} KB ({svg_kb / img_kb:.0%} ảnh)</span><span class="b">{html.escape(counts)}</span></div>
<div class="cols"><figure><figcaption>Ảnh thật (đầu vào) · {img_kb} KB</figcaption><img loading="lazy" src="{thumb(image_path(sid))}"></figure>
<figure><figcaption>SVG từ ảnh (đầu ra) · {svg_kb} KB</figcaption>{scope_classes(res['svg'], key + 'c')}</figure>
<figure><figcaption>Wireframe đen trắng · {wire_kb} KB</figcaption>{scope_classes(res['svg_wire'], key + 'w')}</figure></div></section>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE / "report/bao_cao_img_to_svg.html")
    args = ap.parse_args(argv)

    cases, seen = [], set()
    for line in (DATA / "cases.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        sid = c.get("screen") or c["id"]
        if sid not in seen:  # mỗi màn hình một lần
            seen.add(sid)
            cases.append(c)

    sids = [c.get("screen") or c["id"] for c in cases if (c.get("screen") or c["id"]) not in EXCLUDE]
    sids += sorted(p.name for p in NEW.iterdir() if (p / "screen.jpg").exists()) if NEW.exists() else []
    out_root = args.out.parent / "output"
    rows, blocks = [], []
    for seq, sid in enumerate(sids, 1):
        res = convert(image_path(sid).read_bytes())
        old_od = out_root / sid
        if old_od.exists() and old_od.is_dir():
            shutil.rmtree(old_od)
        for stale in out_root.glob(f"*_{sid}") if out_root.exists() else []:
            if stale.is_dir() and re.fullmatch(rf"\d+_{re.escape(sid)}", stale.name) and stale.name != f"{seq:02d}_{sid}":
                shutil.rmtree(stale)
        od = out_root / f"{seq:02d}_{sid}"  # ảnh gốc + SVG xuất ra, có đánh số thứ tự để dễ theo dõi
        od.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(image_path(sid), od / "screen.jpg")
        (od / "screen.svg").write_text(res["svg"], encoding="utf-8")
        (od / "screen_wire.svg").write_text(res["svg_wire"], encoding="utf-8")
        rows.append(res)
        blocks.append(screen_block(sid, res, seq=seq))
        print(f"{seq:02d}_{sid}", res["timing_s"]["total"], file=sys.stderr, flush=True)
    img_avg = round(sum(image_path(x).stat().st_size for x in sids) / len(sids) / 1024, 1)
    avg = lambda f: round(sum(f(r) for r in rows) / len(rows), 2)  # noqa: E731
    nav = "".join(f'<a href="#{x}">{i}. {x}</a>' for i, x in enumerate(sids, 1))

    page = f"""<!doctype html><html lang="vi"><meta charset="utf-8"><title>Báo cáo: ảnh màn hình → SVG</title><style>{CSS}</style><body>
<header class="hero"><div class="wrap"><h1>Chuyển ảnh màn hình thành SVG có ngữ nghĩa</h1>
<p>Dự án ARTEMIS · <code>artemis/vision/svg_convert/img_to_svg.py</code> · báo cáo <code>make_report.py</code> · đầu vào chỉ là ảnh PNG/JPG</p></div></header>
<nav class="toc"><div class="wrap"><a href="#s1">Tóm tắt</a><a href="#s2">Thuật toán</a><a href="#s3">Tốc độ</a><a href="#s4">Giới hạn</a>
<a href="#s5">{len(rows)} màn hình</a><a href="#s6">Tái lập</a></div></nav>
<main class="wrap">

<h2 id="s1">1. Tóm tắt</h2>
<div class="box">Thuật toán chỉ nhận <b>ảnh chụp màn hình</b>, không dùng XML. Nó xuất SVG gồm:
<ul>
<li>chữ thật (đọc được tiếng Việt);</li>
<li>nút, chip, thẻ;</li>
<li>radio, checkbox, công tắc và chip lọc, <b>kèm trạng thái</b>;</li>
<li>icon, vùng ảnh, đường kẻ.</li>
</ul>
Chạy trên CPU, không cần GPU hay model lớn.</div>
<div class="kpi">
<div>Số màn hình<b>{len(rows)}</b>ảnh chụp thật từ máy và máy ảo</div>
<div>Thời gian<b>{avg(lambda r: r['timing_s']['total'])} s</b>trung bình mỗi màn (OCR {avg(lambda r: r['timing_s']['ocr'])} s); lần đầu thêm khoảng 2 s nạp model</div>
<div>Ảnh gốc → SVG<b>{img_avg} KB → {avg(lambda r: len(r['svg'].encode()) / 1024)} KB</b>trung bình mỗi màn (ảnh JPG gốc so với SVG xuất ra)</div>
<div>Phần tử bấm được<b>{avg(lambda r: sum(1 for e in r['elements'] if e.get('i', -1) >= 0))}</b>trung bình mỗi màn</div>
</div>

<h2 id="s2">2. Thuật toán</h2>
<p>Ý tưởng theo <a href="https://github.com/MulongXie/UIED">UIED</a> (Apache-2.0): OCR tìm chữ, thị giác máy tính cổ điển tìm khối, rồi gộp.
Mọi ngưỡng tính theo dp (bề rộng màn / 360), không có luật riêng cho app nào.</p>
<table><tr><th>Bước</th><th>Cách làm</th></tr>
<tr><td>Chữ</td><td>OCR của ARTEMIS (RapidOCR tìm dòng + VietOCR đọc), có cache dòng đã đọc. Màu chữ/nền từ pixel; tương phản WCAG &lt; 2.5 → <code>low-contrast</code> (thường là disabled). Dòng cùng lề, màu, cỡ, sát nhau → gộp thành đoạn</td></tr>
<tr><td>Nền trang</td><td>Màu phổ biến nhất ở lề trái/phải</td></tr>
<tr><td>Khối màu</td><td>Vùng liền một màu khác nền; lấp lỗ rồi yêu cầu lấp đầy ≥ 72% hộp (nút tròn ≈ 78%); ước lượng bo góc; vùng mỏng dài → đường kẻ. Chạy trên ảnh thu nhỏ 720px</td></tr>
<tr><td>Radio / checkbox / công tắc</td><td>Dò trên ảnh gốc (nét mảnh). Radio: đối xứng tròn, checked nếu có đĩa/chấm bên trong. Checkbox: viền vuông liền. Công tắc: hình viên thuốc, hai đầu khác màu, núm bên phải → on. Không có chữ nhãn cùng hàng → hạ thành icon</td></tr>
<tr><td>Bỏ chữ in trên ảnh</td><td>Sau bước tìm dòng, trước bước đọc: dòng nằm trong vùng ảnh chụp/banner, hoặc dải nền quanh dòng không phẳng
(&lt; 55% pixel gần màu nền chủ đạo) → bỏ, không đọc. Ngoại lệ: nhãn nhỏ trên nền đặc ("Ad", "99+", "-40%") vẫn giữ.
Trên 42 màn: số dòng chữ nhiễu giảm khoảng 1/3, nhanh hơn khoảng 0,07 s/màn</td></tr>
<tr><td>Thanh trượt</td><td>Nét ngang mảnh (≥ 24 dp) có núm tròn dày nằm trên → <code>slider</code> kèm giá trị % theo vị trí núm; nhãn = dòng chữ ngay phía trên. Nét không có núm → đường kẻ / gạch chân ô nhập</td></tr>
<tr><td>Khung báo lỗi</td><td>Khung viền màu đỏ bão hoà (quy ước colorError của Material) → <code>outline (error)</code>, gắn tên nhóm là dòng chữ ngay trên khung. Chỉ dựa trên màu, không dựa vào chữ</td></tr>
<tr><td>Nút nổi trên ảnh/video</td><td>Đĩa tròn gần một màu, mép tròn đều, khác phần ảnh bên ngoài, có hình icon ở giữa (play, ⋮…) → icon bấm được, vẽ đĩa + hình</td></tr>
<tr><td>Hộp thoại, thẻ</td><td>Radio/checkbox/công tắc so với <b>nền ngay quanh nó</b> (không phải nền trang), nên vẫn đúng trong hộp thoại trắng trên nền mờ. Khi hai khối trùng nhau, giữ khối có nhiều pixel thật hơn (hộp thoại thắng bóng đổ bao quanh)</td></tr>
<tr><td>Chip lọc</td><td>Hàng ≥ 2 khối có nhãn, cùng cỡ: khối khác màu số đông → <code>selected</code></td></tr>
<tr><td>Ảnh / icon</td><td>Ảnh: ô lưới 8 dp nhiều màu, nhiều chi tiết, liền nhau ≥ 40 dp. Icon: phần "mực" còn lại cỡ 8–64 dp; vẽ lại trên ảnh gốc (tách nét khỏi nền cục bộ) thành đường viền.
Chữ 1–2 ký tự đứng riêng mà OCR đọc ra ("B", "ID", "O") thường là icon đọc nhầm → chuyển thành icon vẽ từ pixel</td></tr>
<tr><td>Gộp và đánh số</td><td>Chữ trong khối → nút có nhãn; khối chứa nhiều chữ rời → vùng chứa; khối cỡ nút không chữ (FAB) cũng bấm được; thanh trạng thái làm mờ, không đánh số</td></tr>
</table>

<h2 id="s3">3. Tốc độ</h2>
{timing_table()}
<p>OCR chiếm 70–80% thời gian. Các cách đã thử, đo trên toàn bộ màn hình:</p>
<table><tr><th>Cấu hình</th><th>Tổng / màn</th><th>Kết luận</th></tr>
<tr><td>Tất cả trên ảnh gốc</td><td>1,08 s</td><td>bản cũ</td></tr>
<tr><td><b>Khối/ảnh/icon trên ảnh 720px, radio/công tắc trên ảnh gốc</b></td><td><b>khoảng 1,04 s</b></td><td><b>đang dùng</b>. Trên màn lớn, phần hình học giảm từ khoảng 0,6 s còn khoảng 0,25 s</td></tr>
<tr><td>Thu nhỏ cả radio xuống 720px</td><td>—</td><td>bỏ: mất 8/8 radio của case_02</td></tr>
<tr><td>OCR tìm dòng trên ảnh 720px</td><td>1,02 s</td><td>bỏ: gần như không nhanh hơn, kém đi</td></tr>
<tr><td>Bộ đọc Paddle thay VietOCR</td><td>0,75 s</td><td>bỏ: mất dấu tiếng Việt ("Trà Đen Sa", "Bình Thưng")</td></tr>
</table>
<p><b>Có thể làm thêm:</b></p>
<ul>
<li>Chạy OCR song song với phần hình học.</li>
<li>Chỉ OCR vùng màn hình đã đổi so với lần trước.</li>
<li>OCR tìm dòng trên GPU.</li>
</ul>

<h2 id="s4">4. Giới hạn đã biết</h2>
<ul>
<li><b>Icon chưa có tên:</b> SVG có hình dạng icon, nhưng không có chữ "share", "menu"… LLM đọc SVG dạng chữ chỉ thấy toạ độ đường viền, nên khó biết icon là gì (xem mục 4b).</li>
<li><b>Icon rất nhỏ hoặc rời rạc</b> (dấu ⋮) và <b>chữ rất nhỏ</b> (nhãn trên thẻ sản phẩm) có thể bị sót; OCR đôi khi đọc sai một ký tự.</li>
<li><b>Chip không viền</b> chưa nhận được trạng thái.</li>
<li><b>Công tắc bị che</b> (bởi nút nổi) hoặc bị cắt ở mép màn hình thì bị sót.</li>
<li><b>low-contrast chỉ là dấu hiệu</b> của disabled, không chắc chắn.</li>
</ul>
<h3 id="s4b">4b. Làm sao để AI hiểu icon?</h3>
<ul>
<li><b>Gắn tên icon bằng một model phân loại nhỏ:</b> cắt từng icon (vài chục px) đưa vào CNN cỡ MobileNet (khoảng 2–5 triệu tham số), trả về nhãn như "back", "share", "search", "cart", "more", "close". Ghi vào SVG dạng <code>data-label="share"</code>. Đúng loại model "cỡ triệu tham số" như đề xuất ban đầu; cần dữ liệu icon app (ví dụ bộ Rico) để huấn luyện.</li>
<li><b>Thử nhanh không cần huấn luyện:</b> Florence-2 bản OmniParser (230 triệu tham số) đặt tên từng icon, khoảng 0,1 s mỗi icon. Đã thử trước đây: đúng khoảng một nửa.</li>
<li><b>Nhận theo vị trí:</b> icon đầu thanh trên cùng bên trái thường là quay lại hoặc menu, icon hàng đáy là tab. LLM tự suy được từ toạ độ trong SVG.</li>
</ul>

<h2 id="s5">5. Toàn bộ {len(rows)} màn hình</h2>
<p style="color:var(--muted);font-size:.88rem">Bấm để nhảy tới màn. Rê chuột lên SVG để xem loại, nhãn, trạng thái từng phần tử.</p><div class="jump">{nav}</div>
{''.join(blocks)}

<h2 id="s6">6. Tái lập</h2>
<pre>uv run python -m artemis.vision.svg_convert.img_to_svg --image &lt;ảnh&gt; --out out/ten      # .svg .txt .json .html
uv run python -m artemis.vision.svg_convert.img_to_svg --serial emulator-5554 --out out/live
uv run python benchmarks/img_to_svg/make_report.py                                     # báo cáo này</pre>
</main><footer>Báo cáo tạo tự động bởi make_report.py</footer>
</body></html>"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"{args.out} ({len(page) // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
