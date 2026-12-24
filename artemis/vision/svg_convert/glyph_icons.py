"""Icon đứng một mình bị OCR đọc thành 1-2 ký tự ("18" cho icon lưới 4 ô, "8" cho clipboard, "0" cho thùng rác).

Khác lead_icons (icon đứng đầu một nhãn chữ, so được với chữ phía sau): ở đây không có chữ bên cạnh để so,
nên dựa vào hình nét mực: chữ/số là NÉT mảnh (mỗi mảnh liền phủ 30-55% hộp bao của nó, thường 1 mảnh mỗi ký tự),
còn icon dạng khối đặc gồm nhiều mảnh, mỗi mảnh gần như đặc kín (>= 75%). Đo trên 62 màn: chỉ 3 nhãn đạt, cả 3
đều là icon; không chữ/số thật nào đạt.
"""
from __future__ import annotations

import cv2
import numpy as np


def _ink(img, box):
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0 or crop.shape[0] < 6:
        return None
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    return np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60


def solid_glyph_icon(img, box, label: str) -> bool:
    """Nhãn 1-2 ký tự mà nét mực là >= 2 mảnh đặc (trung bình >= 75% hộp bao mỗi mảnh) -> là icon."""
    if not 1 <= len(label.strip()) <= 2:
        return False
    ink = _ink(img, box)
    if ink is None or not ink.any():
        return False
    n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    comps = [s for s in st[1:] if s[4] >= 6]
    if len(comps) < 2:
        return False
    if max(s[4] for s in comps) >= 0.4 * ink.size:
        return False  # một mảnh bao gần hết hộp chữ = nền của badge số ("29" trên đĩa trắng), chữ nằm trong
    return float(np.mean([s[4] / (s[2] * s[3]) for s in comps])) >= 0.75


def ink_box(img, box):
    """Hộp bao sát nét mực trong hộp chữ (để vẽ icon đúng chỗ, không theo hộp OCR rộng)."""
    ink = _ink(img, box)
    if ink is None or not ink.any():
        return tuple(int(v) for v in box)
    ys, xs = np.nonzero(ink)
    x1, y1 = int(box[0]), int(box[1])
    return (x1 + int(xs.min()), y1 + int(ys.min()), x1 + int(xs.max()) + 1, y1 + int(ys.max()) + 1)


def _frac_inside(a, b) -> float:
    ov = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ov / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def fill_empty_buttons(img, els: list, unit: float, k: int, make_icon) -> list:
    """Khối cỡ nút (24-96 dp, gần vuông) không chữ, không icon bên trong (nút nổi FAB đè lên ảnh: bộ dò icon bỏ
    qua vùng ảnh) mà lõi có nét tương phản rõ với màu nút -> dò icon trong lõi. make_icon(box, paths) tạo El icon."""
    from .icon_vector import vectorize
    added = []
    for b in els:
        if b.kind != "block" or b.label or not (24 * unit <= b.w <= 96 * unit and 24 * unit <= b.h <= 96 * unit):
            continue
        if not 0.6 <= b.w / max(1, b.h) <= 1.6:
            continue
        x1, y1, x2, y2 = b.box
        if any(o is not b and o.kind in ("icon", "text", "badge", "image") and x1 <= o.cx <= x2 and y1 <= o.cy <= y2
               and o.w < 0.95 * b.w for o in els):
            continue
        if any(o.kind == "image" and _frac_inside(b.box, o.box) >= 0.8 for o in els):
            continue  # khối nằm trong ảnh: là một phần của ảnh, không phải nút
        if any(o.kind == "text" and _frac_inside(o.box, b.box) > 0 for o in els):
            continue  # có chữ chạm vào: khối là thẻ/nhãn, không phải nút icon rỗng
        q = int(0.2 * min(b.w, b.h))
        core = img[y1 + q:y2 - q, x1 + q:x2 - q].astype(np.int16)
        if core.size == 0:
            continue
        fill = np.median(core.reshape(-1, 3), axis=0)
        ink = np.linalg.norm(core - fill, axis=2) > 80
        if not 0.03 <= ink.mean() <= 0.6:
            continue
        ys, xs = np.nonzero(ink)
        box = (x1 + q + int(xs.min()), y1 + q + int(ys.min()), x1 + q + int(xs.max()) + 1, y1 + q + int(ys.max()) + 1)
        if max(box[2] - box[0], box[3] - box[1]) > 0.55 * min(b.w, b.h):
            continue  # icon của nút chiếm <= ~55% cạnh nút (24 dp trong 40-56 dp); hình to hơn là ảnh trong khung
        paths = vectorize(img, box, unit, k=k, grow=True)
        if paths:
            added.append(make_icon(box, paths))
    return els + added


