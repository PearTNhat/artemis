"""L-205: the user's picks held against later taps (run a97e3859)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


def _runner():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.user_rules = None
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1280, device_height=2772))
    runner._user_choice_trace_dir = lambda: "/tmp"
    runner._diagnostic_log_target = lambda: (None, None)
    return runner


def _el(index, text, bounds, kind="text", **extra):
    return {"index": index, "text": text, "bounds": list(bounds), "data_kind": kind, **extra}


# The restaurant menu after the user picked 'COMBO 3 LY' on the feed card (step 13-15).
_MENU = [
    _el(2, "Trà sữa MayCha - Nguyễn Duy Trinh", (206, 200, 1100, 280)),
    _el(13, "Trà Sữa Trân Châu Phô Mai", (53, 960, 500, 1000)),
    _el(18, "", (460, 782, 564, 884), kind="block"),
    _el(14, "Trà Sữa Truyền Thống", (693, 960, 1100, 1000)),
    _el(25, "Milo Dầm Trân Châu", (53, 1900, 500, 1940)),
]
_MENU_ITEMS = ["Trà Sữa Trân Châu Phô Mai", "Trà Sữa Truyền Thống", "Milo Dầm Trân Châu"]


def test_pick_goes_into_must_do_and_a_new_pick_replaces_it():
    from artemis.agents.flash.user_rules import _missing_concrete_must_do

    r = _runner()
    r._remember_pick_answer(["COMBO 3 LY, 105.000"])
    assert r.user_rules.must_do == ['User pick: "COMBO 3 LY"']
    # the final report must show the pick: checks naming another item do not cover it
    checks = [{"wanted": "Trà Sữa Trân Châu Phô Mai", "on_screen": "Trà Sữa Trân Châu Phô Mai"}]
    assert _missing_concrete_must_do(r.user_rules.must_do, checks) is not None
    assert _missing_concrete_must_do(r.user_rules.must_do, [{"wanted": "COMBO 3 LY", "on_screen": "x"}]) is None
    r._remember_pick_answer(["Trà Sữa Truyền Thống"])
    assert r.user_rules.must_do == ['User pick: "Trà Sữa Truyền Thống"']


def test_store_branch_and_menu_taps_are_not_blocked_by_an_earlier_pick():
    """L-207: the L-205 list-level block told the model to find 'COMBO 3 LY' on a branch list. Lists on the way
    are left to the usual checks; only the item page is checked."""
    r = _runner()
    r._chosen_pick_items = {"combo 3 ly"}
    r._remember_pick_answer(["COMBO 3 LY"])
    branches = [_el(5, "Nguyễn Duy Trinh", (50, 800, 700, 860)), _el(6, "38 Đường Số 3", (50, 1180, 700, 1240)),
                _el(7, "Ngô Tất Tố", (50, 1560, 700, 1620))]
    r._pending_comparable_pick = ["Nguyễn Duy Trinh", "38 Đường Số 3", "Ngô Tất Tố"]
    note = r._unasked_comparable_item_tap("click", {"target": 5, "target_description": "Nguyễn Duy Trinh"},
                                          branches, SimpleNamespace(indexed_elements=branches))
    assert not note or "COMBO 3 LY" not in note


# The item page the model opened instead of the pick (title in the toolbar, main button at the bottom).
_ITEM_PAGE = [
    _el(1, "Trà Sữa Trân Châu Phô Mai", (196, 200, 920, 280)),
    _el(3, "Chọn Topping", (53, 300, 500, 350)),
    _el(20, "Phô Mai Tươi", (150, 600, 600, 650), kind="checkbox", data_state="checked"),
    _el(22, "Cheese Ball", (150, 760, 600, 810), kind="checkbox", data_state="unchecked"),
    _el(26, "Thêm vào giỏ hàng - 82.000", (80, 2480, 1200, 2640), kind="block"),
]


def test_item_page_that_is_not_the_pick_is_refused_once():
    r = _runner()
    r._remember_pick_answer(["COMBO 3 LY SIGNATURE M..."])
    note = r._wrong_item_page_note(_ITEM_PAGE, "ask about its options")
    assert note and "'COMBO 3 LY SIGNATURE'" in note and "go back" in note
    assert r._wrong_item_page_note(_ITEM_PAGE, "ask about its options") is None  # once per page
    pick_page = [_el(1, "COMBO 3 LY SIGNATURE MILK TEA", (196, 200, 1100, 280))] + _ITEM_PAGE[1:]
    r2 = _runner()
    r2._remember_pick_answer(["COMBO 3 LY SIGNATURE M..."])
    assert r2._wrong_item_page_note(pick_page, "ask about its options") is None


def test_a_picked_store_is_a_place_not_an_item():
    """A pick card that mixed a store with dishes: the user picked the store; its menu and item pages are open."""
    r = _runner()
    r._remember_pick_answer(["Trà Sữa MayCha"])
    r._pending_comparable_pick = list(_MENU_ITEMS)
    r._note_pick_container(_MENU)  # the store's menu: its title is the pick, and it lists items
    assert r._pick_is_container
    assert r._wrong_item_page_note(_ITEM_PAGE, "ask about its options") is None
    # the pick's own item page has its name as title but lists no items: still an item
    r2 = _runner()
    r2._remember_pick_answer(["Trà Sữa Trân Châu Phô Mai"])
    r2._pending_comparable_pick = []
    r2._note_pick_container(_ITEM_PAGE)
    assert not r2._pick_is_container


def test_main_button_of_an_item_page_that_is_not_the_pick_is_refused():
    r = _form_runner()
    r._remember_pick_answer(["COMBO 3 LY"])
    st = SimpleNamespace(indexed_elements=_ITEM_PAGE)
    note = r._wrong_item_cta_tap("click", {"target": 26, "target_description": "Thêm vào giỏ hàng"}, _ITEM_PAGE, st)
    assert note and "tap this page's main button" in note
    assert r._wrong_item_cta_tap("click", {"target": 22}, _ITEM_PAGE, st) is None  # not the bottom button


def test_pick_line_drops_a_cut_word_and_quotes():
    from artemis.agents.flash.pick_answer import pick_must_do

    assert pick_must_do(["COMBO 3 LY SIGNATURE M..."]) == 'User pick: "COMBO 3 LY SIGNATURE"'
    assert pick_must_do(["Trà sữa MayCha - Nguyễn Duy Tr…"]) == 'User pick: "Trà sữa MayCha - Nguyễn Duy"'
    assert pick_must_do(['Ly "đặc biệt"']) == 'User pick: "Ly đặc biệt"'


def _form_runner():
    r = _runner()
    r._form_memory = {
        "groups": [
            {"title": "Chọn Topping", "options": ["Phô Mai Tươi", "Cheese Ball", "Phô Mai Cheddar", "Sương Sáo"],
             "chosen": ["Phô Mai Tươi", "Phô Mai Cheddar", "Sương Sáo"], "multi_select": True},
        ],
        "auto_answered": set(),
        "notes_at_answer": 0,
    }
    r._card_option_labels = {"pho mai tuoi", "cheese ball", "pho mai cheddar", "suong sao"}
    r._pending_form_selections = [{"group": "Chọn Topping", "label": "Phô Mai Cheddar", "verified": False}]
    return r


# Step 54: the topping list scrolled to its top; 'Phô Mai Cheddar' further down, off the screen.
_FORM = [
    _el(3, "Chọn Topping", (53, 300, 500, 350)),
    _el(20, "Phô Mai Tươi", (150, 600, 600, 650), kind="checkbox", data_state="checked"),
    _el(22, "Cheese Ball", (150, 760, 600, 810), kind="checkbox", data_state="unchecked"),
    _el(23, "Sợi Pha Lê", (150, 920, 600, 970), kind="checkbox", data_state="unchecked"),
]


def test_tap_described_as_a_pick_but_aimed_at_another_option_is_refused():
    r = _form_runner()
    st = SimpleNamespace(indexed_elements=_FORM)
    tap = {"target": 22, "target_description": "Phô Mai Cheddar"}
    note = r._named_option_mismatch_tap("click", tap, _FORM, st)
    assert note and "[22] is the option 'Cheese Ball'" in note and "not on this screen" in note
    assert r._named_option_mismatch_tap("click", tap, _FORM, st) is None  # said once
    # a description naming the target itself, or a non-option target, passes
    assert r._named_option_mismatch_tap("click", {"target": 22, "target_description": "Cheese Ball"}, _FORM, st) is None
    assert r._named_option_mismatch_tap("click", {"target": 3, "target_description": "Phô Mai Cheddar"}, _FORM, st) is None


def test_option_the_user_did_not_pick_is_not_ticked():
    r = _form_runner()
    st = SimpleNamespace(indexed_elements=_FORM)
    note = r._unpicked_form_option_tap("click", {"target": 22, "target_description": "Phô Mai Cheddar"}, _FORM, st)
    assert note and "did not pick 'Cheese Ball'" in note and "'Phô Mai Cheddar'" in note
    # a pick, an option that shows ticked (unticking), the applier's own taps: all pass
    assert r._unpicked_form_option_tap("click", {"target": 20}, _FORM, st) is None
    ticked = [dict(e, data_state="checked") if e["index"] == 22 else e for e in _FORM]
    assert r._unpicked_form_option_tap("click", {"target": 22}, ticked, SimpleNamespace(indexed_elements=ticked)) is None
    assert r._unpicked_form_option_tap("click", {"target": 22, "phase": "form_apply"}, _FORM, st) is None
    # off the form (a cart listing the picks) nothing is checked
    cart = [_el(22, "Cheese Ball", (150, 760, 600, 810))]
    assert r._unpicked_form_option_tap("click", {"target": 22}, cart, SimpleNamespace(indexed_elements=cart)) is None
    # the user spoke after answering: their words decide
    from artemis.agents.flash.user_rules import UserRules

    r.user_rules = UserRules()
    r.user_rules.add_note("thêm Cheese Ball nữa")
    assert r._unpicked_form_option_tap("click", {"target": 22}, _FORM, st) is None


def test_same_option_in_two_groups_picked_in_one_passes():
    r = _form_runner()
    r._form_memory["groups"].append(
        {"title": "Topping ly 2", "options": ["Cheese Ball", "Sương Sáo"], "chosen": ["Cheese Ball"]})
    st = SimpleNamespace(indexed_elements=_FORM)
    assert r._unpicked_form_option_tap("click", {"target": 22}, _FORM, st) is None


def test_click_sequence_ticking_an_unpicked_option_is_refused():
    r = _form_runner()
    st = SimpleNamespace(indexed_elements=_FORM)
    note = r._unpicked_form_option_tap("click_sequence", {"targets": [20, 22]}, _FORM, st)
    assert note and "did not pick 'Cheese Ball'" in note


def test_a_note_the_system_pinned_is_not_the_users_word():
    """L-207: the pinned "go on" line counted as the user speaking and switched the unpicked-option check off."""
    from artemis.agents.flash.user_rules import UserRules

    r = _form_runner()
    r.user_rules = UserRules()
    r._system_note_texts = {"Go on: tap 'Kiểm tra địa chỉ'"}
    r.user_rules.add_note("Go on: tap 'Kiểm tra địa chỉ'")
    st = SimpleNamespace(indexed_elements=_FORM)
    assert r._unpicked_form_option_tap("click", {"target": 22}, _FORM, st) is not None


def test_address_data_form_is_not_blocked_as_wrong_item_page():
    """L-209 (run 2cc0de39): an address/checkout form has an input above radios and a switch — never an item page."""
    address_form = [
        _el(2, "Chi tiết địa chỉ", (206, 200, 700, 276)),
        _el(18, "Thông tin khác", (55, 494, 1228, 674), kind="input", editable=True),
        _el(7, "Không áp dụng cho địa chỉ này", (1104, 837, 1224, 904), kind="switch", data_state="off"),
        _el(8, "Hướng dẫn giao đơn", (52, 1100, 600, 1150)),
        _el(11, "Gặp mặt ở sảnh", (1080, 1520, 1144, 1582), kind="radio", data_state="unchecked"),
        _el(12, "Khác", (1080, 1676, 1144, 1738), kind="radio", data_state="unchecked"),
        _el(17, "Xác nhận địa chỉ", (82, 2519, 1202, 2692), kind="block"),
    ]
    r = _runner()
    r._remember_pick_answer(["Trà sữa MayCha - Nguyễn Duy Tr.."])
    assert r._wrong_item_page_note(address_form, "ask about its options") is None
    # an item page with an optional note box at the BOTTOM (below checkboxes) is still an item page
    item_with_note = list(_ITEM_PAGE[:-1]) + [
        _el(25, "Lưu ý cho quán", (55, 1900, 1228, 2080), kind="input", editable=True),
        _ITEM_PAGE[-1],
    ]
    assert r._wrong_item_page_note(item_with_note, "ask about its options") is not None
    # even when the wrong item page is scrolled all the way to the bottom (all options scrolled off, only
    # the single note input and 'Thêm vào giỏ' remain visible), _wrong_item_cta_tap must STILL block it
    scrolled_wrong_item = [
        _el(1, "Trà Sữa Trân Châu Phô Mai", (196, 200, 920, 280)),
        _el(25, "Lưu ý cho quán", (55, 1600, 1228, 1780), kind="input", editable=True),
        _el(26, "Thêm vào giỏ hàng - 82.000", (80, 2480, 1200, 2640), kind="block"),
    ]
    r_scrolled = _form_runner()
    r_scrolled._remember_pick_answer(["COMBO 3 LY"])
    note = r_scrolled._wrong_item_cta_tap(
        "click", {"target": 26, "target_description": "Thêm vào giỏ hàng"},
        scrolled_wrong_item, SimpleNamespace(indexed_elements=scrolled_wrong_item),
    )
    assert note and "tap this page's main button" in note


def test_store_or_cart_page_without_options_marks_pick_as_container():
    """L-209 (run 2cc0de39): entering the picked store/cart (title matches pick even when OCR drops the
    hyphen, no option groups) marks it as a container; a search results input does not."""
    r = _runner()
    r._remember_pick_answer(["Trà sữa MayCha - Nguyễn Duy Tr.."])
    # Search results screen: query sits in an input, not a container page
    search_results = [
        _el(2, "trà sữa maycha", (210, 194, 1228, 322), kind="input", editable=True),
        _el(20, "Trà sữa MayCha - Nguyễn D..", (564, 960, 1100, 1003)),
        _el(33, "Trà sữa MayCha - Nguyễn Duy Tr..", (463, 1580, 1100, 1623)),
    ]
    r._pending_comparable_pick = ["Trà sữa MayCha - Nguyễn D..", "Trà sữa MayCha - Nguyễn Duy Tr.."]
    r._note_pick_container(search_results)
    assert not r._pick_is_container
    # Store page (Turn 8 of 2cc0de39): OCR drops the '-' in the title ("Trà sữa MayCha Nguyễn Duy Trinh")
    store_page = [
        _el(3, "Trà sữa MayCha Nguyễn Duy Trinh", (452, 557, 1000, 650)),
        _el(22, "Ưu đãi hôm nay", (51, 1380, 500, 1423)),
        _el(43, "Giỏ hàng 2 món", (154, 2550, 500, 2597)),
    ]
    r._pending_comparable_pick = []
    r._note_pick_container(store_page)
    assert r._pick_is_container
    # Cart page with hyphen-dropped title also marks container
    r2 = _runner()
    r2._remember_pick_answer(["Trà sữa MayCha - Nguyễn Duy Tr.."])
    cart_page = [
        _el(1, "Trà sữa MayCha Nguyễn Duy Trinh", (208, 210, 1100, 260)),
        _el(4, "Tóm tắt đơn hàng", (49, 440, 500, 494)),
        _el(30, "Kiểm tra địa chỉ", (82, 2468, 1202, 2642), kind="block"),
    ]
    r2._note_pick_container(cart_page)
    assert r2._pick_is_container


def test_pick_shown_tolerates_ocr_dropped_spaces_and_glyph_noise_but_rejects_wrong_digit():
    """L-210 (run adca94c7): OCR on the opened item page read 'COMBO 5 LY BEST' / 'COMBO 5 LY BEST SELLER'
    as 'COMBOSLYBEST' (Turn 20) and 'COMBO SILYBEST SELLER' (Turn 23). Guard L-207 must recognise the
    picked item so ask_user_choice is not blocked, while still blocking a different combo number or a
    short generic fragment ('COMBO' / 'SELLER')."""
    for pick in ("COMBO 5 LY BEST", "COMBO 5 LY BEST SELLER"):
        for ocr_title in ("COMBOSLYBEST", "COMBO SILYBEST SELLER", "COMBO5LYBEST SELLER"):
            r = _runner()
            r._remember_pick_answer([pick])
            page = [_el(1, ocr_title, (53, 300, 900, 360))] + _ITEM_PAGE[1:]
            assert r._wrong_item_page_note(page, "ask about its options") is None, (pick, ocr_title)

    # Conflicting explicit digit ('COMBO 3 LY' / 'COMBO 3 LY BEST SELLER') and short fragment ('COMBO' / 'SELLER')
    for wrong_title in ("COMBO 3 LY", "COMBO 3 LY BEST SELLER", "COMBO", "SELLER", "Trà Sữa Trân Châu Phô Mai"):
        r = _runner()
        r._remember_pick_answer(["COMBO 5 LY BEST SELLER"])
        page = [_el(1, wrong_title, (53, 300, 900, 360))] + _ITEM_PAGE[1:]
        assert r._wrong_item_page_note(page, "ask about its options") is not None, wrong_title

