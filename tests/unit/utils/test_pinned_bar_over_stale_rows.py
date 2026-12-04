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
"""L-094: a pinned bottom bar drawn over list rows the tree still reports.

Real dump of run 78c276ab turn 10 (Grab item sheet): the RecyclerView runs to
y=2691 under "Add to Basket - 42.000", which has no node. Swipes started on the
bar and never scrolled (the required group below stayed hidden, the form probe
stopped after one swipe), and the bar's OCR line overlapped the stale node
"Chọn Topping ly 1", counted as covered, was never read, so the model borrowed
the cut-off radio [28] for the button.
"""

from __future__ import annotations

import json
from pathlib import Path

from artemis.utils.visualization import format_minimal_list_with_elements, merge_ocr_into_list
from artemis.workflow.fingerprint import normalize
from artemis.workflow.targets import safe_swipe_in_norm

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens" / "grab_item_sheet_pinned_bar.json"
W, H = 1280, 2772

# What the screenshot shows on each OCR line in the bottom part (read from the image).
_READS = {
    2276: "Trà Lựu Nho Mẫu Đơn Đá Xay",
    2322: "+4.000",
    2418: "You'll save 33.000đ after the discount.",
    2556: "Add to Basket - 42.000",
}


def _data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _refine(lines):
    return [next((v for top, v in _READS.items() if abs(ln["box"][1] - top) < 8), "") for ln in lines]


def test_vertical_swipe_starts_above_the_pinned_bar():
    norm = normalize(_data()["ui_tree"], width=W, height=H)
    up = safe_swipe_in_norm(norm, direction="up")
    down = safe_swipe_in_norm(norm, direction="down")
    assert up is not None and down is not None
    assert up[1] <= 800 and up[3] < up[1]  # finger starts above the bar (it used to start at 892)
    assert down[3] <= 800 and down[1] < down[3]
    assert up[1] - up[3] >= 150


def test_bar_text_over_a_stale_row_is_read_and_listed():
    data = _data()
    text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    merged, stats = merge_ocr_into_list(text, elements, data["ocr"], W, H, _refine)
    assert 'ocr "Add to Basket - 42.000"' in merged
    # A row the tree lists with the same wording stays the tree's (no OCR duplicate).
    assert "Trà Lựu Nho Mẫu Đơn Đá Xay" not in stats["added_texts"]


def test_without_a_reader_covered_bottom_lines_stay_dropped():
    data = _data()
    text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    merged, _ = merge_ocr_into_list(text, elements, data["ocr"], W, H, None)
    assert "Add to Basket" not in merged


def test_ocr_overlaid_bar_caps_swipe_above_its_top_and_survives_icons():
    data = _data()
    text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    # Also simulate an unlabeled icon sitting at the bottom where the bar draws.
    elements.append({
        "index": 99, "center": [640, 2580], "text": "", "bounds": [500, 2540, 800, 2620],
        "class": "android.widget.ImageView", "is_icon": True,
    })
    merged, _ = merge_ocr_into_list(text + "\n[99] (icon) 390,916,625,945", elements, data["ocr"], W, H, _refine)
    assert 'ocr "Add to Basket - 42.000"' in merged
    overlaid = [el for el in elements if el.get("ocr_overlaid")]
    assert overlaid, "expected overlaid OCR elements on the pinned bar"

    # A taller overlaid bar (top at 700/1000) should cap the swipe <= 700 - 40 = 660.
    tall_elements = list(elements) + [{
        "index": 100, "center": [640, 2000], "text": "Tall Pinned Banner",
        "bounds": [40, int(H * 0.70), 1240, int(H * 0.72)],
        "is_ocr": True, "ocr_virtual": True, "ocr_overlaid": True,
    }]
    norm = normalize(data["ui_tree"], width=W, height=H)
    up = safe_swipe_in_norm(norm, direction="up", indexed_elements=tall_elements, screen_width=W, screen_height=H)
    assert up is not None and up[1] <= 660


