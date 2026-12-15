"""Answer key of the style pages, read by the SHAPE convention (15/12/2026, chosen by the user):
radio = a circle, selected = a dot inside; checkbox = a square / slightly rounded square, selected = a tick.
The pages declare what the HTML input is; where the drawing disagrees with the convention:
- the drawing decides the kind when it is unambiguous (``KIND``: a radio drawn as an empty square IS read as a
  checkbox, so that is the right answer);
- the control is put in an "outside the convention" group when the drawing itself is ambiguous (``OUTSIDE``):
  scored and shown separately, not in the main score.
Every scorer loads the key through ``load_truth_pages``."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

KIND = {  # (page, label) -> kind by shape
    ("rounded_green", "Size S"): "checkbox", ("rounded_green", "Size L"): "checkbox",
    ("rounded_green", "Size XL"): "checkbox",
}
OUTSIDE = {  # (page, label) -> why the drawing is ambiguous
    ("rounded_green", "Size M"): "radio vẽ thành ô vuông có chấm",
    ("filled", "Size M"): "radio đã chọn chỉ tô kín, không có chấm (đứng riêng giống chấm màu)",
    ("materialize", "Size M"): "radio đã chọn chỉ tô kín, không có chấm (đứng riêng giống chấm màu)",
    ("ios_round_right", "Size M"): "radio đã chọn vẽ bằng dấu tick",
    **{("ios_round_right", l): "checkbox vẽ hình tròn" for l in ("Trân châu đen", "Thạch dừa", "Pudding trứng", "Kem cheese", "Hạt sen")},
    ("border_only", "Size M"): "đã chọn = chỉ viền đỏ dày, không có chấm",
    ("border_only", "Trân châu đen"): "đã chọn = chỉ viền đỏ dày, không có tick",
    ("border_only", "Pudding trứng"): "đã chọn = chỉ viền đỏ dày, không có tick",
}


def load_truth_pages(path: str | None = None) -> dict:
    T = json.load(open(path or os.path.join(HERE, "truth_pages.json")))
    for page, items in T.items():
        for t in items:
            k = (page, t["label"])
            if k in KIND:
                t["html_kind"], t["kind"] = t["kind"], KIND[k]
            if k in OUTSIDE:
                t["outside"] = OUTSIDE[k]
    return T
