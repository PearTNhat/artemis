"""Lists read by how their text is set (L-303): screens of 2026-12-24 from four apps, scrolled on a phone."""

import json
from pathlib import Path

import pytest

from artemis.agents.flash.list_cards import text_cards
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.svg_choice import ListRow, list_rows
from artemis.agents.flash.list_memory import ListMemory

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
LISTS = json.loads((FIXTURES / "svg_choice" / "lists_2026_12_24.json").read_text())
W, H = 1280, 2772


class _Runner(FlashRunner):
    def __init__(self):
        self.user_choice_enabled = True
        self._list_memory = None

    def _screen_size(self, _elements):
        return W, H


def _card(name):
    r = _Runner()
    for n, screen in enumerate(LISTS[name]):
        r._see_list(screen["elements"], 1 if n else 0, place=tuple(screen["place"]))
    return r._complete_pick_options([{"label": label} for label in r._list_labels()])


def _starts(options, names):
    assert [o["label"][: len(n)] for o, n in zip(options, names)] == names and len(options) == len(names), [o["label"] for o in options]


def test_shops_are_listed_without_the_dishes_shown_under_them():
    """Also the first shop, alone on its screen: how a shop's name looks is only known from the second screen."""
    options = _card("shops_with_dish_strips")
    _starts(options, ["Chè Cô Nga", "Ăn Vặt 1977", "Bánh tráng trộn Nhai Nhai", "Bánh tráng coc 39", "Cá Viên Chiên Đại Lộc"])
    assert "4.7 (307)" in options[0]["detail"] and "46 phút" in options[0]["detail"]


def test_shops_that_come_one_to_a_screen_are_listed_too():
    """No screen shows two names to compare: the lone names of two screens are compared."""
    _starts(_card("one_shop_per_screen"), ["Cá Viên Chiên Đại Lộc", "HTV Quán Tokbokki", "Ăn vặt & cá viên", "BÁNH TRÁNG TRỘN BÉ ÚT"])


def test_a_dish_that_reads_as_bold_as_a_shop_is_still_a_dish():
    """The rating of a shop stands under its name, the price of a dish over it."""
    _starts(_card("shops_whose_dishes_read_bold"), [
        "BÁNH TRÁNG TRỘN BÉ ÚT", "CHÂN CON GÀ", "Trái Cây Cắt", "Bánh Cuốn - Bánh Hỏi", "Bánh Tráng Trộn - Cuốn"])


@pytest.mark.parametrize("n,titles", [(2, []), (4, ["Bánh Cuốn - Bánh", "Bánh Tráng Trộn "])])
def test_a_screen_of_shops_opened_in_the_middle_of_the_list(n, titles):
    screen = LISTS["shops_whose_dishes_read_bold"][n]
    assert [c.title[:16] for c in text_cards(screen["elements"], W, H).cards] == titles


def test_a_list_opened_at_the_dishes_of_a_shop_that_scrolled_away():
    """The first thing on screen is a strip of dishes; the last shop has a flat logo, read as a coloured block."""
    _starts(_card("shops_opened_at_a_strip"), ["Mì trộn Indomie", "MINISTOP"])


def test_one_lone_name_seen_twice_is_no_list():
    screen = LISTS["one_shop_per_screen"][0]
    r = _Runner()
    for step in (0, 1):
        r._see_list(screen["elements"], step, place=(0, 0.0))
    assert r._list_memory.style is None and r._list_labels() == []


def test_a_menu_with_two_layouts_gives_each_dish_once_with_its_whole_name():
    options = _card("shop_menu")
    _starts(options, [
        "Cá Thu", "Combo Thập Cẩm Sốt Tuỳ Chọn", "Combo Thập Cẩm Sốt Bắp Bơ Tỏi", "Combo Thập Cẩm Chiên Thường - L", "Mì Trộn Indomie",
        "Cá Viên Chiên - 8 Viên", "Màn Thầu Chiên Chấm Sữa - 3 Bánh", "Trứng Cút Chiên - 5 Trứng", "Đậu Hủ Phô Mai - 3 Viên",
        "Combo Thập Cẩm Chiên Thường NHỎ", "Combo Thập Cẩm Chiên Sốt"])
    assert options[4]["detail"] == "28.000"


def test_products_are_named_by_their_title_not_by_tags_or_words_on_the_photo():
    options = _card("product_grid")
    assert len(options) == 8, [o["label"] for o in options]
    assert not any(tag in o["label"] for o in options for tag in ("Yêu", "Xử", "Mall", "PHOẢ"))
    assert options[2]["label"].startswith("Son Dưỡng môi Omi Menturm Nhật Bản")
    assert options[2]["detail"].startswith("26.250")


def test_a_name_read_in_two_pieces_is_one_product():
    """The reader joined the first line, after a tag, with the end of the second one and left its first word alone."""
    labels = [o["label"] for o in _card("product_grid_wrapped")]
    assert len(labels) == 12, labels
    assert sum("Air31" in x for x in labels) == 1 and sum("HOCO" in x for x in labels) == 1
    assert "Air31" not in labels


