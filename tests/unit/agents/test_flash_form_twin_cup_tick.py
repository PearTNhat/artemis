"""L-217: a radio pick the system credited is shown empty under its own group's title.

Trace 21687d99 (3 cups listing the same drinks): the applier ticked Cup 1's pick on Cup 2's row and recorded
Cup 1 as done; when the model asked again, the card answered "the system has already ticked every one of those
picks (confirmed)". The live screen showing Cup 1's row empty under "Chọn Ly 1" must void that credit.
"""

from __future__ import annotations

from types import SimpleNamespace

from artemis.agents.flash.form_memory import radio_shows_empty
from artemis.agents.flash.runner import FlashRunner

DRINK = "Choco Mint The Mát M"
SWIPED = SimpleNamespace(status="success", text_summary="Scrolled up.", metadata={})


def _row(i, y, state):
    radio = {"index": i, "data_kind": "radio", "text": DRINK, "data_state": state, "bounds": [86, y, 150, y + 64]}
    if state == "checked":
        radio["checked"] = True
    label = {"index": i + 1, "data_kind": "text", "text": DRINK, "bounds": [220, y + 10, 700, y + 54]}
    return [radio, label]


SCREEN = [
    {"index": 1, "data_kind": "text", "text": "Chọn Ly 1", "bounds": [49, 330, 400, 390]},
    *_row(2, 460, "unchecked"),
    {"index": 10, "data_kind": "text", "text": "Chọn Ly 2", "bounds": [49, 1750, 400, 1810]},
    *_row(11, 1890, "checked"),
]


def _runner():
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    r._form_memory = {
        "groups": [{"title": f"Chọn Ly {n}", "options": [DRINK], "chosen": [DRINK]} for n in (1, 2, 3)],
        "auto_answered": set(),
    }
    r._pending_form_selections = [
        {"group": "Chọn Ly 1", "label": DRINK, "verified": True, "tapped": True, "seen": True},
        {"group": "Chọn Ly 2", "label": DRINK, "verified": False, "seen": False},
    ]
    return r


def test_credited_pick_shown_empty_under_its_own_title_is_voided():
    r = _runner()
    r._update_form_selection_evidence(SCREEN, SCREEN, "swipe", {"direction": "up"}, SWIPED, None)
    cup1, cup2 = r._pending_form_selections
    assert cup1["verified"] is False and not cup1.get("tapped")
    assert cup2["verified"] is True  # its row under "Chọn Ly 2" is ticked


def test_radio_shows_empty_needs_an_explicit_unchecked_reading():
    radio, label = _row(2, 460, "unchecked")
    assert radio_shows_empty(label, [radio])
    assert not radio_shows_empty(label, [dict(radio, data_state="")])  # state unread: no evidence
    checked, label2 = _row(11, 1890, "checked")
    assert not radio_shows_empty(label2, [checked])
    assert not radio_shows_empty(label, [])  # no radio on the row


ORDER = [DRINK, "Choco Mint The Mát L", "Oreo Mint Đá Đập The Mát M", "Oreo Mint Đá Đập The Mát L"]


def _text(i, y, t):
    return {"index": i, "data_kind": "text", "text": t, "bounds": [220, y, 800, y + 44]}


def test_way_to_a_pick_whose_group_rows_show_but_not_its_own_row():
    """Turn 13 of 21687d99: Cup 2's title and its first row had scrolled off the top, its other rows and Cup 3's
    twin of the pick were on screen. The reminder gave no way; it must say to swipe up."""
    r = _runner()
    for g in r._form_memory["groups"]:
        g["options"] = list(ORDER)
    r._pending_form_selections = [{"group": "Chọn Ly 2", "label": DRINK, "verified": False, "seen": False}]
    screen = [
        _text(1, 360, ORDER[1]), _text(2, 500, ORDER[2]), _text(3, 640, ORDER[3]),  # Cup 2's lower rows
        {"index": 4, "data_kind": "text", "text": "Chọn Ly 3", "bounds": [49, 1510, 400, 1570]},
        _text(5, 1630, DRINK),  # Cup 3's twin
    ]
    sel = r._pending_form_selections[0]
    assert r._form_row_direction(sel, screen) == "above"
    line = r._form_choice_reminder(screen)
    assert line and "[5] is in 'Chọn Ly 3'" in line and "swipe direction='up'" in line
    # the pick's own row on screen: no way to give
    assert r._form_row_direction(sel, [_text(9, 220, DRINK), *screen]) is None
