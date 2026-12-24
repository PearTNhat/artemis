"""Ảnh dò hụt: bộ dò theo lưới ô chỉ bắt được một mảnh (thẻ viền trắng in trong thumbnail video, ảnh bị thanh
dính đầu trang che mất phần trên). Phần ảnh còn lại là vùng "bận" (nhiều sắc độ) bao quanh mảnh đã dò.

Cách làm: chia ảnh thành ô 4 dp, ô bận = độ lệch chuẩn độ sáng cao. Lấy vùng ô bận liền nhau chạm vào viền ngoài
của ảnh đã dò; nếu vùng đó phủ phần lớn dải ngang quanh ảnh thì nới ảnh tới hết vùng. Nền trang phẳng (lưới sản phẩm
nền trắng, thẻ, banner chuyển sắc mịn) không bận nên ảnh ở đó giữ nguyên.
Sau khi nới: chữ/icon/vạch kẻ nằm trong phần mới phủ là nội dung in trên ảnh, bỏ (trừ nút/khối nổi lên trên)."""
from __future__ import annotations

import cv2
import numpy as np


def _busy_cells(img, cell: int, page_bg) -> np.ndarray:
    """Ô "nội dung": có vân (lệch chuẩn độ sáng cao) hoặc màu trung bình khác hẳn nền trang."""
    H, W = img.shape[:2]
    h, w = H // cell, W // cell
    c = img[:h * cell, :w * cell].astype(np.float32).reshape(h, cell, w, cell, 3)
    g = c @ np.array([0.114, 0.587, 0.299], np.float32)
    mean = c.mean(axis=(1, 3))
    far = np.linalg.norm(mean - np.asarray(page_bg, np.float32), axis=2) > 40
    return (g.std(axis=(1, 3)) > 14) | far


def _many_colors(img, box, mask_box) -> bool:
    """Phần nới thêm (box trừ mask_box) là ảnh: < 60% điểm gần màu trung vị (khối/thẻ phẳng thì gần hết)."""
    x1, y1, x2, y2 = box
    reg = img[y1:y2, x1:x2].astype(np.int16)
    m = np.ones(reg.shape[:2], bool)
    a1, b1, a2, b2 = mask_box
    m[max(0, b1 - y1):max(0, b2 - y1), max(0, a1 - x1):max(0, a2 - x1)] = False
    px = reg[m]
    if len(px) < 100:
        return False
    med = np.median(px, axis=0)
    return (np.linalg.norm(px - med, axis=1) < 20).mean() < 0.6


def _inside(a, b, frac=0.7) -> bool:
    ov = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ov >= frac * max(1, (a[2] - a[0]) * (a[3] - a[1]))


def _text_on_page_bg(img, box, page_bg, unit: float) -> bool:
    """True when a text box sits cleanly on the flat page background (e.g. a product title under a pale
    photo, run de0134c1 Turn 10), rather than being printed over a photo."""
    H, W = img.shape[:2]
    pad = max(2, int(2 * unit))
    x1, y1, x2, y2 = (int(v) for v in box)
    ax1, ay1 = max(0, x1 - pad), max(0, y1 - pad)
    ax2, ay2 = min(W, x2 + pad), min(H, y2 + pad)
    if ax2 - ax1 < 4 or ay2 - ay1 < 4:
        return False
    bg = np.asarray(page_bg, np.float32)
    strips = [
        img[ay1:max(ay1 + 1, y1), ax1:ax2],
        img[min(ay2 - 1, y2):ay2, ax1:ax2],
        img[ay1:ay2, ax1:max(ax1 + 1, x1)],
        img[ay1:ay2, min(ax2 - 1, x2):ax2],
    ]
    px = np.concatenate([s.reshape(-1, 3) for s in strips if s.size], axis=0).astype(np.float32)
    if len(px) == 0:
        return False
    return float((np.linalg.norm(px - bg, axis=1) < 25).mean()) >= 0.70


UI_TEXT_FLAT = 0.7  # share of a text's surrounding ring near one colour: the text sits on a fill of the UI
KEEP_TEXT_FLAT = 0.9  # ... on a solid fill (toast, chip, search field, status bar): never printed on a photo
UI_TEXT_LINES = 3  # this many UI text lines in the part a grow would add: that part is UI, not the rest of a photo


def _ring_flat(img, box, unit: float) -> float:
    """Share of the ring around a text box that is near the ring's median colour. Text printed on a photo has a
    textured ring; a UI label sits on a fill (a toast, a chip, a translucent notification, the page under a scrim)."""
    H, W = img.shape[:2]
    pad = max(3, int(3 * unit))
    x1, y1, x2, y2 = (int(v) for v in box)
    ax1, ay1, ax2, ay2 = max(0, x1 - pad), max(0, y1 - pad), min(W, x2 + pad), min(H, y2 + pad)
    strips = [img[ay1:max(ay1 + 1, y1), ax1:ax2], img[min(ay2 - 1, y2):ay2, ax1:ax2],
              img[ay1:ay2, ax1:max(ax1 + 1, x1)], img[ay1:ay2, min(ax2 - 1, x2):ax2]]
    parts = [s.reshape(-1, 3) for s in strips if s.size]
    if not parts:
        return 0.0
    px = np.concatenate(parts).astype(np.float32)
    med = np.median(px, axis=0)
    return float((np.linalg.norm(px - med, axis=1) < 25).mean())


