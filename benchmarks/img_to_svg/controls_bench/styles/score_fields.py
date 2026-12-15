"""Scores text-field recognition (enabled inputs) and disabled/muted-button hints on the fields_* pages; writes
benchmarks/img_to_svg/report/bao_cao_khoa_va_o_nhap.html.
    uv run python benchmarks/img_to_svg/controls_bench/styles/score_fields.py [--render-only]"""
import argparse, base64, glob, html, json, os, sys, time
import cv2
D = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(D, *[".."] * 4))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(D))
from artemis.vision.svg_observation import build_svg_observation  # noqa: E402
from run_bench import sim  # noqa: E402
REPORT = os.path.join(ROOT, "benchmarks", "img_to_svg", "report", "bao_cao_khoa_va_o_nhap.html")
CACHE = os.path.join(D, "fields_results.json")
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


def _score_items(truth_list, els):
    items = []
    for t in truth_list:
        if t["kind"] == "input" and t["disabled"]:
            continue  # không đánh dấu ô nhập bị khoá (L-164)
        j = judge(t, els)
        why = []
        if j is None:
            why.append("không thấy chữ của nó trong SVG")
        else:
            if t["kind"] == "input" and not j["is_input"]:
                why.append(f"không nhận là ô nhập (ra {j['el'].get('data_kind') or 'text'})")
            if j["disabled"] != t["disabled"]:
                why.append("báo mờ/khoá nhưng thực ra bấm được" if j["disabled"] else "bị khoá nhưng không báo mờ")
        items.append((t, j, why))
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render-only", action="store_true", help="re-score and render HTML from fields_results.json")
    args = ap.parse_args()
    T = json.load(open(os.path.join(D, "fields_truth.json")))
    cached = json.load(open(CACHE)) if args.render_only and os.path.exists(CACHE) else {}
    res, save = {}, {}
    for f in sorted(glob.glob(os.path.join(D, "shots", "fields_*.png"))):
        name = os.path.basename(f)[7:-4]
        style, dpr = name.rsplit("_", 1)
        img = cv2.imread(f)
        if name in cached:
            els, dt = cached[name]["els"], cached[name]["time"]
        else:
            t0 = time.time()
            els = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())["elements"]
            dt = time.time() - t0
        save[name] = {"time": dt, "els": els}
        items = _score_items(T[style], els)
        res[name] = dict(style=style, dpr=dpr, w=img.shape[1], time=dt, items=items, img=img)
        print(name, sum(1 for *_, w in items if not w), "/", len(items), f"{dt:.1f}s", flush=True)
    if not args.render_only or not os.path.exists(CACHE):
        json.dump(save, open(CACHE, "w"), ensure_ascii=False)
    write(res)


