"""Report: icon recognisers on the 100 labelled icon crops (real screenshot pixels, never the SVG path).

Scored against the VISUAL class of each crop (icon_visual_gt.json, assigned by looking at every crop), not the
XML label: the XML says what the button does in that app ("You", "Update available", "Close sheet" of a parent),
which no generic icon model can know. Brand / app-specific glyphs (YouTube Shorts logo, Google Maps pin) are
listed apart as "needs XML" and not counted.

Inputs : icon_crops/<key>.png, icon_visual_gt.json, results/icon_models_100.json
Output : report_100_icons_eval.html
    uv run python benchmarks/click_verify/make_report_icons.py
"""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent

# accepted words per visual class: a multi-word key matches as a substring, a single word matches a word of the
# prediction or its start ("notif" -> "notifications"); "=x" means the whole prediction must be exactly "x"
CLASSES = {
    "more": ["more", "ellips", "dots", "three dots", "kebab", "overflow"],
    "chevron_down": ["down", "chevron", "expand", "caret"],
    "alarm": ["alarm", "clock"],
    "hourglass": ["hourglass", "timer", "sand"],
    "bed": ["bed", "hotel", "sleep"],
    "close": ["close", "cross", "times", "clear", "⊠", "cancel", "=x", "delete", "multiply", "diagonal cross"],
    "bell": ["bell", "notif", "alert"],
    "search": ["search", "magnif", "zoom", "find"],
    "home": ["home", "house"],
    "add": ["add", "plus", "create", "new"],
    "letter_avatar": ["letter", "avatar", "account", "profile", "person", "user", "=t", "t symbol"],
    "lock": ["lock", "padlock", "secure"],
    "up_circle": ["up", "upgrade", "upload", "update"],
    "back": ["back", "left arrow", "arrow left", "chevron left", "leftwards", "arrow back", "previous"],
    "mic": ["mic", "microphone", "voice"],
    "cast": ["cast"],
    "percent": ["percent", "%"],
    "find_in_page": ["find", "search", "magnif", "zoom"],
    "globe": ["globe", "web", "language", "world", "public", "earth", "internet"],
    "voicemail": ["voicemail", "tape", "cassette"],
    "menu": ["menu", "hamburger", "lines"],
    "image": ["image", "picture", "photo", "landscape", "gallery"],
    "music": ["music", "audio", "note", "song"],
    "movie": ["movie", "video", "film", "clapper", "slate"],
    "document": ["document", "file", "page", "description", "article", "paper"],
    "list": ["list", "table", "rows"],
    "dropdown": ["down", "drop", "caret", "triangle"],
    "check_circle": ["check", "task", "done", "tick"],
    "camera": ["camera", "lens"],
    "stopwatch": ["stopwatch", "timer"],
    "backspace": ["backspace", "delete", "erase"],
    "dialpad": ["dial", "keypad", "grid", "numpad"],
}
BRAND = {"BRAND": "logo riêng của app (YouTube Shorts)", "BRAND_PIN": "ghim Google Maps (XML: \"Search your home\")"}
RULE_NAMES = {"more-vert": "more", "more-horiz": "more", "arrow-left": "back", "chevron-down": "chevron down"}

MODELS = [  # key, title, size / speed note, kind
    ("rule", "Luật hình học", "code, trên ảnh đen trắng của icon", "rule"),
    ("dekho_s", "Dekho Small", "81MB, ~4–9ms CPU", "cls"),
    ("dekho_m", "Dekho Medium", "104MB, ~5ms CPU", "cls"),
    ("siglip_lib", "SigLIP 2 · so kho icon", "~375MB, ~7ms GPU", "cls"),
    ("siglip_name", "SigLIP 2 · chọn tên", "~375MB, ~7ms GPU", "cls"),
    ("siglip32_name", "SigLIP 2 patch32 · chọn tên", "~40ms CPU, ~5ms GPU", "cls"),
    ("cnn", "CNN tự train", "21MB, ~1ms CPU", "text"),
]


