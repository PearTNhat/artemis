"""Scores text-field recognition and the disabled state of fields and buttons on the fields_* pages; writes
benchmarks/img_to_svg/report/bao_cao_khoa_va_o_nhap.html.
    uv run python benchmarks/img_to_svg/controls_bench/styles/score_fields.py"""
import base64, glob, html, json, os, sys, time
import cv2
D = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(D, *[".."] * 4))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(D))
from artemis.vision.svg_observation import build_svg_observation  # noqa: E402
from run_bench import sim  # noqa: E402
REPORT = os.path.join(ROOT, "benchmarks", "img_to_svg", "report", "bao_cao_khoa_va_o_nhap.html")
STYLE_VI = {"bootstrap": "Bootstrap 5", "pico": "Pico 2", "materialize": "Materialize (gạch chân)", "spectre": "Spectre",
            "bulma": "Bulma", "underline": "Tự vẽ: gạch chân", "filled_grey": "Tự vẽ: ô nền xám (Material 3)",
            "dark": "Tự vẽ: nền tối", "pill_grey_cta_green": "Tự vẽ: ô bo tròn xám, nút xanh (kiểu Grab)",
            "outlined": "Tự vẽ: khung viền, nút cam (kiểu Shopee)"}


def flags(e):
    st = set((e.get("data_state") or "").split())
    return bool(e.get("unavailable") or "low-contrast" in st or "disabled" in st)


def inside(a, b, pad=4):
    return b[0] - pad <= (a[0] + a[2]) / 2 <= b[2] + pad and b[1] - pad <= (a[1] + a[3]) / 2 <= b[3] + pad


def judge(t, els):
    """The element showing this field/button's text, whether it is an input, and whether it reads disabled."""
    cands = [e for e in els if sim(t["label"], e.get("text") or "") >= 0.6]
    if not cands:
        return None
    rank = {"input": 0, "block": 1, "outline": 1}
    e = min(cands, key=lambda e: (rank.get(e.get("data_kind"), 2), -sim(t["label"], e.get("text") or "")))
    holders = [h for h in els if h is not e and h.get("data_kind") in ("block", "outline", "input") and inside(e["bounds"], h["bounds"])]
    return {"el": e, "is_input": e.get("data_kind") == "input" or bool(e.get("editable")) or any(h.get("data_kind") == "input" for h in holders),
            "disabled": flags(e) or any(flags(h) for h in holders)}


def crop(img, b, maxw=260):
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, int(b[0]) - 10), max(0, int(b[1]) - 8), min(w, int(b[2]) + 10), min(h, int(b[3]) + 8)
    c = img[y1:y2, x1:x2]
    if c.shape[1] > maxw:
        c = cv2.resize(c, (maxw, max(1, int(c.shape[0] * maxw / c.shape[1]))), interpolation=cv2.INTER_AREA)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]).decode()


def main():
    T = json.load(open(os.path.join(D, "fields_truth.json")))
    rows, res = [], {}
    for f in sorted(glob.glob(os.path.join(D, "shots", "fields_*.png"))):
        name = os.path.basename(f)[7:-4]
        style, dpr = name.rsplit("_", 1)
        img = cv2.imread(f)
        t0 = time.time()
        els = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())["elements"]
        dt = time.time() - t0
        items = []
        for t in T[style]:
            j = judge(t, els)
            why = []
            if j is None:
                why.append("không thấy chữ của nó trong SVG")
            else:
                if t["kind"] == "input" and not j["is_input"]:
                    why.append(f"không nhận là ô nhập (ra {j['el'].get('data_kind') or 'text'})")
                if j["disabled"] != t["disabled"]:
                    why.append("báo bị khoá nhưng thực ra bấm được" if j["disabled"] else "bị khoá nhưng không báo")
            items.append((t, j, why))
        res[name] = dict(style=style, dpr=dpr, w=img.shape[1], time=dt, items=items, img=img)
        print(name, sum(1 for *_, w in items if not w), "/", len(items), f"{dt:.1f}s", flush=True)
    write(res)


