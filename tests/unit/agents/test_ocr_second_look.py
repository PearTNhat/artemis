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
