"""Thanh đáy ghim cố định (thanh điều hướng cử chỉ, thanh tab) đè lên nội dung cuộn phía sau.

Ảnh/thẻ cuộn tới đáy màn bị thanh đáy che mất phần dưới, nhưng hộp dò được vẫn kéo xuống tận đáy -> SVG vẽ ảnh
đè lên thanh. Thanh đáy: khối rộng >= 95% màn, chạm đáy màn, cao <= 80 dp. Phần tử nội dung cắt ngang mép trên
của thanh (bắt đầu trên thanh, kết thúc trong thanh) được cắt về mép trên thanh; phần tử nằm hẳn trong thanh
(nút, icon của thanh) giữ nguyên. Vạch kẻ nằm gọn trong ảnh là nét của ảnh, không phải đường phân cách: bỏ."""
from __future__ import annotations


def _inside(a, b, frac) -> bool:
    ov = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ov >= frac * max(1, (a[2] - a[0]) * (a[3] - a[1]))


def clip_under_bottom_bar(els: list, dividers: list, W: int, H: int, unit: float):
    bars = [e for e in els if e.kind in ("block", "outline") and e.w >= 0.95 * W and e.box[3] >= H - 2
            and e.h <= 80 * unit]
    for bar in bars:
        top = bar.box[1]
        for e in els:
            if e is bar or e.kind not in ("image", "block", "outline", "icon") or e.state == "pictorial":
                continue
            if e.box[1] < top - 8 * unit and top < e.box[3] and e.box[1] < top:
                if e.kind == "icon" and e.box[3] - top > 0.5 * e.h:
                    continue
                e.box = (e.box[0], e.box[1], e.box[2], int(top))
    imgs = [e.box for e in els if e.kind == "image" and e.state != "pictorial"]
    dividers[:] = [d for d in dividers if not any(_inside(d.box, b, 0.95) and d.box[2] - d.box[0] < 0.9 * (b[2] - b[0])
                                                    for b in imgs)]
    return els, dividers
