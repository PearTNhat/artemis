"""Test hồi quy cho img_to_svg: chỉ ghi những điều đã kiểm bằng mắt trên ảnh thật, không so từng pixel SVG.

Mỗi lần sửa bộ dò (chữ đậm, tách dòng, ảnh, icon...) chạy lại để chắc sửa chỗ này không làm hỏng chỗ khác:

  uv run pytest benchmarks/img_to_svg/test_golden.py -q

Cần model OCR cục bộ (như make_report.py); mỗi màn chạy convert một lần (~2-5 s).
Thêm màn mới: thêm vào SCREENS + một hàm test ghi điều đã kiểm (nhãn dùng "chứa chuỗi" vì OCR có thể lệch dấu).
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from img_to_svg import _overlap_frac, convert  # noqa: E402

DATA = [HERE / "data", HERE.parent / "payload_grounding" / "data"]
SCREENS = ["n02_grab_home", "case_00", "case_01", "case_04", "emu_s01", "emu_s03", "n04_grab_results", "n11_shopee_home"]


def _image(sid: str) -> Path:
    for d in DATA:
        p = d / sid / "screen.jpg"
        if p.exists():
            return p
    pytest.skip(f"không có ảnh {sid}")


@lru_cache(maxsize=None)
def _els(sid: str) -> tuple:
    return tuple(convert(_image(sid).read_bytes(), output="wire")["elements"])


def _texts(sid: str) -> list[dict]:
    return [e for e in _els(sid) if e["kind"] == "text"]


def _find(sid: str, part: str) -> dict:
    hits = [t for t in _texts(sid) if part in t["label"]]
    assert hits, f"{sid}: không thấy dòng chứa {part!r}; có: {[t['label'] for t in _texts(sid)]}"
    return hits[0]


# --------------------------------------------------------------------------- #
# Bất biến cho mọi màn
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sid", SCREENS)
def test_no_drawn_shape_over_text(sid):
    """Hình được vẽ lại (icon có path) không được phủ lên dòng chữ đã đọc: vẽ chồng -> chữ nhoè, lộn xộn
    (lỗi cũ: vùng dòng sao/giá bị nhận là icon có nhãn rồi vector hoá cả pixel chữ)."""
    for e in _els(sid):
        if not e.get("paths"):
            continue
        box = tuple(int(v) for v in e["box"])
        for t in _texts(sid):
            tb = tuple(int(v) for v in t["box"])
            assert _overlap_frac(tb, box) <= 0.25, f"{sid}: {e['kind']} {box} vẽ đè lên chữ {t['label']!r} {tb}"


@pytest.mark.parametrize("sid", SCREENS)
def test_images_not_vectorized(sid):
    """Ảnh (avatar, icon app, ảnh sản phẩm) chỉ là khung giữ chỗ: không vẽ lại nội dung ảnh."""
    assert all(not e.get("paths") for e in _els(sid) if e["kind"] == "image")


# --------------------------------------------------------------------------- #
# Chữ đậm: cùng kiểu chữ trong ảnh -> cùng kết quả
# --------------------------------------------------------------------------- #
def test_grab_home_bold_consistent():
    sid = "n02_grab_home"
    assert _find(sid, "Nhà hàng nổi tiếng")["bold"]
    # cùng font, cùng cỡ, không đậm trong ảnh
    for part in ("COMBO 3 LY", "COMBO 5 LY", "SIGNATURE", "BEST SELLER", "Trà Lựu", "Thạch Dừa"):
        assert not _find(sid, part)["bold"], part
    # thanh điều hướng đáy: 4 mục không chọn cùng kiểu
    for part in ("Gần tôi", "Ưu đãi", "Đặt lại", "Giỏ hàng"):
        assert not _find(sid, part)["bold"], part


@pytest.mark.parametrize("sid", ["emu_s01", "emu_s03"])
def test_android_settings_no_bold(sid):
    """Cài đặt Android (Roboto thường): tiêu đề mục và mô tả đều không đậm."""
    bold = [t["label"] for t in _texts(sid) if t["bold"] and len(t["label"]) > 2]
    assert not bold, bold


# --------------------------------------------------------------------------- #
# Giá cũ gạch ngang tách khỏi giá mới
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sid,new,old", [
    ("n02_grab_home", "95.000", "105.000"),
    ("n02_grab_home", "130.000", "150.000"),
    ("case_01", "35.000", "58.000"),
    ("case_01", "54.450", "57.1"),
])
def test_old_price_split_and_struck(sid, new, old):
    n, o = _find(sid, new), _find(sid, old)
    assert n is not o, f"{new!r} và {old!r} bị gộp một dòng: {n['label']!r}"
    assert n["state"] != "strikethrough"
    assert o["state"] == "strikethrough"


# --------------------------------------------------------------------------- #
# Nhãn / nút
# --------------------------------------------------------------------------- #
def test_round_fab_has_only_plus_icon():
    """case_00: nút "+" tròn. 4 góc nền tối giữa hình tròn và hộp bao vuông không được thành 4 "icon" đen."""
    sid = "case_00"
    fabs = [e for e in _els(sid) if e["kind"] == "block" and e["radius"] >= 0.4 * min(
        e["box"][2] - e["box"][0], e["box"][3] - e["box"][1]) and e["box"][1] > 700]
    assert fabs, "không thấy nút tròn"
    fb = tuple(int(v) for v in fabs[0]["box"])
    inside = [e for e in _els(sid) if e["kind"] == "icon" and _overlap_frac(tuple(int(v) for v in e["box"]), fb) > 0.8]
    assert len(inside) == 1, [e["box"] for e in inside]


def test_inline_tag_split_from_text():
    """case_01: nhãn "Mall" nền đỏ đứng sát tên sản phẩm -> hai dòng riêng, không đọc dính "MallCáp..."."""
    mall = _find("case_01", "Mall")
    name = _find("case_01", "Cáp sạc type c")
    assert mall is not name and not name["label"].startswith("Mal")


def test_pill_button_corners_not_icons():
    """n02: nút "Giao hàng" dạng viên thuốc nền tối: 2 đầu bo tròn không được thành vệt "icon" đen."""
    sid = "n02_grab_home"
    btn = _find(sid, "Giao hàng")
    pills = [e for e in _els(sid) if e["kind"] == "block" and _overlap_frac(tuple(btn["box"]), tuple(e["box"])) > 0.9]
    assert pills
    pb = tuple(int(v) for v in pills[0]["box"])
    tol = 12
    for e in _els(sid):
        b = tuple(int(v) for v in e["box"])
        if e["kind"] == "icon" and _overlap_frac(b, pb) > 0.8:
            assert not (b[0] - pb[0] <= tol or pb[2] - b[2] <= tol), f"icon {b} dính mép nút {pb}"