def write(res):
    def cnt(pred, ok):
        n = sum(1 for r in res.values() for t, j, _ in r["items"] if pred(t))
        k = sum(1 for r in res.values() for t, j, _ in r["items"] if pred(t) and ok(t, j))
        return k, n
    def pct(k, n):
        return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "–"
    lines = [
        ("Ô nhập bấm được nhận là ô nhập (<code>data-kind=\"input\"</code>)", cnt(lambda t: t["kind"] == "input", lambda t, j: j and j["is_input"])),
        ("Ô nhập bấm được KHÔNG bị báo nhầm là khoá/mờ", cnt(lambda t: t["kind"] == "input", lambda t, j: j and not j["disabled"])),
        ("Nút bị khoá được báo mờ (gợi ý cho AI)", cnt(lambda t: t["kind"] == "button" and t["disabled"], lambda t, j: j and j["disabled"])),
        ("&nbsp;&nbsp;– nút chính (tô màu)", cnt(lambda t: t["kind"] == "button" and t["disabled"] and t["variant"] == "primary", lambda t, j: j and j["disabled"])),
        ("&nbsp;&nbsp;– nút phụ (viền / chữ)", cnt(lambda t: t["kind"] == "button" and t["disabled"] and t["variant"] == "secondary", lambda t, j: j and j["disabled"])),
        ("Nút bấm được KHÔNG bị báo nhầm là mờ", cnt(lambda t: t["kind"] == "button" and not t["disabled"], lambda t, j: j and not j["disabled"])),
    ]
    tot = "".join(f"<tr><td style='text-align:left'>{a}</td><td><b>{pct(*b)}</b></td></tr>" for a, b in lines)
    times = sorted(r["time"] for r in res.values())
    styles = sorted({r["style"] for r in res.values()}, key=list(STYLE_VI).index)
    widths_seen = sorted({r["w"] for r in res.values()})

    ptab = ""
    cnt_bad_pages = 0
    for s in styles:
        for dpr in ("1.75", "2.625"):
            key = f"{s}_{dpr}"
            r = res.get(key)
            if not r:
                continue
            bad = [(t, w) for t, _, w in r["items"] if w]
            ok = len(r["items"]) - len(bad)
            if bad:
                cnt_bad_pages += 1
            why_lines = [html.escape(f"{'ô' if t['kind'] == 'input' else 'nút'} '{t['label']}'"
                                     f"{' (khoá)' if t['disabled'] else ''}: " + "; ".join(w)) for t, w in bad]
            why = "<br>".join(why_lines) or "<span class='ok-t'>✓ đúng hết</span>"
            cards = ""
            for t, j, w in r["items"]:
                b = j["el"]["bounds"] if j else None
                pic = f'<img loading="lazy" src="{crop(r["img"], b)}">' if b else "<div class='miss'>(không thấy)</div>"
                got = "" if not j else (f"SVG: {j['el'].get('data_kind') or 'text'}"
                                        + (f" · {j['el'].get('data_state')}" if j['el'].get('data_state') else ""))
                role = "ô nhập" if t["kind"] == "input" else ("nút chính" if t.get("variant") == "primary" else "nút phụ")
                st_lbl = "<b>khoá</b>" if t["disabled"] else "bấm được"
                cards += (f"<figure class='{'bad' if w else 'ok'}' data-ctype='{'bad' if w else 'ok'}'>{pic}<figcaption>"
                          f"<b>{role}</b> ({st_lbl}) — {html.escape(t['label'])}<br>"
                          f"<span class='meta'>{html.escape(got)}</span><br>"
                          f"{'<span class=\"ok-t\">✓ đúng</span>' if not w else '<span class=\"err\">✗ ' + html.escape('; '.join(w)) + '</span>'}"
                          f"</figcaption></figure>")
            row_cls = "srow " + ("r-bad" if bad else "r-ok")
            search_txt = f"{STYLE_VI[s]} {s} {r['w']} {' '.join(why_lines)}".lower()
            ptab += (f"<tr class='{row_cls}' data-key='{key}' data-bad='{'1' if bad else '0'}' data-w='{r['w']}' "
                     f"data-search='{html.escape(search_txt)}'>"
                     f"<td style='text-align:left'><span class='sname'>{html.escape(STYLE_VI[s])}</span>"
                     f"<div class='meta'>{s} · {r['time']:.1f}s</div></td>"
                     f"<td>{r['w']} px</td>"
                     f"<td class='{'c-bad' if bad else 'c-ok'}'>{ok}/{len(r['items'])}{'' if not bad else ' ✗'}</td>"
                     f"<td style='text-align:left;font-size:13px'>{why}</td>"
                     f"<td><button type='button' class='tbtn'>Xem mẫu ({len(r['items'])})</button></td></tr>")
            ptab += (f"<tr class='drow' id='d-{key}' data-bad-cards='{len(bad)}' hidden><td colspan='5'>"
                     f"<div class='drawer'><div class='dbar'>"
                     f"<span><b>{html.escape(STYLE_VI[s])}</b> · {r['w']} px · {r['time']:.1f}s"
                     + (f" · <b class='err'>{len(bad)} mục sai</b>" if bad else " · <span class='ok-t'>đúng hết</span>")
                     + "</span>"
                     f"<button type='button' class='sbtn-all' data-drawer='d-{key}'>Hiện đủ {len(r['items'])} mục của trang này</button>"
                     f"</div><div class='grid'>{cards}</div></div></td></tr>")

    wopts = "".join(f"<option value='{w}'>{w} px</option>" for w in widths_seen)
    doc = f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Ô nhập và nút mờ/khoá</title>
