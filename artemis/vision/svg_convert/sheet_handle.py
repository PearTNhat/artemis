"""Thanh kéo (drag handle) của bottom sheet: vạch ngắn bo tròn, nằm giữa màn theo chiều ngang, sát mép trên sheet.

Bộ dò thanh trượt bắt vạch này thành "thanh trượt" ngắn (đã bị bỏ vì thanh trượt thật luôn dài), nên vạch biến mất
khỏi SVG. Ở đây giữ lại đúng mẫu thanh kéo: "thanh trượt" ngắn 16-64 dp, tâm lệch giữa màn <= 8 dp, nằm trong
khoảng 24 dp quanh mép trên của một khối rộng >= 90% màn (sheet) -> khối vạch mảnh bo tròn, không bấm được."""
from __future__ import annotations

import dataclasses


def sheet_handles(els: list, W: int, unit: float) -> list:
    sheets = [e for e in els if e.kind in ("block", "outline") and e.w >= 0.9 * W]
    out = []
    for e in els:
        if e.kind != "slider" or e.w >= 64 * unit:
            out.append(e)
            continue
        if e.w >= 16 * unit and abs(e.cx - W / 2) <= 8 * unit and any(
                abs(e.cy - s.box[1]) <= 24 * unit for s in sheets):
            h = max(2, int(2 * unit))
            col = e.track or e.color
            out.append(dataclasses.replace(e, kind="block", box=(e.box[0], int(e.cy - h), e.box[2], int(e.cy + h)),
                                           color=col, radius=h, state="", label="", i=-1, path="", track=""))
        # "thanh trượt" ngắn khác (viên thuốc, đáy icon chuông): bỏ như trước
    return out
