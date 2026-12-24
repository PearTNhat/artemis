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
from artemis.vision.svg_convert.img_to_svg import _overlap_frac, convert  # noqa: E402

DATA = [HERE / "data", HERE.parent / "payload_grounding" / "data"]
SCREENS = ["n02_grab_home", "case_00", "case_01", "case_04", "case_06", "case_07", "case_09", "case_13", "case_14", "case_16",
           "emu_s01", "emu_s03", "emu_s10", "emu_s17", "grab_s02", "n04_grab_results", "n11_shopee_home", "n14_launcher_home"]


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
def test_01_no_drawn_shape_over_text(sid):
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
def test_02_images_not_vectorized(sid):
    """Ảnh (avatar, icon app, ảnh sản phẩm) chỉ là khung giữ chỗ: không vẽ lại nội dung ảnh."""
    assert all(not e.get("paths") for e in _els(sid) if e["kind"] == "image")


# --------------------------------------------------------------------------- #
# Chữ đậm: cùng kiểu chữ trong ảnh -> cùng kết quả
# --------------------------------------------------------------------------- #
def test_03_grab_home_bold_consistent():
    sid = "n02_grab_home"
    assert _find(sid, "Nhà hàng nổi tiếng")["bold"]
    # cùng font, cùng cỡ, không đậm trong ảnh
    for part in ("COMBO 3 LY", "COMBO 5 LY", "SIGNATURE", "BEST SELLER", "Trà Lựu", "Thạch Dừa"):
        assert not _find(sid, part)["bold"], part
    # thanh điều hướng đáy: 4 mục không chọn cùng kiểu
    for part in ("Gần tôi", "Ưu đãi", "Đặt lại", "Giỏ hàng"):
        assert not _find(sid, part)["bold"], part


@pytest.mark.parametrize("sid", ["emu_s01", "emu_s03"])
def test_04_android_settings_no_bold(sid):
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
def test_05_old_price_split_and_struck(sid, new, old):
    n, o = _find(sid, new), _find(sid, old)
    assert n is not o, f"{new!r} và {old!r} bị gộp một dòng: {n['label']!r}"
    assert n["state"] != "strikethrough"
    assert o["state"] == "strikethrough"


# --------------------------------------------------------------------------- #
# Nhãn / nút
# --------------------------------------------------------------------------- #
def test_06_round_fab_has_only_plus_icon():
    """case_00: nút "+" tròn. 4 góc nền tối giữa hình tròn và hộp bao vuông không được thành 4 "icon" đen."""
    sid = "case_00"
    fabs = [e for e in _els(sid) if e["kind"] == "block" and e["radius"] >= 0.4 * min(
        e["box"][2] - e["box"][0], e["box"][3] - e["box"][1]) and e["box"][1] > 700]
    assert fabs, "không thấy nút tròn"
    fb = tuple(int(v) for v in fabs[0]["box"])
    inside = [e for e in _els(sid) if e["kind"] == "icon" and _overlap_frac(tuple(int(v) for v in e["box"]), fb) > 0.8]
    assert len(inside) == 1, [e["box"] for e in inside]


def test_07_inline_tag_split_from_text():
    """case_01: nhãn "Mall" nền đỏ đứng sát tên sản phẩm -> hai dòng riêng, không đọc dính "MallCáp..."."""
    mall = _find("case_01", "Mall")
    name = _find("case_01", "Cáp sạc type c")
    assert mall is not name and not name["label"].startswith("Mal")


def test_08_pill_button_corners_not_icons():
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


# --------------------------------------------------------------------------- #
# Ảnh: khung giữ chỗ gọn, không mảnh chồng mảnh, không vẽ hình bên trong ảnh
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sid", SCREENS)
def test_09_images_do_not_overlap(sid):
    imgs = [tuple(int(v) for v in e["box"]) for e in _els(sid) if e["kind"] == "image" and e.get("state") != "pictorial"]
    for i, a in enumerate(imgs):
        for b in imgs[i + 1:]:
            small, big = (a, b) if (a[2] - a[0]) * (a[3] - a[1]) <= (b[2] - b[0]) * (b[3] - b[1]) else (b, a)
            assert _overlap_frac(small, big) <= 0.3, f"{sid}: ảnh {small} chồng lên ảnh {big}"


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


