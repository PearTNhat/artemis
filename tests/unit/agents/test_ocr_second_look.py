"""What VietOCR cannot read must not come out as invented letters: symbols, pictures and other scripts (L-292)."""

from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont, ImageOps

from artemis.utils import foreign_script as fs
from artemis.vision.svg_convert import img_to_svg
from artemis.vision.svg_convert.img_to_svg import El
from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _texts(name):
    return [str(e.get("text")) for e in build_svg_observation((_FIX / name).read_bytes())["elements"]]


def _settled(text):
    return getattr(text, "settled", text)


def _second(monkeypatch, read, other, score=0.97):
    chars = [fs._Char(c, (n + 0.5) / len(other), score) for n, c in enumerate(other)]
    monkeypatch.setattr(fs, "_look", lambda img: chars)
    return fs.read_again(Image.new("RGB", (200, 40)), read, lambda img: "")


@pytest.mark.parametrize("read,other,text", [
    ("4.7 (467) - SS", "4.7(467)·$$", "4.7 (467) - $$"),
    ("55", "$$$·", "$$$"),
    ("89.99", "$9.99", "$9.99"),
    ("test Wexample com", "test@example.com", "test@example com"),
    ("4 Quán trứ danh", "★Quantrudanh", "★ Quán trứ danh"),
    ("Quán trứ danh", "★Quantrudanh", "★ Quán trứ danh"),
    ("4 Dưới 18.000đ", "Duoi18.000d", "Dưới 18.000đ"),
    ("17:46 4 1", "17:46", "17:46"),
    ("HISTIES", "品", fs.UNREAD),
    ("1011001", "", fs.UNREAD),
])
def test_the_part_that_only_vietocr_sees_is_corrected(monkeypatch, read, other, text):
    if other:
        assert _settled(_second(monkeypatch, read, other)) == text
    else:
        monkeypatch.setattr(fs, "_look", lambda img: [])
        monkeypatch.setattr(fs, "_load", lambda: object())
        assert _settled(fs.read_again(Image.new("RGB", (200, 40)), read, lambda img: "")) == text


@pytest.mark.parametrize("read,other,score", [
    ("Trà sữa trân châu", "Trascratranchau", 0.97),  # accents are lost, the word is the same
    ("Ống hút giấy", "Onahi'taisv", 0.78),  # cut by a header, VietOCR has it right
    ("Miễn phí", "@Mienphi", 0.97),  # a picture beside the words, not an "@"
    ("Lượng đá 4", "Luongda*", 0.98),  # required_mark.py decides on the pixels
    ("Quận 1", "Quan", 0.6),  # the second model is not sure either
    ("gia", "一韶", 0.3),  # too short to tell letters from a picture: the icon steps decide
])
def test_a_line_that_may_be_right_stays(monkeypatch, read, other, score):
    text = _second(monkeypatch, read, other, score)
    assert (text, _settled(text)) == (read, read)


@pytest.mark.parametrize("read,other,text", [
    ("30.000", "39.000g", "39.000đ"),  # an icon in front of the price confuses VietOCR (L-304)
    ("0011.000đ", "17.000g", "17.000đ"),
    ("40 45.0000", "45.000g", "45.000đ"),
    ("10.0004", "10.000g", "10.000đ"),
    ("446.000g", "446.000g", "446.000g"),  # both read a weight
    ("44.000", "+4.000", "+4.000"),
    ("-5.000", "-5.000", "-5.000"),
])
def test_the_digits_of_a_doubtful_amount_come_from_the_second_model(monkeypatch, read, other, text):
    assert _settled(_second(monkeypatch, read, other)) == text


@pytest.mark.parametrize("read,odd", [("10.0000", True), ("1.250.0004", True), ("10.000", False), ("4.5", False), ("10.000đ", False)])
def test_an_amount_with_four_digits_after_the_dot_is_read_again(read, odd):
    assert fs.is_odd_amount(read) is odd


def test_a_doubtful_amount_the_second_model_doubts_too_stays(monkeypatch):
    assert _second(monkeypatch, "30.000", "39.000g", 0.6) == "30.000"


def test_prices_behind_a_badge_on_a_real_screen():
    from artemis.utils import viet_ocr
    from artemis.utils.local_ocr import local_ocr_settings

    boxes = [(12, 60 * n + 9, 228, 60 * n + 50) for n in range(5)]
    read = viet_ocr.read_lines((_FIX / "prices_after_a_badge.png").read_bytes(), boxes, local_ocr_settings())
    assert [str(_settled(t)) for t in read] == ["33.000đ", "29.000đ", "17.000đ", "39.000đ", "30.000đ"]


def test_without_the_second_model_nothing_changes(monkeypatch):
    monkeypatch.setattr(fs, "_load", lambda: None)
    assert fs.read_again(Image.new("RGB", (200, 40)), "4 Dưới", lambda img: "") == "4 Dưới"