<style>
*{{box-sizing:border-box}}
body{{font:14px/1.5 system-ui,-apple-system,sans-serif;max-width:1260px;margin:20px auto;padding:0 16px 48px;color:#1d1d1f;background:#fff}}
h1{{margin:0 0 8px;font-size:24px}}h2{{margin:22px 0 8px;font-size:18px}}
table{{border-collapse:collapse;margin:8px 0;width:100%}}
td,th{{border:1px solid #e2e4e8;padding:6px 10px;text-align:center;vertical-align:top}}
th{{background:#f7f8fa;font-weight:600}}
.note{{background:#f5f5f7;padding:10px 14px;border-radius:8px;margin:8px 0}}
.toolbar{{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.96);backdrop-filter:blur(6px);
  border:1px solid #dcdfe6;border-radius:10px;padding:10px 12px;margin:12px 0;
  display:flex;flex-wrap:wrap;gap:8px;align-items:center;box-shadow:0 2px 10px rgba(0,0,0,.06)}}
.pills{{display:flex;flex-wrap:wrap;gap:6px}}
.pill{{border:1px solid #cbd2dc;background:#fff;color:#1d1d1f;border-radius:999px;padding:5px 12px;cursor:pointer;font:inherit;font-size:13px}}
.pill:hover{{background:#f3f5f8}}
.pill.active{{background:#1d1d1f;color:#fff;border-color:#1d1d1f}}
.pill.active.bad-pill{{background:#b3261e;border-color:#b3261e}}
.toolbar select,.toolbar input[type=search]{{border:1px solid #cbd2dc;border-radius:6px;padding:5px 8px;font:inherit;font-size:13px}}
.toolbar input[type=search]{{min-width:200px;flex:1 1 200px}}
.chk{{display:inline-flex;align-items:center;gap:5px;font-size:13px;cursor:pointer;user-select:none;padding:4px 8px;border-radius:6px;background:#f5f5f7}}
.actbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:5px 10px;cursor:pointer;font:inherit;font-size:12px}}
.actbtn:hover{{background:#f3f5f8}}
.srow{{cursor:pointer}}.srow:hover{{background:#f7faff}}
.srow.r-bad{{background:#fff7f7}}.srow.r-bad:hover{{background:#ffecec}}
.srow.open{{outline:2px solid #2563eb;outline-offset:-2px}}
.sname{{font-weight:600;color:#0b57d0}}.meta{{font-size:11px;color:#667085}}
.c-ok{{color:#146c2e;font-weight:600}}.c-bad{{color:#b3261e;font-weight:700;background:#fff0f0}}
.ok-t{{color:#146c2e;font-weight:500}}.err{{color:#b3261e;font-weight:600}}
.tbtn{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:4px 8px;cursor:pointer;font-size:12px;white-space:nowrap}}
.tbtn:hover{{background:#eef4ff;border-color:#93b4f5}}
.drow td{{background:#fafbfc;padding:10px 12px;text-align:left}}
.dbar{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;font-size:13px}}
.sbtn-all{{border:1px solid #cbd2dc;background:#fff;border-radius:6px;padding:3px 9px;cursor:pointer;font-size:12px;display:none}}
.grid{{display:flex;flex-wrap:wrap;gap:8px}}
figure{{margin:0;border:2px solid #cfe8d4;border-radius:8px;padding:6px;width:272px;background:#fff}}
figure.bad{{border-color:#e57373;background:#fff5f5}}
figure img{{max-width:256px;display:block;border-radius:4px;margin-bottom:4px}}
figcaption{{font-size:12px;line-height:1.4;word-break:break-word}}
.miss{{height:32px;display:flex;align-items:center;color:#667085;font-size:12px}}
body.only-bad-cards .drow:not(.show-all) figure[data-ctype="ok"]{{display:none}}
body.only-bad-cards .drow:not(.show-all) .sbtn-all{{display:inline-block}}
.stat-line{{font-size:13px;color:#475467;margin-left:auto}}
</style></head><body class="only-bad-cards">
<h1>Nhận diện ô nhập và gợi ý nút mờ / bị khoá</h1>
<p>{time.strftime('%d/%m/%Y')}. Bộ chuyển ảnh → SVG đang chạy thật (luật hình học, không model, không XML).</p>
<div class="note"><b>Bộ test:</b> 10 kiểu giao diện — 5 bộ CSS thật (Bootstrap 5, Pico 2, Materialize, Spectre, Bulma) và 5 kiểu tự vẽ hay gặp
trong app (gạch chân, ô nền xám Material 3, nền tối, ô bo tròn xám + nút xanh kiểu Grab, khung viền + nút cam kiểu Shopee).
Chụp bằng Chrome ở ~720 px và ~1080 px. <b>Phạm vi chấm:</b> 2 ô nhập bấm được (trống &amp; đã điền) và 4 nút (chính/phụ × bấm được/bị khoá) mỗi trang
— đã <b>bỏ chấm ô nhập bị khoá</b> (L-164: không đánh dấu khoá trên ô nhập). Cờ mờ trên nút (<code>low-contrast</code> / <code>disabled</code>) được gửi cho AI dưới dạng <b>gợi ý</b>, không chặn bấm.</div>

<h2>Tổng ({len(res)} ảnh, {sum(len(r['items']) for r in res.values())} phần tử)</h2>
<table style="max-width:720px">{tot}</table>
<p class="meta" style="font-size:13px">Thời gian ảnh → SVG mỗi màn: trung vị {times[len(times) // 2]:.1f}s, chậm nhất {times[-1]:.1f}s.</p>

<h2>Từng kiểu &amp; mẫu ảnh test tại chỗ</h2>
<div class="toolbar">
  <div class="pills">
    <button type="button" class="pill bad-pill active" data-mode="bad">Chỉ trang có lỗi ({cnt_bad_pages})</button>
    <button type="button" class="pill" data-mode="all">Tất cả ({len(res)})</button>
  </div>
  <label class="chk" title="Trong khay mẫu ảnh của từng trang, chỉ hiện các ô/nút bị sai">
    <input type="checkbox" id="onlyBadCards" checked> Chỉ hiện mục sai
  </label>
  <select id="wSel"><option value="">Mọi độ rộng</option>{wopts}</select>
  <input type="search" id="q" placeholder="Tìm kiểu giao diện, lý do sai...">
  <button type="button" class="actbtn" id="expandVis">Mở hết mẫu</button>
  <button type="button" class="actbtn" id="collapseVis">Thu gọn hết</button>
  <span class="stat-line" id="statLine"></span>
</div>

<table>
<thead><tr><th>Kiểu giao diện</th><th>Ảnh</th><th>Đúng</th><th>Lý do sai</th><th>Mẫu test</th></tr></thead>
<tbody>{ptab}</tbody>
</table>

<script>
(() => {{
  let mode = 'bad';
  const rows = [...document.querySelectorAll('tr.srow')];
  const wSel = document.getElementById('wSel');
  const qEl = document.getElementById('q');
  const onlyBad = document.getElementById('onlyBadCards');
  const statLine = document.getElementById('statLine');

  function setDrawer(srow, open) {{
    const d = document.getElementById('d-' + srow.dataset.key);
    if (!d) return;
    d.hidden = !open;
    srow.classList.toggle('open', open);
    const btn = srow.querySelector('.tbtn');
    if (btn) btn.textContent = open ? 'Ẩn mẫu' : 'Xem mẫu (' + d.querySelectorAll('figure').length + ')';
    if (open && d.dataset.badCards === '0') d.classList.add('show-all');
  }}

  function applyFilter(autoOpen) {{
    const w = wSel.value;
    const q = qEl.value.trim().toLowerCase();
    let vis = 0;
    for (const r of rows) {{
      let ok = (mode === 'all') || (r.dataset.bad === '1');
      if (ok && w) ok = r.dataset.w === w;
      if (ok && q) ok = r.dataset.search.includes(q);
      r.hidden = !ok;
      const d = document.getElementById('d-' + r.dataset.key);
      if (ok) {{
        vis++;
        if (autoOpen) setDrawer(r, mode === 'bad');
      }} else if (d) {{
        d.hidden = true;
        r.classList.remove('open');
      }}
    }}
    statLine.textContent = 'Đang hiện ' + vis + ' / ' + rows.length + ' trang';
  }}

  document.querySelectorAll('.pill').forEach(p => p.addEventListener('click', () => {{
    document.querySelectorAll('.pill').forEach(x => x.classList.remove('active'));
    p.classList.add('active');
    mode = p.dataset.mode;
    onlyBad.checked = (mode === 'bad');
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
    applyFilter(true);
  }}));

  onlyBad.addEventListener('change', () => {{
    document.body.classList.toggle('only-bad-cards', onlyBad.checked);
    document.querySelectorAll('.drow.show-all').forEach(d => d.classList.remove('show-all'));
  }});
  wSel.addEventListener('change', () => applyFilter(false));
  qEl.addEventListener('input', () => applyFilter(false));

  document.getElementById('expandVis').addEventListener('click', () => {{
    rows.filter(r => !r.hidden).forEach(r => setDrawer(r, true));
  }});
  document.getElementById('collapseVis').addEventListener('click', () => {{
    rows.forEach(r => setDrawer(r, false));
  }});

  rows.forEach(r => r.addEventListener('click', () => {{
    const d = document.getElementById('d-' + r.dataset.key);
    if (d) setDrawer(r, d.hidden);
  }}));

  document.querySelectorAll('.sbtn-all').forEach(b => b.addEventListener('click', e => {{
    e.stopPropagation();
    const d = document.getElementById(b.dataset.drawer);
    if (d) d.classList.toggle('show-all');
  }}));

  applyFilter(true);
}})();
</script>
</body></html>"""
    open(REPORT, "w").write(doc)
    print("report:", REPORT)
    for a, b in lines:
        print(" ", html.unescape(a).replace("<code>", "").replace("</code>", ""), b)


if __name__ == "__main__":
    main()
