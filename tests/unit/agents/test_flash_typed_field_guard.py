"""Run fc0fc166: tapping the search field that holds the typed query, as if it were a result, looped."""

from artemis.agents.flash.typed_field_guard import own_query_field_note
from types import SimpleNamespace


def test_tap_on_field_holding_the_typed_query_is_refused_once():
    field = {"index": 2, "text": "Trà Sữa Maycha", "data_kind": "input", "bounds": [210, 167, 1230, 297]}
    refused: set = set()
    note = own_query_field_note("click", 2, field, True, ["Maycha"], refused)
    assert note and "[2] is the input field" in note
    assert own_query_field_note("click", 2, field, True, ["Maycha"], refused) is None  # sent again: allowed


def test_other_taps_are_left_alone():
    field = {"index": 2, "text": "Trà Sữa Maycha", "data_kind": "input"}
    row = {"index": 9, "text": "Trà Sữa Maycha - Nguyễn Du"}
    assert own_query_field_note("click", 9, row, False, ["Maycha"], set()) is None  # a result row
    assert own_query_field_note("click", 2, field, True, [], set()) is None  # nothing typed yet
    assert own_query_field_note("click", 2, field, True, ["phở"], set()) is None  # holds something else
    assert own_query_field_note("input_text", 2, field, True, ["Maycha"], set()) is None  # typing into it


def test_suggestion_that_drops_a_typed_word_is_refused_once():
    """Run acd1d347: typed "trà sữa maycha", tapped the suggestion "Trà Sữa Matcha"."""
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.executor = SimpleNamespace(_typed_values=["trà sữa maycha"])
    listed = [
        {"index": 8, "text": "trà sữa maycha", "data_kind": "input", "bounds": [200, 560, 1100, 640]},
        {"index": 10, "text": "Trà Sữa", "bounds": [210, 760, 370, 800]},
        {"index": 11, "text": "Matcha", "bounds": [391, 760, 520, 800]},
        {"index": 13, "text": "Trà Sữa Maycha", "bounds": [210, 950, 520, 990]},
    ]
    note = r._query_drift_tap("click", {"target": 10}, listed, None)
    assert note and "'maycha'" in note and "Trà Sữa Matcha" in note
    assert r._query_drift_tap("click", {"target": 10}, listed, None) is None  # insisted
    assert r._query_drift_tap("click", {"target": 13}, listed, None) is None  # every word there
    # inside a shop the query is no longer on screen: menu rows are not judged
    shop = [{"index": 3, "text": "Trà Sữa Trân Châu", "bounds": [100, 900, 700, 950]}]
    assert r._query_drift_tap("click", {"target": 3}, shop, None) is None
    # the app writes the shop name with a space: "maycha" typed, "May Cha" shown (run 17c78cf3)
    spaced = [listed[0], {"index": 39, "text": "Trà sữa May Cha - Nguyễn Duy Tr", "bounds": [210, 1150, 900, 1190]}]
    assert r._query_drift_tap("click", {"target": 39}, spaced, None) is None
    # a row the user picked on a card is their choice, whatever its spelling (run 17c78cf3)
    picked = [listed[0], {"index": 40, "text": "Trà Sữa Matcha", "bounds": [210, 1250, 900, 1290]}]
    r._query_drift_refused = set()
    assert r._query_drift_tap("click", {"target": 40}, picked, None)
    r._query_drift_refused, r._chosen_pick_items = set(), {"tra sua matcha"}
    assert r._query_drift_tap("click", {"target": 40}, picked, None) is None


def test_query_drift_ignores_off_search_screens_and_bottom_cta_buttons():
    """L-209 (run 2cc0de39): 'Kiểm tra địa chỉ' shares folded 'tra' with 'trà sữa maycha', while the cart
    header repeats the shop name. Off the search screen (no input holding the query) or on a bottom CTA
    button, query_drift_tap must never fire."""
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.executor = SimpleNamespace(_typed_values=["trà sữa maycha"])
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    # Cart screen: header text repeats the shop name (not a search input), bottom CTA reads 'Kiểm tra địa chỉ'
    cart_screen = [
        {"index": 1, "text": "Trà sữa MayCha - Nguyễn Duy Trinh", "data_kind": "text", "bounds": [208, 210, 1100, 260]},
        {"index": 36, "text": "Kiểm tra địa chỉ", "data_kind": "block", "bounds": [82, 2468, 1202, 2642]},
    ]
    assert r._query_drift_tap("click", {"target": 36}, cart_screen, None) is None
    # Even if a search input were still present on screen, a pinned bottom CTA button is not a result row
    with_search = [
        {"index": 2, "text": "trà sữa maycha", "data_kind": "input", "bounds": [210, 194, 1228, 322]},
        {"index": 36, "text": "Kiểm tra địa chỉ", "data_kind": "block", "bounds": [82, 2468, 1202, 2642]},
    ]
    assert r._query_drift_tap("click", {"target": 36}, with_search, None) is None