def test_symbols_on_real_screens():
    shops = _texts("grab_search_shops_icon_tag_f8fa4fee.jpg")
    assert any(t.startswith("4.7 (467)") and "$$" in t for t in shops)
    assert not [t for t in shops if t.rstrip().endswith("SS") or t.rstrip().endswith("ss")]
    dish = _texts("shop_dish_with_description_a3862189.jpg")
    assert any("★ Quán trứ danh Grab" in t for t in dish)
    assert not [t for t in dish if "4 Quán trứ danh" in t]
    assert any("test@example" in t for t in _texts("chrome_email_misread.jpg"))


def test_a_star_the_icon_model_does_not_confirm_is_left_out(monkeypatch):
    monkeypatch.setattr(img_to_svg, "starts_with_star", lambda img, box: False)
    monkeypatch.setattr(img_to_svg, "_LINE_CACHE", [])
    raw = (_FIX / "shop_dish_with_description_a3862189.jpg").read_bytes()
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    assert not [e.label for e in img_to_svg.detect_text(raw, img) if "★ Quán" in e.label]


def test_an_unread_row_keeps_its_box_and_an_icon_loses_the_invented_name():
    row, icon, mixed, elsewhere = (
        El("text", (10, 10, 200, 50), label="HOOS"), El("icon", (10, 60, 50, 100), label="HOOS"),
        El("text", (10, 110, 200, 150), label="Trà HOOS"), El("text", (10, 210, 200, 250), label="HOOS"))
    img_to_svg.settle_labels([row, icon, mixed, elsewhere], [
        (e.box, "HOOS", fs.UNREAD) for e in (row, icon, mixed)])
    assert (row.label, icon.label, mixed.label) == ("(unread text)", "", "Trà")
    assert row.box == (10, 10, 200, 50)
    radio = El("radio", (10, 310, 50, 350), label="HOOS")
    img_to_svg.settle_labels([radio], [((80, 310, 200, 350), "HOOS", fs.UNREAD)])
    assert radio.label == "(unread text)"
    assert elsewhere.label == "HOOS"


def test_icons_around_invented_letters_are_still_found():
    """Taken out before the shapes are looked for, the letters took the back button and the icon of a chip along."""
    menu = _texts("grab_menu_old_cart_ea1d0137.jpg")
    assert "(left arrow icon)" in menu
    shops = _texts("grab_search_shops_65d68f1e.jpg")
    assert any("Miễn phí" == t for t in shops)
    assert not [t for t in shops if t.startswith(("Do Miễn", "CO Miễn", "30 Dưới"))]


def test_rows_in_another_script_stay_on_the_screen():
    page = Image.new("RGB", (1080, 2000), "white")
    draw = ImageDraw.Draw(page)
    # shapes no recognizer knows as letters stand in for a script without a font on every machine
    font = ImageFont.load_default(44)
    draw.text((60, 200), "Settings", fill=(20, 20, 20), font=font)
    row = Image.new("RGB", (420, 60), "white")
    ImageDraw.Draw(row).text((0, 0), "Privacy policy page", fill=(20, 20, 20), font=font)
    page.paste(ImageOps.flip(row), (60, 600))
    raw = io.BytesIO()
    page.save(raw, "PNG")
    found = [e for e in build_svg_observation(raw.getvalue())["elements"] if 560 < e["bounds"][1] < 680]
    assert found
    assert "Settings" in [e["text"] for e in build_svg_observation(raw.getvalue())["elements"]]


def test_a_two_letter_title_is_a_word_and_starts_its_group():
    """L-307: "Ớt" was drawn as an icon, so its options went to the group above and its badge became an option."""
    from artemis.agents.flash.svg_choice import svg_form_groups

    r = build_svg_observation((_FIX / "two_letter_group_title.jpg").read_bytes())
    groups = svg_form_groups(r["elements"], width=1280, height=2772)
    assert groups[-1]["title"] == "Ớt" and len(groups[-1]["options"]) == 3
    assert not any("Chọn" in o["label"] for g in groups for o in g["options"])


@pytest.mark.parametrize("read,second,word", [("Ớt", "Ot", True), ("QC", "QC", True), ("ID", "", False), ("TE", "T", False)])
def test_two_letters_are_a_word_when_both_models_read_them(monkeypatch, read, second, word):
    monkeypatch.setattr(fs, "_look", lambda img: [fs._Char(c, 0.5, 0.9) for c in second])
    assert fs.same_word(None, read) is word


def test_the_dot_after_a_fee_does_not_hide_the_amount():

    line = Image.open(_FIX / "fee_before_a_dot.png").convert("RGB").crop((460, 192, 639, 255))
    assert fs.read_again(line, "10.0000", lambda part: "") == "10.000đ"
