"""L-084: a tap whose description names another listed element; keyboard / scroll notices."""

from __future__ import annotations

from unittest.mock import MagicMock

from artemis.agents.flash.runner import FlashRunner

_LIST = [
    {"index": 3, "text": "Food"},
    {"index": 4, "text": "Car"},
    {"index": 8, "text": "", "is_icon": True},
    {"index": 10, "text": "", "hint": "Company"},
    {"index": 20, "text": "q", "is_keyboard": True},
]


def _runner() -> FlashRunner:
    return FlashRunner.__new__(FlashRunner)


def test_description_naming_another_element_is_refused_once():
    r = _runner()
    args = {"target": 4, "target_description": "Food"}
    note = r._mis_aimed_tap("click", args, _LIST, None)
    assert note and "[4] is 'Car'" in note and "'Food' is [3]" in note
    assert r._mis_aimed_tap("click", args, _LIST, None) is None  # insisted: let it through


def test_matching_description_unlabeled_target_and_unknown_name_pass():
    # A fixed screen with no keyboard: nothing may be hidden, so no unseen-target check.
    r = _runner()
    _LIST_NO_KB = [el for el in _LIST if not el.get("is_keyboard")]
    assert r._mis_aimed_tap("click", {"target": 3, "target_description": "Food tab"}, _LIST_NO_KB, None) is None
    # Unknown icon purpose (not matching another listed label) is left alone.
    assert r._mis_aimed_tap("click", {"target": 8, "target_description": "Camera icon"}, _LIST_NO_KB, None) is None
    # Unlabeled control whose description names ANOTHER listed element ("Food" [3]) IS refused once.
    food_note = r._mis_aimed_tap("click", {"target": 8, "target_description": "Food icon"}, _LIST_NO_KB, None)
    assert food_note and "'Food' is [3]" in food_note
    # Names nothing in the list (app language may differ): not judged.
    assert r._mis_aimed_tap("click", {"target": 10, "target_description": "Phone input field"}, _LIST_NO_KB, None) is None
    # Keyboard keys never count as the intended element.
    note = r._mis_aimed_tap("click", {"target": 4, "target_description": "q key"}, _LIST, None)
    assert note is None or "is [20]" not in note  # a keyboard key is never offered as the target


def test_input_text_with_wrong_field_named_is_refused():
    r = _runner()
    lst = [{"index": 1, "text": "", "hint": "Phone"}, {"index": 2, "text": "", "hint": "Company"}]
    note = r._mis_aimed_tap("input_text", {"target": 2, "target_description": "Phone field"}, lst, None)
    assert note and "'Phone' is [1]" in note


def _tail_texts(runner, elements):
    ledger = MagicMock()
    ledger.elapsed_label.return_value = "T+00:05"
    tail = runner._build_tail(ledger, 3, None, '[1] "OK" 0,0,10,10', elements=elements)
    return [b["text"] for b in tail.content if b.get("type") == "text"]


def test_keyboard_notice_only_while_keyboard_open():
    r = _runner()
    assert any("Keyboard open" in t for t in _tail_texts(r, _LIST))
    assert not any("Keyboard open" in t for t in _tail_texts(r, _LIST[:2]))


def test_scroll_streak_notice_after_three_swipes():
    r = _runner()
    r._scroll_streak = 2
    assert not any("scrolled" in t for t in _tail_texts(r, _LIST[:2]))
    r._scroll_streak = 3
    texts = _tail_texts(r, _LIST[:2])
    assert any("You have scrolled 3 times in a row" in t and "kind='stuck'" in t for t in texts)


from types import SimpleNamespace  # noqa: E402

_FORM = [
    {"index": 8, "text": "", "is_icon": True, "bounds": [107, 175, 346, 243]},
    {"index": 10, "text": "", "nearby_label": "Company", "editable": True, "bounds": [96, 607, 624, 682]},
    {"index": 13, "text": "Name", "is_ocr": True, "bounds": [122, 955, 217, 995]},
    {"index": 14, "text": "Save", "bounds": [505, 91, 567, 132]},
    {"index": 30, "text": "q", "is_keyboard": True},
]


def _form_runner(scrollable=True):
    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=720))
    return r, SimpleNamespace(screen_scrollable=scrollable)


