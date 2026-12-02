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
    # Unlabeled control: its purpose cannot be checked from the list.
    assert r._mis_aimed_tap("click", {"target": 8, "target_description": "Food icon"}, _LIST_NO_KB, None) is None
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
    args = {"target": 10, "target_description": "Phone field"}
    note = r._mis_aimed_tap("input_text", args, _FORM, st)
    assert note and "[10] is 'Company'" in note and "press_key BACK" in note
    assert r._mis_aimed_tap("input_text", args, _FORM, st) is None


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
