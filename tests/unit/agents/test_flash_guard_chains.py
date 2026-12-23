"""Guards that act on the phone themselves, played over several screens with every other guard on (L-260)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artemis.agents.flash import stop_point_guard as spg
from artemis.agents.flash.navigation_memory import NavigationMemory, ScreenSig, action_key
from tests.unit.agents.flash_phone import Phone, text
from tests.unit.agents.test_flash_goal_pick_l258 import SHOPS, _reply
from tests.unit.agents.test_flash_list_rows_l256 import _screen as _cards

LIST = _cards(*SHOPS, bold=True)
PAGES = {"list": LIST, "alpha": [text(1, "About Alpha", 500)], "gamma": [text(1, "About Gamma", 500)],
         "beta": [text(1, "About Beta", 500)]}
MOVES = {("list", "Alpha shop"): "alpha", ("list", "Gamma shop"): "gamma", ("list", "Beta shop"): "beta",
         ("alpha", "back"): "list", ("gamma", "back"): "list", ("beta", "back"): "list"}


def _shops(tmp_path, monkeypatch, *, pick="Beta shop", **more):
    def answer(card):
        o = next(o for o in card["options"] if o["label"].startswith(pick))
        return {"type": "option", "option_id": o["id"], "label": o["label"]}

    return Phone(tmp_path, monkeypatch, PAGES, MOVES, "list", goal="Mở Gamma shop",
                 think=lambda _p: _reply(2, "name", "Gamma shop"), answer=answer, **more)


# --- a guard that opens an item itself


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["warn", "off"])
async def test_the_system_does_not_open_again_what_led_back(tmp_path, monkeypatch, mode):
    """The model opened the item of the goal itself and came back: opening it once more leads back again."""
    p = _shops(tmp_path, monkeypatch, mode=mode)
    await p.tap("Gamma shop")
    await p.back()
    await p.tap("Alpha shop")
    assert p.sent == ["Gamma shop", "back", "Beta shop"] and len(p.cards) == 1


@pytest.mark.asyncio
async def test_other_taps_that_end_at_one_item_are_one_loop(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    await p.tap("Alpha shop")
    assert p.at == "gamma" and not p.cards  # the first time the system may be right
    await p.back()
    await p.tap("Beta shop")
    assert p.sent == ["Gamma shop", "back", "Beta shop"] and len(p.cards) == 1
    assert p.r._nav_memory().excursions[0].source == "goal_pick"


@pytest.mark.asyncio
async def test_the_model_is_not_blamed_for_a_tap_of_the_system(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    await p.tap("Alpha shop")
    assert "Route note" not in await p.back()
    log = (tmp_path / "dead_end.jsonl").read_text()
    assert '"event": "system_tap"' in log and '"source": "goal_pick"' in log


@pytest.mark.asyncio
async def test_what_the_user_picks_is_opened_however_often(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch, pick="Gamma shop")
    await p.tap("Alpha shop")
    for _ in range(2):
        await p.back()
        await p.tap("Alpha shop")
        p.r._chosen_pick_items = set()  # a new question each time
    assert p.sent.count("Gamma shop") == 3


@pytest.mark.asyncio
async def test_a_usual_run_costs_no_more_looks_or_questions(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    before = p.looks
    await p.tap("Gamma shop")
    assert p.sent == ["Gamma shop"] and p.looks - before == 1 and p.ai <= 1 and not p.cards


# --- which way is the way back


def _s(*texts):
    return ScreenSig(frozenset(texts), frozenset())


A, A2, B, C = (_s("list", "x", "y", "z", "cart 0"), _s("list", "x", "y", "z", "cart 1"), _s("detail", "p", "q"),
               _s("photo", "r"))
DEEP = [_s(f"deep {i}", f"line {i}") for i in range(9)]
ASK, TYPE = "ask_user_choice", "input_text"


def _walk(*steps):
    mem, counted = NavigationMemory(), []
    for pre, name, label, post in steps:
        if name == ASK:
            mem.mark(name)
            continue
        exc = mem.record(pre, name, action_key(name, {}, label), label, post)
        if exc:
            counted.append(exc.label)
    return mem, counted


def _open(a):
    return a, "click", "open", B


def _back(a):
    return B, "click", "Back", a


_INTO = [(B, "click", "go", DEEP[0]), *[(DEEP[i], "click", f"n{i}", DEEP[i + 1]) for i in range(8)],
         (DEEP[8], "click", "close", B)]


@pytest.mark.parametrize("steps,counted", [
    ([_open(A), _back(A)], ["open"]),
    ([_open(A), _back(A), _open(A), _back(A)], ["open", "open"]),
    ([_open(A), (None, ASK, "", None), _back(A)], []),
    ([_open(A), (None, ASK, "", None), _back(A), _open(A), _back(A)], ["open"]),
    ([_open(A), (B, TYPE, "name", B), _back(A), _open(A), _back(A)], ["open"]),
    ([_open(A), (B, "click", "photo", C), (C, "click", "Back", B), _back(A)], ["photo", "open"]),
    ([_open(A), _back(A2), _open(A2), _back(A2)], ["open"]),  # the list had changed
    ([_open(A), *_INTO, _back(A), _open(A), _back(A)], ["open"]),  # longer than the memory
])
def test_the_way_back_is_never_the_route_that_is_blamed(steps, counted):
    assert _walk(*steps)[1] == counted


# --- "go on"


ASKS = {"type": "option", "option_id": "1"}


GO = "Tiếp tục"


def _form(title, *options, button=GO, ticked="", extra=(), box=None, error=False):
    els = [text(1, title, 220, bold=True)] if title else []
    if box is not None:
        els.append({"index": 30, "data_kind": "input", "text": box or "Note for the driver", "bounds": [60, 900, 1160, 1020],
                    "data_state": " ".join(["error"] * error + ["empty"] * (not box))})
        els += [text(31, "Please tell the driver where", 1040, data_state="error")] if error else []
    for n, o in enumerate(options):
        els += [{"index": 10 + 2 * n, "data_kind": "radio", "text": o, "bounds": [60, 420 + 120 * n, 120, 480 + 120 * n],
                 "data_state": "checked" if o == ticked else "unchecked", "checked": o == ticked}]
    els += [text(40 + n, line, 1200 + 90 * n) for n, line in enumerate(extra)]
    return [*els, {"index": 90, "data_kind": "block", "text": button, "bounds": [60, 2500, 1160, 2640]}]


def _go_on(tmp_path, monkeypatch, screens, moves, replies):
    p = Phone(tmp_path, monkeypatch, screens, moves, "one", goal="stop before ordering", answer=lambda _c: ASKS)
    p.r.user_rules = SimpleNamespace(must_not=["order"], stop_when=["the order button shows"], no_commitment=True, notes=[])
    replies = list(replies)
    p.judged = []

    def reply(_m):
        p.ai += 1
        return SimpleNamespace(content=replies.pop(0))

    p.r._resolve_safety_judge_llm = lambda: SimpleNamespace(ainvoke=AsyncMock(side_effect=reply))

    async def safe(self, **kw):
        p.judged.append(kw["action_desc"])
        return SimpleNamespace(verdict="safe", reason="", irreversible=False)

    monkeypatch.setattr(spg.TapSafetyJudge, "evaluate", safe)

    async def report():
        return await p.r._stopped_short_refusal({"status": "completed"}, p.state)

    p.report = report
    return p


NOT_YET = '{"final_control_visible": false, "next_control": 90}'
FINAL = '{"final_control_visible": true, "final_control": 90}'
ADDRESS = [f"Address line {n}" for n in range(6)]


@pytest.mark.asyncio
async def test_yes_to_one_form_is_no_yes_to_the_next_with_the_same_button(tmp_path, monkeypatch):
    p = _go_on(tmp_path, monkeypatch,
               {"one": _form("Address", extra=ADDRESS), "two": _form("Contact", extra=["Phone number", "Your full name"])},
               {("one", "Tiếp tục"): "two"}, [NOT_YET] * 2)
    await p.report()
    await p.report()
    assert p.sent.count("Tiếp tục") == 2 and len(p.cards) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("title", ["Address", ""])
async def test_a_form_that_was_held_back_and_then_filled_needs_no_second_yes(tmp_path, monkeypatch, title):
    """No state is reset by hand: the app keeps the user on the form, the box is filled, the system goes on."""
    screens = {"one": _form(title, box="", extra=ADDRESS), "error": _form(title, box="", error=True, extra=ADDRESS),
               "filled": _form(title, box="abc", extra=ADDRESS), "next": _form("Contact", extra=["Phone", "Full name"])}
    p = _go_on(tmp_path, monkeypatch, screens, {("one", GO): "error", ("filled", GO): "next"}, [NOT_YET] * 3)
    p.r._ask_after_form_error = AsyncMock(return_value="")
    await p.report()
    assert p.at == "error"
    p.at = "filled"  # the user's text was typed
    p.xml = p._show(p.state)
    await p.report()
    assert p.at == "next" and len(p.cards) == 1 and len(p.judged) == 2
    await p.report()
    assert len(p.cards) == 2  # the next page is another question


@pytest.mark.asyncio
async def test_two_answers_that_disagree_go_to_the_user(tmp_path, monkeypatch):
    """The user went on through this button; now the model calls the same button the final one."""
    p = _go_on(tmp_path, monkeypatch, {"one": _form("Address", extra=ADDRESS)}, {}, [NOT_YET, FINAL])
    await p.report()
    p.r._stop_point_go_on = None
    await p.report()
    assert len(p.cards) == 2


@pytest.mark.asyncio
async def test_a_final_button_of_another_page_with_the_same_name_is_reached(tmp_path, monkeypatch):
    p = _go_on(tmp_path, monkeypatch,
               {"one": _form("Address", extra=ADDRESS), "two": _form("Payment", extra=["Total", "Card", "Voucher", "Tip"])},
               {("one", "Tiếp tục"): "two"}, [NOT_YET, FINAL])
    await p.report()
    assert await p.report() is None and len(p.cards) == 1 and p.sent == ["Tiếp tục"]


@pytest.mark.asyncio
async def test_a_group_nobody_asked_about_holds_the_go_on_tap(tmp_path, monkeypatch):
    p = _go_on(tmp_path, monkeypatch,
               {"one": _form("Address", extra=ADDRESS),
                "two": _form("Address", "Gửi bảo vệ", "Gặp ở sảnh", ticked="Gặp ở sảnh", extra=ADDRESS)},
               {("one", "Tiếp tục"): "two"}, [NOT_YET] * 2)
    await p.report()
    p.r._stop_point_go_on = None
    note = await p.report()
    assert p.sent.count("Tiếp tục") == 1 and "Gửi bảo vệ" in note


def _lines(*n):
    return [f"Line {i}" for i in n]


@pytest.mark.asyncio
async def test_two_steps_that_share_most_lines_are_two_questions(tmp_path, monkeypatch):
    shared = ["Name A", "Address", "Phone"]
    p = _go_on(tmp_path, monkeypatch, {"one": _form("Recipient", extra=[*shared, "Note"]),
                                       "two": _form("Payment method", extra=[*shared, "Total"])},
               {("one", GO): "two"}, [NOT_YET] * 2)
    await p.report()
    await p.report()
    assert len(p.cards) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("titles", [("A page", "B page", "C page"), ("Checkout",) * 3, ("",) * 3])
async def test_a_yes_does_not_drift_from_page_to_page(tmp_path, monkeypatch, titles):
    """Each page looks half like the one before; the app's title may stay, or there is none."""
    p = _go_on(tmp_path, monkeypatch, {n: _form(t, extra=_lines(*range(k, k + 10)))
                                       for n, t, k in zip(("one", "two", "three"), titles, (0, 4, 8))},
               {("one", GO): "two", ("two", GO): "three"}, [NOT_YET] * 3)
    for _ in range(3):
        await p.report()
    assert len(p.cards) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("other,taps", [
    (_form("Contact", extra=["Phone", "Full name"]), 0),
    (_form("", extra=["Phone", "Full name"]), 0),
    (_form("Address", extra=[*ADDRESS, "Saved a moment ago"]), 1),
])
async def test_the_page_that_changed_while_the_card_was_open_is_not_tapped(tmp_path, monkeypatch, other, taps):
    p = _go_on(tmp_path, monkeypatch, {"one": _form("Address", extra=ADDRESS), "other": other}, {}, [NOT_YET])

    def answer(_card):
        p.at = "other"
        return ASKS

    p.answer = answer
    assert "Not finished yet" in await p.report()
    assert len(p.sent) == taps