def test_unseen_target_on_labeled_field_is_refused_once():
    r, st = _form_runner()
    # L-194: input_text into a text box describes the box's role (often in English on a Vietnamese screen),
    # so words_not_on_screen is skipped for input_text on editable fields; click stays refused once.
    args = {"target": 10, "target_description": "Phone field"}
    assert r._mis_aimed_tap("input_text", args, _FORM, st) is None
    note = r._mis_aimed_tap("click", args, _FORM, st)
    assert note and "[10] is 'Company'" in note and "press_key BACK" in note
    assert r._mis_aimed_tap("click", args, _FORM, st) is None


def test_unseen_target_on_wide_unlabeled_control_is_refused():
    r, st = _form_runner()
    note = r._mis_aimed_tap("click", {"target": 8, "target_description": "Phone field"}, _FORM, st)
    assert note and "unlabeled control" in note


def test_matching_or_visible_targets_pass():
    r, st = _form_runner()
    assert r._mis_aimed_tap("input_text", {"target": 13, "target_description": "Name field"}, _FORM, st) is None
    assert r._mis_aimed_tap("click", {"target": 14, "target_description": "Save button"}, _FORM, st) is None
    assert r._mis_aimed_tap("click", {"target": 10, "target_description": "Company input field"}, _FORM, st) is None


def test_no_check_on_a_fixed_screen_without_keyboard():
    r, st = _form_runner(scrollable=False)
    no_kb = [el for el in _FORM if not el.get("is_keyboard")]
    assert r._mis_aimed_tap("input_text", {"target": 10, "target_description": "Phone field"}, no_kb, st) is None


def test_filled_input_is_named_by_its_hint_not_its_value():
    """Run 14f76ca1: a field holding "0912000333" is still the phone field."""
    r, st = _form_runner()
    form = [
        {"index": 1, "text": "0912000333", "hint": "Phone", "editable": True, "bounds": [96, 300, 624, 380]},
        {"index": 3, "text": "", "nearby_label": "Company", "editable": True, "bounds": [96, 607, 624, 682]},
        {"index": 30, "text": "q", "is_keyboard": True},
    ]
    assert r._mis_aimed_tap("input_text", {"target": 1, "target_description": "Phone number input field"}, form, st) is None
    note = r._mis_aimed_tap("input_text", {"target": 3, "target_description": "Phone number input field"}, form, st)
    assert note is None or "'Phone'" not in note  # [3] is Company; the phone field [1] is on screen, so no "unseen" claim


def test_resource_id_words_count_as_a_name():
    r, st = _form_runner()
    form = [{"index": 2, "text": "", "resource_id": "com.app:id/phone_input", "editable": True, "bounds": [96, 300, 624, 380]},
            {"index": 30, "text": "q", "is_keyboard": True}]
    assert r._mis_aimed_tap("input_text", {"target": 2, "target_description": "phone field"}, form, st) is None


def test_loop_guard_keys_click_sequence_targets():
    """Reviewer 2026-12-02: targets=[...] were not part of the key, so two
    different index sequences on one screen counted as the same action."""
    from artemis.agents.flash.loop_guard import action_key

    a = action_key("click_sequence", {"targets": [9, 17, 17]})
    b = action_key("click_sequence", {"targets": [17]})
    assert a != b and "t:9,17,17" in a


