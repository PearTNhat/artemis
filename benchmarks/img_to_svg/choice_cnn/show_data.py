"""HTML page to review the training data before training: every class of the drawn crops (sample), all real
"other" crops (most control-like first, so label noise shows at the top), a few whole drawn pages, and the
measuring sets (not trained on).
    python show_data.py   -> ../report/du_lieu_train_o_chon.html"""
import base64, glob, json, os
import cv2, numpy as np
from artemis.vision.svg_convert.choice_cnn import MODEL

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "data")
CLASSES = json.load(open(os.path.join(MODEL, "choice_cnn_classes.json")))
VN = {"radio_off": "radio chưa chọn", "radio_on": "radio đã chọn", "check_off": "checkbox chưa chọn",
      "check_on": "checkbox đã chọn", "switch_off": "công tắc tắt", "switch_on": "công tắc bật", "other": "không phải ô chọn"}


def b64(img, size=56):
    img = cv2.resize(img, (size, size), interpolation=cv2.INTER_CUBIC)
    return base64.b64encode(cv2.imencode(".png", img)[1]).decode()


def grid(crops, title="", flag=None):
    h = []
    for i, c in enumerate(crops):
        cls = ' class="sus"' if flag and i in flag else ""
        h.append(f'<img{cls} title="#{i}" src="data:image/png;base64,{b64(c)}">')
    return f'<div class="grid">{"".join(h)}</div>'