@pytest.mark.parametrize("sid", SCREENS)
def test_10_no_plain_icon_inside_image(sid):
    """Icon trong ảnh = hình vẽ của ảnh (bát phở, logo): không vẽ. Chỉ giữ nút nổi trên ảnh (có `track`)."""
    imgs = [tuple(int(v) for v in e["box"]) for e in _els(sid) if e["kind"] == "image" and e.get("state") != "pictorial"]
    btns = [tuple(int(v) for v in e["box"]) for e in _els(sid) if e["kind"] in ("block", "outline")]
    for e in _els(sid):
        if e["kind"] != "icon" or e.get("track"):
            continue
        b = tuple(int(v) for v in e["box"])
        if any(_overlap_frac(b, bb) > 0.8 and any(_overlap_frac(bb, im) > 0.8 and _area(bb) < 0.25 * _area(im)
                                                  for im in imgs) for bb in btns):
            continue  # icon trong nút nhỏ đặt trên ảnh (đĩa "+" thêm món): hợp lệ
        area = (b[2] - b[0]) * (b[3] - b[1])
        for im in imgs:
            if (im[2] - im[0]) * (im[3] - im[1]) > 1.5 * area:
                assert _overlap_frac(b, im) <= 0.6, f"{sid}: icon {b} nằm trong ảnh {im}"


def test_11_share_button_on_header_image():
    """case_09: ảnh đầu trang có nút ✕ (trái) và nút chia sẻ (phải) nổi trên ảnh: cả hai phải là nút bấm được."""
    btns = [e for e in _els("case_09") if e["kind"] == "icon" and e.get("track") and e["box"][1] < 400]
    xs = sorted((e["box"][0] + e["box"][2]) / 2 for e in btns)
    assert any(x < 300 for x in xs) and any(x > 1000 for x in xs), xs


def test_12_identical_chips_not_selected():
    """case_14: chip lọc cùng màu xám, không chip nào được chọn -> không chip nào vẽ thành "đang chọn"."""
    sel = [e["label"] for e in _els("case_14") if e.get("state") == "selected"]
    assert not sel, sel





@pytest.mark.parametrize("sid,on,off", [("case_13", "Delivery", "Dine Out"), ("n02_grab_home", "Giao hàng", "Đi Ăn")])
def test_13_dark_pill_is_selected(sid, on, off):
    """Cặp tab dạng viên thuốc: tab nền tối/đậm là tab đang chọn, tab nền nhạt là chưa chọn."""
    def state_of(part):
        t = _find(sid, part)
        tb = tuple(int(v) for v in t["box"])
        blk = [e for e in _els(sid) if e["kind"] == "block" and _overlap_frac(tb, tuple(int(v) for v in e["box"])) > 0.9]
        return blk[0]["state"] if blk else None
    assert state_of(on) == "selected" and state_of(off) == "unselected", (state_of(on), state_of(off))


# --------------------------------------------------------------------------- #
# Góc bo sheet, thanh tiến trình
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sid", ["case_06", "n05_grab_sort_sheet"])
def test_14_sheet_corners_not_icons(sid):
    """Góc bo của bottom sheet trên lớp phủ mờ không được thành "icon" tam giác đen ở mép màn."""
    W = 720 if sid.startswith(("case_06",)) else 1280
    unit = W / 360
    for e in _els(sid):
        if e["kind"] != "icon":
            continue
        b = tuple(int(v) for v in e["box"])
        small = max(b[2] - b[0], b[3] - b[1]) <= 20 * unit
        assert not (small and (b[0] <= 6 * unit or b[2] >= W - 6 * unit) and e.get("paths")), f"{sid}: icon góc {b}"


@pytest.mark.parametrize("sid", ["emu_s06", "emu_s12"])
def test_15_progress_bar_drawn_filled(sid):
    """Thanh pin 100% / bộ nhớ 7.3 GB: khối dẹt tối phải được tô (thấy mức đầy), không vẽ thành khung rỗng."""
    from artemis.vision.svg_convert.img_to_svg import convert as _c
    svg = _c(_image(sid).read_bytes(), output="wire")["svg_wire"]
    import re
    bars = [m for m in re.finditer(r'<rect data-kind="block"[^>]*height="(\d+)"[^>]*fill="#000"', svg) if int(m.group(1)) <= 40]
    assert bars, "không có thanh tiến trình được tô"


def test_16_colored_outline_chip_selected():
    """n09: chip size "37" viền đỏ là chip đang chọn; "36" nền xám như các chip khác là chưa chọn."""
    st = {e["label"][:2]: e["state"] for e in _els("n09_shopee_variant_sheet")
          if e["kind"] in ("block", "outline") and e["label"][:2] in ("36", "37")}
    assert st.get("37") == "selected" and st.get("36") != "selected", st