def test_search_bar_placeholder_not_refused_as_unseen_target():
    """Trace cff3f998 turns 3 & 5: structural input_text check without word regex."""
    r, st = _form_runner(scrollable=True)
    # Turn 3: non-editable search entry with keyboard closed -> left to the executor,
    # which taps it and types only if an input field takes focus (L-093).
    home_list = [
        {"index": 5, "text": "What shall we deliver?", "bounds": [162, 149, 588, 176]},
        {"index": 8, "text": "Delivery", "bounds": [197, 362, 337, 399]},
    ]
    note_t3 = r._mis_aimed_tap(
        "input_text",
        {"target": 5, "text": "trà sữa", "target_description": "search bar for food items"},
        home_list,
        st,
    )
    assert note_t3 is None
    # Turn 5: open keyboard + OCR header (no EditText node in XML) -> passes cleanly without refusal.
    search_list = [
        {"index": 4, "text": "trà sữa", "bounds": [121, 269, 237, 292]},
        {"index": 19, "text": "Tìm kiếm", "is_keyboard": True},
        {"index": 20, "text": "Would you like to eat something?", "is_ocr": True, "bounds": [253, 81, 807, 103]},
    ]
    assert (
        r._mis_aimed_tap(
            "input_text",
            {"target": 20, "text": "trà sữa", "target_description": "search bar for food items"},
            search_list,
            st,
        )
        is None
    )
    # Focused XML input field while keyboard is open also passes cleanly.
    focused_list = [
        {"index": 20, "text": "Would you like to eat something?", "editable": True, "focused": True},
        {"index": 19, "text": "Tìm kiếm", "is_keyboard": True},
    ]
    assert (
        r._mis_aimed_tap(
            "input_text",
            {"target": 20, "text": "trà sữa", "target_description": "search bar for food items"},
            focused_list,
            st,
        )
        is None
    )
    # Safety: if a dedicated Search element IS elsewhere on screen and target isn't editable, still caught.
    ambiguous = [
        {"index": 2, "text": "Search", "bounds": [800, 80, 950, 120]},
        {"index": 8, "text": "Delivery", "bounds": [197, 362, 337, 399]},
    ]
    note = r._mis_aimed_tap(
        "click",
        {"target": 8, "target_description": "search bar for food"},
        ambiguous,
        st,
    )
    assert note is not None and "'Search' is [2]" in note


def test_unlabeled_small_button_checks_named_element_first_and_allows_real_icons():
    """Trace cff3f998 turn 13: [18] small unlabeled button cannot steal 'Review address' when [45] is listed."""
    r, st = _form_runner(scrollable=True)
    basket_list = [
        {"index": 18, "text": "", "is_icon": True, "bounds": [40, 68, 142, 115]},
        {"index": 45, "text": "Review address", "is_ocr": True, "bounds": [300, 910, 700, 960]},
    ]
    # Calling [18] "Review address button" is caught by `best` and redirected to [45].
    note = r._mis_aimed_tap("click", {"target": 18, "target_description": "Review address button"}, basket_list, st)
    assert note is not None and "unlabeled control" in note and "'Review address' is [45]" in note
    # Calling [18] "back arrow" has no competing named element -> small-icon exemption still passes.
    assert r._mis_aimed_tap("click", {"target": 18, "target_description": "back arrow"}, basket_list, st) is None


def test_trace_9420ce72_same_row_radio_passes_off_row_radio_blocked_and_spaceless_ocr_passes():
    """Trace 9420ce72 turns 13, 17, 23: same-row radio & spaceless OCR pass; wrong-row radio stays blocked."""
    r, st = _form_runner(scrollable=True)
    # Turn 13: [23] unlabeled radio shares vertical row with [9] "Đá vừa" -> allowed.
    t13_list = [
        {"index": 9, "text": "Đá vừa", "bounds": [172, 569, 306, 597]},
        {"index": 23, "text": "", "is_icon": True, "bounds": [30, 555, 152, 606]},
    ]
    assert r._mis_aimed_tap("click", {"target": 23, "target_description": "Đá vừa radio button"}, t13_list, st) is None

    # Turn 23: [14] radio is on "Meet at lobby" row (707..764), NOT "Hand it to me" [8] (647..674) -> blocked once.
    t23_list = [
        {"index": 8, "text": "Hand it to me", "bounds": [233, 647, 496, 674]},
        {"index": 9, "text": "Meet at lobby", "bounds": [81, 722, 807, 749]},
        {"index": 14, "text": "", "is_icon": True, "bounds": [807, 707, 928, 764]},
    ]
    note_t23 = r._mis_aimed_tap("click", {"target": 14, "target_description": "Radio button for Hand it to me"}, t23_list, st)
    assert note_t23 is not None and "'Hand it to me' is [8]" in note_t23

    # Turn 17: [28] ocr "Reviewaddress" matches "Review address button" ignoring spaces.
    t17_list = [{"index": 28, "text": "Reviewaddress", "is_ocr": True, "bounds": [343, 912, 656, 931]}]
    assert r._mis_aimed_tap("click", {"target": 28, "target_description": "Review address button"}, t17_list, st) is None


