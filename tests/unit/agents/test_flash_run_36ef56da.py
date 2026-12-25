"""Run 36ef56da: dishes named in Vietnamese and Chinese. The reader invented letters for the Chinese ones, others on
every screen, so rows came twice on the cards and one pick was never found (L-288); amounts lost their sign (L-289)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from artemis.agents.flash.form_stitcher import stitch_and_group
from artemis.agents.flash.list_memory import ListMemory
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.svg_choice import list_rows
from artemis.utils import foreign_script
from artemis.utils.foreign_script import is_han_page, latin_only
from artemis.vision.svg_convert import img_to_svg
from artemis.vision.svg_convert.choice_controls import split_by_controls
from artemis.vision.svg_convert.img_to_svg import El
from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
W, H = 1280, 2772
FORM = ["form_1_1177fae1", "form_2_75906d98", "form_3_fe65d904", "form_4_23a1488b"]


@cache
def _read(name):
    return build_svg_observation((_FIX / f"{name}.jpg").read_bytes())["elements"]


def _form(names=FORM):
    return {g["title"]: g["options"] for g in
            stitch_and_group([_read(f"chinese_names_{n}") for n in names], width=W, height=H)["groups"]}


def test_every_option_of_the_form_is_there_once():
    groups = {title: [o["label"] for o in options] for title, options in _form().items()}
    assert groups["Thêm topping"] == [
        "Đào Miếng", "Thạch Sương Sáo", "Thạch Dừa Nguyên Vị", "Trân Châu 3Q Trắng", "Thạch Dừa Hương Đào",
        "Hạt Thủy Tinh Củ Năng", "Trân Châu Khoai Môn", "Kem Cheese", "Trân Châu Đường Đen", "Trân Châu Củ Năng",
        "Viên Khoai Dẻo Tam Sắc Đã hết"]
    assert [x.lower() for x in groups["Chọn mức đá"]] == [
        "ít đá", "không đá", "nhiều đá", "để đá riêng", "bình thường"]
    assert groups["Chọn mức đường"] == ["0% đường", "30% đường", "50% đường", "70% đường", "100% đường"]


def test_every_dish_of_the_menu_is_there_once():
    memory, fold = ListMemory(), object.__new__(FlashRunner)._label_fold
    for name in ("menu_1_72bde602", "menu_2_b8f3198d"):
        memory.add_screen(list_rows(_read(f"chinese_names_{name}"), W, H), fold)
    names = memory.labels()
    assert len(names) == 8
    assert {"Trà Chanh Ổi Hồng", "Bí Đao Chanh", "Trà Sữa Khoai Môn Nghiền", "Trà Sữa Socola", "Hồng Trà Đào",
            "Trà Xanh Kem Cheese", "Hồng Trà Kem Tươi"} <= set(names)


@pytest.mark.parametrize("name,amounts", [
    ("chinese_names_form_2_75906d98", ["+3.000", "+5.000", "+8.000", "+9.000"]),
    ("grab_greyed_two_line_label", ["+4.000"]),  # one was read "44.000"
    ("grab_topping_unavailable", ["+10.000"]),
])
def test_an_extra_price_keeps_its_plus(name, amounts):
    texts = [str(e.get("text")) for e in _read(name)]
    assert set(amounts) <= set(texts)
    assert "44.000" not in texts
    assert not [t for t in texts if t.startswith("-") and t[1:2].isdigit()]


def test_a_page_in_chinese_keeps_its_text():
    page = ["微信支付", "我的钱包 VIP", "设置"]
    assert is_han_page(page)
    assert not is_han_page(["Trà đào - 蜜桃紅茶", "Thêm vào giỏ hàng"])


def test_the_dash_before_a_chinese_line_goes_with_it():
    from artemis.vision.svg_convert.img_to_svg import El, merge_paragraphs

    def line(text, y):
        return El("text", (100, y, 500, y + 40), label=text, color="#222222")

    assert merge_paragraphs([line("Để đá riêng -", 100), line("冰塊分開装", 145)], 3.5)[0].label == "Để đá riêng"
    assert merge_paragraphs([line("Trà sữa -", 100), line("size lớn", 145)], 3.5)[0].label == "Trà sữa - size lớn"


def test_names_that_differ_only_in_chinese_keep_it():
    assert latin_only(["Trà A - 大", "Trà A - 小", "Trà B - 大", "Trà C"]) == ["Trà A - 大", "Trà A - 小", "Trà B", "Trà C"]


def test_without_the_chinese_model_a_line_stays_as_read(monkeypatch):
    monkeypatch.setattr(foreign_script, "_load", lambda: None)
    assert foreign_script.read_again(Image.new("RGB", (80, 20)), "Trà 1914", lambda _: "x") == "Trà 1914"


def _paragraph(*lines):
    boxes = [(200, y, 600, y + 40) for y, _ in lines]
    return El("text", (200, boxes[0][1], 600, boxes[-1][3]), label=" ".join(t for _, t in lines),
              lines=[(b, t, "", "") for b, (_, t) in zip(boxes, lines)])


def test_only_rows_of_two_controls_are_cut_apart():
    first, second = El("checkbox", (80, 118, 140, 178)), El("checkbox", (80, 208, 140, 268))
    tight = _paragraph((100, "Name one"), (146, "goes on"), (192, "Name two"), (238, "goes on"))
    assert [t.label for t in split_by_controls([tight], [first, second])] == ["Name one goes on", "Name two goes on"]

    wrapped = _paragraph((100, "Name one"), (146, "goes on"))
    assert split_by_controls([wrapped], [first]) == [wrapped]
    assert split_by_controls([tight], []) == [tight]


def test_a_control_in_the_middle_of_a_text_does_not_cut_it():
    address = _paragraph((100, "161 First street"), (146, "Second ward"), (192, "70000"))
    assert split_by_controls([address], [El("radio", (80, 136, 140, 196))]) == [address]


def test_the_title_above_the_first_row_is_not_part_of_it():
    header = _paragraph((100, "Name of the dish"), (162, "First option"))
    assert [t.label for t in split_by_controls([header], [El("radio", (80, 172, 112, 204))])] == [
        "Name of the dish", "First option"]


def test_rows_that_only_scrolled_are_not_read_again(monkeypatch):
    """The box around a line shifts by a few pixels after a scroll, its ink does not (L-290)."""
    monkeypatch.setattr(img_to_svg, "_LINE_CACHE", [])
    found, lookup = [], img_to_svg._cache_lookup
    monkeypatch.setattr(img_to_svg, "_cache_lookup", lambda *a: found.append(lookup(*a)) or found[-1])
    for name in FORM[:2]:
        found.clear()
        raw = (_FIX / f"chinese_names_{name}.jpg").read_bytes()
        img_to_svg.detect_text(raw, cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR))
    assert sum(t is not None for t in found) >= 12