def test_a_price_above_the_name_and_a_brand_between_them():
    _starts(_card("products_price_first"), ["Tai Nghe Baseus Encok", "Tai Nghe Apple EarPods"])


def test_a_name_that_starts_after_two_tags_and_wraps():
    labels = [o["label"] for o in _card("products_tagged")]
    assert any(x.startswith("Tai Nghe Bluetooth Không Dây Pro") for x in labels)
    assert not any("Laz" in x for x in labels)


def _line(text, x, y, line_h=40, ink="#222222", right=600):
    return {"text": text, "data_kind": "text", "bounds": [x, y, right, y + line_h], "ink": ink, "paper": "#ffffff", "line_h": line_h}


def test_a_second_line_that_starts_with_a_number_belongs_to_the_name():
    els = [line for y in (500, 900, 1300) for line in (
        _line(f"Wireless earphones {y}", 50, y), _line("6.0 LED display thirty hours", 50, y + 48),
        _line("50.000", 50, y + 100, ink="#ee4422", right=200))]
    cards = text_cards(els, W, H).cards
    assert [c.title for c in cards] == [f"Wireless earphones {y} 6.0 LED display thirty hours" for y in (500, 900, 1300)]


def test_a_form_is_never_read_as_a_list():
    els = [e for e in LISTS["shop_menu"][3]["elements"]]
    boxes = [{"index": 900 + n, "text": "", "data_kind": "radio", "bounds": [40, 900 + 90 * n, 90, 950 + 90 * n]} for n in range(2)]
    assert text_cards(els, W, H).cards and not text_cards(els + boxes, W, H).cards


def test_words_with_no_price_or_rating_make_no_list():
    plain = [{**e, "text": "Cài đặt chung"} if any(c.isdigit() for c in e.get("text") or "") else e
             for e in LISTS["shop_menu"][3]["elements"]]
    assert not text_cards(plain, W, H).cards


def _fold(s):
    return str(s or "").lower()


def _row(title, top, bottom, x=50, lines=("10.000",)):
    return ListRow(title, lines, spot=(x, top, bottom))


def test_one_card_read_differently_on_two_screens_is_one_item():
    m = ListMemory()
    m.add_screen([_row("Combo Thap", 2600, 2650), _row("Mi tron", 2600, 2650, 700)], _fold, (0, 0.0), (W, H))
    m.add_screen([_row("Combo Thap Cam Chien Lon", 1600, 1700), _row("Mi tr0n", 1600, 1650, 700)], _fold, (0, 1000.0), (W, H))
    assert m.labels() == ["Combo Thap Cam Chien Lon", "Mi tron"]
    assert m.current_label("Combo Thap") == "Combo Thap Cam Chien Lon"


def test_the_place_proves_nothing_across_a_jump_of_unknown_length():
    m = ListMemory()
    m.add_screen([_row("Pho bo", 1600, 1650), _row("Bun cha", 1900, 1950)], _fold, (0, 0.0), (W, H))
    m.add_screen([_row("Com tam", 1600, 1650), _row("Mi quang", 1900, 1950)], _fold, (1, 0.0), (W, H))
    assert m.labels() == ["Pho bo", "Bun cha", "Com tam", "Mi quang"]


def test_a_page_header_that_stays_is_not_taken_for_a_page_that_stood_still():
    """Six rows of a tall header stay, the list under it moves by a length nobody can tell: unknown, not zero."""
    from PIL import Image, ImageDraw

    from artemis.agents.flash.scroll_picture import page_move

    def screen(seed, rows):
        import random
        rnd, im = random.Random(seed), Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(im)
        for y in range(420, 960, 60):
            d.rectangle([60, y, 900, y + 20], fill="black")
        for y in range(1040, 2700, 40):
            d.rectangle([rnd.randint(40, 500), y + rnd.randint(0, 15), rnd.randint(520, 1200), y + 25], fill="black")
        head = [{"text": f"Header line {n}", "bounds": [60, y, 900, y + 40], "data_kind": "text"} for n, y in enumerate(range(420, 960, 90))]
        return im, head + [{"text": t, "bounds": [60, 1100 + 200 * n, 700, 1150 + 200 * n], "data_kind": "text"} for n, t in enumerate(rows)]

    a, a_els = screen(1, ["Alpha house", "Bravo corner", "Charlie place"])
    b, b_els = screen(2, ["Delta garden", "Echo market", "Foxtrot plaza"])
    assert page_move(a_els, b_els, a, b, H, "down") is None


def test_real_product_grid_from_the_picture():
    pytest.importorskip("cv2")
    from artemis.vision.svg_observation import build_svg_observation

    obs = build_svg_observation((FIXTURES / "svg_regression" / "shopee_product_grid.jpg").read_bytes())
    rows = list_rows(obs["elements"], obs["w"], obs["h"])
    assert len(rows) == 4 and all("Omi" in r.title and any(ch.isdigit() for ch in r.lines[0] + r.lines[-1]) for r in rows), rows