def test_input_text_on_a_text_search_entry_is_left_to_the_executor():
    """db7586c2 turn 3: "search bar" sent to the TextView 'What shall we deliver?'
    with the keyboard closed was refused, then the executor refused it too. The
    executor now taps such an entry and types only if a field takes focus (L-093),
    so the wording check stays off for non-fields; input fields keep it."""
    r, st = _form_runner(scrollable=True)
    home = [
        {"index": 1, "text": "What shall we deliver?", "class": "android.widget.TextView", "bounds": [207, 413, 753, 488]},
        {"index": 8, "text": "Delivery", "class": "android.widget.TextView", "bounds": [197, 362, 337, 399]},
    ]
    args = {"target": 1, "text": "trà sữa", "target_description": "search bar"}
    assert r._mis_aimed_tap("input_text", args, home, st) is None
    # L-194: input_text into an EditText with a role description also passes; click with unseen wording stays refused.
    field = [dict(home[0], **{"class": "android.widget.EditText"}), home[1]]
    assert r._mis_aimed_tap("input_text", args, field, st) is None
    note = r._mis_aimed_tap("click", {"target": 1, "target_description": "search bar"}, home, st)
    assert note is not None and "nothing on this screen is called that" in note


def test_input_text_on_editable_box_with_english_description_passes_while_click_refused():
    """Run 06fb4b07 step 11 (L-194): English role description for input_text on a Vietnamese search box."""
    r, st = _topping_runner(scrollable=True)
    screen = [
        {
            "index": 7,
            "text": "Bạn có muốn ăn gì không?",
            "editable": True,
            "data_kind": "input",
            "bounds": [40, 200, 1240, 320],
        },
        {
            "index": 8,
            "text": "Giao đồ ăn",
            "data_kind": "block",
            "bounds": [40, 400, 600, 520],
        },
    ]
    assert (
        r._mis_aimed_tap(
            "input_text",
            {"target": 7, "text": "trà sữa maycha", "target_description": "search box for food"},
            screen,
            st,
        )
        is None
    )
    # Same English description on a normal button with click is still refused once.
    note = r._mis_aimed_tap(
        "click",
        {"target": 8, "target_description": "search box for food"},
        screen,
        st,
    )
    assert note is not None and "nothing on this screen is called that" in note


def test_mis_aimed_tap_flags_different_column_and_floating_overlay():
    r, st = _form_runner(scrollable=True)
    menu = [
        {"index": 30, "text": "GrabMore", "is_ocr": True, "bounds": [337, 891, 459, 947]},
        {"index": 31, "text": "", "is_icon": True, "bounds": [837, 891, 959, 947]},
        {"index": 33, "text": "Trà Lựu Đỏ Thạch Dừa", "is_ocr": True, "bounds": [42, 963, 413, 979]},
    ]
    note_30 = r._mis_aimed_tap(
        "click", {"target": 30, "target_description": "Add button for Trà Lựu Đỏ Thạch Dừa"}, menu, st
    )
    assert note_30 is not None and "covering part of [33]" in note_30
    note_31 = r._mis_aimed_tap(
        "click", {"target": 31, "target_description": "Add button for Trà Lựu Đỏ Thạch Dừa"}, menu, st
    )
    assert note_31 is not None and "different column/card" in note_31 and "direction='down'" in note_31
    # Second try still passes so the model is never trapped.
    assert r._mis_aimed_tap(
        "click", {"target": 31, "target_description": "Add button for Trà Lựu Đỏ Thạch Dừa"}, menu, st
    ) is None


