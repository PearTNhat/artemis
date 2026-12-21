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


def test_pick_matches_tolerates_ocr_dropped_spaces_and_glyph_noise_but_rejects_wrong_digit():
    """L-210 (run adca94c7): OCR read 'COMBO 5 LY BEST' as 'COMBOSLYBEST' / 'COMBO SILYBEST SELLER'. The pick
    applier finds the user's pick on screen with this matcher; a different combo number or a short generic
    fragment ('COMBO' / 'SELLER') is not the pick."""
    r = _runner()
    for pick in ("COMBO 5 LY BEST", "COMBO 5 LY BEST SELLER"):
        for ocr_title in ("COMBOSLYBEST", "COMBO SILYBEST SELLER", "COMBO5LYBEST SELLER"):
            assert r._pick_matches(pick, ocr_title), (pick, ocr_title)
    for wrong_title in ("COMBO 3 LY", "COMBO 3 LY BEST SELLER", "COMBO", "SELLER", "Trà Sữa Trân Châu Phô Mai"):
        assert not r._pick_matches("COMBO 5 LY BEST SELLER", wrong_title), wrong_title


def test_store_pick_does_not_block_the_item_form_card():
    """L-215 (run 28e8879e): the user picked a STORE ('Trà Sữa MoonChaa - Lê Văn Việt') on a pick card; on an
    item page inside that store the model's form_options card (toppings, size) was refused by the removed
    L-207 'wrong item page' guard and the model then ticked the options itself. No guard may refuse a form
    card for not showing the earlier pick."""
    r = _runner()
    r._remember_pick_answer(["Trà Sữa MoonChaa - Lê Văn Việt"])
    assert not hasattr(r, "_wrong_item_page_note")
    assert not hasattr(r, "_wrong_item_cta_tap")
    # the pick still binds the final report through MUST DO
    assert any("MoonChaa" in line for line in r.user_rules.must_do)


def test_point_on_an_unpicked_option_is_checked_like_its_index():
    """L-231: the guard read only indexes, so the same unpicked option tapped by [x, y] passed."""
    r = _form_runner()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    st = SimpleNamespace(indexed_elements=_FORM)
    note = r._unpicked_form_option_tap("click", {"target": [375, 785]}, _FORM, st)
    assert note and "did not pick 'Cheese Ball'" in note
    assert r._unpicked_form_option_tap("click_sequence", {"sequence": [[375, 625], [375, 785]]}, _FORM, st)