def trail_icon(img, t) -> tuple | None:
    """Icon đứng cuối dòng bị đọc thành 2 ký tự ("455.240đ co": "co" là icon xu). Trả về (hộp icon, hộp chữ còn
    lại, nhãn còn lại) hoặc None. Chỉ nhận khi từ cuối 2 ký tự nhưng nét mực cuối là một khối (các mảnh chồng
    nhau theo chiều ngang, như vé + dấu tích), gần vuông (rộng/cao 0.8-1.3) và cao bằng phần chữ còn lại: chữ thật
    2 ký tự ("cm", "kg", "OK") là hai mảnh nằm cạnh nhau."""
    tok = t.label.split()
    if t.lines or len(tok) < 2 or len(tok[-1]) != 2:
        return None
    ink = _ink(img, t.box)
    if ink is None:
        return None
    h = t.box[3] - t.box[1]
    cols = np.flatnonzero(ink.any(axis=0))
    if len(cols) < 2:
        return None
    br = np.flatnonzero(np.diff(cols) > max(2, 0.2 * h))
    if not len(br):
        return None
    a, b = cols[br[-1] + 1], cols[-1] + 1
    last, rest = ink[:, a:b], ink[:, :cols[br[-1]] + 1]
    n, _, st, _ = cv2.connectedComponentsWithStats(last.astype(np.uint8), 8)
    comps = sorted((s for s in st[1:] if s[4] >= 6), key=lambda s: s[0])
    if not comps:
        return None
    reach = comps[0][0] + comps[0][2]
    for c in comps[1:]:  # các mảnh nằm cạnh nhau theo chiều ngang = từng chữ cái; icon thì các mảnh chồng lên nhau
        if c[0] >= reach:
            return None
        reach = max(reach, c[0] + c[2])
    rys = np.flatnonzero(rest.any(axis=1))
    lys = np.flatnonzero(last.any(axis=1))
    if not len(rys) or not len(lys):
        return None
    rh, ih, iw = rys[-1] - rys[0] + 1, lys[-1] - lys[0] + 1, b - a
    if not (0.8 <= iw / ih <= 1.45 and ih >= 0.9 * rh):
        return None
    if max(c[2] for c in comps) < 0.75 * iw:
        return None  # icon có một thân chính phủ gần hết bề ngang; hai chữ chồng nét ("Lý") thì mỗi chữ chỉ ~một nửa
    x1, y1, x2, y2 = t.box
    icon = (x1 + int(a), y1 + int(lys[0]), x1 + int(b), y1 + int(lys[-1]) + 1)
    keep = (x1, y1, x1 + int(cols[br[-1]]) + 1, y2)
    return icon, keep, " ".join(tok[:-1])


def drop_cut_by_sheet(els: list, W: int, unit: float, img=None) -> list:
    """Menu thả xuống / bottom sheet / hộp thoại phủ ngang màn: chữ, icon nằm VẮT QUA mép trên/dưới của tấm phủ là
    nội dung bên dưới bị che mất một phần (mảnh chữ bị cắt đọc thành icon): coi như không thấy, bỏ."""
    sheets = [e for e in els if e.kind == "block" and e.w >= 0.9 * W and e.h >= 100 * unit]
    if not sheets:
        return els
    drop = set()
    for e in els:
        if e.kind not in ("icon", "text", "glyph") or e.h <= 0:
            continue
        for sh in sheets:
            for edge in (sh.box[1], sh.box[3]):
                if e.box[1] + 0.2 * e.h < edge < e.box[3] - 0.2 * e.h and sh.box[0] <= e.cx <= sh.box[2]:
                    drop.add(id(e))
            if abs(e.box[1] - sh.box[3]) <= 2 and sh.box[0] <= e.cx <= sh.box[2] and _sheet_above(img, sh, e):
                drop.add(id(e))  # mảnh bắt đầu đúng ở mép dưới tấm phủ: phần còn lại bị tấm phủ che
    return [e for e in els if id(e) not in drop]