def test_mis_aimed_tap_never_redirects_to_input_field_and_allows_card_add_button():
    """b95ea0d0 Turns 15-16: unlabeled '+' inside card [12] matches name before price, not search box [3]."""
    r, st = _form_runner(scrollable=True)
    search_screen = [
        {"index": 3, "text": "Trà Sữa Kem Trứng Khè M", "class": "android.widget.EditText", "hint": "search", "bounds": [137, 129, 847, 181]},
        {"index": 12, "text": "Trà Sữa Kem Trứng Khè M, 33.000", "class": "android.view.ViewGroup", "bounds": [40, 204, 959, 349]},
        {"index": 21, "text": "", "is_icon": True, "bounds": [857, 287, 979, 344]},
        {"index": 28, "text": "", "is_icon": True, "bounds": [857, 459, 979, 516]},
        {"index": 14, "text": "Trà Sữa Kem Trứng Khè L, 39.000", "class": "android.view.ViewGroup", "bounds": [40, 368, 959, 520]},
    ]
    # [21] sits inside card [12] and matches 'Trà Sữa Kem Trứng Khè M' -> must pass immediately.
    assert r._mis_aimed_tap(
        "click", {"target": 21, "target_description": "plus button for Trà Sữa Kem Trứng Khè M"}, search_screen, st
    ) is None
    # Tapping wrong card [28] redirects to card [12] ('Trà Sữa Kem Trứng Khè M, 33.000'), NEVER search box [3].
    note = r._mis_aimed_tap(
        "click", {"target": 28, "target_description": "plus button for Trà Sữa Kem Trứng Khè M"}, search_screen, st
    )
    assert note is not None and "[12]" in note and "[3]" not in note


# L-102: run 41350249 turn 9 — the box of the "Pudding Trứng Sữa" row was tapped as
# "Trân Châu Phô Mai", whose words all appear in other labels on screen.
_TOPPINGS = [
    {"index": 9, "text": "Sợi Pha Lê", "bounds": [220, 878, 479, 956]},
    {"index": 10, "text": "+7.000", "bounds": [1033, 881, 1202, 953]},
    {"index": 13, "text": "Trân Châu Trắng", "bounds": [220, 1164, 627, 1242]},
    {"index": 15, "text": "Pudding Trứng Sữa", "bounds": [220, 1308, 690, 1386]},
    {"index": 16, "text": "+7.000", "bounds": [1033, 1308, 1202, 1383]},
    {"index": 33, "text": "Phô Mai Tươi", "bounds": [220, 2594, 538, 2672]},
    {"index": 41, "text": "", "bounds": [39, 840, 195, 981]},
    {"index": 44, "text": "", "bounds": [39, 1269, 195, 1411]},
]


def _topping_runner(scrollable=True):
    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    return r, SimpleNamespace(screen_scrollable=scrollable)


def test_unlabeled_box_whose_row_names_another_option_is_refused_once():
    r, st = _topping_runner()
    args = {"target": 44, "target_description": "Trân Châu Phô Mai"}
    note = r._mis_aimed_tap("click", args, _TOPPINGS, st)
    assert note and "row 'Pudding Trứng Sữa'" in note and "scroll" in note
    assert r._mis_aimed_tap("click", args, _TOPPINGS, st) is None  # insisted


def test_unlabeled_box_matching_its_row_label_passes():
    r, st = _topping_runner()
    assert r._mis_aimed_tap("click", {"target": 41, "target_description": "Sợi Pha Lê checkbox"}, _TOPPINGS, st) is None
    assert r._mis_aimed_tap("click", {"target": 44, "target_description": "Pudding"}, _TOPPINGS, st) is None


def test_generic_description_is_not_judged_by_row():
    r, st = _topping_runner(scrollable=False)
    assert r._mis_aimed_tap("click", {"target": 44, "target_description": "checkbox"}, _TOPPINGS, st) is None


def test_control_described_by_purpose_is_not_judged_by_row():
    r, st = _topping_runner()
    assert r._mis_aimed_tap("click", {"target": 44, "target_description": "Add button"}, _TOPPINGS, st) is None


def test_user_pick_missing_from_screen_is_refused_on_another_row():
    r, st = _topping_runner()
    r._pending_form_selections = [{"label": "Cheese Ball", "group": "Chọn topping"}]
    note = r._mis_aimed_tap("click", {"target": 44, "target_description": "Cheese Ball"}, _TOPPINGS, st)
    assert note and "row 'Pudding Trứng Sữa'" in note


