"""L-256: the text of a card goes only into its own form, by the shortest way, and is reported as it was seen."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from artemis.agents.flash import list_memory
from artemis.agents.flash.runner import FlashRunner
from tests.unit.agents.test_flash_run_5737f914 import FIELD, H, HEAD, LOW, OPTION, W

FIELDS = [{"id": "f1", "label": "Other info", "text": "abc"}]
CONTEXT = {"titles": ["address details"], "names": ["something else", "other info"]}


def _runner(pages, at, *, reads_back=True, offsets=None):
    """A phone showing ``pages[at]``; one swipe goes one page on."""
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r.pos, r.swipes, r.sent = at, [], []
    if offsets:
        r._form_probe_map = {"screens": [{"screen_idx": i, "els": p, "rows": []} for i, p in enumerate(pages)]}

    async def look(state):
        state.indexed_elements = pages[r.pos]
        return True

    async def swipe(direction, state, tc_id, span=None, why=""):
        r.swipes.append((direction, span))
        new = min(len(pages) - 1, max(0, r.pos + (1 if direction == "down" else -1)))
        moved, r.pos = new != r.pos, new
        state.indexed_elements = pages[new]
        return list_memory.MOVED if moved else list_memory.END

    async def type_plain(text, box, state, tc_id):
        r.sent.append(text)
        r._box_text_sent = True
        return reads_back

    r._refresh_live_state, r._plain_swipe, r._type_plain_box = look, swipe, type_plain
    return r, SimpleNamespace(indexed_elements=pages[at], latest_screenshot=None)


def _fill(r, state, pages=()):
    r._card_form_context = CONTEXT
    return asyncio.run(r._fill_card_fields(FIELDS, state, "t", list(pages)))


FORM = [HEAD, FIELD, OPTION]
OTHER = [{"index": 1, "data_kind": "text", "text": "Profile", "bounds": [200, 230, 620, 290]}, FIELD,
         {"index": 3, "data_kind": "text", "text": "Phone number", "bounds": [50, 900, 500, 950]}]


def test_nothing_is_typed_or_scrolled_on_another_page():
    r, state = _runner([OTHER], 0)
    state.indexed_elements = FORM  # what was read before the page changed
    out = _fill(r, state, [FORM])
    assert r.sent == [] and r.swipes == [] and out["f1"].moved


def test_the_form_itself_is_typed_into():
    r, state = _runner([FORM], 0)
    assert _fill(r, state, [FORM])["f1"].ok and r.sent == ["abc"]


def test_a_text_that_was_not_read_back_is_not_called_done():
    from artemis.agents.flash.form_extras import fields_instruction

    r, state = _runner([FORM], 0, reads_back=False)
    out = _fill(r, state, [FORM])
    assert not out["f1"].ok and out["f1"].sent
    note = r._card_fields_note(FIELDS, FIELDS, out)
    assert "already typed" not in note and "not read back" in note and "empty" in note and "type over" in note
    assert "already typed" in r._card_fields_note(FIELDS, FIELDS, {"f1": out["f1"]._replace(ok=True)})
    assert "type exactly 'abc'" in fields_instruction(FIELDS, FIELDS)


def test_a_number_the_screen_reads_otherwise_is_told_for_a_card_box_too():
    r, state = _runner([FORM], 0)
    out = _fill(r, state, [FORM])
    seen = {"f1": out["f1"]._replace(unlike=" (the screen reads '0905': compare the digits)")}
    assert "the screen reads '0905'" in r._card_fields_note(FIELDS, FIELDS, seen)
    assert "the screen reads" not in r._card_fields_note(FIELDS, FIELDS, out)


def _shifted(els, dy):
    return [{**e, "bounds": [e["bounds"][0], e["bounds"][1] + dy, e["bounds"][2], e["bounds"][3] + dy]} for e in els
            if e["bounds"][1] + dy >= 0]


_PAGE = [HEAD, FIELD, OPTION, LOW] + [
    {"index": 20 + k, "data_kind": "text", "text": f"Line number {k} of page", "bounds": [60, 900 + 260 * k, 700, 950 + 260 * k]}
    for k in range(10)]


def _view(top):
    return [e for e in _shifted(_PAGE, -top) if e["bounds"][3] <= H]


def test_the_saved_form_shows_the_way_and_the_page_is_not_pulled_past_its_top():
    r, state = _runner([_view(0), _view(700)], 1, offsets=True)
    assert _fill(r, state, [_view(0), _view(700)])["f1"].ok
    (direction, span), = r.swipes
    assert direction == "up" and span == pytest.approx(700 * 1000 / H, abs=15)


def test_a_box_below_is_reached_without_going_up_first():
    low_box = {**FIELD, "bounds": [50, 2800, 1220, 2980]}
    page = [HEAD, OPTION, LOW, low_box, *_PAGE[4:]]
    a, b = ([e for e in _shifted(page, -t) if e["bounds"][3] <= H] for t in (0, 800))
    r, state = _runner([a, b], 0, offsets=True)
    assert _fill(r, state, [a, b])["f1"].ok and [d for d, _ in r.swipes] == ["down"]