def test_swipe_retries_mid_container_and_reports_neutral_when_still_stuck():
    import asyncio
    from types import SimpleNamespace
    from artemis.mcp.action_executor import McpActionExecutor
    from artemis.mcp.action_types import ActionResult

    data = _data()
    xml_text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)

    def _run_case(move_on_second: bool):
        ctx = SimpleNamespace(
            last_raw_observation={"elements": data["ui_tree"], "width": W, "height": H, "seq": 1},
            data_engine=None,
            device=SimpleNamespace(device_width=W, device_height=H),
        )
        ex = McpActionExecutor(ctx, actuator=SimpleNamespace(extensions=lambda: (), controller=None), agent_name="flash")
        ex._wait_screen_settled = lambda *_a, **_kw: asyncio.sleep(0)
        calls: list[dict] = []

        class _Sess:
            started = True

            async def call(self, name, args):
                calls.append(dict(args))
                return ActionResult.success(name, "ok")

            async def observe(self, settle_ms=0, include_image=False, persist=True):
                moved = move_on_second and len(calls) >= 2
                els = (
                    [{"index": 1, "text": "Group 2 below", "bounds": [50, 500, 500, 580], "center": [275, 540]}]
                    if moved
                    else elements
                )
                txt = '[1] "Group 2 below"' if moved else xml_text
                return SimpleNamespace(
                    ok=True, hierarchy_ok=True, elements=els, elements_text=txt,
                    width=W, height=H, screenshot_path=None, scrollable=True, message="ok", timed_out=False,
                )

        ex._session = _Sess()
        ex._last_elements_signature = ex._elements_signature(elements)
        state = SimpleNamespace(
            indexed_elements=elements,
            indexed_points=[e["center"] for e in elements],
            latest_screenshot=None,
            screen_scrollable=True,
        )
        res = asyncio.run(ex.execute("swipe", {"direction": "down"}, "tc_swipe", state, index_elements=elements))
        return ex, calls, res

    # Case 1: first swipe blocked by pinned bar, mid-container retry succeeds.
    ex1, calls1, res1 = _run_case(move_on_second=True)
    assert len(calls1) == 2
    assert calls1[0]["start"][0] != calls1[1]["start"][0]
    assert calls1[1]["start"][1] < calls1[0]["start"][1]
    assert "moved toward its BOTTOM" in res1.text_summary
    assert ex1.scroll_edge_state() is None

    # Case 2: both swipes fail -> neutral message with both points, no BOTTOM edge claim.
    ex2, calls2, res2 = _run_case(move_on_second=False)
    assert len(calls2) == 2
    assert "The screen did not move when swiped from" in res2.text_summary
    assert "BOTTOM edge" not in res2.text_summary
    assert ex2.scroll_edge_state() is None


