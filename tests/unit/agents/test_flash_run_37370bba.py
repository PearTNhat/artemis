"""Run 37370bba (Grab combo with a note): five false refusals / slips fixed together."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from artemis.agents.flash.form_extras import note_in_box, note_seen
from artemis.agents.flash.typed_field_guard import typing_target_note

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def test_a_typed_note_read_back_without_its_last_letter_counts_as_typed():
    # the caret right after "r" ate the letter in the read-back of the note box
    assert note_seen("Dừng lại đi hết hàng r", ["Thêm lưu ý cho quán", "Dừng lại đi hết hàng"])
    assert note_seen("Dừng lại đi hết hàng r", ["dung lai di het hang r"])
    assert not note_seen("Dừng lại đi hết hàng r", ["Thêm lưu ý cho quán"])
    assert not note_seen("ít đá", ["ít"])  # a short note must be read whole


def test_the_note_box_on_the_real_screen_shows_the_note():
    from artemis.vision.svg_observation import build_svg_observation

    o = build_svg_observation((_FIX / "grab_note_typed_cursor.jpg").read_bytes())
    box = next(e["bounds"] for e in o["elements"] if e.get("focused"))
    assert note_in_box("Dừng lại đi hết hàng r", o["elements"], box)
    assert not note_in_box("Dừng lại đi hết hàng r", o["elements"], (0, 0, 500, 200))


def test_the_basket_bar_is_not_an_item_of_the_menu():
    from artemis.agents.flash.svg_choice import svg_comparable_items
    from artemis.vision.svg_observation import build_svg_observation

    o = build_svg_observation((_FIX / "grab_menu_basket_bar.jpg").read_bytes())
    items = svg_comparable_items(o["elements"], o["w"], o["h"])
    assert "COMBO 3 LY TRÁI CÂY TƯƠI" in items and not any("Giỏ hàng" in t for t in items)
    bar = [e for e in o["elements"] if e.get("pinned_bar")]
    assert bar and any("Giỏ hàng" in str(e.get("text")) for e in bar)


def test_typing_into_the_bottom_action_button_is_refused():
    els = [
        {"index": 29, "bold": True, "pinned_bar": True, "text": "Thêm vào giỏ hàng - 464.000", "kind": "block", "bounds": [82, 2489, 1202, 2668]},
        {"index": 30, "text": "", "kind": "input", "editable": True, "bounds": [50, 1640, 1140, 1910]},
        {"index": 31, "text": "Search", "kind": "block", "bounds": [50, 300, 1140, 400]},
        {"index": 32, "text": "", "kind": "checkbox", "bounds": [80, 900, 140, 960]},
    ]
    args = {"target": 29, "text": "note"}
    assert "not a text box" in typing_target_note("input_text", args, els, 1280, 2772)
    assert typing_target_note("input_text", {"target": 30, "text": "x"}, els, 1280, 2772) is None
    assert typing_target_note("input_text", {"target": 31, "text": "x"}, els, 1280, 2772) is None  # maybe a box
    assert "checkbox" in typing_target_note("input_text", {"target": 32, "text": "x"}, els, 1280, 2772)
    assert typing_target_note("click", args, els, 1280, 2772) is None


class _Verdict:
    def __init__(self, v):
        self.verdict = v


def test_an_unsure_judge_still_asks_the_user_but_the_system_does_not_tap(monkeypatch):
    """The safety judge timed out on the basket bar: the report "reached the basket" was accepted before."""
    from artemis.agents.flash import stop_point_guard as spg

    calls = {}

    class _R(spg.StopPointGuardMixin):
        user_choice_enabled = True
        user_rules = SimpleNamespace(stop_when=["checkout screen with the order button"], no_commitment=True,
                                     must_not=["do not place the order"])
        goal = "order and stop before placing it"

        def _resolve_safety_judge_llm(self):
            class _L:
                async def ainvoke(self, _m):
                    return SimpleNamespace(content='{"final_control_visible": false, "next_control": 33}')
            return _L()

        async def _ask_go_on(self, next_el, state, auto_tap=True, **_):
            calls["auto_tap"] = auto_tap
            return "asked"

    class _Judge:
        def __init__(self, **_):
            pass

        async def evaluate(self, **_):
            return _Verdict(calls.get("verdict", "unsure"))

    monkeypatch.setattr(spg, "TapSafetyJudge", _Judge)
    monkeypatch.setattr(spg, "_extract_reply_text", lambda r: r.content)
    state = SimpleNamespace(indexed_elements=[{"index": 33, "text": "Giỏ hàng 2 món"}, {"index": 1, "text": "Menu"}])
    r = _R()
    assert asyncio.run(r._stopped_short_refusal({"status": "completed"}, state)) == "asked"
    assert calls["auto_tap"] is False
    calls["verdict"] = "forbid"
    r2 = _R()
    assert asyncio.run(r2._stopped_short_refusal({"status": "completed"}, state)) is None


def test_numeric_and_truncated_notes():
    assert not note_seen("Giao tầng 1", ["Giao tầng 2"])
    assert not note_seen("Giao tầng 1", ["Giao tầng 12"])
    assert not note_seen("Giao tầng 1", ["Giao tầng 1", "2"])
    assert not note_seen("Giao tầng 1", ["Giao tầng"])
    assert not note_seen("x" * 40 + "abc", ["x" * 40])
    assert note_seen("x" * 40 + "ab", ["x" * 40])


def test_allow_uncertain_bottom_fields_but_protect_real_step_80_button():
    from artemis.vision.svg_observation import build_svg_observation

    o = build_svg_observation((_FIX / "form_bottom_action_37370bba.jpg").read_bytes())
    button = next(e for e in o["elements"] if "464.000" in e.get("text", ""))
    args = {"target": button["index"]}
    assert typing_target_note("input_text", args, o["elements"], o["w"], o["h"])
    for changes in ({"bold": False}, {"text": ""}, {"data_state": "low-contrast"}, {"focused": True},
                    {"editable": True}, {"pinned_bar": False}):
        assert typing_target_note("input_text", args, [{**button, **changes}], o["w"], o["h"]) is None
