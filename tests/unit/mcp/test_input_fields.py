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


def test_input_text_on_a_form_label_goes_to_the_field_right_under_it():
    """Run 1677de7e: input_text aimed at the "Mật khẩu" label line instead of its box."""
    from artemis.vision.input_fields import field_under_label

    label = {"index": 9, "text": "Mật khẩu", "data_kind": "text", "bounds": [28, 470, 160, 505]}
    field = {"index": 17, "text": "Mật khẩu", "data_kind": "input", "editable": True, "bounds": [33, 518, 689, 606]}
    other = {"index": 20, "text": "Ghi chú", "data_kind": "input", "editable": True, "bounds": [33, 900, 689, 990]}
    title = {"index": 2, "text": "Đăng ký", "data_kind": "text", "bounds": [200, 100, 520, 140]}
    assert field_under_label(label, [label, field, other, title], 720) is field
    assert field_under_label(title, [label, field, other, title], 720) is None  # nothing right under it
    assert field_under_label(field, [label, field, other, title], 720) is None  # already a field


def test_password_mask_dots_are_counted_and_other_rows_are_not():
    import numpy as np
    import cv2
    from artemis.vision.input_fields import masked_dots

    img = np.full((120, 600, 3), 255, np.uint8)
    cv2.rectangle(img, (10, 10), (590, 100), (0, 0, 0), 2)
    for i in range(8):
        cv2.circle(img, (40 + i * 22, 55), 6, (0, 0, 0), -1)
    assert masked_dots(img, (10, 10, 590, 100)) == 8
    txt = np.full((120, 600, 3), 255, np.uint8)
    cv2.putText(txt, "Abc12345", (30, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 3)
    assert masked_dots(txt, (10, 10, 590, 100)) == 0


def test_input_text_on_a_label_whose_field_is_under_the_keyboard_is_refused():
    """Run 76afea56: "Mật khẩu" label right above the keyboard, its box hidden; the text went nowhere."""
    from types import SimpleNamespace
    from artemis.mcp.action_executor import McpActionExecutor as ActionExecutor

    ex = object.__new__(ActionExecutor)
    ex.ctx = SimpleNamespace(last_svg_keyboard_top=682,
                             device=SimpleNamespace(device_width=720, device_height=1280))
    label = {"index": 10, "text": "Mật khẩu", "data_kind": "text", "bounds": [28, 467, 160, 507]}
    email = {"index": 9, "text": "test@example.com", "data_kind": "input", "editable": True,
             "bounds": [37, 363, 685, 443]}
    msg = ex._label_field_under_keyboard(label, [email, label])
    assert msg and "hidden under the keyboard" in msg
    ex.ctx.last_svg_keyboard_top = None  # keyboard closed: not refused here
    assert ex._label_field_under_keyboard(label, [email, label]) is None
    ex.ctx.last_svg_keyboard_top = 682
    top = {"index": 8, "text": "Email", "data_kind": "text", "bounds": [29, 310, 112, 345]}
    assert ex._label_field_under_keyboard(top, [top, email, label]) is None  # its field is visible below it


def test_find_input_fields_collects_placeholder_fields_only_for_pale_grey_ink():
    """L-197: pale neutral-grey placeholder text (< 160 contrast) is flagged in placeholders,
    including inside a search box with a search icon; dark typed text is not."""
    import cv2

    img = _page()
    # Field 1: pale grey placeholder inside a search bar with search icon
    img[100:180, 30:690] = 248
    cv2.putText(img, "Search food here", (100, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (135, 135, 135), 2)
    # Field 2: dark typed text inside a search bar with search icon
    img[220:300, 30:690] = 248
    cv2.putText(img, "tra sua maycha", (100, 270), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    # Field 3: pale grey placeholder without icon
    img[340:410, 30:690] = 250
    cv2.putText(img, "VD: Toa A, tang 3", (54, 386), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (117, 117, 117), 2)

    els = [
        _box(1, (30, 100, 690, 180)),
        {"index": 2, "kind": "icon", "icon": "search", "label": "", "bounds": [50, 125, 80, 155]},
        _box(3, (30, 220, 690, 300)),
        {"index": 4, "kind": "icon", "icon": "search", "label": "", "bounds": [50, 245, 80, 275]},
        _box(5, (30, 340, 690, 410), kind="outline"),
    ]
    svg = (
        '<rect data-kind="block" data-i="1" x="30" y="100" width="660" height="80" rx="40"/>'
        '<text x="100" y="150" font-size="28">Search food here</text>'
        '<rect data-kind="block" data-i="3" x="30" y="220" width="660" height="80" rx="40"/>'
        '<text x="100" y="270" font-size="28">tra sua maycha</text>'
        '<rect data-kind="outline" data-i="5" x="30" y="340" width="660" height="70"/>'
        '<text x="54" y="386" font-size="28">VD: Toa A, tang 3</text>'
    )
    placeholders: list[int] = []
    found = find_input_fields(els, svg, img, W, placeholders=placeholders)
    assert found == [1, 3, 5]
    assert placeholders == [1, 5]  # field 3 holds dark typed text -> NOT a placeholder


def test_svg_input_did_not_land_catches_countdown_promo_sheet_and_allows_real_typing():
    """L-213 (run dd5fe8de Turn 9): input_text into an orange promo banner with a ticking countdown
    (14:58 -> 14:34) opens no keyboard, focuses no field, shows no typed text, and keeps the same
    worded page labels -> detected as did_not_land. Real typing (keyboard/focused/text/page change) passes."""
    from artemis.mcp.action_executor import McpActionExecutor

    pre = [
        {"index": 1, "data_kind": "text", "text": "Deal chớp nhoáng giảm thêm 30%"},
        {"index": 2, "data_kind": "block", "text": "14:58"},
        {"index": 6, "data_kind": "text", "text": "Cơm Gà Hoa Biếc - Đường Số 3"},
        {"index": 15, "data_kind": "text", "text": "Phở Lòng Bò & Bún Bò Gia Hân"},
    ]
    post_same_countdown = [
        {"index": 1, "data_kind": "text", "text": "Deal chớp nhoáng giảm thêm 30%"},
        {"index": 2, "data_kind": "block", "text": "14:34"},
        {"index": 6, "data_kind": "text", "text": "Cơm Gà Hoa Biếc - Đường Số 3"},
        {"index": 15, "data_kind": "text", "text": "Phở Lòng Bò & Bún Bò Gia Hân"},
    ]
    assert McpActionExecutor._svg_input_did_not_land(
        "trà sữa maycha", pre_elements=pre, post_elements=post_same_countdown, post_svg_text="<svg/>"
    ) is True
    # Keyboard opened -> valid typing
    assert McpActionExecutor._svg_input_did_not_land(
        "trà sữa maycha",
        pre_elements=pre,
        post_elements=post_same_countdown,
        post_svg_text='<svg><rect data-kind="keyboard"/></svg>',
    ) is False
    # Typed text appeared -> valid typing
    post_typed = post_same_countdown + [
        {"index": 20, "data_kind": "input", "text": "trà sữa maycha", "data_state": "focused"}
    ]
    assert McpActionExecutor._svg_input_did_not_land(
        "trà sữa maycha", pre_elements=pre, post_elements=post_typed, post_svg_text="<svg/>"
    ) is False
    # Navigated to search results (page changed) -> valid typing
    post_results = [
        {"index": 1, "data_kind": "text", "text": "Trà sữa MayCha - Nguyễn Duy Trinh"},
        {"index": 2, "data_kind": "text", "text": "Trà sữa Sunday Basic"},
    ]
    assert McpActionExecutor._svg_input_did_not_land(
        "trà sữa maycha", pre_elements=pre, post_elements=post_results, post_svg_text="<svg/>"
    ) is False


