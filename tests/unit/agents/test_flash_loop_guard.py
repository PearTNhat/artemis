# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The Flash loop guard stops a model that keeps redoing the same thing."""

from artemis.agents.flash.loop_guard import LoopGuard

PKG = "com.example.app"


def _screen(*labels):
    nodes = [
        {"package": PKG, "class": "android.widget.FrameLayout", "bounds": "[0,0][1000,1000]", "visible-to-user": "true"}
    ] + [
        {
            "package": PKG,
            "class": "android.widget.TextView",
            "bounds": f"[0,{100 * i}][1000,{100 * i + 80}]",
            "visible-to-user": "true",
            "text": t,
        }
        for i, t in enumerate(labels, 1)
    ]
    return {"elements": nodes, "width": 1000, "height": 1000}


def test_same_action_on_same_screen_warns_then_stops():
    g = LoopGuard()
    scr = _screen("Search for a city", "Clear")
    g.note("click", {"target": 4}, scr, [500, 378])
    assert g.pop_notice() is None and g.stop_reason is None
    g.note("click", {"target": 4}, scr, [502, 380])  # same control, a few units off
    g.note("click", {"target": 4}, scr, [500, 378])
    assert "Loop warning" in g.pop_notice()
    assert g.stop_reason is None  # the first tap had a different step before it
    g.note("click", {"target": 4}, scr, [500, 378])
    assert g.stop_reason and "3 times" in g.stop_reason


def test_a_redone_sequence_is_caught_on_its_repeated_steps():
    g = LoopGuard()
    home, search = _screen("Clock", "Tokyo"), _screen("Search for a city")
    for _ in range(3):
        g.note("click", {"target": 11}, home, [500, 738])
        g.note("input_text", {"text": "Helsinki", "target": 2}, search, [582, 88])
    assert g.stop_reason


def test_repetition_that_changes_the_screen_is_not_a_loop():
    g = LoopGuard()
    for qty in range(1, 8):  # tap "+" while the quantity label grows
        g.note("click", {"target": 3}, _screen("Pho", f"Quantity {qty}"), [900, 500])
    assert g.stop_reason is None and g.pop_notice() is None


def test_different_targets_and_waits_do_not_count():
    g = LoopGuard()
    scr = _screen("Settings", "Wi-Fi", "Bluetooth")
    for y in (200, 300, 400):
        g.note("click", {}, scr, [500, y])
    for _ in range(5):
        g.note("wait_for_screen_change", {}, scr)
    assert g.stop_reason is None


def test_no_tree_never_counts():
    g = LoopGuard()
    for _ in range(5):
        g.note("click", {}, None, [500, 500])
    assert g.stop_reason is None


def test_fixing_a_form_then_confirming_again_is_not_a_loop():
    """Tap confirm -> pick an option -> confirm again: the step before differs."""
    g = LoopGuard()
    scr = _screen("Delivery instructions", "Confirm address")
    for opt_y in (300, 400, 500, 600):
        g.note("click", {}, scr, [500, 936])
        g.note("click", {}, scr, [500, opt_y])
    assert g.stop_reason is None


def test_click_sequences_with_different_points_differ():
    g = LoopGuard()
    scr = _screen("Board")
    for i in range(6):
        g.note("click_sequence", {"sequence": [[100 * i, 100], [100, 100 * i]]}, scr)
    assert g.stop_reason is None


def test_oscillating_between_two_screens_warns_early_and_stops():
    """Trace cff3f998 pattern: Menu [31] <-> Basket [18] warns at 2 cycles and stops at 3."""
    g = LoopGuard()
    menu = _screen("Menu", "Add to Basket")
    basket = _screen("Basket", "Total 59.000", "Review address")
    # Cycle 1
    g.note("click", {"target": 31}, menu, [375, 930])
    g.note("click", {"target": 18}, basket, [90, 90])
    assert g.pop_notice() is None and g.stop_reason is None
    # Cycle 2 -> warns on step 4 about oscillating between two screens
    g.note("click", {"target": 31}, menu, [375, 930])
    g.note("click", {"target": 18}, basket, [90, 90])
    notice = g.pop_notice()
    assert notice and "back and forth between two screens" in notice
    assert g.stop_reason is None
    # Cycle 3 -> stops
    g.note("click", {"target": 31}, menu, [375, 930])
    g.note("click", {"target": 18}, basket, [90, 90])
    assert g.stop_reason and "oscillating" in g.stop_reason


def test_oscillating_cff3f998_ticking_clock_screen(monkeypatch):
    """Exact cff3f998 screen hashes: static menu + basket with ticking 08:08->07:50->07:30."""
    import artemis.agents.flash.loop_guard as lg

    menu_k = "abc50d445ff3c873"
    basket_keys = ["16fdd592a1ab68d7", "da2ed60397c01623", "6079b2e7ccbe3f4a"]
    monkeypatch.setattr(lg, "screen_content_key", lambda raw: raw["key"] if raw else None)

    g = LoopGuard()
    # Step 12-13: Cycle 1
    g.note("click", {"target": 31}, {"key": menu_k}, [375, 930])
    g.note("click", {"target": 18}, {"key": basket_keys[0]}, [90, 90])
    assert g.pop_notice() is None and g.stop_reason is None
    # Step 14-15: Cycle 2 (basket hash changed due to 07:50 countdown, menu stayed abc50d445ff3c873) -> warn
    g.note("click", {"target": 31}, {"key": menu_k}, [375, 930])
    g.note("click", {"target": 18}, {"key": basket_keys[1]}, [90, 90])
    notice = g.pop_notice()
    assert notice and "back and forth between two screens" in notice
    assert g.stop_reason is None
    # Step 16-17: Cycle 3 (basket 07:30) -> stop
    g.note("click", {"target": 31}, {"key": menu_k}, [375, 930])
    g.note("click", {"target": 18}, {"key": basket_keys[2]}, [90, 90])
    assert g.stop_reason and "oscillating" in g.stop_reason


# --- SVG mode: no raw tree is published, the guard keys on the SVG elements --------------------------------


def _svg_ctx(*labels):
    from types import SimpleNamespace

    els = [
        {"index": i, "text": t, "bounds": [40, 100 * i, 600, 100 * i + 60], "class": "android.widget.TextView",
         "is_svg": True, "data_kind": "text"}
        for i, t in enumerate(labels, 1)
    ]
    return SimpleNamespace(last_raw_observation=None, last_svg_observation={"elements": els, "w": 720, "h": 1280})


def test_guard_screen_falls_back_to_svg_elements():
    from artemis.agents.flash.loop_guard import guard_screen
    from artemis.workflow.targets import screen_content_key

    ctx = _svg_ctx("Size S", "Size M")
    scr = guard_screen(ctx)
    assert scr is not None and screen_content_key(scr) is not None
    assert guard_screen(_svg_ctx("Size S", "Size M")) == scr  # same screen -> same key input


def test_svg_swipe_down_up_oscillation_is_stopped():
    """Run f6b2afe6: the model swiped down, then up, then down... 20 turns; the guard saw no screen."""
    from artemis.agents.flash.loop_guard import guard_screen

    top, below = _svg_ctx("Kích cỡ", "Size S", "Size M"), _svg_ctx("Lượng đường", "Topping", "Kem cheese")
    g = LoopGuard()
    seq = [(top, "down"), (below, "up")] * 3
    for i, (ctx, d) in enumerate(seq):
        g.note("swipe", {"direction": d}, guard_screen(ctx))
        if g.stop_reason:
            break
    assert g.stop_reason and "oscillating" in g.stop_reason
    assert i < len(seq)