def test_fresh_page_swipe_up_reverses_once_but_same_page_radio_click_does_not():
    import asyncio
    from types import SimpleNamespace
    from artemis.mcp.action_executor import McpActionExecutor
    from artemis.mcp.action_types import ActionResult

    data = _data()
    xml_text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)

    def _make_exec(screen_ref):
        ctx = SimpleNamespace(
            last_raw_observation={"elements": data["ui_tree"], "width": W, "height": H, "seq": 1},
            data_engine=None,
            device=SimpleNamespace(device_width=W, device_height=H),
        )
        ex = McpActionExecutor(ctx, actuator=SimpleNamespace(extensions=lambda: (), controller=None), agent_name="flash")
        ex._wait_screen_settled = lambda *_a, **_kw: asyncio.sleep(0)
        calls: list[tuple[str, dict]] = []

        class _Sess:
            started = True

            async def call(self, name, args):
                calls.append((name, dict(args)))
                return ActionResult.success(name, "ok")

            async def observe(self, settle_ms=0, include_image=False, persist=True):
                els, txt = screen_ref["els"], screen_ref["txt"]
                return SimpleNamespace(
                    ok=True, hierarchy_ok=True, elements=els, elements_text=txt,
                    width=W, height=H, screenshot_path=None, scrollable=True, message="ok", timed_out=False,
                )

        ex._session = _Sess()
        state = SimpleNamespace(
            indexed_elements=screen_ref["els"],
            indexed_points=[e["center"] for e in screen_ref["els"]],
            latest_screenshot=None,
            screen_scrollable=True,
        )
        return ex, calls, state

    # 1) New page opened by click replacing most labels -> swipe(up) stuck twice reverses once to down.
    old_els = [{"index": 1, "text": "Home item", "bounds": [50, 200, 400, 300], "center": [225, 250]}]
    screen1 = {"els": old_els, "txt": '[1] "Home item"'}
    ex1, calls1, st1 = _make_exec(screen1)
    ex1._fresh_screen_unscrolled = False
    ex1._last_elements_signature = ex1._elements_signature(old_els)
    screen1["els"], screen1["txt"] = elements, xml_text  # click opens the item sheet
    asyncio.run(ex1.execute("click", {"target": 1}, "tc_open", st1, index_elements=old_els))
    assert ex1._fresh_screen_unscrolled is True
    calls1.clear()
    res1 = asyncio.run(ex1.execute("swipe", {"direction": "up"}, "tc_up1", st1, index_elements=elements))
    assert [c[0] for c in calls1] == ["swipe", "swipe", "swipe", "swipe"]
    assert "just opened" in res1.text_summary and "scrolled down instead" in res1.text_summary

    # 2) Same-page radio click (78c276ab turn 19->20) after prior swipe -> stays unscrolled=False, no reversal.
    screen2 = {"els": elements, "txt": xml_text}
    ex2, calls2, st2 = _make_exec(screen2)
    ex2._fresh_screen_unscrolled = False
    ex2._last_elements_signature = "old_sig_before_radio"
    # Radio click changes signature slightly (e.g. checked state) while keeping all labels.
    ex2._last_elements_signature = ex2._elements_signature(elements) + "|checked"
    asyncio.run(ex2.execute("click", {"target": 1}, "tc_radio", st2, index_elements=elements))
    assert ex2._fresh_screen_unscrolled is False
    calls2.clear()
    res2 = asyncio.run(ex2.execute("swipe", {"direction": "up"}, "tc_up2", st2, index_elements=elements))
    assert len(calls2) == 2  # initial + mid-container retry, NO reversal
    assert "The screen did not move when swiped from" in res2.text_summary
    assert "just opened" not in res2.text_summary

    # 3) Explicit start/end swipe -> no retry, no reversal.
    calls2.clear()
    res3 = asyncio.run(
        ex2.execute(
            "swipe",
            {"start": [500, 600], "end": [500, 300], "target_description": "clear list area"},
            "tc_custom",
            st2,
            index_elements=elements,
        )
    )
    assert res3.status == "success", res3.text_summary
    assert len(calls2) == 1
    assert "just opened" not in res3.text_summary

    # 4) Scrolled page -> "See more" keeps old labels and adds >10 new ones -> no reversal.
    base_els = [
        {"index": i, "text": f"Existing {i}", "bounds": [50, 200 + i * 60, 400, 250 + i * 60], "center": [225, 225 + i * 60]}
        for i in range(1, 5)
    ] + [e for e in elements if e.get("class") == "androidx.recyclerview.widget.RecyclerView"][:1]
    expanded_els = list(base_els) + [
        {"index": 20 + i, "text": f"Extra {i}", "bounds": [50, 500 + i * 50, 400, 540 + i * 50], "center": [225, 520 + i * 50]}
        for i in range(12)
    ]
    screen4 = {"els": base_els, "txt": "base"}
    ex4, calls4, st4 = _make_exec(screen4)
    ex4._fresh_screen_unscrolled = False
    ex4._last_elements_signature = ex4._elements_signature(base_els)
    screen4["els"], screen4["txt"] = expanded_els, "expanded"
    asyncio.run(ex4.execute("click", {"target": 1}, "tc_seemore", st4, index_elements=base_els))
    assert ex4._fresh_screen_unscrolled is False
    calls4.clear()
    res4 = asyncio.run(ex4.execute("swipe", {"direction": "up"}, "tc_up4", st4, index_elements=expanded_els))
    assert len(calls4) == 2 and "just opened" not in res4.text_summary

    # 5) A sheet just opened (flag on, never swiped) -> BACK to the previous page,
    #    which Android restores at its old scroll position -> the flag goes off and
    #    a stuck swipe up is not reversed with an "at its top" claim. Every
    #    spelling of the key counts.
    for key in ("BACK", "KEYCODE_BACK", "back"):
        screen5 = {"els": elements, "txt": xml_text}
        ex5, calls5, st5 = _make_exec(screen5)
        ex5._fresh_screen_unscrolled = True
        ex5._last_elements_signature = "other_page_sig"
        asyncio.run(ex5.execute("press_key", {"key": key}, "tc_back", st5, index_elements=elements))
        assert ex5._fresh_screen_unscrolled is False, key
        calls5.clear()
        res5 = asyncio.run(ex5.execute("swipe", {"direction": "up"}, "tc_up5", st5, index_elements=elements))
        assert len(calls5) == 2 and "just opened" not in res5.text_summary, key

    # 6) Control: another key that changes the screen (HOME) does mark a fresh page.
    screen6 = {"els": elements, "txt": xml_text}
    ex6, _, st6 = _make_exec(screen6)
    ex6._fresh_screen_unscrolled = False
    ex6._last_elements_signature = "other_page_sig"
    asyncio.run(ex6.execute("press_key", {"key": "HOME"}, "tc_home", st6, index_elements=elements))
    assert ex6._fresh_screen_unscrolled is True


