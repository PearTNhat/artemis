"""The whole list seen while scrolling, and the way back (L-249). Names as read in run a082a63b."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from artemis.agents.flash import list_memory
from artemis.agents.flash.list_memory import (
    MORE_LABEL, ListMemory, complete_options, same_item, with_more_option, without_more_option)
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.svg_choice import ListRow

PAGES = [
    ["Trà sữa MayCha - Nguyễn D..", "Trà sữa MayCha - Nguyễn Duy Tr..", "Trà Hú - Trà Sữa Đậm Hú Hồ..."],
    ["Trà sữa MayCha Nguyễn Duy Tr..", "Trà Hú - Trà Sữa Đậm Hú Hồ..", "Trà Sữa HongKong Baley - Nguyễ.."],
    ["Trà sữa Sunday Basic - Nguy.", "Trà sữa Sunday Basic - Nguyễn D..", "Gong Cha - TTTM Estella PI.."],
    ["Hồng Trà Ngô Gia - Nguyễn...", "Hồng Trà Sữa Tam Hảo - 104 Ngu..", "Mixue Điện Biên Phủ - Hàng"],
    ["ÔLong Châu - Trà Sữa & Trà", "Trà Sữa TuiBao - Nguyễn Thị Định", "Trà Hú - Trà Sữa Đậm Hồn - 16.."],
]


def _els(page):
    return [{"index": 1, "data_kind": "text", "text": "Kết quả tìm kiếm", "bounds": [40, 200, 700, 260]}] + [{"index": 10 + i, "data_kind": "text", "text": t, "bounds": [450, 500 + 600 * i, 1150, 560 + 600 * i]}
            for i, t in enumerate(page)]


def _runner(monkeypatch, page=0):
    """A phone that shows PAGES, one per swipe."""
    r = object.__new__(FlashRunner)
    r.user_choice_enabled = True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    r._raise_if_device_offline = lambda **_: None
    r._diagnostic_log_target = lambda: (None, None)
    r.at, r.swipes, r.taps = page, [], []
    state = SimpleNamespace(indexed_elements=_els(PAGES[page]), latest_screenshot=None)

    async def execute(name, args, tc_id, st, **_kw):
        if name == "click":
            r.taps.append(next(e["text"] for e in st.indexed_elements if e["index"] == args["target"]))
        else:
            assert r.ctx._form_probe_swipe_override  # no fling
            r.swipes.append(args["direction"])
            r.at = min(len(PAGES) - 1, max(0, r.at + (1 if args["direction"] == "down" else -1)))
            st.indexed_elements = _els(PAGES[r.at])
        return SimpleNamespace(status="success", metadata={}, text_summary="")

    r.executor = SimpleNamespace(execute=execute)
    monkeypatch.setattr(list_memory, "list_rows", lambda els, w, h: [ListRow(e["text"]) for e in els if e["index"] >= 10])
    return r, state


def _scrolled_down(r, state):
    r._see_screen(state)
    asyncio.run(r._probe_list(state, "t"))
    r.swipes.clear()


def test_every_shop_of_every_screen_is_kept_once(monkeypatch):
    r, state = _runner(monkeypatch)
    _scrolled_down(r, state)
    labels = r._list_labels()
    assert len(labels) == 13  # 15 rows, two of them seen on two screens
    assert labels[:2] == PAGES[0][:2]  # two branches, one screen: two items


def test_the_card_gets_what_the_model_left_out(monkeypatch):
    r, state = _runner(monkeypatch)
    r._see_screen(state)
    card = r._complete_pick_options([{"id": "1", "label": PAGES[0][0], "detail": "4.5"}, {"id": "2", "label": PAGES[0][1]}])
    assert [o["label"] for o in card] == PAGES[0] and card[0]["detail"] == "4.5" and [o["id"] for o in card] == ["1", "2", "3"]
    _scrolled_down(r, state)
    assert len(r._complete_pick_options([{"id": str(i), "label": t} for i, t in enumerate(PAGES[4])])) == 13


def test_a_card_about_another_list_is_left_alone(monkeypatch):
    r, state = _runner(monkeypatch)
    r._see_screen(state)
    other = [{"id": "1", "label": "Size M"}, {"id": "2", "label": "Size L"}]
    assert r._complete_pick_options(other) == other


def test_a_pick_from_the_first_screen_is_scrolled_back_to_and_opened(monkeypatch):
    r, state = _runner(monkeypatch)
    _scrolled_down(r, state)
    res = asyncio.run(r._apply_pick_selection(PAGES[0][0], state, "t"))
    assert res["applied"] and r.taps == [PAGES[0][0]] and set(r.swipes) == {"up"}
    assert r._list_labels() == []  # the opened page has its own list


def test_an_item_that_is_gone_ends_the_search(monkeypatch):
    r, state = _runner(monkeypatch)
    _scrolled_down(r, state)
    r._list_memory.items[0]["label"] = "Quán đã đóng cửa"
    assert asyncio.run(r._apply_pick_selection("Quán đã đóng cửa", state, "t")) is None
    assert r.taps == [] and len(r.swipes) <= 25


def test_same_item():
    fold = str.lower
    assert same_item("Tra Sua TuiBao Nguyen Thi..", "Tra Sua TuiBao - Nguyen Thi Dinh", fold)
    assert not same_item("COMBO 3 LY SIGNATURE", "COMBO 5 LY SIGNATURE", fold)
    memory = ListMemory()
    memory.add_screen(["Branch A long name 1", "Branch A long name 1"], fold)
    assert len(memory.items) == 2


def test_show_more_is_an_instruction_not_a_pick():
    options = [{"id": "1", "label": "A"}, {"id": "2", "label": "B"}]
    card, mid = with_more_option("pick_item", options)
    assert card[-1]["label"] == MORE_LABEL and with_more_option("stuck", options)[1] is None
    assert without_more_option({"type": "option", "option_id": mid}, mid)["more"]
    both = without_more_option({"type": "options", "option_ids": ["1", mid], "labels": ["A", MORE_LABEL]}, mid)
    assert both["labels"] == ["A"]
    assert complete_options([], ["x"], str.lower) == []