CHAINS = [  # (title, note, [(model, min score)]) evaluated like chain(): first step that gives a name wins
    ("Luật → Dekho S ≥ 0.95 → SigLIP 2 chọn tên", "patch16-224: ~7ms GPU / ~115ms CPU mỗi icon",
     [("rule", 0), ("dekho_s", 0.95), ("siglip_name", 0)]),
    ("Luật → Dekho S ≥ 0.95 → SigLIP 2 patch32-256 chọn tên", "nhanh hơn ~2.5 lần: ~40ms CPU / ~5ms GPU mỗi icon",
     [("rule", 0), ("dekho_s", 0.95), ("siglip32_name", 0)]),
    ("Luật → SigLIP 2 chọn tên", "", [("rule", 0), ("siglip_name", 0)]),
    ("Luật → Dekho S ≥ 0.95 → Dekho M", "không SigLIP", [("rule", 0), ("dekho_s", 0.95), ("dekho_m", 0)]),
]


def ok(pred: str, cls: str) -> bool:
    if not pred or cls not in CLASSES:
        return False
    p = re.sub(r"[-_]", " ", pred.lower()).strip(" .")
    words = re.findall(r"[^\s,.;:!?()]+", p)
    for k in CLASSES[cls]:
        if k.startswith("="):
            if p == k[1:]:
                return True
        elif " " in k or not k.isalnum():
            if k in p:
                return True
        elif any(w == k or (len(k) >= 4 and w.startswith(k)) for w in words):
            return True
    return False


def pred_of(r: dict, key: str) -> tuple[str, float | None]:
    v = r.get(key)
    if key == "rule":
        return RULE_NAMES.get(r["shape"], r["shape"].replace("-", " ")) if r["shape"] else "", None
    if isinstance(v, list):  # [name, score] or [name, src, score]
        return str(v[0]), float(v[-1])
    return (v or "").strip(), None


def chain(r: dict) -> tuple[str, str]:
    """What img_to_svg ships: rules (svg_enrich, shape) -> Dekho Small >= 0.95 -> CNN (both on the real crop)."""
    p, _ = pred_of(r, "rule")
    if p:
        return p, "luật"
    p, s = pred_of(r, "dekho_s")
    if s is not None and s >= 0.95:
        return p, "Dekho S"
    p, _ = pred_of(r, "cnn")
    return (p, "CNN") if p else ("", "—")


def main():
    gt = json.load(open(HERE / "icon_visual_gt.json", encoding="utf-8"))
    R = json.load(open(HERE / "results" / "icon_models_100.json", encoding="utf-8"))
    keys = list(gt)
    scored = [k for k in keys if gt[k] in CLASSES]
    brand = [k for k in keys if gt[k] in BRAND]
    xml_off = {k for k in scored if not ok(R[k]["xml"], gt[k])}  # XML label does not name the drawn shape

    stats = []
    for mk, title, note, _ in MODELS:
        n_ok = sum(ok(pred_of(R[k], mk)[0], gt[k]) for k in scored)
        n_named = sum(bool(pred_of(R[k], mk)[0]) for k in scored)
        stats.append((mk, title, note, n_ok, n_named))
    ch_ok = sum(ok(chain(R[k])[0], gt[k]) for k in scored)
    ch_named = sum(bool(chain(R[k])[0]) for k in scored)
    extra = []
    for title, note, steps in CHAINS:
        a = b = 0
        for k in scored:
            v = ""
            for mk, t in steps:
                if v:
                    break
                p, sc = pred_of(R[k], mk)
                if sc is None or sc >= t:
                    v = p
            a += ok(v, gt[k])
            b += bool(v)
        extra.append((title, note, a, b))

    def cell(text, good, sub=""):
        c = "neu" if not text else ("ok" if good else "bad")
        return (f'<td><span class="pred pred-{c}">{html.escape(text) or "—"}</span>'
                + (f'<div class="sub">{html.escape(sub)}</div>' if sub else "") + "</td>")

    rows = []
    for k in keys:
        r, g = R[k], gt[k]
        img = base64.b64encode((HERE / "icon_crops" / f"{k}.png").read_bytes()).decode()
        is_brand = g in BRAND
        cp, csrc = chain(r)
        c_ok = ok(cp, g)
        tags = []
        if is_brand:
            tags.append('<span class="pill warn">cần XML</span>')
        elif k in xml_off:
            tags.append('<span class="pill warn">XML ≠ hình</span>')
        if not is_brand:
            tags.append(f'<span class="pill {"ok" if c_ok else "bad"}">chuỗi {"đúng" if c_ok else "sai"}</span>')
        tds = [f'<td class="c-vis"><img src="data:image/png;base64,{img}"></td>',
               f'<td><code>{r["sid"]}</code> <span class="sub">#{r["i"]}</span><div>{"".join(tags)}</div></td>',
               f'<td><b>{html.escape(BRAND.get(g, g.replace("_", " ")))}</b><div class="sub">XML: {html.escape(r["xml"][:40])}</div></td>',
               cell(cp, c_ok, csrc) if not is_brand else cell(cp, False, csrc).replace("pred-bad", "pred-neu")]
        for mk, *_ in MODELS:
            p, s = pred_of(r, mk)
            sub = f"{s:.3f}" if s is not None else ""
            tds.append(cell(p[:40], ok(p, g), sub) if not is_brand else cell(p[:40], False, sub).replace("pred-bad", "pred-neu"))
        state = "brand" if is_brand else ("ok" if c_ok else "bad")
        rows.append(f'<tr data-state="{state}" data-xmloff="{int(k in xml_off)}">{"".join(tds)}</tr>')

    n = len(scored)
    summary = "".join(
        f'<tr><td>{html.escape(t)}</td><td class="sub">{html.escape(note)}</td><td><b>{a}</b>/{n}</td>'
        f'<td>{b}</td><td>{b - a}</td><td><div class="bar"><i style="width:{100 * a / n:.0f}%"></i></div></td></tr>'
        for _, t, note, a, b in sorted(stats, key=lambda x: -x[3]))
    head = "".join(f"<th>{html.escape(t)}</th>" for _, t, *_ in MODELS)
    doc = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nhận icon từ ảnh thật: 6 cách nhận trên 100 icon</title>