# --- L-099: an empty pinned bar node in the tree marks the rows it covers ---


def _n(bounds, text="", cls="android.widget.TextView", **kw):
    l, t, r, b = bounds
    return {"bounds": f"[{l},{t}][{r},{b}]", "text": text, "class": cls, "package": "app", **kw}


def _sheet_screen(bar_after_list=True):
    # Live Grab item page (2026-12-03): RecyclerView rows, then (outside its
    # subtree) an empty full-width View pinned over the list bottom.
    rows = [
        _n((0, 1364, 1280, 2720), cls="androidx.recyclerview.widget.RecyclerView", scrollable="true"),
        _n((172, 2149, 686, 2226), "Trà Nho Mẫu Đơn Đá Xay L"),
        _n((172, 2265, 760, 2423), "Trà Lựu Nho Mẫu Đơn Đá Xay L"),
        _n((30, 2265, 152, 2423), cls="android.view.View", clickable="true"),
        _n((40, 2528, 435, 2647), "Chọn Topping ly 1"),
    ]
    bar = [
        _n((0, 52, 1280, 2720), cls="androidx.compose.ui.platform.ComposeView"),
        _n((0, 2342, 1280, 2720), cls="android.view.View"),
        _n((386, 2545, 893, 2610), "Add to Basket - 42.000"),
    ]
    return rows + bar if bar_after_list else rows[:1] + bar[1:2] + rows[1:]


def test_empty_pinned_bar_marks_rows_under_it():
    from artemis.utils.visualization import find_pinned_bar_cover

    nodes = _sheet_screen()
    covered, top = find_pinned_bar_cover(nodes, 1280, 2772)
    assert top == 2342
    texts = {n.get("text") for n in nodes if id(n) in covered}
    assert "Trà Lựu Nho Mẫu Đơn Đá Xay L" in texts and "Chọn Topping ly 1" in texts
    assert "Trà Nho Mẫu Đơn Đá Xay L" not in texts and "Add to Basket - 42.000" not in texts

    text, elements, _ = format_minimal_list_with_elements(nodes, 1280, 2772, compact=True)
    by_text = {e.get("text"): e for e in elements}
    assert by_text["Trà Lựu Nho Mẫu Đơn Đá Xay L"].get("under_bar") is True
    assert not by_text["Add to Basket - 42.000"].get("under_bar")
    assert any(e.get("under_bar") and not e.get("text") for e in elements)  # the radio
    assert "under bottom bar" in text


def test_bar_inside_list_subtree_or_full_page_is_not_a_cover():
    from artemis.utils.visualization import find_pinned_bar_cover

    # A footer row that belongs to the list (inside its subtree) covers nothing.
    assert find_pinned_bar_cover(_sheet_screen(bar_after_list=False), 1280, 2772)[0] == set()
    # A dialog/page over most of the list is not a bar (other checks own it).
    page = _sheet_screen()[:5] + [_n((0, 1400, 1280, 2720), cls="android.view.View")]
    assert find_pinned_bar_cover(page, 1280, 2772)[0] == set()
    # A bottom nav laid out below the list does not overlap it.
    nav = _sheet_screen()[:1] + [_n((0, 1364, 1280, 2500), cls="androidx.recyclerview.widget.RecyclerView", scrollable="true")]
    nav += [_n((172, 2300, 760, 2400), "Row"), _n((0, 2500, 1280, 2720), cls="android.view.View")]
    assert find_pinned_bar_cover(nav[1:], 1280, 2772)[0] == set()


