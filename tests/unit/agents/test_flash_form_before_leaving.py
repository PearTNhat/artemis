"""Run 910058aa, address form: the user's text for a starred box was never typed, the page was swiped six times for it,
the system went on over the empty box, and a one-letter note was taken for an icon (L-334, L-335, L-336)."""

import asyncio

import pytest

from artemis.agents.flash.form_answer_scope import card_context, same_form
from artemis.agents.flash.form_box_text import TypedBox, find_text_box
from artemis.agents.flash.form_error_ask import given_for
from artemis.agents.flash.form_errors import open_required_items
from artemis.agents.flash.form_extras import note_in_box
from artemis.agents.flash.required_field_guard import required_field_note
from tests.unit.agents.flash_phone import text
from tests.unit.agents.test_flash_card_fields import _runner as _card_runner
from tests.unit.agents.test_flash_guard_chains import ADDRESS, GO, NOT_YET, _form, _go_on

W, H = 1220, 2712
TITLE = {"index": 13, "data_kind": "text", "text": "Other info *", "bounds": [54, 1001, 367, 1060]}
BOX = {"index": 17, "data_kind": "block", "text": "Other info", "bounds": [44, 1082, 1200, 1279], "editable": True,
       "data_state": "empty"}
CTA = {"index": 90, "data_kind": "block", "text": GO, "bounds": [60, 2500, 1160, 2640]}


def _switch(state):
    return {"index": 18, "data_kind": "switch", "text": "Not needed here", "bounds": [1080, 1330, 1200, 1390], "data_state": state}


# --- L-334: the star of a required box is not part of its name ---

@pytest.mark.parametrize("on_card,on_screen", [("Other info *", "Other info"), ("Other info", "Other info *"), ("Other info*", "Other info")])
def test_a_box_is_found_with_or_without_its_star(on_card, on_screen):
    assert find_text_box([TITLE, {**BOX, "text": on_screen}], on_card) is not None
    assert given_for(on_screen, {on_card: "abc"}) == "abc"


def test_a_box_of_another_name_is_not_found():
    assert find_text_box([TITLE, BOX], "Other *") is None and given_for("Other info", {"Other *": "abc"}) == ""


def test_a_card_with_starred_titles_belongs_to_the_form_that_shows_them_without():
    card = {"options": [{"label": "Meet me", "group": "Delivery instructions *"}]}
    assert same_form([text(1, "Delivery instructions", 300)], card_context(card))
    assert not same_form([text(1, "Payment method", 300)], card_context(card))


def test_a_starred_box_in_view_is_typed_into_without_a_swipe():
    page = [text(1, "Address details", 230), TITLE, BOX, text(3, "Something else", 1500)]
    r, state = _card_runner([page], 0)
    r._card_form_context = {"titles": ["address details"], "names": ["something else"]}
    out = asyncio.run(r._fill_card_fields([{"id": "f1", "label": "Other info *", "text": "abc"}], state, "t", [page]))
    assert out["f1"].ok and r.sent == ["abc"] and r.swipes == []


# --- L-335: what a form still lacks, asked in one place before its bottom button ---

def test_an_empty_starred_box_is_still_open():
    assert "Other info" in open_required_items([TITLE, BOX, CTA], H)[0]


@pytest.mark.parametrize("els", [
    [{**TITLE, "text": "Other info"}, BOX, CTA],  # not required
    [TITLE, {**BOX, "data_state": ""}, text(30, "abc", 1150), CTA],  # filled
    [TITLE, BOX, _switch("on"), CTA],  # the switch under it says it is not needed
])
def test_a_box_that_needs_nothing_is_not_open(els):
    assert open_required_items(els, H) == []


def test_a_switch_that_is_off_leaves_the_box_open():
    assert open_required_items([TITLE, BOX, _switch("off"), CTA], H)


def _note(**more):
    return required_field_note("click", 90, CTA, [TITLE, BOX, CTA], W, H, more.pop("left_empty", None), set(), **more)


def test_the_text_the_user_already_gave_is_to_be_typed_not_asked_again():
    assert "already gave 'abc'" in _note(given={"Other info *": "abc"})
    assert "already gave" not in _note()


def test_a_box_the_user_left_empty_holds_nothing_back():
    assert _note(left_empty=["Other info *"]) is None


def _address(tmp_path, monkeypatch, *extra):
    page = [text(1, "Address", 220, bold=True), *extra, *[text(40 + n, a, 1500 + 90 * n) for n, a in enumerate(ADDRESS)], CTA]
    done = _form("Contact", extra=["Phone", "Full name"])
    return _go_on(tmp_path, monkeypatch, {"one": page, "next": done}, {("one", GO): "next"}, [NOT_YET] * 2)


