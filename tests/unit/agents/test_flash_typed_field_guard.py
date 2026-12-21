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


def _runner(typed="trà sữa maycha"):
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.executor = SimpleNamespace(_typed_values=[typed])
    return r


_FIELD = {"index": 8, "text": "trà sữa maycha", "data_kind": "input", "bounds": [200, 160, 1100, 300]}


def test_suggestion_that_drops_a_typed_word_moves_to_the_one_exact_row():
    """Run 4a244be7: typed "trà sữa maycha"; the list held "Trà Sữa Maycha" and the model tapped
    "Trà Sữa Matcha". The one row reading the whole query gets the tap, without an AI turn (L-219)."""
    r = _runner()
    listed = [
        _FIELD,
        {"index": 9, "text": "Trà Sữa Maycha", "bounds": [210, 560, 560, 620]},
        {"index": 10, "text": "Trà Sữa Matcha", "bounds": [210, 745, 560, 805]},
        {"index": 11, "text": "Trà Sữa Sacha", "bounds": [210, 930, 530, 990]},
        {"index": 18, "text": 'Tìm kiếm "trà sữa maycha" trong Nhà hàng', "bounds": [66, 1285, 990, 1335]},
        {"index": 19, "text": 'Tìm kiếm "trà sữa maycha" trong chén đĩa', "bounds": [66, 1420, 975, 1470]},
    ]
    args = {"target": 10, "target_description": "Trà Sữa"}
    assert r._query_drift_tap("click", args, listed, None) is None
    assert args["target"] == 9 and args["target_description"] == "Trà Sữa Maycha"
    assert "[9] 'Trà Sữa Maycha'" in r._query_drift_redirect_note
    assert r._query_drift_tap("click", {"target": 9}, listed, None) is None  # every word there


def test_suggestion_that_drops_a_typed_word_is_refused_once_when_several_rows_hold_the_query():
    """Run acd1d347: no row reads only the query, but "search ... in" rows hold every word: name them."""
    r = _runner()
    listed = [
        _FIELD,
        {"index": 10, "text": "Trà Sữa", "bounds": [210, 760, 370, 800]},
        {"index": 11, "text": "Matcha", "bounds": [391, 760, 520, 800]},
        {"index": 13, "text": "Trà Sữa Maycha - Q2", "bounds": [210, 950, 620, 990]},
        {"index": 14, "text": 'Tìm kiếm "trà sữa maycha" trong Nhà hàng', "bounds": [66, 1285, 990, 1335]},
    ]
    note = r._query_drift_tap("click", {"target": 10}, listed, None)
    assert note and "'maycha'" in note and "Trà Sữa Matcha" in note
    assert "[13] 'Trà Sữa Maycha - Q2'" in note and "[14]" in note
    assert r._query_drift_tap("click", {"target": 10}, listed, None) is None  # insisted
    assert r._query_drift_tap("click", {"target": 13}, listed, None) is None  # every word there
    # inside a shop the query is no longer on screen: menu rows are not judged
    shop = [{"index": 3, "text": "Trà Sữa Trân Châu", "bounds": [100, 900, 700, 950]}]
    assert r._query_drift_tap("click", {"target": 3}, shop, None) is None
    # the app writes the shop name with a space: "maycha" typed, "May Cha" shown (run 17c78cf3)
    spaced = [_FIELD, {"index": 39, "text": "Trà sữa May Cha - Nguyễn Duy Tr", "bounds": [210, 1150, 900, 1190]}]
    assert r._query_drift_tap("click", {"target": 39}, spaced, None) is None
    # a row the user picked on a card is their choice, whatever its spelling (run 17c78cf3)
    picked = [_FIELD, {"index": 40, "text": "Trà Sữa Matcha", "bounds": [210, 1250, 900, 1290]},
              {"index": 41, "text": "Trà Sữa Maycha - Q2", "bounds": [210, 1400, 900, 1440]}]
    r._query_drift_refused = set()
    assert r._query_drift_tap("click", {"target": 40}, picked, None)
    r._query_drift_refused, r._chosen_pick_items = set(), {"tra sua matcha"}
    assert r._query_drift_tap("click", {"target": 40}, picked, None) is None


def test_suggestion_is_not_refused_when_no_row_holds_the_typed_query():
    """L-219: nothing on the screen carries every typed word, so there is nothing better to tap."""
    r = _runner()
    listed = [
        _FIELD,
        {"index": 10, "text": "Trà Sữa Matcha", "bounds": [210, 745, 560, 805]},
        {"index": 11, "text": "Trà Sữa Sacha", "bounds": [210, 930, 530, 990]},
    ]
    args = {"target": 10}
    assert r._query_drift_tap("click", args, listed, None) is None
    assert args["target"] == 10 and not getattr(r, "_query_drift_redirect_note", None)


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