def _sheet_above(img, sh, e) -> bool:
    """The panel really lies right above the element: the strip just above it has the panel's colour. A box whose
    bottom edge only reaches the element through a rounded corner (dim backdrop over a bottom sheet: its box runs down
    the sheet's rounded corner to the close "X" in the sheet's top row, case_06) has the element's own surface there."""
    if img is None or not getattr(sh, "color", ""):
        return True
    y = int(sh.box[3]) - 3
    strip = img[max(0, y - 3):max(1, y), int(e.box[0]):int(e.box[2])].reshape(-1, 3).astype(float)
    if not len(strip):
        return True
    c = sh.color.lstrip("#")
    col = np.array([int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)], float)  # BGR like the image
    return float(np.linalg.norm(strip.mean(axis=0) - col)) < 40


def drop_glyph_text_in_icons(els: list) -> list:
    """Chữ 1-2 ký tự nằm gọn (>= 70%) trong icon / ô icon đã vẽ lại ("A" trong icon cỡ chữ): là ký hiệu của icon,
    vẽ thêm chữ sẽ chồng lên hình. Bỏ dòng chữ, đưa ký hiệu thành nhãn icon nếu icon chưa có nhãn."""
    shapes = [e for e in els if e.kind in ("icon", "tile") and (e.paths or e.path)]
    drop = set()
    for t in els:
        if t.kind != "text" or not 1 <= len(t.label.strip()) <= 2:
            continue
        for s in shapes:
            if _frac_inside(t.box, s.box) >= 0.7:
                drop.add(id(t))
                if not s.label:
                    s.label = t.label.strip()
                break
    return [e for e in els if id(e) not in drop]