# --------------------------------------------------------------------------- #
# Ảnh sản phẩm bo góc, vùng "tranh" giả
# --------------------------------------------------------------------------- #
def test_17_rounded_product_photos_found():
    """case_13: hai ảnh món ăn bo góc bên trái (~ x 50–412) phải là hai khung ảnh khít, không vỡ mảnh."""
    imgs = [tuple(int(v) for v in e["box"]) for e in _els("case_13") if e["kind"] == "image"]
    for top in (1388, 1915):
        hit = [b for b in imgs if abs(b[0] - 50) < 25 and abs(b[1] - top) < 25 and abs(b[2] - 412) < 25]
        assert hit, f"không thấy ảnh tại y~{top}: {imgs}"


@pytest.mark.parametrize("sid", ["emu_s10", "grab_s02"])
def test_18_no_fake_pictorial_over_ui(sid):
    """Trang cài đặt (xám) / nền màu có nút đăng nhập không được thành một ảnh "tranh" lớn đè lên giao diện."""
    assert not [e for e in _els(sid) if e["kind"] == "image" and e.get("state") == "pictorial"]


# --------------------------------------------------------------------------- #
# Nút bán trong suốt trên ảnh, bản đồ, hàng ảnh nhỏ, thanh chuyển sắc, nút "+" trên ảnh món
# --------------------------------------------------------------------------- #
def test_19_translucent_header_buttons():
    """case_04: 4 nút mờ trên ảnh bìa (quay lại, chia sẻ, giỏ, ⋮) đều là nút bấm được."""
    xs = sorted(int((e["box"][0] + e["box"][2]) / 2) for e in _els("case_04")
                if e["kind"] == "icon" and e.get("track") and e["box"][1] < 400)
    assert len(xs) >= 4 and xs[0] < 150 and xs[-1] > 1150, xs


def test_20_map_not_redrawn():
    """emu_s17: bản đồ là một nền tranh; ranh giới/nhãn vùng không bị vẽ lại thành hàng chục icon."""
    els = _els("emu_s17")
    assert any(e["kind"] == "image" and e.get("state") == "pictorial" for e in els)
    painted = [e for e in els if e["kind"] == "icon" and not e.get("track") and 280 < e["box"][1] < 820
               and e["box"][0] > 100 and e["box"][2] < 560]
    assert len(painted) <= 1, [e["box"] for e in painted]


def test_21_variant_thumbnails_split():
    """case_04: 4 ảnh biến thể nhỏ là 4 khung ảnh riêng, không chồng/gộp."""
    th = [e for e in _els("case_04") if e["kind"] == "image" and 1300 < e["box"][1] < 1450]
    assert len(th) == 4, [e["box"] for e in th]


def test_22_gradient_bar_one_block():
    """case_04: thanh "Giá độc quyền" nền chuyển sắc là một khối liền (không cắt khúc)."""
    bars = [e for e in _els("case_04") if e["kind"] == "block" and 1540 < e["box"][1] < 1580]
    assert len(bars) == 1 and bars[0]["box"][2] - bars[0]["box"][0] > 1000, [e["box"] for e in bars]


def test_23_add_buttons_on_food_photos():
    """case_07: 3 ảnh món liền nhau là 3 khung ảnh, mỗi ảnh có nút "+" giữ hình icon."""
    els = _els("case_07")
    photos = [e for e in els if e["kind"] == "image" and 1440 < e["box"][1] < 1480]
    plus = [e for e in els if e["kind"] == "icon" and 1660 < e["box"][1] < 1700]
    assert len(photos) >= 3 and len(plus) >= 3, ([e["box"] for e in photos], [e["box"] for e in plus])


def test_24_chips_on_white_not_merged():
    """case_14: chip xám nhạt trên nền trắng là các khối riêng (khe trắng giữa chip không phải "cùng màu"),
    kể cả hàng 5 chip sao (không gộp chip 1 với chip 3 qua chip 2)."""
    stars = [e for e in _els("case_14") if e["kind"] == "block" and 1470 < e["box"][1] < 1500]
    assert len(stars) == 5, [e["box"] for e in stars]
    top = [e for e in _els("case_14") if e["kind"] == "block" and 340 < e["box"][1] < 360]
    assert len(top) == 2, [e["box"] for e in top]