def test_small_svg_icon_label_is_not_refused_by_unseen_target_tap():
    """L-169: small SVG icons like '(add icon)' are described by purpose (e.g. Vietnamese)."""
    r, st = _topping_runner(scrollable=True)
    listed = [
        {"index": 38, "text": "Được yêu thích", "bounds": [722, 2185, 1017, 2254]},
        {"index": 42, "text": "(add icon)", "bounds": [1102, 2564, 1202, 2665]},
        {"index": 43, "text": "(add icon)", "bounds": [200, 2564, 900, 2665]},  # wide (>=20% screen)
    ]
    # Small icon (<20% width) described in Vietnamese passes without false positive.
    assert (
        r._mis_aimed_tap("click", {"target": 42, "target_description": "nút thêm món vào giỏ hàng"}, listed, st)
        is None
    )
    # Wide element with mismatched unseen description is still refused once.
    note = r._mis_aimed_tap("click", {"target": 43, "target_description": "nút thêm món vào giỏ hàng"}, listed, st)
    assert note and "(add icon)" in note


def test_icon_tile_with_caption_under_it_is_not_refused():
    """Run acd1d347: the home grid draws a picture [8] with its name "Đồ ăn" [10] under it. Tapping the
    picture by that name was refused as an unlabeled control; picture and caption are one tile."""
    r = _runner()
    grid = [
        {"index": 8, "text": "", "data_kind": "image", "bounds": [85, 427, 228, 569]},
        {"index": 9, "text": "", "data_kind": "image", "bounds": [341, 427, 484, 569]},
        {"index": 10, "text": "Đồ ăn", "bounds": [82, 585, 190, 628]},
        {"index": 11, "text": "Xe máy", "bounds": [347, 588, 470, 632]},
    ]
    assert r._mis_aimed_tap("click", {"target": 8, "target_description": "Đồ ăn"}, grid, None) is None
    # the NEXT tile's caption still counts as a mis-aim: [9] is over "Xe máy", not "Đồ ăn"
    note = r._mis_aimed_tap("click", {"target": 9, "target_description": "Đồ ăn"}, grid, None)
    assert note and "'Đồ ăn' is [10]" in note


def test_unlabeled_top_bar_icon_is_not_named_by_the_title_beside_it():
    """A back arrow with the screen title on the same row: the title is not the arrow's name."""
    from types import SimpleNamespace

    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400))
    bar = [
        {"index": 1, "text": "", "data_kind": "icon", "bounds": [20, 90, 110, 170]},
        {"index": 2, "text": "Đồ ăn", "bounds": [140, 100, 400, 160]},
        {"index": 5, "text": "", "data_kind": "icon", "bounds": [960, 900, 1040, 980]},
        {"index": 6, "text": "Trà Sữa Maycha", "bounds": [40, 910, 600, 970]},
    ]
    note = r._mis_aimed_tap("click", {"target": 1, "target_description": "Đồ ăn"}, bar, None)
    assert note and "'Đồ ăn' is [2]" in note
    # a list row keeps working: "+" button named by its item on the same row
    assert r._mis_aimed_tap("click", {"target": 5, "target_description": "Trà Sữa Maycha"}, bar, None) is None


def test_card_corner_add_icon_above_own_title_is_not_refused_but_other_card_icon_is():
    """L-210 (run adca94c7 Turn 17): tapping the '+' icon at the bottom-right corner of a grid card's photo
    ([13] '(add icon)') while describing that card's title ([15] 'COMBO 5 LY BEST') must pass; tapping the
    adjacent card's '+' icon ([12]) while describing 'COMBO 5 LY BEST' must still be refused."""
    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    grid = [
        {"index": 12, "text": "(add icon)", "data_kind": "block", "bounds": [462, 780, 562, 880]},
        {"index": 13, "text": "(add icon)", "data_kind": "block", "bounds": [1100, 780, 1202, 880]},
        {"index": 14, "text": "Trà Sữa Trân Châu Phô", "bounds": [53, 954, 500, 994]},
        {"index": 15, "text": "COMBO 5 LY BEST", "bounds": [693, 953, 1096, 994]},
    ]
    assert (
        r._mis_aimed_tap(
            "click",
            {"target": 13, "target_description": "Thêm COMBO 5 LY BEST vào giỏ hàng"},
            grid,
            None,
        )
        is None
    )
    # Cross-column '+' icon on the left card when describing the right card must still be refused.
    note = r._mis_aimed_tap(
        "click",
        {"target": 12, "target_description": "Thêm COMBO 5 LY BEST vào giỏ hàng"},
        grid,
        None,
    )
    assert note and "'COMBO 5 LY BEST' is [15]" in note
    # Right card '+' icon when describing the left card must also be refused.
    note2 = r._mis_aimed_tap(
        "click",
        {"target": 13, "target_description": "Thêm Trà Sữa Trân Châu Phô vào giỏ hàng"},
        grid,
        None,
    )
    assert note2 and "'Trà Sữa Trân Châu Phô' is [14]" in note2