def drop_cut_by_screen_edge(els: list, H: int, unit: float, W: int = 10 ** 6) -> list:
    """Dòng chữ / icon bị cạnh dưới màn hình cắt (danh sách cuộn dở): nửa trên các chữ cái bị dò thành icon rời,
    vẽ ra rối. Phần tử chạm cạnh dưới (cách < 4 px) hoặc vượt ra ngoài màn coi như không thấy, bỏ."""
    hs = sorted(e.h for e in els if e.kind == "text")
    med = hs[len(hs) // 2] if hs else 0
    out = []
    for e in els:
        if e.kind in ("icon", "text", "glyph") and e.box[3] >= H - 4 and e.box[1] > H - 32 * unit:
            if e.kind != "text" or e.h < 0.7 * med:  # chữ còn >= 70% chiều cao thường gặp: vẫn đọc được, giữ
                continue
        if e.kind == "icon" and e.state == "status-bar" and (e.box[1] <= 0 or e.box[0] < 0 or e.box[2] > W):
            continue  # icon thanh trạng thái bị mép màn cắt / tràn ra ngoài: mảnh vụn
        out.append(e)
    return out


def _hexd(a: str, b: str) -> float:
    if not (a and b and len(a) == 7 and len(b) == 7):
        return 999.0
    return float(np.linalg.norm(np.array([int(a[i:i + 2], 16) - int(b[i:i + 2], 16) for i in (1, 3, 5)])))


def merge_split_icons(els: list, unit: float, revector) -> list:
    """Icon gồm hai nửa rời (⇅ = hai mũi tên) bị dò thành hai icon sát nhau: hộp chạm nhau (khe <= 2 dp), cùng màu,
    hộp gộp vẫn cỡ một icon (<= 32 dp, gần vuông) -> một icon. revector(box) trả về paths cho hộp gộp."""
    icons = [e for e in els if e.kind == "icon" and not e.track and not e.label]
    used = set()
    for a in icons:
        if id(a) in used:
            continue
        for b in icons:
            if b is a or id(b) in used:
                continue
            gx = max(a.box[0], b.box[0]) - min(a.box[2], b.box[2])
            gy = max(a.box[1], b.box[1]) - min(a.box[3], b.box[3])
            if gx > 2 * unit or gy > 2 * unit:
                continue
            u = (min(a.box[0], b.box[0]), min(a.box[1], b.box[1]), max(a.box[2], b.box[2]), max(a.box[3], b.box[3]))
            w, h = u[2] - u[0], u[3] - u[1]
            if max(w, h) > 32 * unit or not 0.6 <= w / max(1, h) <= 1.6 or _hexd(a.color, b.color) > 40:
                continue
            paths = revector(u)
            if not paths:
                continue
            a.box, a.paths = u, paths
            if a.i < 0 <= b.i:
                a.i = b.i
            used.add(id(b))
            break
    return [e for e in els if id(e) not in used]


def _sub_bbox(d: str):
    import re
    xs, ys = [], []
    x = y = 0.0
    for cmd, args in re.findall(r"([MmLlHhVv])([^MmLlHhVvZz]*)", d):
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "HhVv":
            for v in nums:
                if cmd == "H":
                    x = v
                elif cmd == "h":
                    x += v
                elif cmd == "V":
                    y = v
                else:
                    y += v
                xs.append(x)
                ys.append(y)
            continue
        for i in range(0, len(nums) - 1, 2):
            if cmd in "ML":
                x, y = nums[i], nums[i + 1]
            else:
                x, y = x + nums[i], y + nums[i + 1]
            xs.append(x)
            ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def strip_text_from_icons(els: list) -> list:
    """Đường vẽ icon nới ra ngoài hộp icon ăn cả chữ bên cạnh (logo YouTube vẽ luôn chữ "Y" của "Youtube"): mảnh path
    có tâm ngoài hộp icon mà nằm >= 60% trong một dòng chữ -> là nét chữ, cắt khỏi icon (chữ đã được vẽ riêng)."""
    texts = [e for e in els if e.kind == "text"]
    for ic in els:
        if ic.kind != "icon" or not ic.paths:
            continue
        near = [t for t in texts if _frac_inside(t.box, ic.box) < 0.5]
        if not near:
            continue
        new = []
        for col, d in ic.paths:
            subs = ["M" + s for s in d.split("M") if s.strip()]
            keep = []
            for sd in subs:
                bb = _sub_bbox(sd)
                if bb is not None:
                    cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                    out = not (ic.box[0] <= cx <= ic.box[2] and ic.box[1] <= cy <= ic.box[3])
                    if out and any(_frac_inside(bb, t.box) >= 0.6 for t in near):
                        continue
                keep.append(sd)
            if keep:
                new.append((col, "".join(keep)))
        ic.paths = new
    return els


def clean_block_labels(els: list) -> list:
    """Nhãn khối/nút ghép từ chữ OCR trước khi tách icon đầu nhãn ("1 Mi Cay", "D Trà Sữa", "Cơm 1"): nhãn khối có
    thêm ký tự lẻ mà chữ bên trong khối (đã làm sạch) không có -> lấy lại nhãn theo chữ bên trong."""
    texts = [e for e in els if e.kind == "text" and e.label.strip()]
    for b in els:
        if b.kind not in ("block", "outline") or not b.label.strip():
            continue
        inner = sorted((t for t in texts if b.box[0] <= t.cx <= b.box[2] and b.box[1] <= t.cy <= b.box[3]),
                       key=lambda t: (round(t.cy / max(1, t.h)), t.box[0]))
        if not inner:
            continue
        joined = " ".join(t.label.strip() for t in inner)
        tok = b.label.split()
        extra = [w for w in tok if w not in joined.split()]
        if extra and all(len(w) == 1 for w in extra) and len(tok) - len(extra) == len(joined.split()):
            b.label = joined
    return els