def main():
    rng = np.random.default_rng(0)
    parts = ["""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Dữ liệu train ô chọn</title><style>
body{font:14px/1.5 system-ui,sans-serif;margin:24px;max-width:1300px;color:#222}
h2{margin-top:36px;border-bottom:1px solid #ddd}.grid{display:flex;flex-wrap:wrap;gap:3px}
.grid img{width:56px;height:56px;border:1px solid #ddd;image-rendering:auto}.grid img.sus{border:2px solid #d00}
.note{color:#555}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 10px}
.page{max-width:100%;border:1px solid #ccc;margin:6px 0}</style></head><body>
<h1>Dữ liệu train model phân loại ô chọn — xem trước khi train</h1>
<p class="note">Mỗi ô là một ảnh cắt 40×40 px quanh ô chọn đúng như model sẽ thấy (phóng to để xem). Nhãn của ảnh sinh
lấy từ mã HTML đã vẽ nó, nên không có nhãn sai do gắn tay; điều cần xem là ảnh có <b>trông đúng</b> loại đó không.
Ảnh thật dùng làm lớp "không phải ô chọn" có thể lẫn ô chọn thật (nhiễu) — xếp những ảnh giống ô chọn nhất lên đầu, viền đỏ = 200 ảnh nghi ngờ nhất.</p>"""]
    synth = [s for s in ("synth", "synth_small") if os.path.exists(os.path.join(D, s, "crops.npz"))]
    X, Y, SRC = [], [], []
    for s in synth:
        d = np.load(os.path.join(D, s, "crops.npz")); X += list(d["x"]); Y += list(d["y"]); SRC += [s] * len(d["y"])
    Y = np.array(Y); SRC = np.array(SRC)
    rows = "".join(f"<tr><td>{VN[c]}</td>" + "".join(f"<td>{int(((Y == k) & (SRC == s)).sum())}</td>" for s in synth) + "</tr>"
                   for k, c in enumerate(CLASSES))
    neg = np.load(os.path.join(D, "real_neg3.npz"))
    parts.append(f"<h2>1. Số lượng</h2><table><tr><th>Lớp</th>" + "".join(f"<th>{s} (ảnh vẽ)</th>" for s in synth)
                 + f"</tr>{rows}</table><p>Ảnh thật làm lớp 'không phải ô chọn': <b>{len(neg['x'])}</b> (mỗi ảnh dùng 2 lần khi train).</p>"
                 "<p class='note'>synth = 300 trang vẽ; synth_small = 120 trang thêm, 35% radio/checkbox rất nhỏ (9–13 px CSS, như ô gốc của trình duyệt). "
                 "Khi train, 10% ảnh vẽ được để riêng làm tập kiểm tra để chọn epoch — bộ đo ở mục 5 không bao giờ dùng để chọn model.</p>"
                 "<p class='note'><b>Quy ước theo hình dáng</b> (ảnh cắt không thấy HTML, nên một hình chỉ mang một nhãn): "
                 "<b>hình tròn luôn là radio</b> — đã chọn = có chấm ở giữa hoặc tô kín, không bao giờ có dấu tick; "
                 "<b>checkbox luôn là ô vuông hoặc bo nhẹ</b> (góc ≤ 20% cạnh, không bao giờ tròn) — đã chọn = dấu tick <b>nằm trong khung</b> "
                 "(ô tô màu + tick trắng, hoặc khung + tick màu). "
                 "Đã bỏ: checkbox tròn có tick, dấu tick đứng một mình không khung, 'đã chọn = viền đổi màu/dày hơn', 'ô vuông tô đặc không tick', radio vuông. "
                 "Icon Material là chính ô chọn (radio_button_checked, check_box, toggle_on, circle…) không còn bị dùng làm lớp 'không phải ô chọn'.</p>")
    parts.append("<h2>2. Ảnh vẽ — mẫu ngẫu nhiên 96 ảnh mỗi lớp</h2>")
    for k, c in enumerate(CLASSES):
        for s in synth:
            idx = np.where((Y == k) & (SRC == s))[0]
            pick = rng.choice(idx, min(96, len(idx)), replace=False)
            parts.append(f"<h3>{VN[c]} — {s}</h3>" + grid([X[i] for i in pick]))
    pages = sorted(glob.glob(os.path.join(D, synth[-1], "page_*.png")))[:2] if synth else []
    if pages:
        parts.append("<h2>3. Hai trang vẽ nguyên (ảnh cắt lấy từ đây)</h2>")
        for p in pages:
            im = cv2.imread(p); im = cv2.resize(im, (im.shape[1] // 2, im.shape[0] // 2))
            parts.append(f'<img class="page" src="data:image/jpeg;base64,{base64.b64encode(cv2.imencode(".jpg", im)[1]).decode()}">')
    x = neg["x"]
    net = cv2.dnn.readNetFromONNX(os.path.join(MODEL, "choice_cnn.onnx"))
    from artemis.vision.svg_convert.choice_cnn import prep
    net.setInput(np.stack([prep(c) for c in x])); z = net.forward()
    p = np.exp(z - z.max(1, keepdims=True)); p /= p.sum(1, keepdims=True)
    order = np.argsort(p[:, 6])
    parts.append(f"<h2>4. Ảnh thật làm lớp 'không phải ô chọn' — tất cả {len(x)} ảnh</h2><p class='note'>Cắt từ ảnh chụp các lần chạy cũ "
                 "(traces/images), đã bỏ ảnh thuộc bộ đo, mọi icon có chữ ngay bên cạnh cùng hàng, ảnh trùng, và 2 ô chọn thật (radio xanh, tròn có tick). "
                 "200 ảnh viền đỏ đã được Gemini và Claude cùng xem: không còn ô chọn nào. Xếp theo mức model cũ thấy giống ô chọn, "
                 "giống nhất ở đầu. Rê chuột để xem số thứ tự (#).</p>" + grid([x[i] for i in order], flag=set(range(200))))
    for n, title in (("real", "ô app thật"), ("styles", "ô bộ CSS lạ, chấm theo quy ước hình dáng"),
                     ("styles_out", "ô bộ CSS lạ vẽ NGOÀI quy ước — tính riêng, không vào điểm chính")):
        p_ = os.path.join(D, f"eval_{n}.npz")
        if not os.path.exists(p_):
            continue
        e = np.load(p_)
        parts.append(f"<h2>5. Bộ đo (KHÔNG train): {len(e['y'])} {title}</h2>")
        if n == "styles":
            parts.append("<p class='note'>6 ô vuông rỗng của trang 'bo tròn xanh lá' (HTML khai báo là radio) được chấm là "
                         "<b>checkbox chưa chọn</b> theo hình dáng (xem <code>controls_bench/styles/convention.py</code>).</p>")
        if n == "styles_out":
            import sys as _s; _s.path.insert(0, os.path.join(HERE, "..", "controls_bench", "styles"))
            from convention import OUTSIDE
            why = sorted({v for v in OUTSIDE.values()})
            parts.append("<p class='note'>Hình vẽ nhập nhằng so với quy ước: " + "; ".join(why) + ".</p>")
        for k, c in enumerate(CLASSES):
            idx = np.where(e["y"] == k)[0]
            if len(idx):
                parts.append(f"<h3>{VN[c]} ({len(idx)})</h3>" + grid([e["x"][i] for i in idx[:96]]))
    parts.append("</body></html>")
    out = os.path.join(HERE, "..", "report", "du_lieu_train_o_chon.html")
    open(out, "w").write("".join(parts))
    print(os.path.abspath(out), os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    main()