@pytest.mark.asyncio
async def test_a_tap_that_changed_nothing_is_not_sent_again_by_itself(tmp_path, monkeypatch):
    p = _go_on(tmp_path, monkeypatch, {"one": _form("Address", extra=ADDRESS)}, {}, [NOT_YET] * 2)
    await p.report()
    p.r._stop_point_go_on = None  # as when the clock of the page moved on
    await p.report()
    assert len(p.cards) == 2


# --- a page that opened empty


EMPTY = {**PAGES, "gamma": [text(1, "Back", 120)]}


@pytest.mark.asyncio
async def test_a_page_that_never_loaded_is_opened_once_more(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    p.screens = EMPTY
    await p.tap("Alpha shop")
    assert "Route note" not in await p.back()
    p.screens = PAGES
    await p.tap("Alpha shop")
    assert p.sent == ["Gamma shop", "back", "Gamma shop"] and not p.cards


@pytest.mark.asyncio
async def test_a_page_that_stays_empty_is_not_opened_for_ever(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    p.screens = EMPTY
    for _ in range(3):
        await p.tap("Alpha shop")
        if p.at == "gamma":
            await p.back()
    assert p.sent.count("Gamma shop") == 2 and len(p.cards) == 1


@pytest.mark.asyncio
async def test_a_page_with_one_picture_did_open(tmp_path, monkeypatch):
    p = _shops(tmp_path, monkeypatch)
    p.screens = {**PAGES, "gamma": [{"index": 1, "data_kind": "image", "text": "", "bounds": [0, 400, 1220, 2300]}]}
    await p.tap("Alpha shop")
    await p.back()
    await p.tap("Beta shop")
    assert p.sent.count("Gamma shop") == 1 and len(p.cards) == 1


# --- the same with files: nothing here is about shops


@pytest.mark.asyncio
async def test_a_folder_of_the_goal_is_opened_once(tmp_path, monkeypatch):
    files = _cards(["Reports 2025", "12 items"], ["Reports 2026", "3 items"], ["Photos", "80 items"], bold=True)
    screens = {"list": files, "r26": [text(1, "Budget.xlsx", 500), text(2, "Plan.docx", 600)], "photos": [text(1, "IMG 1", 500)]}
    p = Phone(tmp_path, monkeypatch, screens, {("list", "Reports 2026"): "r26", ("r26", "back"): "list",
              ("list", "Photos"): "photos"}, "list", goal="Mở thư mục Reports 2026",
              think=lambda _p: _reply(2, "name", "Reports 2026"),
              answer=lambda c: next({"type": "option", "option_id": o["id"], "label": o["label"]}
                                    for o in c["options"] if o["label"] == "Photos"))
    await p.tap("Photos")
    assert p.at == "r26"
    await p.back()
    await p.tap("Photos")
    assert p.sent == ["Reports 2026", "back", "Photos"] and len(p.cards) == 1


# --- what the card leaves out


def _pair(title, first, ticked, second="Không"):
    out = [{"id": f"{first}1", "label": "Có", "group": title}, {"id": f"{first}2", "label": second, "group": title}]
    if ticked is not None:
        out[ticked]["detail"] = "already selected"
    return out


@pytest.mark.parametrize("other,left", [
    (None, ["b1", "b2"]),  # the new group is untouched
    (0, ["b1", "b2"]),  # it came with a choice made by the app
    (1, ["b1", "b2"]),
])
def test_a_new_group_with_the_options_of_an_answered_one_is_shown(other, left):
    from artemis.agents.flash.form_card_trim import without_answered_groups

    card = {"options": [*_pair("Ăn tại chỗ", "a", 0), *_pair("Lấy hoá đơn", "b", other)], "groups": [],
            "extras": {"note": {"title": "Ghi chú"}}}
    page = [{"index": n, "data_kind": "radio", "text": o["label"], "bounds": [60, 300 + 100 * n, 120, 360 + 100 * n],
             "checked": "detail" in o} for n, o in enumerate(card["options"])]
    without_answered_groups(card, ["Ghi chú"], [{"title": "Ăn tại chỗ", "options": ["Có", "Không"], "chosen": ["Có"]}], [page])
    assert [o["id"] for o in card["options"]] == left
    assert [g["title"] for g in card["answered_groups"]] == ["Ăn tại chỗ"]


# --- a refusal of one screen says nothing about the next


def test_the_same_index_on_another_screen_is_another_tap():
    from artemis.agents.flash.runner import FlashRunner

    def page(name):
        return [text(1, "Mint", 100), {"index": 5, "data_kind": "image", "text": "", "bounds": [60, 900, 400, 1240]},
                {"index": 6, "data_kind": "text", "text": name, "bold": True, "bounds": [460, 910, 1100, 960]},
                {"index": 7, "data_kind": "image", "text": "", "bounds": [60, 1400, 400, 1740]},
                {"index": 8, "data_kind": "text", "text": "Other", "bold": True, "bounds": [460, 1410, 1100, 1460]}]

    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1220, device_height=2712))

    def tap(els):
        return r._mis_aimed_tap("click", {"target": 5, "target_description": "Mint"}, els, SimpleNamespace(indexed_elements=els))

    assert tap(page("Latte")) and tap(page("Latte")) is None
    assert tap(page("Mocha"))