def test_25_selected_tab_bar_not_image():
    """case_14: vạch cam đánh dấu mục đang chọn ở tab dọc là thanh màu, không thành khung ảnh tràn ra ngoài màn."""
    els = _els("case_14")
    assert not [e for e in els if e["kind"] == "image" and e["box"][0] < 0]
    assert [e for e in els if e["kind"] == "block" and e["box"][2] - e["box"][0] < 20 and e["box"][3] - e["box"][1] > 100]


def test_26_filled_disc_not_radio():
    """case_10: nút tròn trắng có mũi tên đỏ (đĩa đặc, không có vòng nền) không phải radio."""
    assert not [e for e in _els("case_10") if e["kind"] == "radio"]








def test_27_footer_cta_text_and_photos():
    """n07: ba ảnh đánh giá là ba khung riêng, không lấn xuống thanh đáy; chữ "Mua với voucher" trên nút đỏ còn."""
    els = _els("n07_shopee_size_guide")
    photos = [e for e in els if e["kind"] == "image" and 2190 < e["box"][1] < 2240]
    assert len(photos) == 3 and all(e["box"][3] <= 2600 for e in photos), [e["box"] for e in photos]
    assert any("voucher" in t["label"] for t in _texts("n07_shopee_size_guide"))
    assert any("Giỏ hàng" in t["label"] and not t["label"].startswith("The ") for t in _texts("n07_shopee_size_guide"))


def test_28_lead_icon_not_read_as_letter():
    """n03: icon đồng hồ / mũi tên đầu chip không bị đọc thành "D", "1", "A" dính vào nhãn."""
    labels = [t["label"] for t in _texts("n03_grab_search_keyboard") if t["box"][1] < 1350]  # vùng chip, trên bàn phím
    assert any(l.startswith("Trà Sữa Maycha") for l in labels), labels
    assert not [l for l in labels if l in ("D", "1", "A") or l.startswith("D Trà")], labels
    # "Cơm": icon mũi tên OCR đọc thành chữ "1" riêng; "Kfc": icon bị gộp vào hộp chữ mà không ra ký tự nào
    els = _els("n03_grab_search_keyboard")
    for word in ("Cơm", "Kfc"):
        chip = [e for e in els if e["kind"] == "block" and e["label"] == word]
        assert chip, word
        b = chip[0]["box"]
        assert [e for e in els if e["kind"] == "icon" and _in(_c(e["box"]), b)], word
    # nhãn chip không còn dính ký tự rác của icon ("1 Mi Cay", "D Trà Sữa")
    chips = [e["label"] for e in els if e["kind"] == "block" and 700 < e["box"][1] < 1500 and e["label"]]
    assert "Mi Cay" in chips and "Trà Sữa" in chips, chips
    assert not [c for c in chips if len(c.split()[0]) == 1], chips





def test_29_count_badge_not_switch():
    """n07: số "99+" trên giỏ hàng là badge (viên thuốc có chữ), không phải công tắc; tag "★ 4.6" / "12-12" trên thẻ
    sản phẩm (n12) cũng không phải công tắc, còn công tắc thật ở Cài đặt (n17) vẫn giữ."""
    badges = [e for e in _els("n07_shopee_size_guide") if e["kind"] == "badge"]
    assert [e["label"] for e in badges] == ["99+"]
    assert not [e for e in _els("n07_shopee_size_guide") if e["kind"] == "switch"]
    assert not [e for e in _els("n12_shopee_search_grid") if e["kind"] == "switch"]
    assert len([e for e in _els("n17_settings_date_disabled") if e["kind"] == "switch"]) == 4


def test_30_plain_pill_in_photo_not_badge():
    """case_08, case_15: mảng màu trơn trong ảnh chụp/hình minh hoạ không thành badge."""
    for sid in ("case_08", "case_15"):
        assert not [e for e in _els(sid) if e["kind"] == "badge"], sid


def test_31_solid_toolbar_icons_not_digits():
    """n03: icon lưới 4 ô và clipboard trên thanh công cụ bàn phím (OCR đọc "18", "8") là icon; "GIF" vẫn là chữ,
    hàng phím số 1-0 vẫn là chữ. emu_s12: icon thùng rác không còn đọc thành "0"."""
    els = _els("n03_grab_search_keyboard")
    bar = [e for e in els if 1740 < (e["box"][1] + e["box"][3]) / 2 < 1840]
    assert [e["label"] for e in bar if e["kind"] == "text"] == ["GIF"], [(e["kind"], e["label"]) for e in bar]
    assert len([e for e in bar if e["kind"] == "icon"]) >= 4
    digits = [t["label"] for t in _texts("n03_grab_search_keyboard") if 1860 < t["box"][1] < 2000]
    assert len([d for d in digits if d.isdigit()]) >= 9, digits
    assert not [t for t in _texts("emu_s12") if t["label"] == "0" and t["box"][0] < 120]