@pytest.mark.asyncio
async def test_the_system_does_not_go_on_over_an_empty_required_box(tmp_path, monkeypatch):
    p = _address(tmp_path, monkeypatch, TITLE, BOX)
    p.r._card_field_values = {"Other info *": "abc"}
    said = await p.report()
    assert p.sent == [] and "already gave 'abc'" in said


@pytest.mark.asyncio
async def test_the_system_does_not_go_on_before_the_users_note_is_typed(tmp_path, monkeypatch):
    p = _address(tmp_path, monkeypatch)
    p.r._pending_form_extras = {"note": "ring twice"}
    p.r._screen_shows_form = lambda _els: True
    said = await p.report()
    assert p.sent == [] and "ring twice" in said


@pytest.mark.asyncio
async def test_the_system_does_not_go_on_before_the_users_pick_is_ticked(tmp_path, monkeypatch):
    p = _address(tmp_path, monkeypatch)
    p.r._pending_form_selections = [{"group": "Where", "label": "Lobby", "tapped": False, "verified": False}]
    p.r._screen_shows_form = lambda _els: True
    said = await p.report()
    assert p.sent == [] and "Lobby" in said


@pytest.mark.asyncio
@pytest.mark.parametrize("extra,left", [((), []), ((TITLE, BOX), ["Other info *"]), ((TITLE, BOX, _switch("on")), [])])
async def test_a_complete_form_is_gone_through_at_once(tmp_path, monkeypatch, extra, left):
    p = _address(tmp_path, monkeypatch, *extra)
    p.r._fields_left_empty = left
    await p.report()
    assert p.sent == [GO] and len(p.cards) == 1


# --- L-336: one letter alone in a box is read as a picture of that letter ---

def _letter(name, x=106):
    return {"index": 8, "data_kind": "icon", "text": name, "bounds": [x, 1248, x + 19, 1274]}


NOTE = {"index": 9, "data_kind": "block", "text": "1/255", "bounds": [55, 1173, 1200, 1548]}
EMPTY_NOTE = {**NOTE, "data_kind": "input", "text": "Add a note", "editable": True, "data_state": "empty"}


@pytest.mark.parametrize("typed,icon", [("s", "(letter s icon)"), ("S", "(letter s small icon)"), ("7", "(number 7 icon)")])
def test_a_note_of_one_letter_is_seen_in_its_box(typed, icon):
    assert note_in_box(typed, [_letter(icon), NOTE], tuple(NOTE["bounds"]))
    box = TypedBox(EMPTY_NOTE, [EMPTY_NOTE], "Add a note")
    assert box.holds(typed, [_letter(icon), {**EMPTY_NOTE, "data_state": ""}])


@pytest.mark.parametrize("icon", ["(letter x icon)", "(heart icon)", "(shopping bag up icon)"])
def test_another_picture_is_not_the_note(icon):
    assert not note_in_box("s", [_letter(icon), NOTE], tuple(NOTE["bounds"]))


# --- L-335: the box is out of view, but the text for it is known and was never seen in it (turn 16 of the run) ---

def _scrolled(tmp_path, monkeypatch, *, seen=(), form=True):
    p = _address(tmp_path, monkeypatch, text(3, "Meet me", 500), text(4, "Something else", 700))
    p.r._card_field_values = {"Other info *": "abc"}
    p.r._card_fields_seen = set(seen)
    names = ["meet me", "something else"] if form else ["card number", "expiry date"]
    p.r._card_form_context = {"titles": [], "names": names}
    return p


@pytest.mark.asyncio
async def test_a_text_not_typed_yet_holds_the_go_on_once_when_its_box_is_out_of_view(tmp_path, monkeypatch):
    p = _scrolled(tmp_path, monkeypatch)
    said = await p.report()
    assert p.sent == [] and "'abc'" in said and "Other info" in said and "scroll" in said
    again = await p.report()  # said once: a box that cannot be read back does not trap the run
    assert "'abc'" not in again and f"tap [90] '{GO}' now" in again and len(p.cards) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("more", [{"seen": ["other info"]}, {"form": False}])
async def test_a_text_that_was_seen_or_is_of_another_form_holds_nothing(tmp_path, monkeypatch, more):
    p = _scrolled(tmp_path, monkeypatch, **more)
    await p.report()
    assert p.sent == [GO]


def test_the_models_own_tap_is_held_once_too(tmp_path, monkeypatch):
    p = _scrolled(tmp_path, monkeypatch)
    tap = lambda: p.r._required_field_tap("click", {"target": 90}, p.state.indexed_elements, p.state)  # noqa: E731
    assert "'abc'" in tap() and tap() is None
