"""L-222: a tap that led away from a screen and back with nothing changed (run 22d349df looped 4 times)."""

from __future__ import annotations

import json
from pathlib import Path

from artemis.agents.flash.dead_end_guard import DeadEndGuardMixin, other_ways
from artemis.agents.flash.navigation_memory import (
    NavigationMemory,
    ScreenSig,
    action_key,
    match_level,
    route_key,
    screen_sig,
)

_RUN = json.loads((Path(__file__).parents[2] / "fixtures/navigation/run_22d349df_route_loop.json").read_text())


def _sig(texts, states=()):
    return ScreenSig(frozenset(texts), frozenset(states))


def test_screen_levels_tell_a_late_label_from_a_real_change():
    base = [f"label {c}" for c in "abcdefghijklmnop"]
    a = _sig(base)
    assert match_level(a, _sig(base)) == "exact"
    assert match_level(a, _sig(base + ["late street name"])) == "sure"  # a label that loaded late
    assert match_level(a, _sig(base + ["2"])) == "near"  # a quantity 1 -> 2 is never "the same screen"
    assert match_level(a, _sig(base, ["#4:checked"])) == "near"  # nor a ticked box
    assert match_level(a, _sig(["something else"])) is None


def test_real_run_two_ways_back_count_as_one_route():
    """Steps 5-10 of run 22d349df: 'Giao hàng' -> dialog -> 'Đã hiểu' (or Back) -> the same page, again."""
    mem = NavigationMemory()
    closed = []
    for s in _RUN:
        key = action_key(s["name"], s["args"], s["target_text"])
        exc = mem.record(screen_sig(s["pre"]), s["name"], key, s["target_text"], screen_sig(s["post"]))
        if exc:
            closed.append((s["step"], exc.label, exc.level))
    # closed by 'Đã hiểu', by Back, by 'Đã hiểu': one route, the way back is not a route of its own
    assert closed == [(6, "Giao hàng", "sure"), (8, "Giao hàng", "exact"), (10, "Giao hàng", "exact")]
    page = screen_sig(_RUN[8]["pre"])  # the page before step 9
    assert mem.routes_from(page, "click:giao hàng") == (3, 3)
    assert mem.routes_from(page, "click:about") == (0, 0)


class _Guard(DeadEndGuardMixin):
    def __init__(self, mode, folder):
        self.dead_end_mode = mode
        self._folder = folder

    def _user_choice_trace_dir(self):
        return str(self._folder)


def _replay(guard):
    notes, refusals = [], []
    for s in _RUN:
        els = [{"index": s["args"].get("target"), "text": s["target_text"]}] if s["target_text"] else []
        guard._dead_end_follow(s["name"], s["args"], els)
        refused = guard._dead_end_tap(s["name"], s["args"], els, s["pre"])
        if refused:
            refusals.append((s["step"], refused))
            break
        note = guard._dead_end_after(s["name"], s["args"], els, s["pre"], s["post"], [])
        if note:
            notes.append((s["step"], note))
    return notes, refusals