def write(res):
    def cnt(pred, ok):
        n = sum(1 for r in res.values() for t, j, w in r["items"] if pred(t))
        k = sum(1 for r in res.values() for t, j, w in r["items"] if pred(t) and ok(t, j))
        return k, n
    def pct(k, n):
        return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "–"
    lines = [
        ("Ô nhập được nhận là ô nhập (<code>data-kind=\"input\"</code>)", cnt(lambda t: t["kind"] == "input", lambda t, j: j and j["is_input"])),
        ("&nbsp;&nbsp;– ô bấm được", cnt(lambda t: t["kind"] == "input" and not t["disabled"], lambda t, j: j and j["is_input"])),
        ("&nbsp;&nbsp;– ô bị khoá", cnt(lambda t: t["kind"] == "input" and t["disabled"], lambda t, j: j and j["is_input"])),
        ("Ô nhập bị khoá được báo là khoá", cnt(lambda t: t["kind"] == "input" and t["disabled"], lambda t, j: j and j["disabled"])),
        ("Ô nhập bấm được KHÔNG bị báo nhầm là khoá", cnt(lambda t: t["kind"] == "input" and not t["disabled"], lambda t, j: j and not j["disabled"])),
        ("Nút bị khoá được báo là khoá", cnt(lambda t: t["kind"] == "button" and t["disabled"], lambda t, j: j and j["disabled"])),
        ("&nbsp;&nbsp;– nút chính (tô màu)", cnt(lambda t: t["kind"] == "button" and t["disabled"] and t["variant"] == "primary", lambda t, j: j and j["disabled"])),
        ("&nbsp;&nbsp;– nút phụ (viền / chữ)", cnt(lambda t: t["kind"] == "button" and t["disabled"] and t["variant"] == "secondary", lambda t, j: j and j["disabled"])),
        ("Nút bấm được KHÔNG bị báo nhầm là khoá", cnt(lambda t: t["kind"] == "button" and not t["disabled"], lambda t, j: j and not j["disabled"])),
    ]
    tot = "".join(f"<tr><td style='text-align:left'>{a}</td><td><b>{pct(*b)}</b></td></tr>" for a, b in lines)
    times = sorted(r["time"] for r in res.values())
    styles = sorted({r["style"] for r in res.values()}, key=list(STYLE_VI).index)
    ptab = ""
    for s in styles:
        for dpr in ("1.75", "2.625"):
            r = res.get(f"{s}_{dpr}")
            if not r:
                continue
            bad = [(t, w) for t, j, w in r["items"] if w]
            ok = len(r["items"]) - len(bad)
            why = "<br>".join(html.escape(f"{'ô' if t['kind'] == 'input' else 'nút'} '{t['label']}'"
                                          f"{' (khoá)' if t['disabled'] else ''}: " + "; ".join(w)) for t, w in bad) or "✓ đúng hết"
            ptab += (f"<tr><td style='text-align:left'><a href='#{s}_{dpr}'>{html.escape(STYLE_VI[s])}</a></td>"
                     f"<td>{r['w']} px</td><td style='color:{'#146c2e' if not bad else '#b3261e'}'>{ok}/{len(r['items'])}</td>"
                     f"<td style='text-align:left;font-size:13px'>{why}</td></tr>")
    body = ""
    for key, r in res.items():
        cards = ""
        for t, j, w in r["items"]:
            b = j["el"]["bounds"] if j else None
            pic = f'<img src="{crop(r["img"], b)}">' if b else "<div style='height:30px'>(không thấy)</div>"
            got = "" if not j else (f"SVG: {j['el'].get('data_kind') or 'text'}"
                                    + (f" · {j['el'].get('data_state')}" if j['el'].get('data_state') else ""))
            cards += (f"<figure class='{'bad' if w else 'ok'}'>{pic}<figcaption><b>{'ô nhập' if t['kind'] == 'input' else 'nút'}</b>"
                      f" {'<b>khoá</b>' if t['disabled'] else 'bấm được'} — {html.escape(t['label'])}<br>{html.escape(got)}<br>"
                      f"{'✓ đúng' if not w else '✗ ' + html.escape('; '.join(w))}</figcaption></figure>")
        body += f"<section id='{key}'><h3>{html.escape(STYLE_VI[r['style']])} — {r['w']} px · {r['time']:.1f}s</h3><div class='grid'>{cards}</div></section>"
    doc = f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Ô nhập và trạng thái bị khoá</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1180px;margin:24px auto;padding:0 16px;color:#1d1d1f}}
table{{border-collapse:collapse;margin:8px 0}}td,th{{border:1px solid #ddd;padding:5px 10px;text-align:center;vertical-align:top}}
.grid{{display:flex;flex-wrap:wrap;gap:8px}}figure{{margin:0;border:2px solid #cfe8d4;border-radius:6px;padding:4px;width:270px;background:#fafafa}}
figure.bad{{border-color:#f2b8b5;background:#fff5f5}}figcaption{{font-size:12px}}section{{border-top:1px solid #eee;margin-top:14px}}
.note{{background:#f5f5f7;padding:10px 14px;border-radius:8px}}</style></head><body>
<h1>Nhận ô nhập và trạng thái "bị khoá" (ô nhập, nút)</h1>
<p>{time.strftime('%d/%m/%Y')}. Bộ chuyển ảnh → SVG đang chạy thật (luật hình học, không model, không XML).</p>
<div class="note"><b>Bộ test:</b> 10 kiểu giao diện — 5 bộ CSS thật (Bootstrap 5, Pico 2, Materialize, Spectre, Bulma) và 5 kiểu tự vẽ hay gặp
trong app (gạch chân, ô nền xám Material 3, nền tối, ô bo tròn xám + nút xanh kiểu Grab, khung viền + nút cam kiểu Shopee).
Mỗi trang có 4 ô nhập (trống bấm được, đã điền bấm được, trống bị khoá, đã điền bị khoá) và 4 nút (chính / phụ, bấm được / bị khoá).
Chụp bằng Chrome ở 720 px và 1080 px. <b>Đáp án lấy từ mã HTML</b> (thuộc tính <code>disabled</code>), không gắn tay.
"Bị khoá" trong SVG = <code>data-state</code> có <code>low-contrast</code> hoặc <code>disabled</code> (trên phần tử hoặc khối chứa nó).</div>
<h2>Tổng ({len(res)} ảnh, {sum(len(r['items']) for r in res.values())} phần tử)</h2><table>{tot}</table>
<p>Thời gian ảnh → SVG mỗi màn: trung vị {times[len(times) // 2]:.1f}s, chậm nhất {times[-1]:.1f}s.</p>
<h2>Từng kiểu: đúng / sai và lý do</h2><table><tr><th>Kiểu</th><th>Ảnh</th><th>Đúng</th><th>Lý do sai</th></tr>{ptab}</table>
<h2>Ảnh cắt từng phần tử</h2>{body}</body></html>"""
    open(REPORT, "w").write(doc)
    print("report:", REPORT)
    for a, b in lines:
        print(" ", html.unescape(a).replace("<code>", "").replace("</code>", ""), b)


if __name__ == "__main__":
    main()