def test_what_holds_a_step_back():
    from artemis.agents.flash.go_on_consent import GoOnConsent

    asked = _form("Address", box="", extra=ADDRESS)
    button = asked[-1]

    def held(now):
        return GoOnConsent(GO, asked, 2712).held_back(now, button)

    assert held(_form("Address", box="", error=True, extra=ADDRESS))
    assert held([*asked[:-1], {**button, "data_state": "disabled", "unavailable": True}])  # greyed out
    assert held([{**e, "data_state": "focused"} if e["index"] == 30 else e for e in asked])  # the app went to the box
    assert held([*asked, {"index": 33, "data_kind": "input", "text": "Floor", "data_state": "empty",
                          "bounds": [60, 1800, 1160, 1900]}])  # a box that depends on another answer
    assert not held(asked) and not held(_form("Contact", box="", extra=ADDRESS[:2]))


def test_the_real_loop_is_known_when_the_shop_is_opened_the_second_time():
    """Steps 22-47 of run 2755d873: a guard opened the shop five times from one screen, over an answer of the user."""
    run = json.loads((Path(__file__).parents[2] / "fixtures/navigation/run_2755d873_shop_loop.json").read_text())
    screens = [_s(*t) for t in run["screens"]]
    mem, known, blamed = NavigationMemory(), [], []
    for s in run["steps"]:
        if s["name"] == ASK:
            mem.mark(ASK)
            continue
        key, source = action_key(s["name"], {}, s["target"]), s.get("source", "ai")
        pre = screens[s["pre"]]
        if source != "ai":
            known.append(mem.routes_from(pre, key)[0])
        exc = mem.record(pre, s["name"], key, s["target"], screens[s["post"]] if "post" in s else _s(), source)
        if exc:
            blamed.append(exc.label)
    assert known == [0, 1, 2, 2, 3] and set(blamed) == {"shop"}
