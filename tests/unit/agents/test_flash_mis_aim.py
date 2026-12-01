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
    r = _runner()
    assert r._mis_aimed_tap("click", {"target": 3, "target_description": "Food tab"}, _LIST, None) is None
    # Unlabeled control: its purpose cannot be checked from the list.
    assert r._mis_aimed_tap("click", {"target": 8, "target_description": "Food icon"}, _LIST, None) is None
    # Names nothing in the list (app language may differ): not judged.
    assert r._mis_aimed_tap("click", {"target": 10, "target_description": "Phone input field"}, _LIST, None) is None
    # Keyboard keys never count as the intended element.
    assert r._mis_aimed_tap("click", {"target": 4, "target_description": "q key"}, _LIST, None) is None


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
