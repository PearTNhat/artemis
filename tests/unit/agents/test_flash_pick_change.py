"""The newest choice of the user wins on every card (L-246, run a082a63b)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from artemis.agents.flash.pick_change import maybe_replaced, seen_item_named, without_ordinal
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_rules import UserRules, unpack_note

SHOPS = ["Trà sữa MayCha - Nguyễn Duy Tr..", "Trà Hú - Trà Sữa Đậm Hú Hồ..", "Trà Sữa TuiBao - Nguyễn Thị Định"]


class _LLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def ainvoke(self, messages):
        self.prompts.append(messages[0].content)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(content=reply)


def _runner(*replies):  # user_choice_enabled is off: no card
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace()
    r.user_rules = UserRules(must_do=["Ứng dụng Grab", "Trà sữa maycha"], must_not=["Không đặt hàng"])
    r.llm = _LLM(*replies)
    r._resolve_safety_judge_llm = lambda: r.llm
    r._note_seen_items(SHOPS)
    return r


def test_a_shop_named_on_a_stuck_card_replaces_the_pick_and_the_goal_line():
    r = _runner('{"replaced": [1]}')
    r._remember_pick_answer(["Trà sữa MayCha - Nguyễn Duy T"])
    r._chosen_pick_items = {r._label_fold("Trà sữa MayCha - Nguyễn Duy T")}
    note = asyncio.run(r._change_of_mind("stuck", {"type": "custom", "text": "2. Trà Sữa TuiBao - Nguyễn Thị Định"}))
    assert note[0] == SHOPS[2] and "TuiBao" in note[1]
    assert r.user_rules.must_do == ["Ứng dụng Grab", 'User pick: "Trà Sữa TuiBao - Nguyễn Thị Định"']
    assert r.user_rules.must_not == ["Không đặt hàng"]
    assert not any("maycha" in c for c in r._chosen_pick_items)


def test_show_me_more_is_not_a_pick():
    r = _runner('{"item": null}')
    assert asyncio.run(r._item_chosen_by_text("cho tôi xem thêm vài món nữa đi")) is None
    r = _runner(TimeoutError(), TimeoutError())  # no model: the words name no seen item
    assert asyncio.run(r._item_chosen_by_text("cho tôi xem thêm vài món nữa đi")) is None


def test_a_name_that_is_not_listed_is_still_a_pick():
    r = _runner('{"item": "Gong Cha"}')
    assert asyncio.run(r._item_chosen_by_text("Gong Cha")) == "Gong Cha"


def test_a_name_cut_by_the_screen_is_found_without_a_model():
    r = _runner()
    assert asyncio.run(r._item_chosen_by_text("Trà sữa MayCha - Nguyễn Duy T")) == SHOPS[0]
    assert r.llm.prompts == []


def test_an_instruction_on_a_stuck_card_changes_nothing():
    r = _runner('{"item": null}')
    r._remember_pick_answer([SHOPS[0]])
    before = list(r.user_rules.must_do)
    assert asyncio.run(r._change_of_mind("stuck", {"type": "option", "label": "Tìm kiếm lại"})) is None
    assert r.user_rules.must_do == before


@pytest.mark.parametrize("reply", [TimeoutError(), "no json", '{"replaced": []}', '{"replaced": [9]}'])
def test_a_goal_line_stays_when_the_model_does_not_say_replaced(reply):
    r = _runner(reply, reply)
    asyncio.run(r._settle_goal_lines(SHOPS[2]))
    assert "Trà sữa maycha" in r.user_rules.must_do


def test_a_pick_that_fits_the_goal_costs_no_question():
    assert maybe_replaced(["tra sua maycha", "ung dung grab"], "tra sua may cha - nguyen duy") == []
    assert maybe_replaced(["tra sua maycha", "ung dung grab"], "tra sua tuibao") == [0]


def test_the_words_of_the_earlier_pick_are_unpinned():
    r = _runner()
    r._remember_pick_answer(["Gong Cha"])
    r.user_rules.add_note("Gong Cha")
    r.user_rules.add_note("ít đường")
    r._pick_note_text = "Gong Cha"
    r._remember_pick_answer([SHOPS[2]])
    assert [unpack_note(n)[1] for n in r.user_rules.notes] == ["ít đường"]


def test_name_matching_is_not_ambiguous():
    items = [("tra sua a - quan 1", "A1"), ("tra sua a - quan 2", "A2")]
    assert seen_item_named("tra sua a", items) is None
    assert seen_item_named("tra sua a - quan 2", items) == "A2"
    assert without_ordinal("2. Abc") == "Abc" and without_ordinal("7 Eleven") == "7 Eleven"


def _cards(monkeypatch, option):
    from artemis.agents.flash import commitment_gate

    cards = []

    async def _wait(**kw):
        cards.append(kw)
        return {"type": "option", "option_id": option}, 0.0

    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: _wait)
    return cards


@pytest.mark.parametrize("option,kept", [("1", False), ("2", True), ("3", True)])
def test_without_the_model_the_user_settles_the_conflict(monkeypatch, option, kept):
    """Two shops in MUST DO cannot both be shown at the end: the run would fail (review of L-246)."""
    cards = _cards(monkeypatch, option)
    r = _runner(TimeoutError(), TimeoutError())
    r.user_choice_enabled = True
    r._user_choice_trace_dir = lambda: "/nonexistent"
    back = asyncio.run(r._settle_goal_lines(SHOPS[2], SHOPS))
    assert bool(back) is (option == "2")
    assert len(cards) == 1 and ("Trà sữa maycha" in r.user_rules.must_do) is kept


def test_a_brand_without_a_common_word_is_checked_through_the_list():
    r = _runner('{"replaced": [1]}')
    r.user_rules.must_do[:] = ["Ứng dụng Grab", "Quán MayCha"]
    asyncio.run(r._settle_goal_lines("Phúc Long", [*SHOPS, "Phúc Long"]))
    r._remember_pick_answer(["Phúc Long"])
    assert r.user_rules.must_do == ["Ứng dụng Grab", 'User pick: "Phúc Long"']
