"""Choice lists from the SVG element list (KE_HOACH_DANH_SACH_LUA_CHON_SVG, L-136).

The fixtures are the runtime SVG element lists of real screenshots, saved by
``benchmarks/img_to_svg/choice_bench.py --save`` (no OCR at test time, no phone XML).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from artemis.agents.flash.svg_choice import svg_comparable_items, svg_form_groups

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_choice"


def _screen(name):
    d = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    return d["elements"], d["width"], d["height"]


def _groups(name):
    els, w, h = _screen(name)
    return svg_form_groups(els, width=w, height=h)


def _summary(name):
    return [(g["title"], [o["label"] for o in g["options"]]) for g in _groups(name)]


def test_filter_sheet_chips_group_by_heading_even_with_nothing_selected():
    """case_14: every chip the same grey (nothing chosen yet); one group per heading, groups of 1-2
    chips and groups over two rows included; the side navigation column is not a heading."""
    got = dict(_summary("case_14"))
    assert list(got) == ["Loại Shop", "Tình Trạng", "Các lựa chọn thanh toán", "Đánh Giá",
                         "Dịch Vụ & Khuyến Mãi", "Thời gian giao hàng"]
    assert got["Tình Trạng"] == ["Đã sử dụng", "Mới"]
    assert got["Các lựa chọn thanh toán"] == ["0% TRẢ GÓP"]
    assert len(got["Đánh Giá"]) == 5 and len(got["Thời gian giao hàng"]) == 4
    groups = _groups("case_14")
    assert not any(o.get("selected") for g in groups for o in g["options"])
    assert all(g["multi_select"] is None for g in groups)  # chips: unknown until a tap shows it
    labels = [o["label"] for g in groups for o in g["options"]]
    assert "Tìm kiếm" not in labels  # the pinned search button is taller than the chips


def test_item_sheet_radio_and_checkbox_groups_with_rules_and_state():
    """case_02: radio groups (size, ice, sugar) and a checkbox topping; only the ticked ones are
    selected (L-134); the rule beside a heading is read verbatim."""
    groups = _groups("case_02")
    by_title = {g["title"]: g for g in groups}
    ice = by_title["CHỌN LƯỢNG ĐÁ"]
    assert [o["label"] for o in ice["options"]] == ["Bình Thường", "Ít Đá", "Không Đá", "Đá Riêng"]
    assert ice["multi_select"] is False
    assert [o.get("selected", False) for o in ice["options"]] == [True, False, False, False]
    sugar = by_title["CHỌN LƯỢNG ĐƯỜNG (0)"]
    assert sugar["rule"] == "Pick 1" and sugar["max_select"] == 1
    assert by_title["Topping"]["multi_select"] is True


def test_radio_sheet_and_checkbox_panel_take_their_headings():
    assert _summary("n06") == [
        ("Lọc theo", ["Được đề xuất", "Đánh giá", "Phí giao hàng", "Thời gian giao hàng"]),
        ("Tùy chọn quán", ["Dưới 18.000đ", "Dưới 30 phút", "Từ 4.4", "Khuyến mãi", "Bán chạy",
                           "Gần đây", "Có thể xuất hóa đơn"]),
    ]
    # n05: a sort sheet over a results page; boxes of the page behind it are no group
    assert _summary("n05") == [("Lọc theo", ["Được đề xuất", "Đánh giá", "Phí giao hàng", "Thời gian giao hàng"])]


def test_size_chips_keep_selected_and_sold_out_flags():
    (g,) = _groups("n09")
    assert g["title"] == "Size/Cỡ" and len(g["options"]) == 7
    by = {o["label"].split()[0]: o for o in g["options"]}
    assert by["37"].get("selected") is True
    assert all(by[s].get("unavailable") for s in ("40", "41", "42"))


@pytest.mark.parametrize("name", ["n13", "n15", "n16", "n14", "n20", "contacts"])
def test_screens_without_choices_give_nothing(name):
    """Settings lists with switches, the launcher, a calculator keypad, a contact form."""
    els, w, h = _screen(name)
    assert svg_form_groups(els, width=w, height=h) == []
    assert svg_comparable_items(els, w, h) == []


def test_product_grid_and_dish_carousel_are_comparable_items():
    els, w, h = _screen("n12")
    assert svg_form_groups(els, width=w, height=h) == []
    assert svg_comparable_items(els, w, h) == ["Áo Khoác Gió Pha", "Áo Khoác Gió Nam Nữ", "Áo thun nam dài tay"]
    els, w, h = _screen("case_07")
    assert svg_form_groups(els, width=w, height=h) == []
    # L-208: case_07 is a two-shop search page where the phở strip belongs to the first shop;
    # offer the two shops rather than dropping the second shop for the first shop's preview dishes.
    assert svg_comparable_items(els, w, h) == ["Phở Bò Thuần Việt", "Phở Tuấn"]


def test_plain_text_lines_never_form_a_group():
    els = [{"data_kind": "text", "text": t, "bounds": [40, y, 600, y + 40]}
           for t, y in (("Delivery", 300), ("Under 30 min", 360), ("Top rated", 420), ("Promo", 480))]
    assert svg_form_groups(els, width=1080, height=2400) == []


def test_same_label_in_two_groups_stays_in_its_own_group():
    """'Ít' under both 'Đá' and 'Đường': each option belongs to the heading above it."""
    els = []
    for head, y in (("Đá", 300), ("Đường", 800)):
        els.append({"data_kind": "text", "text": head, "bounds": [40, y, 300, y + 60]})
        for i, lab in enumerate(("Bình thường", "Ít")):
            ty = y + 100 + 120 * i
            els.append({"data_kind": "radio", "data_state": "unchecked", "text": "", "bounds": [40, ty, 100, ty + 60]})
            els.append({"data_kind": "text", "text": lab, "bounds": [140, ty, 500, ty + 60]})
    groups = svg_form_groups(els, width=1080, height=2400)
    assert [(g["title"], [o["label"] for o in g["options"]]) for g in groups] == [
        ("Đá", ["Bình thường", "Ít"]), ("Đường", ["Bình thường", "Ít"])]


# --- L-139: Chrome form run 4b86e24c ------------------------------------------------------------------------


def test_heading_required_mark_misread_by_ocr_is_stripped_but_group_numbers_kept():
    from artemis.agents.flash.svg_choice import _split_mark

    assert _split_mark("Lượng đá +") == ("Lượng đá", True)
    assert _split_mark("Kích cỡ x") == ("Kích cỡ", True)
    assert _split_mark("Size *") == ("Size", True)
    assert _split_mark("Chọn Ly 2") == ("Chọn Ly 2", False)  # a group number stays
    assert _split_mark("Vitamin C") == ("Vitamin C", False)
    assert _split_mark("Loại sữa") == ("Loại sữa", False)


def test_probe_merges_group_whose_mark_was_read_as_a_digit_on_one_screen():
    from artemis.agents.flash.form_probe import _stem_twin

    opts = [{"label": "Bình thường"}, {"label": "Ít"}, {"label": "Không"}]
    first = {"title": "Lượng đá 4", "options": list(opts)}
    twin = _stem_twin({"title": "Lượng đá", "options": list(opts)}, [first])
    assert twin is first and first["title"] == "Lượng đá"
    # numbered groups with the same options are different groups
    ly1 = {"title": "Chọn Ly 1", "options": list(opts)}
    assert _stem_twin({"title": "Chọn Ly 2", "options": list(opts)}, [ly1]) is None
    # same stem but other options: not the same group
    assert _stem_twin({"title": "Lượng đá", "options": [{"label": "Nhiều"}]}, [{"title": "Lượng đá 4", "options": list(opts)}]) is None


def test_product_cards_read_as_framed_boxes_count_as_comparable_items():
    """A light picture on a light card: the converter frames the whole card and puts its text in the label."""
    from artemis.agents.flash.svg_choice import _card_name, svg_comparable_items

    assert _card_name("Áo thun trắng 129.000đ") == "Áo thun trắng"
    assert _card_name("129.000đ") == ""
    assert _card_name("(mail icon)") == ""
    els = [
        {"index": 1, "data_kind": "outline", "text": "Áo thun trắng 129.000đ", "bounds": [19, 384, 351, 759]},
        {"index": 2, "data_kind": "outline", "text": "Quần jean xanh 359.000đ", "bounds": [369, 384, 701, 759]},
        {"index": 3, "data_kind": "image", "text": "", "bounds": [19, 777, 351, 1039]},
        {"index": 4, "data_kind": "text", "text": "Giày thể thao", "bounds": [40, 1055, 216, 1087]},
        {"index": 5, "data_kind": "text", "text": "599.000đ", "bounds": [39, 1097, 180, 1127]},
    ]
    assert svg_comparable_items(els, 720, 1280) == ["Áo thun trắng", "Quần jean xanh", "Giày thể thao"]
    # one framed box alone is not a list
    assert svg_comparable_items(els[:1], 720, 1280) == []


def test_badges_printed_on_product_photos_are_not_a_chip_group():
    """L-178 (Grab store page, run 4399a689): two pills drawn on the product photos under a section
    heading were read as a chip group, so the form probe ran on a store page. A pill inside a picture
    is a badge; the same pills off the pictures still form a group."""
    def screen(on_photo: bool):
        els = [{"data_kind": "text", "text": "For you", "bounds": [52, 2040, 450, 2110]}]
        for x in (52, 683):
            if on_photo:
                els.append({"data_kind": "image", "text": "", "bounds": [x, 2133, x + 597, 2503]})
            els.append({"data_kind": "block", "text": "Badge " + str(x), "bounds": [x + 30, 2185, x + 320, 2254]})
        return els
    assert svg_form_groups(screen(True), width=1280, height=2772) == []
    assert [o["label"] for g in svg_form_groups(screen(False), width=1280, height=2772) for o in g["options"]] == [
        "Badge 52", "Badge 683"]


def test_text_of_a_banner_over_the_app_is_neither_heading_nor_option():
    """L-178 (run 4399a689 step 28): a heads-up notification over a radio sheet gave the group a title
    made of its "Reply / Mark as read" text. Elements flagged ``overlay`` are left out."""
    els = [{"data_kind": "text", "text": "Reply Mark as read", "bounds": [40, 200, 700, 260], "overlay": True},
           {"data_kind": "text", "text": "Pick a cup", "bounds": [40, 300, 500, 360]}]
    for i, lab in enumerate(("Small", "Large")):
        y = 400 + 120 * i
        els.append({"data_kind": "radio", "data_state": "unchecked", "text": "", "bounds": [40, y, 100, y + 60]})
        els.append({"data_kind": "text", "text": lab, "bounds": [140, y, 500, y + 60]})
    els[1]["overlay"] = False
    assert [g["title"] for g in svg_form_groups(els, width=1080, height=2400)] == ["Pick a cup"]
    els.insert(2, {"data_kind": "text", "text": "Notification", "bounds": [40, 330, 500, 380], "overlay": True})
    assert [g["title"] for g in svg_form_groups(els, width=1080, height=2400)] == ["Pick a cup"]


def test_every_shop_of_a_result_list_is_offered_with_its_name_not_the_logo():
    """Run bb54c25d step 15 (L-179): three shops on screen, two offered, one named after its logo ("MAYCHA
    Muying"). The first row has a short ad tag before the name."""
    els, w, h = _screen("shops_pale_photos_ad_tag")
    assert svg_comparable_items(els, w, h) == [
        "Trà sữa MayCha - Nguyễn D..", "Trà sữa MayCha - Nguyễn Duy Tr..", "Trà sữa Sunday Basic - Nguyễn D.."]


def test_row_picture_read_as_a_framed_box_takes_the_name_beside_it():
    els, w, h = _screen("shops_pale_photos_ad_tag")
    for e in els:
        if e["data_kind"] == "image" and e["bounds"][0] < 60 and e["bounds"][1] < 1000:
            e.update(data_kind="outline", text="MAYCHA Muying")
    assert svg_comparable_items(els, w, h)[0] == "Trà sữa MayCha - Nguyễn D.."


def test_shop_header_and_one_dish_are_not_a_list():
    els, w, h = _screen("shop_header_over_dishes")
    assert svg_comparable_items(els, w, h) == []


def test_single_shop_with_preview_strip_is_not_a_pick_list():
    """Run a97e3859 step 10 (L-208): 1 shop row over a horizontal strip of preview dish photos
    must not trigger a pick_item card mixing the shop name with its preview photos."""
    els, w, h = _screen("shop_with_preview_strip")
    assert svg_comparable_items(els, w, h) == []


def test_two_shops_with_preview_strips_offer_only_the_shops():
    """L-208: when two shops each have a horizontal preview strip of dishes right under them,
    the comparable list contains only the two shops, not their preview photos."""
    w, h = 1280, 2772
    els: list[dict] = []
    for base_y, shop, previews in (
        (300, "Quán Trà Sữa A", ("Combo 1", "Combo 2")),
        (1350, "Quán Trà Sữa B", ("Combo 3", "Combo 4")),
    ):
        els.append({"data_kind": "image", "text": "", "bounds": [50, base_y, 410, base_y + 360]})
        els.append({"data_kind": "text", "text": shop, "bounds": [460, base_y + 30, 950, base_y + 85]})
        for idx, dish in enumerate(previews):
            x = 55 + idx * 400
            y = base_y + 440
            els.append({"data_kind": "image", "text": "", "bounds": [x, y, x + 365, y + 330]})
            els.append({"data_kind": "text", "text": dish, "bounds": [x, y + 360, x + 320, y + 410]})
    assert svg_comparable_items(els, w, h) == ["Quán Trà Sữa A", "Quán Trà Sữa B"]


def test_real_card_grid_under_bold_section_heading_stays_selectable():
    """L-208 regression guard: a shop header separated from a real dish grid by a bold section
    heading must keep the real dish cards selectable (not dropped as a preview strip)."""
    w, h = 1280, 2772
    els = [
        {"data_kind": "image", "text": "", "bounds": [50, 300, 410, 660]},
        {"data_kind": "text", "text": "Trà Sữa MayCha", "bold": True, "bounds": [460, 330, 950, 390]},
        {"data_kind": "text", "text": "Món ngon phải thử", "bold": True, "bounds": [50, 720, 600, 780]},
        {"data_kind": "image", "text": "", "bounds": [55, 820, 420, 1150]},
        {"data_kind": "text", "text": "Trà Sữa Trân Châu", "bounds": [55, 1180, 390, 1230]},
        {"data_kind": "image", "text": "", "bounds": [455, 820, 820, 1150]},
        {"data_kind": "text", "text": "Hồng Trà Sữa", "bounds": [455, 1180, 790, 1230]},
    ]
    assert svg_comparable_items(els, w, h) == ["Trà Sữa Trân Châu", "Hồng Trà Sữa"]


def test_real_screenshot_shop_preview_strip_has_no_comparable_items():
    """End-to-end screenshot regression (L-208): run a97e3859 step 10 image through SVG observation."""
    from artemis.vision import svg_observation as so

    img = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "grab_shop_preview_strip.jpg"
    so._cache.clear()
    obs = so.build_svg_observation(img.read_bytes())
    assert svg_comparable_items(obs["elements"], obs["w"], obs["h"]) == []


def test_radio_group_inside_tall_error_border_is_not_dropped():
    """L-209 (run 2cc0de39): a radio group sitting inside a tall error outline > 0.12*h below the section
    heading (e.g. when no sub-heading sits inside the border) must still be returned by svg_form_groups."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Hướng dẫn giao đơn", "bounds": [52, 1100, 600, 1149], "bold": True},
        {"index": 2, "data_kind": "outline", "data_state": "error", "text": "Hướng dẫn giao đơn", "bounds": [51, 1211, 1230, 1825]},
        {"index": 3, "data_kind": "radio", "data_state": "unchecked", "text": "Gặp mặt ở sảnh", "bounds": [1081, 1520, 1143, 1582]},
        {"index": 4, "data_kind": "radio", "data_state": "unchecked", "text": "Khác", "bounds": [1081, 1676, 1143, 1738]},
    ]
    groups = svg_form_groups(els, width=1280, height=2772)
    assert len(groups) == 1
    assert groups[0]["title"] == "Hướng dẫn giao đơn"
    assert [o["label"] for o in groups[0]["options"]] == ["Gặp mặt ở sảnh", "Khác"]
    # Without a bridging outline (e.g. checkboxes far below an unrelated page title on a cart screen), do not
    # invent a headerless group.
    unbridged = [e for e in els if e["index"] != 2]
    assert svg_form_groups(unbridged, width=1280, height=2772) == []


def test_grid_card_two_line_titles_are_joined_without_dropping_first_line():
    """L-210 (run adca94c7): grid cards with 2-line wrapped titles ('COMBO 5 LY BEST' + 'SELLER',
    'Milo Dầm Trân Châu Hồ' + 'Phách XL' where line 2 has slightly taller glyph box) must join both
    lines and stop before the bold price line."""
    w, h = 1280, 2772
    els = [
        {"data_kind": "image", "text": "", "bounds": [683, 427, 1280, 910]},
        {"data_kind": "text", "text": "COMBO 5 LY BEST", "bounds": [693, 954, 1096, 994]},
        {"data_kind": "text", "text": "SELLER", "bounds": [692, 1008, 860, 1049]},
        {"data_kind": "text", "text": "130.000", "bold": True, "bounds": [694, 1095, 860, 1135]},
        {"data_kind": "image", "text": "", "bounds": [690, 1196, 1228, 1737]},
        {"data_kind": "text", "text": "Milo Dầm Trân Châu Hồ", "bounds": [693, 1782, 1180, 1821]},
        {"data_kind": "text", "text": "Phách XL", "bounds": [689, 1832, 900, 1882]},
        {"data_kind": "text", "text": "34.000", "bold": True, "bounds": [691, 1919, 860, 1965]},
    ]
    assert svg_comparable_items(els, w, h) == [
        "COMBO 5 LY BEST SELLER",
        "Milo Dầm Trân Châu Hồ Phách XL",
    ]


def test_real_screenshot_two_line_menu_grid_returns_full_titles():
    """End-to-end screenshot regression (L-210): run adca94c7 Turn 12 menu grid through SVG observation.
    Verifies both card_id propagation on all 4 cards (including Card 1 whose title sits left of its
    inset photo) and full 2-line title extraction."""
    from artemis.vision import svg_observation as so

    img = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "grab_two_line_menu_grid.jpg"
    so._cache.clear()
    obs = so.build_svg_observation(img.read_bytes())
    card_texts: dict[int, list[str]] = {}
    for el in obs["elements"]:
        cid = el.get("card_id")
        if cid is not None and el.get("text"):
            card_texts.setdefault(int(cid), []).append(el["text"])
    assert len(card_texts) == 4
    # Card 1 must include its merged 2-line title ('Trà Sữa Trân Châu Phô Mai') alongside its '+' icon
    assert any("Trà Sữa Trân Châu Phô Mai" in ts for ts in card_texts.values())
    items = svg_comparable_items(obs["elements"], obs["w"], obs["h"])
    assert items == [
        "Trà Sữa Trân Châu Phô Mai",
        "COMBO 5 LY BEST SELLER",
        "COMBO 3 LY TRÁI CÂY TƯƠI",
        "Milo Dầm Trân Châu Hồ Phách XL",
    ]


def test_real_screenshot_pale_photo_does_not_swallow_title_and_merges_two_lines():
    """End-to-end screenshot regression (L-212, run de0134c1 Turn 10):
    1. grow_photos must not expand a pale photo downward into UI text on the white page background
       ('Trà Sữa Trân Châu Phô').
    2. merge_paragraphs must merge wrapped 2-line titles on a 2-column grid into ONE text element."""
    from artemis.vision import svg_observation as so

    img = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "grab_pale_photo_below_title.jpg"
    so._cache.clear()
    obs = so.build_svg_observation(img.read_bytes())
    texts = [el.get("text") for el in obs["elements"] if el.get("text")]
    assert "Trà Sữa Trân Châu Phô Mai" in texts
    assert "COMBO 5 LY BEST SELLER" in texts
    assert "Mai" not in texts
    items = svg_comparable_items(obs["elements"], obs["w"], obs["h"])
    assert items == [
        "MUA 1 MÓN MỚI - TẶNG BEST SELLER",
        "COMBO 3 LY SIGNATURE MAYCHA",
        "Trà Sữa Trân Châu Phô Mai",
        "COMBO 5 LY BEST SELLER",
    ]


def test_optional_max_1_checkbox_group_sets_max_select_1():
    """L-212 (run de0134c1): an optional checkbox group whose rule has a single digit '1'
    (e.g. 'Không bắt buộc, tối đa 1' / 'Optional, max 1') keeps multi_select=True (uncheckable to 0)
    while setting max_select=1 so the choice card blocks picking 2 options."""
    from artemis.agents.flash.svg_choice import _multi
    from artemis.agents.flash.user_choice import infer_group_selection_mode

    assert _multi("checkbox", [{"label": "Không Đá"}, {"label": "Đá Riêng"}], "Không bắt buộc, tối đa 1") == (True, 1)
    assert _multi("radio", [{"label": "M"}, {"label": "L"}], "Chọn 1") == (False, 1)
    assert infer_group_selection_mode("Không bắt buộc, tối đa 1", widget_multi=True) == (True, 1)
    assert infer_group_selection_mode("Pick 1", widget_multi=False) == (False, 1)





# --- L-240: an ad tag read as a small icon before a shop name (run f8fa4fee turn 6) ----------------------------

_F8 = json.loads((FIX / "shops_icon_tag_f8fa4fee.json").read_text(encoding="utf-8"))
_SHOPS = ["KOI THé - TTTM Estella", "Trà sữa MayCha - Nguyễn Duy Tr..", "Trà Hú - Trà Sữa Đậm Hú Hồ.."]


def test_full_width_row_between_store_groups_is_not_a_candidate():
    """The first shop's "QC" tag came out as a letter icon: its name started past the tag zone, the shop got no
    name beside its picture, and the "see all 13 shops" line under the picture became its title."""
    titles = svg_comparable_items(_F8, 1280, 2772)
    assert titles == _SHOPS
    assert not any(t.startswith("Xem tất cả") for t in titles)


def test_a_star_icon_before_the_rating_does_not_take_the_name():
    assert svg_comparable_items(_F8, 1280, 2772)[0] == "KOI THé - TTTM Estella"  # the rating line is below it


def test_a_wide_icon_is_no_tag():
    els = [dict(e) for e in _F8]
    for e in els:
        if e.get("data_icon") == "letter q":
            e["bounds"] = [420, 960, 540, 1010]  # 120 px: a picture-sized icon, not a tag
    assert "KOI THé - TTTM Estella" not in svg_comparable_items(els, 1280, 2772)


def test_real_search_screen_lists_the_three_shops(monkeypatch):
    pytest.importorskip("cv2")
    from artemis.vision.svg_convert import img_to_svg
    from artemis.vision.svg_observation import build_svg_observation

    # another test may have read the same line on a scrolled screen, with one dot less at its cut-off end
    monkeypatch.setattr(img_to_svg, "_LINE_CACHE", [])

    img = (Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
           / "grab_search_shops_icon_tag_f8fa4fee.jpg").read_bytes()
    assert svg_comparable_items(build_svg_observation(img)["elements"], 1280, 2772) == _SHOPS