def grow_photos(img, els: list, dividers: list, unit: float, page_bg=(255, 255, 255)):
    H, W = img.shape[:2]
    cell = max(4, int(4 * unit))
    busy = _busy_cells(img, cell, page_bg)
    hb_b, wb_b = busy.shape
    for t in els:
        if t.kind == "text" and _text_on_page_bg(img, t.box, page_bg, unit):
            tx1, ty1, tx2, ty2 = (int(v) for v in t.box)
            busy[max(0, ty1 // cell):min(hb_b, (ty2 + cell - 1) // cell),
                 max(0, tx1 // cell):min(wb_b, (tx2 + cell - 1) // cell)] = False
    num, lab = cv2.connectedComponents(busy.astype(np.uint8), connectivity=4)
    floats = [e for e in els if e.kind in ("block", "outline", "switch", "badge") and e.h <= 64 * unit]
    occupied = np.zeros(busy.shape, bool)  # ô thuộc chip/nút có nhãn (và chữ của chúng)
    for b in els:
        if b.kind in ("block", "outline") and b.label:
            bx1, by1, bx2, by2 = (int(v) // cell for v in b.box)
            occupied[max(0, by1):by2 + 1, max(0, bx1):bx2 + 1] = True
    for im in [e for e in els if e.kind == "image" and e.state != "pictorial"]:
        x1, y1, x2, y2 = (int(v) for v in im.box)
        if min(x2 - x1, y2 - y1) < 32 * unit:
            continue
        # vòng ô cách mép ảnh 2 ô (bỏ qua viền trắng mảnh của thẻ in trong ảnh); cần >= 2 cạnh phần lớn là nội dung
        hb, wb = busy.shape
        full = []
        for side in range(4):
            best = None
            for d in (2, 3, 4):
                cx1, cy1, cx2, cy2 = x1 // cell - d, y1 // cell - d, x2 // cell + d - 1, y2 // cell + d - 1
                if side < 2:
                    k = (cy1, cy2)[side]
                    sd = lab[k, max(0, cx1):min(wb, cx2 + 1)] if 0 <= k < hb else None
                else:
                    k = (cx1, cx2)[side - 2]
                    sd = lab[max(0, cy1):min(hb, cy2 + 1), k] if 0 <= k < wb else None
                if sd is not None and len(sd) and (best is None or (sd > 0).mean() > (best > 0).mean()):
                    best = sd
            if best is not None and (best > 0).mean() >= 0.6:
                full.append(best)
        if len(full) < 2:
            continue  # quanh ảnh phần lớn là nền phẳng: ảnh đã đủ
        ring = np.concatenate(full)
        ids = [k for k in np.unique(ring) if k > 0 and (ring == k).sum() >= 4]
        ids = [k for k in ids if (occupied[lab == k]).mean() < 0.5]  # vùng của chip/nút có nhãn, không phải ảnh
        if not ids:
            continue
        ys, xs = np.nonzero(np.isin(lab, ids))
        nb = (min(x1, int(xs.min()) * cell), min(y1, int(ys.min()) * cell),
              max(x2, min(W, (int(xs.max()) + 1) * cell)), max(y2, min(H, (int(ys.max()) + 1) * cell)))
        if (nb[2] - nb[0]) * (nb[3] - nb[1]) > 0.5 * W * H or nb == (x1, y1, x2, y2):
            continue  # vùng bận lan khắp màn: là trang nhiều nội dung, không phải một ảnh
        if (nb[2] - nb[0]) * (nb[3] - nb[1]) < 1.3 * (x2 - x1) * (y2 - y1):
            continue
        if not _many_colors(img, nb, (x1, y1, x2, y2)):
            continue  # phần nới là khối/thẻ một màu chứa ảnh, không phải phần còn lại của ảnh
        if any(o is not im and o.kind == "image" and _inside(o.box, nb, 0.3) and not _inside(o.box, im.box, 0.3)
               for o in els):
            continue  # nuốt ảnh khác (lưới ảnh): không nới
        old = (x1, y1, x2, y2)
        # chữ nằm trong phần sắp nới: nhiều dòng trên nền phẳng là giao diện (hàng nhãn dưới một thông báo kính mờ,
        # thanh dịch trang của trình duyệt), không phải phần còn lại của ảnh -> không nới (run 16f0c81f, L-218)
        flat = {id(e): _ring_flat(img, e.box, unit) for e in els
                if e.kind == "text" and _inside(e.box, nb, 0.7) and not _inside(e.box, old, 0.7)}
        if sum(f >= UI_TEXT_FLAT for f in flat.values()) >= UI_TEXT_LINES:
            continue
        im.box = nb
        keep = []
        for e in els:
            if e is im or e.kind in ("image",) or e in floats:
                keep.append(e)
                continue
            if flat.get(id(e), 0.0) >= KEEP_TEXT_FLAT:
                keep.append(e)  # chữ trên nền đặc (toast, chip, ô tìm kiếm): của giao diện, giữ
                continue
            if _inside(e.box, nb, 0.7) and not _inside(e.box, old, 0.7):
                continue  # chữ/icon in trên phần ảnh mới phủ
            keep.append(e)
        els[:] = keep
        dividers[:] = [d for d in dividers if not _inside(d.box, nb, 0.8)]
    return els, dividers


def snap_to_backdrop(els: list) -> list:
    """Ảnh sản phẩm đặt trên ô nền xám nhạt riêng (khung ảnh): bộ dò thấy một khối không chữ + một ảnh lệch ra ngoài
    khối vài chục px (dính sang chữ bên cạnh). Ảnh phủ >= 50% khối và >= 70% ảnh nằm trong khối -> khối là phông của
    ảnh: ảnh lấy đúng hộp khối, bỏ khối."""
    texts = [e for e in els if e.kind == "text"]
    drop = set()
    for b in els:
        if b.kind != "block" or b.label:
            continue
        if any(b.box[0] <= t.cx <= b.box[2] and b.box[1] <= t.cy <= b.box[3] for t in texts):
            continue
        for im in els:
            if im.kind != "image" or im.state == "pictorial":
                continue
            ov = max(0, min(b.box[2], im.box[2]) - max(b.box[0], im.box[0])) * \
                max(0, min(b.box[3], im.box[3]) - max(b.box[1], im.box[1]))
            if ov >= 0.5 * b.w * b.h and ov >= 0.7 * im.w * im.h and im.w * im.h <= 1.5 * b.w * b.h:
                im.box = b.box
                if im.i < 0 <= b.i:
                    im.i = b.i
                drop.add(id(b))
                break
    return [e for e in els if id(e) not in drop]


def photo_bands(img, els: list, dividers: list, unit: float, page_bg, make_image):
    """Banner ảnh ngang màn (ảnh có nhiều mảng mịn như trời/biển + nhiều chữ in): lưới ô 'bận' không đủ dày nên bộ
    dò ảnh bỏ sót. Ở đây: vùng liền khác nền trang, rộng >= 90% màn, cao >= 40 dp, gần như đặc kín hình chữ nhật,
    nhiều màu (không phải khối một màu), chưa có ảnh/khối nào phủ -> một ảnh. Chữ/icon/vạch in bên trong bỏ."""
    H, W = img.shape[:2]
    cell = max(4, int(4 * unit))
    busy = _busy_cells(img, cell, page_bg)
    n, lab, st, _ = cv2.connectedComponentsWithStats(busy.astype(np.uint8), 4)
    added = []
    for k in range(1, n):
        x, y, w, h, a = st[k]
        box = (x * cell, y * cell, min(W, (x + w) * cell), min(H, (y + h) * cell))
        bw, bh = box[2] - box[0], box[3] - box[1]
        if bw < 0.9 * W or bh < 40 * unit or bw * bh > 0.5 * W * H or a < 0.85 * w * h:
            continue
        if box[1] < 26 * unit:
            continue
        if any(o.kind in ("image", "block") and _inside(box, o.box, 0.3) for o in els):
            continue
        if not _many_colors(img, box, (0, 0, 0, 0)):
            continue
        im = make_image(box)
        added.append(im)
        els[:] = [e for e in els if e.kind in ("image", "block", "outline") or not _inside(e.box, box, 0.7)]
        dividers[:] = [d for d in dividers if not _inside(d.box, box, 0.8)]
    els += added
    return els, dividers


def snap_to_screen_edges(img, els: list, dividers: list, unit: float, page_bg):
    """Ảnh/tranh minh hoạ chạy tràn mép màn nhưng hộp dò hụt vài chục dp (nút nổi FAB đè lên mép, lưới ô dò bỏ sót
    phần mịn): nếu khoảng giữa mép hộp và mép màn (<= 48 dp) phần lớn không phải nền trang và nhiều màu -> nới tới mép.
    Vạch kẻ nằm trong ảnh sau khi nới là nét của tranh, bỏ."""
    H, W = img.shape[:2]
    lim = 48 * unit
    bgc = np.asarray(page_bg, np.int16)

    def content(x1, y1, x2, y2):
        reg = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.int16)
        return len(reg) > 50 and (np.linalg.norm(reg - bgc, axis=1) > 30).mean() > 0.6 and \
            _many_colors(img, (x1, y1, x2, y2), (0, 0, 0, 0))
    for im in [e for e in els if e.kind == "image" and e.state != "pictorial"]:
        if im.w < 0.5 * W:
            continue
        x1, y1, x2, y2 = (int(v) for v in im.box)
        if 0 < W - x2 <= lim and content(x2, y1, W, y2):
            x2 = W
        if 0 < x1 <= lim and content(0, y1, x1, y2):
            x1 = 0
        if 0 < H - y2 <= lim and content(x1, y2, x2, H):
            y2 = H
        if (x1, y1, x2, y2) != tuple(int(v) for v in im.box):
            im.box = (x1, y1, x2, y2)
            dividers[:] = [d for d in dividers if not _inside(d.box, im.box, 0.8)]
    return els, dividers