def test_shadow_mode_only_logs(tmp_path):
    notes, refusals = _replay(_Guard("shadow", tmp_path))
    assert not notes and not refusals
    events = [json.loads(line) for line in (tmp_path / "dead_end.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events].count("route_back") == 3
    assert any(e["event"] == "repeat_route" and e["label"] == "Giao hàng" for e in events)


def test_warn_and_block_modes(tmp_path):
    notes, refusals = _replay(_Guard("warn", tmp_path))
    assert [n[0] for n in notes] == [6, 8, 10] and "'Giao hàng' led away from this screen and back" in notes[0][1] and not refusals
    notes, refusals = _replay(_Guard("block", tmp_path))
    # step 9 is the 3rd 'Giao hàng' from the page after two sure returns: refused once
    assert [r[0] for r in refusals] == [9] and "Tap not sent" in refusals[0][1]
    assert _replay(_Guard("off", tmp_path)) == ([], [])


def test_other_ways_names_only_what_is_on_screen():
    text = other_ways([{"index": 5, "editable": True}, {"index": 6, "text": "x"}], ["Giao hàng"])
    assert "[5]" in text and "[6]" not in text and "'Giao hàng'" in text


# --- review fixes: suggestions only with evidence (B), one route per row (C), refused once per screen (D) ---


def test_other_ways_names_only_what_the_screen_shows():
    plain = other_ways([{"index": 3, "text": "OK"}], [])
    assert "scroll" not in plain and "tab" not in plain and "go back to the previous screen" in plain
    assert "scroll down" in other_ways([], [], scroll=True)
    at_end = other_ways([{"index": 5, "data_kind": "input"}], [], scroll=False)
    assert "the input field [5]" in at_end and "scroll down:" not in at_end and "did not move" in at_end


def test_a_swipe_on_this_screen_tells_whether_it_scrolls():
    page, moved = _sig(["a", "b", "c"]), _sig(["d", "e", "f"])
    mem = NavigationMemory()
    assert mem.scrolls(page) is None
    mem.record(page, "swipe", "swipe:down", "", moved)
    assert mem.scrolls(page) is True
    mem.record(page, "swipe", "swipe:down", "", page)  # the next swipe did nothing: the end of the page
    assert mem.scrolls(page) is False


def _row(i, y, label, name):
    return [{"index": i, "text": label, "bounds": [900, y, 1000, y + 60]},
            {"index": 100 + i, "text": name, "bounds": [100, y, 600, y + 60]}]


def test_same_label_on_different_rows_are_different_routes():
    els = _row(1, 500, "Details", "Milk tea A") + _row(2, 700, "Details", "Milk tea B")
    a = route_key("click", {"target": 1}, "Details", els[0], els)
    b = route_key("click", {"target": 2}, "Details", els[2], els)
    assert a == "click:details@milk tea a" and b == "click:details@milk tea b"
    lone = [{"index": 1, "text": "Delivery", "bounds": [0, 0, 100, 50]}]
    assert route_key("click", {"target": 1}, "Delivery", lone[0], lone) == "click:delivery"  # unique: as before
    icon = {"index": 7, "data_icon": "add", "bounds": [900, 500, 960, 560]}
    assert route_key("click", {"target": 7}, "(add icon)", icon, [icon, *els]).startswith("click:(add icon)@")


def test_a_ticking_clock_is_the_same_screen():
    base = "".join(f"<text>label {c}</text>" for c in "abcdefghij")
    one = screen_sig(f'<svg>{base}<text role="timer">Ends in 02:31:05</text></svg>')
    two = screen_sig(f'<svg>{base}<text role="timer">Ends in 02:30:58</text></svg>')
    assert match_level(one, two) == "exact"


def test_refused_once_even_when_a_label_loads_late(tmp_path):
    guard = _Guard("block", tmp_path)
    _replay(guard)  # step 9 refused
    page = _RUN[8]["pre"]
    late = page.replace("</svg>", "<text>late street label</text></svg>")
    els = [{"index": _RUN[8]["args"].get("target"), "text": "Giao hàng"}]
    assert guard._dead_end_tap("click", _RUN[8]["args"], els, late) is None  # not refused a second time


def test_the_action_after_a_note_is_logged(tmp_path):
    _replay(_Guard("shadow", tmp_path))
    events = [json.loads(line) for line in (tmp_path / "dead_end.jsonl").read_text().splitlines()]
    after = [e for e in events if e["event"] == "after_note"]
    # in the real run the model went straight back to 'Giao hàng' after each return
    assert after and after[0]["next_label"] == "Giao hàng" and after[0]["repeated"] is True


def test_selected_time_preserves_progress():
    for attrs in ("", ' data-kind="input"', ' data-state="selected"'):
        before = screen_sig(f"<svg><text{attrs}>07:30</text></svg>")
        after = screen_sig(f"<svg><text{attrs}>08:30</text></svg>")
        assert match_level(before, after) not in ("exact", "sure")


def test_shared_attribute_does_not_merge_rows():
    elements = _row(1, 500, "+", "A") + _row(2, 700, "+", "B")
    for i, y in enumerate((500, 700)):
        elements.append({"index": 20 + i, "text": "Size M", "bounds": [700, y, 850, y + 60]})
    assert route_key("click", {}, "+", elements[0], elements) == "click:+@a"
    assert route_key("click", {}, "+", elements[2], elements) == "click:+@b"
    elements[3]["text"] = "A"
    key = route_key("click", {}, "+", elements[0], elements)
    page, dialog = _sig(["A", "+"]), _sig(["X"])
    mem = NavigationMemory()
    for _ in range(2):
        mem.record(page, "click", key, "+", dialog)
        mem.record(dialog, "back", "", "", page)
    assert mem.routes_from(page, key) == (0, 2)


def test_warn_and_shadow_keep_both_warning_responses(tmp_path):
    for mode in ("warn", "shadow"):
        folder = tmp_path / mode
        folder.mkdir()
        _replay(_Guard(mode, folder))
        events = map(json.loads, (folder / "dead_end.jsonl").read_text().splitlines())
        responses = [(e["note"], e["delivered"], e["repeated"]) for e in events if e["event"] == "after_note"]
        assert responses == [("warn", mode == "warn", True)] * 2


def test_block_logs_attempt_before_refusal_then_waits_for_next_choice(tmp_path):
    guard = _Guard("block", tmp_path)
    _replay(guard)
    log = tmp_path / "dead_end.jsonl"
    events = list(map(json.loads, log.read_text().splitlines()))
    assert [e["note"] for e in events if e["event"] == "after_note"] == ["warn", "warn"]
    assert events[-1]["would_block"]
    guard._dead_end_follow("swipe", {"direction": "down"}, [])
    response = json.loads(log.read_text().splitlines()[-1])
    assert response["note"] == "block" and response["delivered"] and not response["repeated"]