def test_mis_aim_trusts_svg_card_id_directly_for_same_and_different_cards():
    """When SVG <g data-kind='card'> attaches card_id to elements, same card_id passes directly and
    different card_id is refused even if coordinates would otherwise look adjacent."""
    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    grid = [
        {"index": 12, "text": "(add icon)", "data_kind": "block", "bounds": [462, 780, 562, 880], "card_id": 1},
        {"index": 13, "text": "(add icon)", "data_kind": "block", "bounds": [1100, 780, 1202, 880], "card_id": 2},
        {"index": 14, "text": "Trà Sữa Trân Châu Phô", "bounds": [53, 954, 500, 994], "card_id": 1},
        {"index": 15, "text": "COMBO 5 LY BEST", "bounds": [693, 953, 1096, 994], "card_id": 2},
    ]
    assert (
        r._mis_aimed_tap("click", {"target": 13, "target_description": "COMBO 5 LY BEST"}, grid, None)
        is None
    )
    note = r._mis_aimed_tap("click", {"target": 12, "target_description": "COMBO 5 LY BEST"}, grid, None)
    assert note and "'COMBO 5 LY BEST' is [15]" in note




def test_option_offered_on_a_card_answered_by_typing_is_refused_on_another_row():
    """L-178 (promo_form, run a1c38791 steps 42-43): the card was answered with typed text, so no picks
    were tracked, and "Thạch Dừa" / "Kem Trứng Khè" were not on screen: the boxes of the "Hạt Nổ Củ Năng"
    / "Pudding Trứng Sữa" rows were ticked. A name the card offered still names an option."""
    r, st = _topping_runner()
    assert r._mis_aimed_tap("click", {"target": 44, "target_description": "Kem Trứng Khè checkbox"},
                            _TOPPINGS, st) is None  # before any card: not judged
    r._card_option_labels = {"kem trung khe", "thach dua", "pudding trung sua"}
    note = r._mis_aimed_tap("click", {"target": 44, "target_description": "Kem Trứng Khè checkbox"}, _TOPPINGS, st)
    assert note and "row 'Pudding Trứng Sữa'" in note
    assert r._mis_aimed_tap("click", {"target": 44, "target_description": "Pudding Trứng Sữa checkbox"},
                            _TOPPINGS, st) is None  # the row's own option
    r2, st2 = _topping_runner()
    r2._card_option_labels = {"thach dua"}
    note = r2._mis_aimed_tap("click", {"target": 41, "target_description": "Thạch Dừa checkbox"}, _TOPPINGS, st2)
    assert note and "row 'Sợi Pha Lê'" in note  # step 42: no shared word, not on screen