<style>
body{{margin:0;background:#f4f6fb;color:#1c2333;font:13.5px/1.5 system-ui,"Segoe UI",sans-serif}}
.wrap{{max-width:1600px;margin:0 auto;padding:0 18px}}
.hero{{background:linear-gradient(135deg,#2b4c7e,#5f3dc4);color:#fff;padding:22px 0}}
.hero h1{{margin:0 0 6px;font-size:1.5rem}} .hero p{{margin:4px 0;max-width:1100px;opacity:.92}}
h2{{margin:22px 0 8px;font-size:1.1rem}}
table{{border-collapse:collapse;background:#fff;width:100%}}
th,td{{border:1px solid #e3e7ef;padding:6px 8px;vertical-align:top;text-align:left}}
th{{background:#eef1f8;position:sticky;top:44px;z-index:5;font-size:12px}}
.sum td{{white-space:nowrap}} .sub{{color:#5b6577;font-size:11.5px}}
.bar{{width:220px;height:10px;background:#eef1f8;border-radius:5px}} .bar i{{display:block;height:10px;background:#3b5bdb;border-radius:5px}}
.c-vis img{{max-width:96px;max-height:96px;image-rendering:auto;background:#fff;border:1px solid #e3e7ef}}
.pred{{display:inline-block;padding:1px 6px;border-radius:6px;font-size:12px}}
.pred-ok{{background:#ebfbee;color:#2b8a3e}} .pred-bad{{background:#fff5f5;color:#c92a2a}} .pred-neu{{background:#f1f3f5;color:#5b6577}}
.pill{{display:inline-block;margin:3px 3px 0 0;padding:0 6px;border-radius:9px;font-size:11px;border:1px solid}}
.pill.ok{{color:#2b8a3e}} .pill.bad{{color:#c92a2a}} .pill.warn{{color:#e67700}}
.filters{{position:sticky;top:0;z-index:10;background:rgba(255,255,255,.96);padding:8px 0;border-bottom:1px solid #e3e7ef}}
.filters button{{margin-right:6px;padding:4px 10px;border:1px solid #c5cbe0;border-radius:6px;background:#fff;cursor:pointer}}
.filters button.on{{background:#3b5bdb;color:#fff;border-color:#3b5bdb}}
ul{{margin:6px 0 0 18px;padding:0}}
</style></head><body>
<div class="hero"><div class="wrap">
<h1>Nhận icon từ ảnh thật: 6 cách nhận trên {len(keys)} icon không chữ</h1>
<p>Mọi model đều nhận icon từ <b>ảnh cắt thật</b> trên ảnh chụp màn hình, không đọc từ SVG.
Chấm theo <b>hình nhìn thấy</b> của từng icon (gán bằng tay sau khi xem từng ảnh, file <code>icon_visual_gt.json</code>),
không theo nhãn XML: XML ghi chức năng trong app (ví dụ "You" cho ảnh đại diện chữ T), model nhận icon chung không thể biết.</p>
<p>{len(brand)} icon logo / biểu tượng riêng của app tách sang nhóm <b>cần XML</b>, không tính điểm.
{len(xml_off)} icon có nhãn XML không mô tả hình (đánh dấu "XML ≠ hình").</p>
</div></div>
<div class="wrap">
<h2>Tổng kết ({n} icon được chấm)</h2>
<table class="sum"><tr><th>Model</th><th>Cỡ / tốc độ</th><th>Đúng</th><th>Có đặt tên</th><th>Sai</th><th></th></tr>
<tr style="background:#f3f0ff"><td><b>Chuỗi trong img_to_svg</b>: luật → Dekho S ≥ 0.95 → CNN</td><td class="sub">đang dùng</td>
<td><b>{ch_ok}</b>/{n}</td><td>{ch_named}</td><td>{ch_named - ch_ok}</td><td><div class="bar"><i style="width:{100 * ch_ok / n:.0f}%"></i></div></td></tr>
{"".join(f'<tr style="background:#f8f9ff"><td>{html.escape(t)}</td><td class="sub">{html.escape(no)}</td><td><b>{a}</b>/{n}</td><td>{b}</td><td>{b - a}</td><td><div class="bar"><i style="width:{100 * a / n:.0f}%"></i></div></td></tr>' for t, no, a, b in extra)}
<tr><td colspan="6" class="sub">— Từng model dùng một mình —</td></tr>
{summary}</table>
<ul class="sub">
<li>"Đúng" của từng model là kết quả top-1 khi dùng một mình, không ngưỡng; "Sai" = có đặt tên nhưng sai. Luật hình học chỉ đặt tên khi chắc.</li>
<li>Đã thử và bỏ vì yếu (số liệu trong README): SmolVLM-256M 43/96, moondream 27/96, OmniParser v2 27/96, TinyCLIP 5/96.</li>
<li>Dữ liệu: <code>results/icon_models_100.json</code>; ảnh: <code>icon_crops/</code>; sinh bằng <code>make_report_icons.py</code>.</li>
</ul>
<h2>Từng icon</h2>
<div class="filters"><button class="on" data-f="all">Tất cả</button><button data-f="bad">Chuỗi sai</button>
<button data-f="xml">XML ≠ hình</button><button data-f="brand">Cần XML</button></div>
<table><thead><tr><th>Ảnh thật</th><th>Màn hình</th><th>Hình nhìn thấy (đáp án)</th><th>Chuỗi đang dùng</th>{head}</tr></thead>
<tbody id="tb">{"".join(rows)}</tbody></table>
</div>
<script>
document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{{
  document.querySelectorAll('.filters button').forEach(x=>x.classList.remove('on'));b.classList.add('on');
  const f=b.dataset.f;document.querySelectorAll('#tb tr').forEach(tr=>{{
    tr.style.display=(f==='all'||(f==='bad'&&tr.dataset.state==='bad')||(f==='brand'&&tr.dataset.state==='brand')
      ||(f==='xml'&&tr.dataset.xmloff==='1'))?'':'none';}});}});
</script></body></html>"""
    out = HERE / "report_100_icons_eval.html"
    out.write_text(doc, encoding="utf-8")
    print(f"Wrote {out} ({len(doc) / 1024:.0f} KB); chain {ch_ok}/{n}")
    for _, t, _, a, b in sorted(stats, key=lambda x: -x[3]):
        print(f"  {t:26s} {a:3d}/{n}  named {b:3d}  wrong {b - a}")


if __name__ == "__main__":
    main()