# --- L-101: run 80dbe8d5 step 17 (helper v1.2.1). The bar has no full-width node:
# only its message text and its button are listed, inside the list's bounds,
# after the list rows. Its drawn edge (2342 px) is 65 px above the message text.

COMBO = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens" / "grab_combo_bar_children_only.json"


def _combo_elements():
    data = json.loads(COMBO.read_text(encoding="utf-8"))
    _text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    return _text, elements


def test_bar_listed_only_as_its_content_still_covers_rows():
    text, elements = _combo_elements()
    by_text = {e.get("text"): e for e in elements if e.get("text")}
    # The row the run tapped 3 times: label and radio sit on the bar's edge.
    assert by_text["Oreo Mint (Đá Đập) The Mát M"].get("under_bar") is True
    assert by_text["Oreo Mint (Đá Đập) The Mát L"].get("under_bar") is True
    radio = next(e for e in elements if not e.get("text") and e.get("bounds") == [39, 2272, 195, 2415])
    assert radio.get("under_bar") is True
    # Rows above the bar stay tappable; the bar's own content is not "under" itself.
    assert not by_text["Choco Mint The-Mát L"].get("under_bar")
    assert not by_text["Add to Basket - 95.000"].get("under_bar")
    assert not by_text["You'll save 10.000₫ after the discount."].get("under_bar")
    assert "under bottom bar" in text


def test_list_without_a_bar_has_no_cover():
    from artemis.utils.visualization import find_pinned_bar_cover

    data = json.loads(COMBO.read_text(encoding="utf-8"))
    no_bar = [n for n in data["ui_tree"] if n.get("text") not in ("You'll save 10.000₫ after the discount.", "Add to Basket - 95.000")]
    no_bar = [n for n in no_bar if n.get("bounds") != "[78,2486][1202,2668]"]
    covered, top = find_pinned_bar_cover(no_bar, W, H)
    assert covered == set() and top is None


def test_bar_whose_text_fits_inside_one_row_still_covers_rows():
    """Run 7cbf0d0c step 19: 'You'll save…' lies inside the row above it; a tap on the
    'Trân Châu Trắng' checkbox at 920‰ hit 'Add to Basket' and closed the form."""
    data = json.loads((COMBO.parent / "grab_item_bar_text_inside_row.json").read_text(encoding="utf-8"))
    _text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    by_text = {e.get("text"): e for e in elements if e.get("text")}
    for covered in ("Trân Châu Trắng", "Pudding Trứng Sữa"):
        assert by_text[covered].get("under_bar") is True
    box = next(e for e in elements if not e.get("text") and e.get("bounds") == [39, 2478, 195, 2621])
    assert box.get("under_bar") is True
    assert not by_text["Sợi Pha Lê"].get("under_bar")
    assert not by_text["Add to Basket - 57.000"].get("under_bar")


def test_bar_listed_only_as_an_inset_button_covers_half_hidden_row():
    """Run 6c8abf4c turn 3: the bar is one 88%-wide button inside the last row; '50 Đá' is
    half under it and 'Đá Riêng' fully. A half-hidden row counts as covered."""
    data = json.loads((COMBO.parent / "grab_item_bar_inset_button.json").read_text(encoding="utf-8"))
    _text, elements, _ = format_minimal_list_with_elements(data["ui_tree"], W, H, compact=True)
    by_text = {e.get("text"): e for e in elements if e.get("text")}
    assert by_text["50 Đá"].get("under_bar") is True
    assert by_text["Đá Riêng"].get("under_bar") is True
    assert not by_text["Không Đá"].get("under_bar")
    assert not by_text["Add to Basket - 42.000"].get("under_bar")
