"""Run 910058aa: two entries of a shop list under one name on the card, and a topping that was ticked but had scrolled
under the photo, so the cart button was held back twice (L-332, L-333)."""

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artemis.agents.flash.list_memory import complete_options
from artemis.agents.flash.runner import FlashRunner

SHOPS = json.loads((Path(__file__).parents[2] / "fixtures/svg_choice/shops_twice_with_ad_tag_910058aa.json").read_text(encoding="utf-8"))
AD, PLAIN, MAYCHA = "Hồng Trà Ngô Gia - Nguyễn...", "Hồng Trà Ngô Gia - Nguyễn Thị Đị..", "Trà sữa MayCha - Nguyễn D.."
FOLD = object.__new__(FlashRunner)._label_fold


def _card(options):
    r = object.__new__(FlashRunner)
    r.user_choice_enabled = True
    r._screen_size = lambda _els: (1280, 2772)
    r._see_list(copy.deepcopy(SHOPS))
    return r._complete_pick_options(options)


# --- the card shows the entries as the app does (L-332) ---

@pytest.mark.parametrize("said", [
    [(PLAIN, 20), (PLAIN, 36), (MAYCHA, 50)],  # what the model sent in the run
    [(AD, 20), (PLAIN, 36), (MAYCHA, 50)],
    [(PLAIN, 36), (MAYCHA, 50)],
    [("Hồng Trà Ngô Gia - Nguyễn Thị Định", 36), (MAYCHA, 50)],
])
def test_each_entry_keeps_the_name_it_has_on_screen(said):
    card = _card([{"label": label, "index": index} for label, index in said])
    assert [o["label"] for o in card] == [AD, PLAIN, MAYCHA]
    at = {AD: 20, PLAIN: 36, MAYCHA: 50}
    assert all(o.get("index") in (None, at[o["label"]]) for o in card), card


def test_the_ad_tag_of_an_entry_is_on_the_card_and_only_there():
    details = {o["label"]: o["detail"] for o in _card([{"label": AD}, {"label": PLAIN}, {"label": MAYCHA}])}
    assert details[AD].endswith(" · QC") and details[MAYCHA].endswith(" · QC") and "QC" not in details[PLAIN]


def test_the_models_reading_of_a_single_entry_stays():
    out = complete_options([{"label": "Trà Sữa Oolong Nướng"}, {"label": "Trà Đào"}], ["Tra Sua Oolong Nuong", "Trà Đào"], FOLD)
    assert [o["label"] for o in out] == ["Trà Sữa Oolong Nướng", "Trà Đào"]


# --- a tick that scrolled out of view is looked up before the model goes on (L-333) ---

def _runner(found, *, read=True):
    r = object.__new__(FlashRunner)
    picks = [{"group": "TOPPING", "label": "Trân châu trắng", "tapped": True, "verified": False},
             {"group": "TOPPING", "label": "Vụn ốc quế", "tapped": True, "verified": True}]
    r._pending_form_selections = picks
    r._form_still_open = lambda _state: True
    r._refresh_live_state = AsyncMock(return_value=read)

    async def look(_state, _tc_id, *, recheck=False):
        assert recheck and [p["label"] for p in r._pending_form_selections] == ["Trân châu trắng"]
        r._pending_form_selections[0]["verified"] = found

    r._apply_form_selections = AsyncMock(side_effect=look)
    return r


def _summary(**kw):
    return {"applied": ["TOPPING: 'Vụn ốc quế'"], "applied_count": 1, "total_count": 2,
            "unconfirmed": ["TOPPING: 'Trân châu trắng'"], "remaining": [], **kw}


def _look_up(r, summary):
    asyncio.run(r._look_up_hidden_ticks(summary, SimpleNamespace(indexed_elements=[]), "t"))
    return summary


def test_a_tick_found_after_scrolling_back_is_applied():
    r = _runner(True)
    out = _look_up(r, _summary())
    assert out["unconfirmed"] == [] and out["applied_count"] == 2 and "TOPPING: 'Trân châu trắng'" in out["applied"]
    assert len(r._pending_form_selections) == 2 and r._pending_form_selections[0]["rechecked"]


def test_a_tick_that_is_not_there_stays_unconfirmed():
    out = _look_up(_runner(False), _summary())
    assert out["unconfirmed"] == ["TOPPING: 'Trân châu trắng'"] and out["applied_count"] == 1


@pytest.mark.parametrize("kw, read, reads", [({"unconfirmed": []}, True, 0), ({"remaining": ["x"]}, True, 0), ({}, False, 1)])
def test_no_look_when_all_is_seen_or_the_page_was_not_finished_or_cannot_be_read(kw, read, reads):
    r = _runner(True, read=read)
    _look_up(r, _summary(**kw))
    assert r._refresh_live_state.await_count == reads and not r._apply_form_selections.await_count