def test_32_wire_shapes_opaque():
    """Wireframe vẽ như giấy dán chồng: khung/khối/ảnh tô trắng đặc, không để nét lớp dưới lộ qua (n08: nút "+"
    nổi che viền thẻ báo thức bên dưới)."""
    from artemis.vision.svg_convert.img_to_svg import convert as _c
    from artemis.vision.svg_convert.svg_compact import expand_classes
    svg = expand_classes(_c(_image("n08_clock_alarms_off").read_bytes(), output="wire")["svg_wire"])
    import re
    rects = re.findall(r'<rect[^>]*data-kind="(?:block|outline)"[^>]*>', svg)
    assert rects and not [r for r in rects if 'fill="none"' in r], rects[:3]


def test_33_thick_sliders():
    """n15 (3 thanh âm lượng), n16 (độ sáng): thanh trượt rãnh dày có núm là slider, đúng mức, có nhãn dòng trên;
    không còn "công tắc" giả trên rãnh."""
    sl = {e["label"]: int(e["state"].rstrip("%")) for e in _els("n15_settings_sound_dark") if e["kind"] == "slider"}
    assert set(sl) >= {"Phương tiện", "Nhạc chuông", "Báo thức"}, sl
    assert sl["Phương tiện"] < 25 and sl["Nhạc chuông"] > 85 and 55 < sl["Báo thức"] < 75, sl
    br = [e for e in _els("n16_settings_display") if e["kind"] == "slider"]
    assert len(br) == 1 and "Độ sáng" in br[0]["label"] and 30 < int(br[0]["state"].rstrip("%")) < 50
    assert not [e for e in _els("n16_settings_display") if e["kind"] == "switch" and abs(e["box"][1] - br[0]["box"][1]) < 40]


def test_34_storage_bar_not_slider():
    """emu_s12: thanh bộ nhớ (không có núm kéo) là thanh tiến trình, không phải slider."""
    assert not [e for e in _els("emu_s12") if e["kind"] == "slider"]


def test_35_search_icon_no_floating_disc():
    """n02: kính lúp trong ô tìm kiếm trắng trên nền ảnh không bị vẽ thành nút tròn nổi to."""
    big = [e for e in _els("n02_grab_home") if e["kind"] == "icon" and 340 < e["box"][1] < 560 and e["box"][2] - e["box"][0] > 120]
    assert not big, [e["box"] for e in big]





def test_36_header_icons_not_swallowed_by_fake_image():
    """n11: dải header cam (ô tìm kiếm + giỏ + chat) không bị nhận thành ảnh nuốt mất icon giỏ hàng/chat; badge "99+"
    còn; icon vé sau giá không còn đọc thành chữ "co"."""
    els = _els("n11_shopee_home")
    assert not [e for e in els if e["kind"] == "image" and e["box"][1] < 330 and e["box"][3] < 340]
    assert len([e for e in els if e["kind"] == "icon" and e["box"][0] > 1000 and e["box"][3] < 300]) >= 2
    assert any(t["label"].startswith("455.240") and not t["label"].endswith(" co") for t in _texts("n11_shopee_home"))