def test_add_icon_at_the_bottom_of_a_thumbnail_row_is_named_by_the_row_title():
    """L-215 (run 28e8879e Turn 17): a menu row has its picture on the left ([30]), the title on top ([28]),
    the price below and the '+' at the bottom right ([34], ~145 px under the title). 'Nút thêm món Trà sữa
    hạnh nhân vào giỏ hàng' on [34] was refused as aimed at [28]. The row's picture ties the two; the '+' of
    the row above, outside this row's picture span, is still refused."""
    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    rows = [
        {"index": 12, "text": "(add icon)", "data_kind": "block", "bounds": [981, 1400, 1083, 1502]},
        {"index": 13, "text": "", "data_kind": "image", "bounds": [89, 1190, 402, 1505]},
        {"index": 14, "text": "Trà sữa trân châu", "bounds": [456, 1210, 853, 1255]},
        {"index": 30, "text": "", "data_kind": "image", "bounds": [89, 1609, 402, 1924]},
        {"index": 28, "text": "Trà sữa hạnh nhân", "bounds": [456, 1630, 853, 1675]},
        {"index": 29, "text": "Trà sữa hạnh nhân thơm ngon, thêm topping hạnh nhân đặc biệt",
         "bounds": [453, 1695, 1000, 1785]},
        {"index": 31, "text": "22.000", "bounds": [457, 1828, 560, 1860]},
        {"index": 34, "text": "(add icon)", "data_kind": "block", "bounds": [981, 1820, 1083, 1922]},
    ]
    desc = "Nút thêm món Trà sữa hạnh nhân vào giỏ hàng"
    assert r._mis_aimed_tap("click", {"target": 34, "target_description": desc}, rows, None) is None
    note = r._mis_aimed_tap("click", {"target": 12, "target_description": desc}, rows, None)
    assert note and "is [28]" in note


def test_row_thumbnail_icon_pair_rejects_second_column_and_image_targets():
    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    # Two-column layout sharing the exact same vertical band: column 1 = Món A, column 2 = Món B.
    two_col = [
        {"index": 1, "text": "", "data_kind": "image", "bounds": [40, 1000, 220, 1260]},
        {"index": 2, "text": "Trà sữa hạnh nhân", "bounds": [240, 1020, 520, 1065]},
        {"index": 3, "text": "(add icon)", "data_kind": "block", "bounds": [520, 1170, 600, 1250]},
        {"index": 4, "text": "", "data_kind": "image", "bounds": [660, 1000, 840, 1260]},
        {"index": 5, "text": "Trà đào cam sả", "bounds": [860, 1020, 1140, 1065]},
        {"index": 6, "text": "(add icon)", "data_kind": "block", "bounds": [1140, 1170, 1220, 1250]},
    ]
    desc_a = "Nút thêm món Trà sữa hạnh nhân"
    assert r._mis_aimed_tap("click", {"target": 3, "target_description": desc_a}, two_col, None) is None
    # Column 2's '+' icon must NOT pair with column 1's title across column 2's thumbnail.
    note_col2 = r._mis_aimed_tap("click", {"target": 6, "target_description": desc_a}, two_col, None)
    assert note_col2 and "is [2]" in note_col2
    # An image sitting below the title inside the thumbnail's vertical span is not an action icon.
    img_below = [
        {"index": 1, "text": "", "data_kind": "image", "bounds": [40, 1000, 340, 1340]},
        {"index": 2, "text": "Trà sữa hạnh nhân", "bounds": [380, 1020, 820, 1065]},
        {"index": 4, "text": "", "data_kind": "image", "bounds": [900, 1140, 1120, 1320]},
    ]
    note_img = r._mis_aimed_tap("click", {"target": 4, "target_description": desc_a}, img_below, None)
    assert note_img and "is [2]" in note_img
    # Right-thumbnail row with action icon left of the title still pairs cleanly.
    right_thumb_row = [
        {"index": 10, "text": "(add icon)", "data_kind": "block", "bounds": [40, 1170, 120, 1250]},
        {"index": 11, "text": "Trà sữa hạnh nhân", "bounds": [140, 1020, 620, 1065]},
        {"index": 12, "text": "", "data_kind": "image", "bounds": [900, 1000, 1200, 1260]},
    ]
    assert r._mis_aimed_tap("click", {"target": 10, "target_description": desc_a}, right_thumb_row, None) is None


def test_point_described_as_another_element_is_checked_like_its_index():
    """L-231: a point over 'Car' described as 'Food' was never checked (only indexes were read)."""
    from types import SimpleNamespace

    r = _runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    listed = [{"index": 3, "text": "Food", "bounds": [0, 100, 400, 160]},
              {"index": 4, "text": "Car", "bounds": [500, 100, 900, 160]}]
    note = r._mis_aimed_tap("click", {"target": [700, 130], "target_description": "Food"}, listed, None)
    assert note and "[4] is 'Car'" in note and "'Food' is [3]" in note
    assert r._mis_aimed_tap("click", {"target": [200, 130], "target_description": "Food"}, listed, None) is None
