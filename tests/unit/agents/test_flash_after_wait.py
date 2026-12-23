"""The user touches the phone while a card is open (L-269). Pictures, ticks and row matching are the real code."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from artemis.agents.flash.after_wait import frame_changed, tap_still_aims
from artemis.agents.flash.form_applier import extract_probe_screen_rows
from artemis.agents.flash.user_choice import _validate_multi_answer_with_reason, build_pending_choice_payload
from artemis.agents.flash.user_rules import UserRules
from artemis.mcp.commitment_gate import TargetMovedError
from tests.unit.agents.flash_phone import H, W, Phone, picture_of, text

ROW = 150
NAMES = ["Aloe", "Pearl", "Jelly", "Flan"]
SEND = "Add to cart"


def _page(groups, ticked=(), *, scroll=0, gone=()):
    """``groups``: {title: names}; ``ticked``: "title/name"; ``gone``: rows whose tick cannot be read."""
    els, y = [], 900 - scroll
    for title, names in groups.items():
        els.append(text(len(els), title, y, bold=True))
        for n in names:
            y += ROW
            key = f"{title}/{n}"
            els.append(text(len(els), n, y))
            els.append({"index": len(els), "text": "", "hit": key, "data_kind": "checkbox",
                        "bounds": [1100, y, 1160, y + 60], "checked": key in ticked,
                        "data_state": "" if key in gone else "checked" if key in ticked else "unchecked"})
        y += ROW
    els.append({**text(len(els), SEND, 2350, kind="block"), "pinned_bar": True})
    return [{**e, "center": [(e["bounds"][0] + e["bounds"][2]) // 2, (e["bounds"][1] + e["bounds"][3]) // 2]} for e in els]


TOPPING = {"Topping": NAMES}


def _phone(tmp_path, monkeypatch, pages, moves, picks, answer, *, groups=TOPPING, start="form", probe=None):
    p = Phone(tmp_path, monkeypatch, pages, moves, start, goal="Buy a drink", think=lambda _p: "{}", answer=answer)
    r = p.r
    els = pages[probe or start]
    listed = [{"title": t, "options": [{"label": n} for n in ns]} for t, ns in groups.items()]
    r._form_probe_map = {
        "start_els": els, "pinned_keys": set(), "scrolled": 0, "span": 520, "at_bottom": False,
        "group_titles": list(groups), "screens": [{"screen_idx": 0, "els": els, "rows": extract_probe_screen_rows(
            els, listed, list(range(len(listed))), W, H)}]}
    r._note_form_asked([{"label": n} for ns in groups.values() for n in ns])
    r._form_memory = {"groups": [{"title": t, "options": list(ns), "chosen": [lb for g, lb in picks if g == t]}
                                 for t, ns in groups.items()]}
    r._pending_form_selections = [{"group": g, "label": lb, "seen": True, "tapped": True, "verified": False, "sent": 1}
                                  for g, lb in picks]
    return p


def _missing(*names):
    def answer(card):
        rows = [o for o in card["options"] if any(n in o["label"] for n in names)]
        return {"type": "options", "option_ids": [o["id"] for o in rows], "labels": [o["label"] for o in rows]}
    return answer


NOTHING_MISSING = _missing("Không thiếu")


async def _send_twice(p):
    await p.tap(SEND)  # the first time the model is told to look again
    return await p.tap(SEND)


@pytest.mark.asyncio
async def test_what_the_user_did_not_speak_of_stays_unconfirmed(tmp_path, monkeypatch):
    names = ["Aloe", "Pearl", "Jelly"]
    blind = {f"Topping/{n}" for n in names}
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING, gone=blind)}, {}, [("Topping", n) for n in names],
               _missing("Aloe", "Pearl"))
    await _send_twice(p)
    assert len(p.cards) == 1 and p.cards[0]["multi_select"]
    assert not next(s for s in p.r._pending_form_selections if s["label"] == "Jelly")["verified"]
    assert SEND not in p.sent and "Topping/Jelly" not in p.sent


@pytest.mark.asyncio
async def test_an_empty_box_is_ticked_without_asking(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING), "ok": _page(TOPPING, {"Topping/Pearl"})},
               {("form", "Topping/Pearl"): "ok"}, [("Topping", "Pearl")], NOTHING_MISSING)
    await _send_twice(p)
    assert p.sent == ["Topping/Pearl"] and not p.cards
    assert p.r._pending_form_selections[0]["verified"]


@pytest.mark.asyncio
async def test_a_tick_that_is_there_after_all_costs_no_question(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING, {"Topping/Pearl"})}, {}, [("Topping", "Pearl")],
               NOTHING_MISSING)
    await _send_twice(p)
    assert p.sent == [SEND] and not p.cards


@pytest.mark.asyncio
async def test_same_names_in_two_groups(tmp_path, monkeypatch):
    groups = {"Cup one": ["Aloe", "Pearl"], "Cup two": ["Aloe", "Pearl"]}
    blind = {"Cup one/Aloe", "Cup two/Aloe"}
    p = _phone(tmp_path, monkeypatch, {"form": _page(groups, gone=blind)}, {},
               [("Cup one", "Aloe"), ("Cup two", "Aloe")], _missing("Cup two"), groups=groups)
    await _send_twice(p)
    assert [o["label"] for o in p.cards[0]["options"]][1:] == ["Cup one: Aloe", "Cup two: Aloe"]
    assert p.sent == ["Cup two/Aloe"]


def _user_goes_to(where, then):
    def answer(card):
        PHONE[0].at = where
        return then(card)
    return answer


PHONE = [None]


async def _while_card_open(tmp_path, monkeypatch, pages, moves, where, then, **kw):
    blind = _page(TOPPING, gone={"Topping/Pearl"})
    p = PHONE[0] = _phone(tmp_path, monkeypatch, {"form": blind, **pages}, moves, [("Topping", "Pearl")],
                          _user_goes_to(where, then), **kw)
    return p, await _send_twice(p)


@pytest.mark.asyncio
async def test_the_user_ticks_it_while_the_card_is_open(tmp_path, monkeypatch):
    p, _ = await _while_card_open(tmp_path, monkeypatch, {"done": _page(TOPPING, {"Topping/Pearl"})}, {}, "done",
                                  _missing("Pearl"))
    assert p.sent == [] and p.r._pending_form_selections[0]["verified"]


@pytest.mark.asyncio
async def test_the_user_scrolls_by_exactly_one_row(tmp_path, monkeypatch):
    p, _ = await _while_card_open(
        tmp_path, monkeypatch,
        {"down": _page(TOPPING, scroll=ROW), "ok": _page(TOPPING, {"Topping/Pearl"}, scroll=ROW)},
        {("down", "Topping/Pearl"): "ok"}, "down", _missing("Pearl"))
    assert p.sent == ["Topping/Pearl"] and p.at == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize("then", [_missing("Pearl"), NOTHING_MISSING])
async def test_the_user_opens_another_form_with_the_same_button(tmp_path, monkeypatch, then):
    other = {"Ice": ["None", "Pearl"], "Sugar": ["Low", "Full"]}
    p, note = await _while_card_open(tmp_path, monkeypatch, {"other": _page(other)}, {}, "other", then)
    assert p.sent == [] and "not sent" in note


@pytest.mark.asyncio
async def test_nobody_touches_the_phone_and_all_is_there(tmp_path, monkeypatch):
    p, _ = await _while_card_open(tmp_path, monkeypatch, {}, {}, "form", NOTHING_MISSING)
    assert p.sent == [SEND]


@pytest.mark.asyncio
async def test_the_system_taps_again_once_and_then_leaves_it_to_the_user(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING, gone={"Topping/Pearl"})}, {}, [("Topping", "Pearl")],
               _missing("Pearl"))
    for _ in range(6):
        note = await p.tap(SEND)
    assert p.sent.count("Topping/Pearl") == 1 and SEND not in p.sent
    assert "the user selects it" in note


@pytest.mark.asyncio
async def test_a_refused_tap_is_no_try(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING, gone={"Topping/Pearl"})}, {}, [("Topping", "Pearl")],
               _missing("Pearl"))
    real = p.r.executor.execute

    async def refuse(name, args, tc_id, state, **kw):
        if name == "click" and "apply" in tc_id:
            return SimpleNamespace(status="error", text_summary="Not sent: the target moved", screenshot_bytes=None)
        return await real(name, args, tc_id, state, **kw)

    p.r.executor.execute = refuse
    await _send_twice(p)
    assert p.r._pending_form_selections[0]["sent"] == 1 and not p.r._pending_form_selections[0]["tapped"]


@pytest.mark.asyncio
async def test_confirmed_picks_cost_nothing(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, {"form": _page(TOPPING, {"Topping/Pearl"})}, {}, [("Topping", "Pearl")], None)
    p.r._pending_form_selections[0]["verified"] = True
    looks, ai = p.looks, p.ai
    await p.tap(SEND)
    assert p.sent == [SEND] and not p.cards and p.looks - looks == 1 and p.ai == ai


# --- the first card of a form, and the card of a list


async def _form_card(tmp_path, monkeypatch, pages, moves, where):
    p = PHONE[0] = Phone(tmp_path, monkeypatch, {"form": _page(TOPPING), **pages}, moves, "form", goal="Buy a drink",
                         think=lambda _p: "{}", answer=_user_goes_to(where, _missing("Pearl")))
    await p.turn("ask_user_choice", kind="form_options", question="Topping?", multi_select=True,
                 options=[{"label": n, "group": "Topping", "group_rule": "Optional, max 4"} for n in NAMES])
    assert len(p.cards) == 1
    return p, [s for s in p.sent if "/" in s]


@pytest.mark.asyncio
@pytest.mark.parametrize("where,taps", [("form", ["Topping/Pearl"]), ("done", []), ("down", ["Topping/Pearl"]),
                                        ("other", [])])
async def test_the_answer_of_a_form_card_meets_the_screen_of_now(tmp_path, monkeypatch, where, taps):
    pages = {"done": _page(TOPPING, {"Topping/Pearl"}), "down": _page(TOPPING, scroll=ROW),
             "ok": _page(TOPPING, {"Topping/Pearl"}, scroll=ROW), "other": _page({"Ice": ["None", "Pearl"]})}
    moves = {("form", "Topping/Pearl"): "done", ("down", "Topping/Pearl"): "ok", ("other", "Ice/Pearl"): "form"}
    p, sent = await _form_card(tmp_path, monkeypatch, pages, moves, where)
    assert sent == taps
    assert p.at == {"form": "done", "down": "ok"}.get(where, where)


def _shop_card(where):
    def answer(card):
        PHONE[0].at = where
        o = next(o for o in card["options"] if o["label"].startswith("Beta shop"))
        return {"type": "option", "option_id": o["id"], "label": o["label"]}
    return answer


@pytest.mark.asyncio
async def test_a_picked_item_is_found_again_after_the_list_moved(tmp_path, monkeypatch):
    from tests.unit.agents.test_flash_guard_chains import LIST, MOVES, PAGES

    one_card = 300
    moved = [{**e, "bounds": [e["bounds"][0], e["bounds"][1] - one_card, e["bounds"][2], e["bounds"][3] - one_card]}
             for e in LIST]
    moved = [{**e, "index": e["index"] + 40} for e in moved]  # the numbers of the old screen name nothing now
    p = PHONE[0] = Phone(tmp_path, monkeypatch, {**PAGES, "moved": moved},
                         {**MOVES, ("moved", "Beta shop"): "beta"}, "list", goal="Open a shop",
                         think=lambda _p: "{}", answer=_shop_card("moved"))
    await p.turn("ask_user_choice", kind="pick_item", question="Which?",
                 options=[{"label": n} for n in ("Alpha shop", "Gamma shop", "Beta shop")])
    assert p.at == "beta"


@pytest.mark.asyncio
async def test_the_recorded_step_shows_the_screen_that_was_tapped(tmp_path, monkeypatch):
    from tests.unit.agents.test_flash_goal_pick_l258 import _reply
    from tests.unit.agents.test_flash_guard_chains import LIST, MOVES, PAGES

    moved = [{**e, "bounds": [e["bounds"][0], e["bounds"][1] - 300, e["bounds"][2], e["bounds"][3] - 300]} for e in LIST]
    p = PHONE[0] = Phone(tmp_path, monkeypatch, {**PAGES, "moved": moved}, {**MOVES, ("moved", "Beta shop"): "beta"},
                         "list", goal="Open a shop", think=lambda _p: _reply(0, "", ""), answer=_shop_card("moved"))
    p.r.ctx.data_engine = MagicMock(current_session_id="s")
    steps = []
    monkeypatch.setattr(p.r, "_record_action_step", lambda *a, **_k: steps.append(a[5]) or 1)
    await p.tap("Alpha shop")
    assert p.at == "beta" and steps == [picture_of(moved)]


# --- "yes, tap it" was said about one screen


def _approve(where):
    def answer(_card):
        PHONE[0].at = where
        return {"type": "option", "option_id": "1"}
    return answer


def _order(total, *, button="Place order"):
    return [text(0, "16:20", 20), text(1, "Order summary", 400), text(2, "Milk tea", 600), text(3, "Total", 800),
            text(4, total, 900), text(5, button, 2350, kind="block")]


@pytest.mark.asyncio
@pytest.mark.parametrize("where,allowed", [("order", True), ("later", True), ("dearer", False), ("other", False)])
async def test_an_approval_holds_for_the_screen_it_was_given_on(tmp_path, monkeypatch, where, allowed):
    """The button stands at the same place and looks the same on every one of these screens."""
    later = [{**e, "text": "16:21"} if e["text"] == "16:20" else e for e in _order("78.000")]
    other = [text(0, "16:20", 20), text(1, "Flight to Rome", 400), text(2, "Two bags", 600), text(3, "Seat", 800),
             text(4, "12A", 900), text(5, "Place order", 2350, kind="block")]
    pages = {"order": _order("78.000"), "later": later, "dearer": _order("178.000"), "other": other}
    p = PHONE[0] = Phone(tmp_path, monkeypatch, pages, {}, "order", goal="Buy a drink", answer=_approve(where))
    ask = p.r._confirm_flagged_tap(action_name="click", target_label="Place order", verdict="unsure", reason="r",
                                   state=p.state)
    if allowed:
        assert await ask == (True, None)
    else:
        with pytest.raises(TargetMovedError):
            await ask


@pytest.mark.asyncio
async def test_the_models_own_doubt_is_settled_for_one_screen_too(tmp_path, monkeypatch):
    p = PHONE[0] = Phone(tmp_path, monkeypatch, {"order": _order("78.000"), "dearer": _order("178.000")}, {}, "order",
                         goal="Buy a drink", answer=_approve("dearer"))
    p.r.user_rules, p.r.executor.commitment_mode = UserRules(must_not=["Do not order"]), "ask"
    for _ in range(2):  # the first time it is refused without a card
        note = await p.r._rule_check_tap("click", {"target": 5, "target_description": "Place order"},
                                         {"effect": "orders", "violates": "yes"}, p.state)
    assert len(p.cards) == 1 and "screen has changed" in note and True not in p.r._rule_tap_answers.values()


# --- the two comparisons


def test_one_new_tick_is_a_change_and_the_clock_is_not():
    a, b = picture_of(_page(TOPPING)), picture_of(_page(TOPPING, {"Topping/Flan"}))
    clock = text(99, "10:42", 20)
    assert frame_changed(a, b) and not frame_changed(a, a) and frame_changed(a, None)
    assert not frame_changed(a, picture_of([*_page(TOPPING), clock]))


def test_a_planned_tap_holds_only_on_the_same_screen():
    els = _page(TOPPING)
    send = {"target": els[-1]["index"]}

    def aims(now):
        return tap_still_aims("click", send, els, now, W, H)

    assert aims([{**e, "index": e["index"] + 5} for e in els])
    assert not aims(_page(TOPPING, {"Topping/Flan"})) and not aims(_page({"Ice": NAMES[:2]})) and not aims([])


def test_the_card_takes_several_answers():
    pending = build_pending_choice_payload(
        choice_id="c", session_id=None, kind="form_options", question="?", multi_select=True, allow_auto=False,
        options=[{"id": "1", "label": "none"}, {"id": "2", "label": "A"}, {"id": "3", "label": "B"}])

    def check(ids):
        return _validate_multi_answer_with_reason({"type": "options", "option_ids": ids}, pending)[0]

    assert check(["2", "3"])["option_ids"] == ["2", "3"] and check(["1"])
    assert "auto" not in [o["id"] for o in pending["options"]]
