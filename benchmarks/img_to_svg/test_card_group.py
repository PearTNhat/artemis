"""card_group: thumbnails in a row become cards with their overlay buttons and captions, in reading order."""
import re
import xml.etree.ElementTree as ET

from artemis.vision.svg_convert.card_group import group_cards

W, H = 1280, 2772


def _img(i, x, y, w=330, h=330):
    return (f'<g data-kind="image" data-i="{i}"><rect x="{x}" y="{y}" width="{w}" height="{h}"/>'
            f'<text x="{x + 10}" y="{y + 40}" font-size="32">IMG</text></g>')


def _plus(i, x, y):
    return f'<rect data-kind="block" data-i="{i}" data-icon="add" x="{x}" y="{y}" width="98" height="98" rx="49"/>'


def _txt(i, x, y, s):
    return f'<text data-i="{i}" x="{x}" y="{y}" font-size="40" textLength="{len(s) * 22}">{s}</text>'


def _svg(body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">\n' + "\n".join(body) + "\n</svg>"


def test_row_of_dishes_grouped_in_reading_order():
    body = [_img(3, 793, 1458), _img(1, 50, 1458), _img(2, 421, 1458),
            _plus(6, 1001, 1666), _plus(4, 260, 1666), _plus(5, 629, 1666),
            _txt(9, 793, 1940, "DISH C"), _txt(7, 50, 1940, "DISH A"), _txt(8, 421, 1940, "DISH B")]
    svg = _svg(body)
    out, log = group_cards(svg, W, H)
    ET.fromstring(out)
    assert [c["image"] for c in log] == ["1", "2", "3"]
    assert [c["members"] for c in log] == [["4", "7"], ["5", "8"], ["6", "9"]]
    # only order and nesting change
    strip = [ln for ln in out.splitlines() if ln.strip() not in ('<g data-kind="card">', "</g>")]
    assert sorted(strip) == sorted(svg.splitlines())
    cards = re.findall(r'<g data-kind="card">(.*?)\n</g>', out, re.S)
    assert "DISH B" in cards[1] and 'data-i="5"' in cards[1]


def test_lone_picture_is_not_a_card():
    svg = _svg([_img(1, 50, 400, 600, 400), _txt(2, 50, 860, "Caption")])
    out, log = group_cards(svg, W, H)
    assert log == [] and out == svg


def test_card_without_members_is_left_alone():
    svg = _svg([_img(1, 50, 400), _img(2, 421, 400), _txt(3, 50, 1500, "Far away")])
    out, log = group_cards(svg, W, H)
    assert log == [] and out == svg


def test_tab_bar_labels_under_the_last_card_row_are_not_card_lines():
    """Run ef490a19 (720x1280): the bottom tab bar's labels sat under the last row of product cards and were
    put inside those cards."""
    w, h = 720, 1280
    body = [_img(1, 19, 768, 333, 263), _img(2, 369, 768, 333, 263),
            '<text data-i="3" x="38" y="1073" font-size="27">Khăn choàng len</text>',
            '<text data-i="4" x="40" y="1111" font-size="23">149.000d</text>',
            '<text data-i="5" x="386" y="1072" font-size="27">Túi đeo chéo</text>',
            '<text data-i="6" x="388" y="1112" font-size="23">219.000d</text>',
            '<text data-i="7" x="42" y="1197" font-size="25">Trang chủ</text>',
            '<text data-i="8" x="450" y="1199" font-size="28">Giỏ hàng</text>']
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">\n' + "\n".join(body) + "\n</svg>"
    out, log = group_cards(svg, w, h)
    assert [c["members"] for c in log] == [["3", "4"], ["5", "6"]]


def test_card_is_written_after_the_page_blocks_so_they_do_not_cover_its_text():
    """Run ef490a19: cards were written at their picture's place (first in the SVG); the white background
    blocks written after them hid the names and prices in the drawing."""
    w, h = 720, 1280
    body = [_img(1, 19, 768, 333, 263), _img(2, 369, 768, 333, 263),
            '<rect data-kind="block" x="21" y="1030" width="680" height="113" fill="#fff"/>',
            '<text data-i="3" x="38" y="1073" font-size="27">Khăn choàng len</text>',
            '<text data-i="4" x="386" y="1072" font-size="27">Túi đeo chéo</text>']
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">\n' + "\n".join(body) + "\n</svg>"
    out, _ = group_cards(svg, w, h)
    lines = out.splitlines()
    block = next(i for i, ln in enumerate(lines) if 'data-kind="block"' in ln)
    cards = [i for i, ln in enumerate(lines) if ln.strip() == '<g data-kind="card">']
    assert len(cards) == 2 and all(c > block for c in cards)


def test_inset_thumbnail_still_groups_card_title_at_outer_margin():
    """Run adca94c7 Turn 12: Card 1's photo starts at x=85 while its wrapped 2-line title starts at x=48..53;
    both lines must join Card 1 without pulling anything from Card 2."""
    body = [
        _img(11, 85, 484, 512, 426),
        _plus(12, 462, 780),
        _txt(14, 53, 986, "Tra Sua Tran Chau Pho"),
        _txt(16, 48, 1043, "Mai"),
        _img(10, 683, 427, 597, 483),
        _plus(13, 1100, 780),
        _txt(15, 693, 986, "COMBO 5 LY BEST"),
        _txt(17, 692, 1041, "SELLER"),
    ]
    out, log = group_cards(_svg(body), W, H)
    assert [c["image"] for c in log] == ["11", "10"]
    assert [c["members"] for c in log] == [["12", "14", "16"], ["13", "15", "17"]]

