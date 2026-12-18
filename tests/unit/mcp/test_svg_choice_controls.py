"""Radio / checkbox: wrapped labels, greyed-out (disabled) options, options rescued by their column (L-163)."""

from pathlib import Path

import cv2
import pytest

from artemis.vision import svg_observation as so

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
ROOT = Path(__file__).resolve().parents[3]


def _controls(raw: bytes):
    if hasattr(so, "_cache"):
        so._cache.clear()
    return [e for e in so.build_svg_observation(raw)["elements"] if e.get("data_kind") in ("radio", "checkbox")]


@pytest.fixture(scope="module")
def grab_topping():
    return _controls((FIX / "grab_topping_unavailable.jpg").read_bytes())


def test_greyed_out_checkbox_is_disabled_and_the_others_are_not(grab_topping):
    """Run 62a3f568 step 16: "Trân Châu Matcha Phô Mai / Unavailable" was listed like any other checkbox."""
    gone = next(e for e in grab_topping if e["text"].startswith("Trân Châu Matcha Phô Mai"))
    assert "disabled" in gone["data_state"].split() and gone.get("unavailable")
    others = [e for e in grab_topping if e is not gone and e["data_kind"] == "checkbox"]
    assert len(others) >= 8 and not any("disabled" in e["data_state"] for e in others)


def test_radio_label_is_its_wrapped_name_not_the_price_on_its_row(grab_topping):
    radios = [e for e in grab_topping if e["data_kind"] == "radio"]
    assert radios and radios[0]["text"].startswith("Trà Sữa Trân Châu Hoàng Kim")
    assert not any(e["text"].startswith("+") for e in radios)


def test_filled_checked_box_is_rescued_by_its_column_on_a_small_screen():
    """Grab filter panel at 540 px: the green ticked box blurred into an icon tile ("verified icon")."""
    img = cv2.imread(str(ROOT / "benchmarks" / "img_to_svg" / "data" / "n06_grab_filter_panel" / "screen.jpg"))
    h, w = img.shape[:2]
    small = cv2.resize(img, (540, int(h * 540 / w)), interpolation=cv2.INTER_AREA)
    ctl = _controls(cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    ticked = [e for e in ctl if e["data_kind"] == "checkbox" and e.get("checked")]
    assert [e["text"] for e in ticked] == ["Khuyến mãi"]


def test_short_dark_label_is_not_taken_for_greyed_out():
    """"Tắc ép" (short word, black) averaged to #4e4e4e by OCR, like the greyed rows: measured on its stroke cores."""
    ctl = _controls((FIX / "grab_short_dark_label_beside_greyed.jpg").read_bytes())
    dis = sorted(e["text"] for e in ctl if "disabled" in (e.get("data_state") or "").split())
    assert dis == ["Chè khoai môn", "Chè đậu đỏ", "Sữa chua"]


def test_app_icon_glyph_inside_its_disc_is_not_a_checkbox():
    """Launcher with a dragged icon: the Files folder and Messages bubble (flat shapes inside a disc) became
    "checked" checkboxes."""
    assert _controls((FIX / "launcher_icon_glyph_in_disc.jpg").read_bytes()) == []


def test_two_line_greyed_label_keeps_its_name_line():
    """Name line and the small "Unavailable" line sit at equal distance from the box: both are the label, and the
    line of the next row is not."""
    ctl = _controls((FIX / "grab_greyed_two_line_label.jpg").read_bytes())
    gone = [e for e in ctl if "disabled" in (e.get("data_state") or "").split()]
    assert len(gone) == 1 and gone[0]["text"].startswith("Trân Châu Matcha Phô Mai")


def test_mostly_sold_out_screen_marks_all_greyed_checkboxes_and_joins_tspan_cleanly():
    """Run aabcd13b down_9 (L-203): 6 of 7 checkboxes were greyed out (including a lone 1-option promo group),
    and multi-line <tspan> text was glued without a space ('hờinhất') causing duplicate stitched labels."""
    from artemis.agents.flash.form_stitcher import stitch_and_group

    if hasattr(so, "_cache"):
        so._cache.clear()
    obs = so.build_svg_observation((FIX / "grab_mostly_sold_out_form.jpg").read_bytes())
    cbs = [e for e in obs["elements"] if e.get("data_kind") == "checkbox"]
    enabled = [e["text"] for e in cbs if "disabled" not in (e.get("data_state") or "").split()]
    disabled = [e["text"] for e in cbs if "disabled" in (e.get("data_state") or "").split()]
    assert enabled == ["Phô Mai Cheddar"]
    assert len(disabled) == 6
    assert any("Nhớ áp mã KM" in t for t in disabled)
    assert all(e.get("unavailable") for e in cbs if "disabled" in (e.get("data_state") or "").split())

    # parse_wire_svg joins <tspan> lines with a space; stitch_and_group must not duplicate labels.
    assert not any("hờinhất" in (e.get("text") or "") for e in obs["elements"])
    stitched = stitch_and_group([obs["elements"]], width=obs["w"], height=obs["h"])
    all_opts = [o for g in stitched["groups"] for o in g["options"]]
    promo = next(o for o in all_opts if "Nhớ áp mã KM" in o["label"])
    assert promo["label"].count("Nhớ áp mã KM") == 1
    assert promo.get("unavailable") is True
    taro = next(o for o in all_opts if "Khoai Môn Nghiền" in o["label"])
    assert taro["label"].count("Khoai Môn Nghiền") == 1
    assert taro.get("unavailable") is True