def _c(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _in(p, b):
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def test_37_no_rim_sliver_icon():
    """case_00: mép trái của nút tab đang chọn (thanh điều hướng) không thành icon vệt đen nằm lệch ra ngoài màn."""
    assert not [e for e in _els("case_00") if e["kind"] == "icon" and e["box"][0] < 5 and e["box"][1] > 1000]


def test_38_tag_star_and_sheet_edge():
    """case_01: tag "★ 4.9" có viền là khung + icon sao, không phải ảnh; mảnh chữ "Thêm kết quả" bị menu thả xuống
    che nửa (vắt qua mép dưới menu) không thành icon."""
    els = _els("case_01")
    tag = [e for e in els if e["kind"] == "outline" and _in(_c(e["box"]), (40, 2010, 190, 2090))]
    assert tag and any(e["kind"] == "icon" and _in(_c(e["box"]), tag[0]["box"]) for e in els)
    assert not [e for e in els if e["kind"] == "image" and _in(_c(e["box"]), (40, 2010, 190, 2090))]
    assert not [e for e in els if e["kind"] == "icon" and 1100 <= e["box"][1] <= 1130]


def test_39_outline_corner_radius():
    """case_03: khung đỏ báo lỗi bo góc theo ảnh thật (không vẽ góc vuông)."""
    err = [e for e in _els("case_03") if e["kind"] == "outline" and e["state"] == "error"]
    assert err and err[0]["radius"] >= 30


def test_40_gradient_banner_one_block():
    """case_07 / case_16 / n04: banner "Save up to…" nền chuyển sắc vàng -> hồng là một khối liền chứa cả chữ và logo."""
    for sid in ("case_07", "case_16", "n04_grab_results"):
        els = _els(sid)
        t = next(e for e in els if e["kind"] == "text" and ("delivery" in e["label"] or "phí giao" in e["label"]))
        blk = [e for e in els if e["kind"] == "block" and _in(_c(t["box"]), e["box"])]
        assert blk and blk[0]["box"][2] >= t["box"][2], sid


def test_41_cut_chip_not_image():
    """case_16: chip "Unde…" bị cắt ở mép phải màn là khung + icon + chữ, không phải ảnh."""
    els = _els("case_16")
    assert not [e for e in els if e["kind"] == "image" and _in(_c(e["box"]), (1060, 440, 1280, 620))]


def test_42_header_icons_on_tinted_and_photo_header():
    """case_13 (header vàng chuyển sắc), n02 (header ảnh sân cỏ): có icon back ở lề trái hàng tiêu đề; case_13 có tim."""
    for sid, boxes in (("case_13", [(60, 200, 180, 310), (960, 200, 1080, 310)]),
                       ("n02_grab_home", [(60, 200, 180, 310), (1080, 170, 1240, 330)])):
        icons = [e for e in _els(sid) if e["kind"] == "icon"]
        for b in boxes:
            assert any(_in(_c(e["box"]), b) for e in icons), (sid, b)


def test_43_cut_thumbnail_is_one_image():
    """case_17: thumbnail video bị hàng chip che phần trên là một ảnh liền ngang màn; chữ in trên ảnh ("1000", "7")
    bỏ; không có mảnh ảnh nào đè lên chip "All"."""
    els = _els("case_17")
    assert any(e["kind"] == "image" and e["box"][0] <= 5 and e["box"][2] >= 715 and e["box"][1] < 260 for e in els)
    assert not [e for e in els if e["kind"] == "text" and e["label"].strip() in ("1000", "7")]
    assert not [e for e in els if e["kind"] == "image" and e["box"][1] < 230 and e["box"][3] > 150 and e["box"][2] < 200]


def test_44_bottom_edge_cut_line_dropped():
    """emu_s06: dòng chữ bị cạnh dưới màn cắt nửa không thành chuỗi icon vẽ chồng lên "Battery widget"."""
    els = _els("emu_s06")
    assert not [e for e in els if e["kind"] == "icon" and e["box"][1] > 1200]


def test_45_date_ranges_and_split_chip():
    """emu_s13: "Dec 6 – 12", "Dec 13 – 19", "Dec 20 – 26" là một dòng chữ (dấu gạch không thành icon/"1"/"?");
    chip "Christmas Day" trong suốt trên tranh là một khối, không phải 2 dải + khung."""
    els = _els("emu_s13")
    labels = [e["label"] for e in els if e["kind"] == "text"]
    for want in ("Dec 6 – 12", "Dec 13 – 19", "Dec 20 – 26"):
        assert want in labels, want
    assert any("2026 – Jan" in s for s in labels)
    chip = [e for e in els if e["kind"] in ("block", "outline") and "Christmas Day" in e["label"]]
    assert len(chip) == 1
    assert not [e for e in els if e["kind"] == "block" and not e["label"] and _in(_c(e["box"]), chip[0]["box"])]





def test_46_keyboard_keys_all_labelled():
    """n03: mọi phím chữ/số có nhãn đúng (OCR dòng bỏ sót 8, 9, 0, d, j, k...): đọc lại cả hàng phím ghép sát."""
    keys = [e for e in _els("n03_grab_search_keyboard") if e["kind"] == "block" and 2000 <= e["box"][1] <= 2320
            and e["box"][2] - e["box"][0] < 140]
    rows = {}
    for k in keys:
        rows.setdefault(round(k["box"][1] / 140), []).append(k)
    got = ["".join(k["label"] for k in sorted(r, key=lambda k: k["box"][0])) for _, r in sorted(rows.items())]
    assert "qwertyuiop" in got and "asdfghjkl" in got and "zxcvbnm" in "".join(got)


def test_47_shoe_image_snapped_to_backdrop():
    """n09: ảnh giày trong ô nền xám là một ảnh đúng khung ô, không lấn sang giá tiền, không còn khối nền chồng."""
    els = _els("n09_shopee_variant_sheet")
    shoe = [e for e in els if e["kind"] == "image" and _in(_c(e["box"]), (41, 880, 460, 1300))]
    assert len(shoe) == 1 and shoe[0]["box"][2] <= 470
    assert not [e for e in els if e["kind"] == "block" and e["box"] == shoe[0]["box"]]


def test_48_divider_cut_fake_image():
    """n12: vùng header + hàng chip có đường kẻ ngang chạy qua không phải ảnh; icon ⇅ cạnh ô tìm kiếm là một icon."""
    els = _els("n12_shopee_search_grid")
    assert not [e for e in els if e["kind"] == "image" and e["box"][1] < 330 < e["box"][3]]
    assert len([e for e in els if e["kind"] == "icon" and _in(_c(e["box"]), (1160, 200, 1250, 290))]) == 1





def test_49_logo_glyph_not_doubled_and_bottom_banner():
    """case_08: logo không vẽ lại chữ "Y" của dòng chữ bên cạnh; banner ảnh cuối trang là một ảnh."""
    els = _els("case_08")
    logo = [e for e in els if e["kind"] == "icon" and _in(_c(e["box"]), (30, 70, 100, 120))]
    text = [e for e in els if e["kind"] == "text" and "outube" in e["label"]]
    assert logo and text
    for col, d in logo[0]["paths"]:
        for sub in d.split("M")[1:]:
            x = int(sub.split()[0])
            assert x < text[0]["box"][0] + 4, "nét chữ của dòng chữ bên cạnh lọt vào logo"
    assert [e for e in els if e["kind"] == "image" and e["box"][1] < 1060 < e["box"][3] and e["box"][2] - e["box"][0] >= 700]








def test_50_card_under_photo_small_radius():
    """case_11: thẻ sản phẩm nằm dưới ảnh không bị vẽ thành khung bo tròn to (góc trên bị ảnh khuyết vào)."""
    els = _els("case_11")
    cards = [e for e in els if e["kind"] in ("block", "outline") and e["box"][2] - e["box"][0] > 500 and e["box"][1] > 1200]
    assert cards and all(e.get("radius", 0) <= 40 for e in cards)


def test_51_calculator_n20():
    """n20: giữ dấu "=" của "= 3.000"; phím là các khối riêng (không dính cả hàng); phím "1" có nhãn và chữ như
    các phím số khác (không phải icon vẽ nét)."""
    assert any(t["label"].startswith("= 3") for t in _texts("n20_calculator_dark"))
    keys = [e for e in _els("n20_calculator_dark") if e["kind"] == "block" and 1530 < e["box"][1] < 1560]
    assert len(keys) == 4, [e["box"] for e in keys]
    els = _els("n20_calculator_dark")
    ones = [e for e in els if e["kind"] == "block" and e["label"].strip() == "1"]
    assert ones
    b = ones[0]["box"]
    assert [e for e in els if e["kind"] == "text" and e["label"].strip() == "1" and _in(_c(e["box"]), b)]
    assert not [e for e in els if e["kind"] == "icon" and _in(_c(e["box"]), b)]


def test_52_dot_menu():
    """Nút ⋮: n07, n09 (OCR đọc thành "8") là một icon nhãn "⋮", không còn chữ "8"/mảnh vụn, có số thứ tự để AI bấm;
    n20, n08, n18, case_17 (OCR không đọc ra gì) vẫn có icon "⋮"; emu_s03 (chấm bị mép màn cắt) không."""
    for sid in ("n07_shopee_size_guide", "n09_shopee_variant_sheet"):
        els = _els(sid)
        dots = [e for e in els if e["kind"] == "icon" and e.get("label") == "⋮"]
        assert len(dots) == 1, sid
        b = dots[0]["box"]
        assert not [e for e in els if e is not dots[0] and e["kind"] in ("text", "icon")
                    and b[0] <= (e["box"][0] + e["box"][2]) / 2 <= b[2] and b[1] <= (e["box"][1] + e["box"][3]) / 2 <= b[3]], sid
    dots = [e for e in _els("n07_shopee_size_guide") if e.get("label") == "⋮"]
    assert dots and dots[0]["i"] >= 0
    for sid in ("n20_calculator_dark", "n08_clock_alarms_off", "n18_settings_apps", "case_17"):
        assert [e for e in _els(sid) if e["kind"] == "icon" and e.get("label") == "⋮"], sid
    assert not [e for e in _els("emu_s03") if e.get("label") in ("⋮", "⋯") and e["box"][3] >= 1270]


def test_53_launcher_n14():
    """n14 màn hình chính: icon app là ảnh bấm được; tên app ở các ô dò thiếu icon cũng được đọc."""
    imgs = [e for e in _els("n14_launcher_home") if e["kind"] == "image"]
    assert len(imgs) >= 4, len(imgs)
    labels = {e["label"] for e in _texts("n14_launcher_home")}
    for want in ("UC Browser", "Fonos", "Shopping", "Metanode"):
        assert want in labels


def test_54_short_bars_not_sliders():
    """Thanh kéo của sheet, viên thuốc, đáy icon chuông (emu_s17, n10, emu_s09) không phải thanh trượt; thanh trượt thật
    (n15, emu_s04) vẫn giữ; thanh kéo trên "Hello" (emu_s17) vẫn vẽ thành vạch mảnh giữa màn."""
    for sid in ("emu_s17", "n10_shopee_popup_ad", "emu_s09"):
        assert not [e for e in _els(sid) if e["kind"] == "slider"], sid
    assert len([e for e in _els("n15_settings_sound_dark") if e["kind"] == "slider"]) == 3
    assert len([e for e in _els("emu_s04") if e["kind"] == "slider"]) == 5
    els = _els("emu_s17")
    assert [e for e in els if e["kind"] == "block" and 300 < e["box"][0] < 360 and 820 < e["box"][1] < 880
            and e["box"][3] - e["box"][1] <= 12]
    assert not [e for e in els if e["kind"] == "slider" and e["box"][1] > 800]


def test_55_fab_and_illustration_emu_s13():
    """emu_s13: nút nổi "+" có icon bên trong; tranh minh hoạ cuối màn tràn hết bề ngang (nút nổi không cắt ảnh)."""
    els = _els("emu_s13")
    fab = [e for e in els if e["kind"] == "block" and e["box"][0] > 540 and e["box"][1] > 1050]
    assert fab
    b = fab[0]["box"]
    assert [e for e in els if e["kind"] == "icon" and b[0] < (e["box"][0] + e["box"][2]) / 2 < b[2]
            and b[1] < (e["box"][1] + e["box"][3]) / 2 < b[3]]
    els = _els("emu_s13")
    assert [e for e in els if e["kind"] == "image" and e["box"][1] > 1050 and e["box"][0] == 0 and e["box"][2] == 720]


def test_56_photos_stop_at_bottom_bar():
    """case_12: ảnh cuộn tới đáy màn dừng ở mép trên thanh đáy (thanh đè lên ảnh, không phải ảnh đè lên thanh)."""
    els = _els("case_12")
    bar = [e for e in els if e["kind"] == "block" and e["box"][2] - e["box"][0] >= 700 and e["box"][3] >= 1278]
    assert bar
    photos = [e for e in els if e["kind"] == "image" and e["box"][1] > 1000]
    assert len(photos) == 3 and all(e["box"][3] <= bar[0]["box"][1] for e in photos)


def test_57_popup_close_button():
    """n10: nút ✕ tròn ở góc popup quảng cáo (nằm trên vùng bị phủ mờ) là nút bấm được."""
    els = _els("n10_shopee_popup_ad")
    assert [e for e in els if e["kind"] == "icon" and e["i"] >= 0 and _in(_c(e["box"]), (1060, 715, 1185, 840))]


def test_58_bottom_tab_bar_icons():
    """n11: thanh tab đáy có vạch ngăn với nội dung phía trên; ảnh sản phẩm không lấn xuống thanh; mỗi tab có icon;
    icon "Tôi" không còn bị đọc thành chữ "2"."""
    els = _els("n11_shopee_home")
    tabs = [t for t in _texts("n11_shopee_home") if t["box"][1] > 2660]
    assert len(tabs) >= 5
    top = min(t["box"][1] for t in tabs) - 140
    assert not [e for e in els if e["kind"] == "image" and e["box"][3] > top + 40]
    for t in tabs:
        assert [e for e in els if e["kind"] in ("icon", "badge") and abs(_c(e["box"])[0] - _c(t["box"])[0]) < 60
                and top - 20 < e["box"][1] < t["box"][1]], t["label"]
    assert not [t for t in _texts("n11_shopee_home") if t["label"] == "2"]
