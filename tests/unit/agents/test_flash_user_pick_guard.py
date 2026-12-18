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


@pytest.mark.asyncio
async def test_item_of_a_list_without_the_users_pick_is_refused_then_asked(monkeypatch):
    """Run a97e3859: the user picked 'COMBO 3 LY'; on the menu the model opened 'Trà Sữa Trân Châu Phô Mai'."""
    from artemis.agents.flash import runner as runner_mod

    r = _runner()
    r._chosen_pick_items = {"combo 3 ly"}
    r._remember_pick_answer(["COMBO 3 LY"])
    r._pending_comparable_pick = list(_MENU_ITEMS)
    st = SimpleNamespace(indexed_elements=_MENU, latest_screenshot=None)
    tap = {"target": 13, "target_description": "Trà Sữa Trân Châu Phô Mai"}
    for _ in range(2):
        note = r._unasked_comparable_item_tap("click", tap, _MENU, st)
        assert "the user chose 'COMBO 3 LY' earlier" in note and "is a different item" in note
        assert r._pick_escape_request is None
    assert r._unasked_comparable_item_tap("click", tap, _MENU, st) is not None
    assert r._pick_escape_request is not None
    shown: list = []

    async def fake_wait(**kwargs):
        shown.append(kwargs)
        return {"type": "option", "label": _MENU_ITEMS[1], "labels": [_MENU_ITEMS[1]]}, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    await r._open_pick_escape_card(st)
    assert "Bạn đã chọn 'COMBO 3 LY'" in shown[0]["reason"]
    assert r.user_rules.must_do == ['User pick: "Trà Sữa Truyền Thống"']
    assert r._unasked_comparable_item_tap("click", {"target": 14, "target_description": "Trà Sữa Truyền Thống"},
                                          _MENU, st) is None


def test_a_picked_store_does_not_block_the_items_of_its_own_page():
    """The pick card mixed a store with dishes; picking the store, its menu is what the user chooses from."""
    r = _runner()
    r._chosen_pick_items = {"tra sua maycha"}
    r._remember_pick_answer(["Trà Sữa MayCha"])
    r._pending_comparable_pick = list(_MENU_ITEMS)
    st = SimpleNamespace(indexed_elements=_MENU)
    note = r._unasked_comparable_item_tap("click", {"target": 13, "target_description": "Trà Sữa Trân Châu Phô Mai"},
                                          _MENU, st)
    assert note is None or "earlier" not in note  # the usual "ask the user" check, not the off-list refusal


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
