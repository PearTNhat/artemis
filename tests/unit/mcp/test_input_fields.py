"""L-145: text input fields (not typed into yet) found from the SVG + screenshot, no UI tree."""
import numpy as np

from artemis.vision.input_fields import find_input_fields, mark_input_kind

W = 720


def _page():
    return np.full((1280, W, 3), 255, np.uint8)


def _box(i, bounds, kind="block", state=None):
    return {"index": i, "kind": kind, "label": "", "bounds": list(bounds), "state": state}


def test_search_bar_with_a_search_icon_is_an_input():
    img = _page()
    img[100:180, 30:690] = 240  # light grey bar
    els = [_box(1, (30, 100, 690, 180)), {"index": 2, "kind": "icon", "icon": "search", "label": "",
                                          "bounds": [50, 125, 80, 155]}]
    svg = '<rect data-kind="block" data-i="1" x="30" y="100" width="660" height="80" rx="40"/>' \
          '<text x="100" y="150" font-size="28">Search contacts</text>'
    assert find_input_fields(els, svg, img, W) == [1]


def test_pale_hint_at_the_left_padding_is_an_input():
    img = _page()
    img[100:170, 30:690] = 250
    img[120:150, 54:300] = 117  # placeholder grey ink (#757575)
    els = [_box(1, (30, 100, 690, 170), kind="outline")]
    svg = '<rect data-kind="outline" data-i="1" x="30" y="100" width="660" height="70"/>' \
          '<text x="54" y="146" font-size="28">Tìm sản phẩm..</text>'
    assert find_input_fields(els, svg, img, W) == [1]


def test_coloured_button_and_centred_label_are_not_inputs():
    img = _page()
    img[300:380, 30:690] = (40, 160, 40)  # green CTA
    img[500:580, 30:690] = 245
    img[520:550, 280:440] = 117
    els = [_box(1, (30, 300, 690, 380)), _box(2, (30, 500, 690, 580))]
    svg = '<rect data-kind="block" data-i="1" x="30" y="300" width="660" height="80"/>' \
          '<text x="60" y="350" font-size="28">Update</text>' \
          '<rect data-kind="block" data-i="2" x="30" y="500" width="660" height="80"/>' \
          '<text x="280" y="545" font-size="28">Continue</text>'
    assert find_input_fields(els, svg, img, W) == []


def test_two_line_row_is_not_an_input():
    img = _page()
    img[100:200, 30:690] = 245
    img[115:135, 54:200] = 117
    els = [_box(1, (30, 100, 690, 200))]
    svg = '<rect data-kind="block" data-i="1" x="30" y="100" width="660" height="100"/>' \
          '<text x="54" y="135" font-size="24">Wi-Fi</text><text x="54" y="180" font-size="20">Connected</text>'
    assert find_input_fields(els, svg, img, W) == []


def test_mark_input_kind_keeps_the_label():
    out = mark_input_kind('<rect data-kind="block" data-i="4" data-label="Search" x="1"/>', 4)
    assert 'data-kind="input"' in out and 'data-label="Search"' in out


def test_empty_box_under_a_form_label_is_a_field_and_a_placeholder_box_is_not():
    from artemis.vision.input_fields import empty_field_boxes

    els = [{"index": 1, "kind": "text", "label": "Email", "bounds": [29, 311, 111, 345]}]
    svg = ('<rect class="w2" data-kind="block" x="33" y="359" width="656" height="88" rx="17"/>'
           '<rect class="w2" data-kind="block" x="33" y="700" width="656" height="88" rx="17"/>')  # no label: skeleton
    assert empty_field_boxes(svg, els, None, W) == [((33, 359, 689, 447), "Email", True)]


def test_underline_with_a_hint_above_is_a_field_and_a_faint_full_width_divider_is_not():
    from artemis.vision.input_fields import underline_fields

    img = _page()
    img[756:760, 33:607] = 150  # darker neutral underline, page margins on both sides
    img[1000:1002, 0:W] = 220  # faint list divider edge to edge
    els = [{"index": 3, "kind": "text", "label": "Nhập họ tên", "bounds": [38, 700, 215, 736]}]
    out = underline_fields([(33, 756, 607, 760), (0, 1000, W, 1002)], els, img, W)
    assert [(o[2]) for o in out] == [3]
