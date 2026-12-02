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

"""Unit tests for Pillar G: Event-driven waiting, cross-screen targeting, and Anchor Guard."""

import asyncio
import base64
import io
from unittest.mock import AsyncMock, Mock
from PIL import Image, ImageDraw
import pytest

from artemis.mcp.action_executor import McpActionExecutor, _ArgError
from artemis.mcp.action_types import ActionCode
from artemis.mcp.actuators.adb import AdbActuator
from artemis.utils.screen_diff import (
    compare_screen_pixels,
    compare_xml_hierarchy,
    find_matching_text_elements,
    flatten_hierarchy,
    mask_noise,
    unaccent,
)


def _make_executor(width=1080, height=2400):
    ctx = Mock()
    ctx.device.device_width = width
    ctx.device.device_height = height
    actuator = Mock()
    actuator.controller = Mock()
    actuator.extensions.return_value = []
    return McpActionExecutor(ctx, actuator=actuator)


def _indexed_state():
    state = Mock()
    state.indexed_elements = [
        {
            "index": 1,
            "center": [540, 400],
            "text": "Order summary",
            "bounds": [100, 350, 980, 450],
            "class": "android.widget.TextView",
        },
        {
            "index": 2,
            "center": [540, 1200],
            "text": "Review address",
            "bounds": [100, 1150, 980, 1250],
            "class": "android.widget.Button",
        },
        {
            "index": 3,
            "center": [540, 2000],
            "text": "Place order",
            "bounds": [100, 1950, 980, 2050],
            "class": "android.widget.Button",
        },
    ]
    state.indexed_points = [[540, 400], [540, 1200], [540, 2000]]
    state.latest_ui_hierarchy = None
    return state


# --- Target text & Anchor Guard tests ------------------------------------------------


def test_target_text_resolves_to_element_center():
    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    # click with target_text="Review address"
    wire_name, wire_args, _, recorded = executor._translate(
        "click", {"target_text": "Review address"}, state
    )
    assert wire_name == "click"
    # center [540, 1200] in 1000x2000 => [540, 600] in 0-1000 normalized
    assert wire_args["target"] == [540, 600]
    assert recorded["target_text"] == "Review address"
    assert recorded["snapped_to_text"] == "Review address"


def test_target_text_anchor_guard_fails_when_not_found():
    executor = _make_executor()
    state = _indexed_state()
    with pytest.raises(_ArgError) as excinfo:
        executor._translate("click", {"target_text": "Non-existent text"}, state)
    assert "Anchor Guard: target_text 'Non-existent text' for click was not found on screen" in str(excinfo.value)


def test_target_text_commitment_guard_aborts_sensitive_action():
    executor = _make_executor()
    state = _indexed_state()
    with pytest.raises(_ArgError) as excinfo:
        executor._translate("click", {"target_text": "Place order"}, state)
    assert "Commitment Guard" in str(excinfo.value)


def test_target_text_ambiguity_guard_aborts_when_multiple_matches():
    executor = _make_executor()
    state = Mock()
    state.indexed_elements = [
        {"index": 1, "center": [100, 200], "text": "Select", "bounds": [50, 150, 150, 250]},
        {"index": 2, "center": [100, 600], "text": "Select", "bounds": [50, 550, 150, 650]},
    ]
    with pytest.raises(_ArgError) as excinfo:
        executor._translate("click", {"target_text": "Select"}, state)
    assert "ambiguous" in str(excinfo.value)


def test_unaccented_matching():
    assert unaccent("Đặt hàng") == "dat hang"
    assert unaccent("Tài khoản") == "tai khoan"
    assert unaccent("Đang tải...") == "dang tai..."

    elements = [
        {"text": "Đặt hàng", "bounds": [100, 100, 400, 200], "center": [250, 150]}
    ]
    matches = find_matching_text_elements(elements, "dat hang")
    assert len(matches) == 1
    assert matches[0]["text"] == "Đặt hàng"


# --- Event-driven wait tool tests ----------------------------------------------------


def test_wait_tools_translation():
    executor = _make_executor()
    state = _indexed_state()

    # wait_for_screen_change
    wire_name, wire_args, _, _ = executor._translate(
        "wait_for_screen_change", {"timeout_s": 20, "region": [100, 200, 800, 900]}, state
    )
    assert wire_name == "wait_for_screen_change"
    assert wire_args["timeout_ms"] == 20000
    assert wire_args["region"] == [100, 200, 800, 900]

    # wait_for_text
    wire_name, wire_args, _, _ = executor._translate(
        "wait_for_text", {"text": ["Ready", "Sẵn sàng"], "timeout_s": 10}, state
    )
    assert wire_name == "wait_for_text"
    assert wire_args["text"] == ["Ready", "Sẵn sàng"]
    assert wire_args["timeout_ms"] == 10000
    assert wire_args["wait_state"] == "appear"

    # wait_until_gone
    wire_name, wire_args, _, _ = executor._translate(
        "wait_until_gone", {"text": "Loading...", "timeout_s": 12}, state
    )
    assert wire_name == "wait_for_text"
    assert wire_args["text"] == "Loading..."
    assert wire_args["timeout_ms"] == 12000
    assert wire_args["wait_state"] == "disappear"


@pytest.mark.asyncio
async def test_adb_actuator_wait_for_text_success_and_timeout():
    ctx = Mock()
    ctx.device.device_width = 1080
    ctx.device.device_height = 2400
    actuator = AdbActuator(ctx)

    # Mock screen data response
    mock_data = Mock()
    mock_data.width = 1080
    mock_data.height = 2400
    mock_data.elements = [
        {"text": "Order confirmed", "bounds": [100, 200, 500, 300], "center": [300, 250]}
    ]
    mock_data.base64 = None
    actuator.controller.get_screen_data = AsyncMock(return_value=mock_data)

    # 1. Successful appear
    res = await actuator.wait_for_text("Order confirmed", wait_state="appear", timeout_ms=500)
    assert res.ok is True
    assert "Found text 'Order confirmed'" in res.message

    # 2. Timeout appear (soft handover: returns ok=True with [TIMEOUT_REACHED] and counter)
    res = await actuator.wait_for_text("Missing header", wait_state="appear", timeout_ms=300)
    assert res.ok is True
    assert "[TIMEOUT_REACHED]" in res.message
    assert "chưa thấy xuất hiện text" in res.message
    assert "lần chờ thứ 1" in res.message

    # 3. Repeated timeout increments wait count
    res2 = await actuator.wait_for_text("Missing header", wait_state="appear", timeout_ms=300)
    assert res2.ok is True
    assert "lần chờ thứ 2" in res2.message

    # 4. Interactive action resets wait counter
    await actuator.click(500, 500)
    assert actuator._wait_count == 0
    assert actuator._cumulative_wait_s == 0.0


@pytest.mark.asyncio
async def test_adb_actuator_wait_for_screen_change_detected():
    ctx = Mock()
    ctx.device.device_width = 1080
    ctx.device.device_height = 2400
    actuator = AdbActuator(ctx)

    img1 = Image.new("RGB", (1080, 2400), color="white")
    buf1 = io.BytesIO()
    img1.save(buf1, format="JPEG")
    b64_1 = base64.b64encode(buf1.getvalue()).decode("utf-8")

    img2 = Image.new("RGB", (1080, 2400), color="blue")
    buf2 = io.BytesIO()
    img2.save(buf2, format="JPEG")
    b64_2 = base64.b64encode(buf2.getvalue()).decode("utf-8")

    data1 = Mock(base64=b64_1, width=1080, height=2400, elements=[])
    data2 = Mock(base64=b64_2, width=1080, height=2400, elements=[])

    # First returns data1 (stabilization), then data2 (change detected)
    actuator.controller.get_screen_data = AsyncMock(side_effect=[data1, data1, data2])

    res = await actuator.wait_for_screen_change(timeout_ms=3000)
    assert res.ok is True
    assert "Screen visually changed" in res.message or "Screen changed" in res.message


def test_crop_region_strict_x1_y1_x2_y2():
    from artemis.utils.screen_diff import crop_region

    img = Image.new("RGB", (1000, 1000), color="white")
    # AI specifies chessboard: x from 0 to 1000, y from 300 to 750 => [0, 300, 1000, 750]
    cropped = crop_region(img, [0, 300, 1000, 750], width=1000, height=1000)
    # Width must be 1000, height must be 450 (750 - 300)
    assert cropped.size == (1000, 450)


@pytest.mark.asyncio
async def test_wait_until_gone_empty_xml_does_not_declare_gone():
    ctx = Mock()
    ctx.device.device_width = 1080
    ctx.device.device_height = 2400
    actuator = AdbActuator(ctx)

    # 1. First poll: Spinner is present
    data_with_spinner = Mock(
        elements=[{"text": "Đang tìm tài xế...", "bounds": [100, 200, 500, 300]}],
        width=1080,
        height=2400,
    )
    # 2. Second poll: XML glitch (empty list) -> should NOT trigger gone!
    data_glitch_empty = Mock(elements=[], width=1080, height=2400)
    # 3. Third poll: Spinner is still present!
    # 4. Fourth & Fifth poll: Gone for real with normal content present
    data_normal_content = Mock(
        elements=[{"text": "Tài xế Nguyễn Văn A", "bounds": [100, 200, 500, 300]}],
        width=1080,
        height=2400,
    )

    actuator.controller.get_screen_data = AsyncMock(
        side_effect=[
            data_with_spinner,
            data_glitch_empty,
            data_with_spinner,
            data_normal_content,
            data_normal_content,
        ]
    )

    res = await actuator.wait_until_gone("Đang tìm tài xế", timeout_ms=5000)
    assert res.ok is True
    assert "disappeared from screen" in res.message


def test_compare_xml_hierarchy_with_region_filtering():
    from artemis.utils.screen_diff import compare_xml_hierarchy

    # Region: lower half of screen [0, 500, 1000, 1000]
    region = [0, 500, 1000, 1000]
    width = 1000
    height = 1000

    # Header changed at y=100 (outside region)
    el1 = [{"text": "Title 1", "bounds": [100, 50, 900, 150]}]
    el2 = [{"text": "Title 2", "bounds": [100, 50, 900, 150]}]

    changed, _ = compare_xml_hierarchy(el1, el2, region=region, width=width, height=height)
    assert changed is False, "Changes outside region must be ignored"

    # Board changed at y=700 (inside region)
    el3 = [{"text": "Knight e4", "bounds": [100, 650, 300, 750]}]
    el4 = [{"text": "Knight f6", "bounds": [100, 650, 300, 750]}]

    changed_inside, diff = compare_xml_hierarchy(el3, el4, region=region, width=width, height=height)
    assert changed_inside is True, "Changes inside region must be detected"
    assert "added: ['Knight f6']" in diff


def test_compare_screen_pixels_cell_threshold_default():
    from artemis.utils.screen_diff import compare_screen_pixels

    img1 = Image.new("RGB", (100, 100), color="black")
    img2 = Image.new("RGB", (100, 100), color="black")
    draw = ImageDraw.Draw(img2)
    # Draw a tiny dot (less than 20 cells when downscaled to 64x64)
    draw.rectangle([5, 5, 8, 8], fill="white")

    changed, cells = compare_screen_pixels(img1, img2)
    # Default cell_threshold=20 rejects tiny changes
    assert changed is False
    assert cells < 20


def test_status_bar_mask_height_4_percent():
    from artemis.utils.screen_diff import mask_noise

    img = Image.new("L", (1000, 2000), color=255)
    masked = mask_noise(img, elements=[], width=1000, height=2000)
    pixels = masked.load()

    # 4% of 2000 is 80px. Top 80px should be masked (0), while pixel at y=85 should still be 255
    assert pixels[500, 40] == 0  # inside status bar
    assert pixels[500, 90] == 255  # below status bar, app content preserved


def test_occlusion_guard_injects_flag_in_elements():
    from artemis.utils.visualization import format_minimal_list_with_elements

    # Overlapping elements: idx 1 and idx 2 overlap > 50%
    fused = [
        {
            "text": "List item",
            "bounds": "[100,1000][900,1200]",
            "class": "android.view.View",
        },
        {
            "text": "Floating button",
            "bounds": "[700,1050][900,1200]",
            "class": "android.widget.Button",
        },
    ]
    _, elements, _ = format_minimal_list_with_elements(fused, width=1000, height=2000)
    occluded_els = [el for el in elements if el.get("occluded")]
    assert len(occluded_els) > 0, "Occluded element must have el['occluded'] == True"

    # Now verify Anchor Guard in McpActionExecutor rejects occluded best match
    executor = _make_executor(width=1000, height=2000)
    state = Mock()
    state.indexed_elements = elements
    state.indexed_points = [el["center"] for el in elements]
    state.latest_ui_hierarchy = None

    with pytest.raises(_ArgError) as excinfo:
        executor._translate("click", {"target_text": occluded_els[0]["text"]}, state)
    assert "is occluded or obscured" in str(excinfo.value)


def test_is_interactive_boolean_string():
    from artemis.utils.visualization import format_minimal_list_with_elements

    # Node with string "false" for checked
    node = {
        "text": "Inactive option",
        "bounds": "[100,500][900,600]",
        "checked": "false",
        "clickable": "false",
        "focusable": "false",
        "class": "android.widget.TextView",
    }
    # Many items to trigger > 80 threshold
    fused = [
        {
            "text": f"Item {i}",
            "bounds": f"[100,{i*10}][900,{i*10+8}]",
            "clickable": "true",
            "class": "android.widget.TextView",
        }
        for i in range(85)
    ]
    fused.append(node)

    _, elements, _ = format_minimal_list_with_elements(fused, width=1000, height=2000)
    last_el = next((e for e in elements if e.get("text") == "Inactive option"), None)
    # Since checked="false" is not truthy, it is filtered out above 100 items if non-interactive
    assert last_el is not None
    assert last_el.get("checked") == "false"


def test_flatten_hierarchy_nested_structures():
    # 1. Empty / falsy
    assert flatten_hierarchy([]) == []
    assert flatten_hierarchy(None) == []

    # 2. Already flat list
    flat_input = [{"text": "A"}, {"text": "B"}]
    assert flatten_hierarchy(flat_input) == [{"text": "A"}, {"text": "B"}]

    # 3. Single root dict with children
    tree_input = {
        "text": "Root",
        "children": [
            {"text": "Child 1"},
            {"text": "Child 2", "children": [{"text": "Grandchild 1"}]},
        ],
    }
    flattened = flatten_hierarchy(tree_input)
    assert len(flattened) == 4
    assert [n["text"] for n in flattened] == ["Root", "Child 1", "Child 2", "Grandchild 1"]
    assert "children" not in flattened[0]
    assert "children" not in flattened[2]

    # 4. List of nested nodes
    list_trees = [
        {"text": "R1", "children": [{"text": "C1"}]},
        {"text": "R2", "children": [{"text": "C2"}]},
    ]
    flattened_list = flatten_hierarchy(list_trees)
    assert len(flattened_list) == 4
    assert [n["text"] for n in flattened_list] == ["R1", "C1", "R2", "C2"]


@pytest.mark.asyncio
async def test_target_text_ambiguity_guard_with_fresh_observe_data():
    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()

    # Fresh observation returns two elements matching "Confirm" at distant centers: [200, 500] and [800, 500]
    fresh_elements = [
        {
            "index": 1,
            "text": "Confirm",
            "center": [200, 500],
            "bounds": [100, 450, 300, 550],
            "class": "android.widget.Button",
        },
        {
            "index": 2,
            "text": "Confirm",
            "center": [800, 500],
            "bounds": [700, 450, 900, 550],
            "class": "android.widget.Button",
        },
    ]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock()
    session_mock.observe = AsyncMock()
    obs_mock = Mock()
    obs_mock.ok = True
    obs_mock.hierarchy_ok = True
    obs_mock.elements = fresh_elements
    obs_mock.screenshot_path = None
    obs_mock.elements_text = ""
    session_mock.observe.return_value = obs_mock

    executor._session = session_mock

    res = await executor.execute("click", {"target_text": "Confirm"}, "call_ambiguity", state)
    assert res.status == "error"
    assert "ambiguous" in res.text_summary
    assert "2 matches found at different positions" in res.text_summary


@pytest.mark.asyncio
async def test_target_text_updates_state_indexed_elements_with_processed_format():
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()

    # Fresh observation returns properly processed elements with center, index, bounds
    fresh_elements = [
        {
            "index": 1,
            "text": "Search settings",
            "center": [500, 300],
            "bounds": [100, 250, 900, 350],
            "class": "android.widget.EditText",
        }
    ]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))
    session_mock.observe = AsyncMock()
    obs_mock = Mock()
    obs_mock.ok = True
    obs_mock.hierarchy_ok = True
    obs_mock.elements = fresh_elements
    obs_mock.screenshot_path = None
    obs_mock.elements_text = ""
    session_mock.observe.return_value = obs_mock

    executor._session = session_mock

    res = await executor.execute("click", {"target_text": "Search settings"}, "call_ok", state)
    assert res.status == "success"

    # state.indexed_elements was updated with processed elements from observe(), not raw nodes
    assert len(state.indexed_elements) == 1
    assert state.indexed_elements[0]["center"] == [500, 300]
    assert state.indexed_elements[0]["index"] == 1
    assert state.indexed_points == [[500, 300]]



def _live_session(elements, *, hierarchy_ok=True, ok=True):
    from artemis.mcp.action_types import ActionResult

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))
    obs_mock = Mock()
    obs_mock.ok = ok
    obs_mock.hierarchy_ok = hierarchy_ok
    obs_mock.elements = elements
    obs_mock.screenshot_path = None
    obs_mock.elements_text = ""
    session_mock.observe = AsyncMock(return_value=obs_mock)
    return session_mock


@pytest.mark.asyncio
async def test_target_text_never_falls_back_to_the_stale_turn_snapshot(monkeypatch):
    """The text exists only on the screen the turn started on ("Review address"
    in the snapshot); the live screen no longer shows it. The tap must be refused
    rather than land on the old position on the new screen."""
    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    live_elements = [
        {
            "index": 1,
            "text": "Address details",
            "center": [500, 300],
            "bounds": [100, 250, 900, 350],
            "class": "android.widget.TextView",
        }
    ]
    session_mock = _live_session(live_elements)
    executor._session = session_mock
    monkeypatch.setattr("artemis.mcp.action_executor.asyncio.sleep", AsyncMock())

    res = await executor.execute("click", {"target_text": "Review address"}, "call_stale", state)

    assert res.status == "error"
    assert "was not found on screen" in res.text_summary
    session_mock.call.assert_not_called()
    # The state now mirrors the live screen, not the stale snapshot.
    assert [el["text"] for el in state.indexed_elements] == ["Address details"]


@pytest.mark.asyncio
async def test_target_text_refused_when_live_screen_cannot_be_observed(monkeypatch):
    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    session_mock = _live_session([], hierarchy_ok=False, ok=False)
    executor._session = session_mock
    monkeypatch.setattr("artemis.mcp.action_executor.asyncio.sleep", AsyncMock())

    res = await executor.execute("click", {"target_text": "Review address"}, "call_blind", state)

    assert res.status == "error"
    assert "could not observe the live screen" in res.text_summary
    session_mock.call.assert_not_called()


def test_focused_full_page_webview_is_not_masked_so_board_changes_are_seen():
    """Regression (trace a2bd7a07, lichess in Chrome): the WebView is focused and
    spans the page. Masking every focused element blacked out the whole board in
    both frames, so wait_for_screen_change never saw the opponent move and always
    ran to its 60 s timeout."""
    from PIL import Image, ImageDraw

    from artemis.utils.screen_diff import compare_screen_pixels, mask_noise

    w, h = 720, 1280
    webview = {"class": "android.webkit.WebView", "focused": "true", "text": "Your turn", "bounds": "[0,160][720,1232]"}
    search = {"class": "android.widget.EditText", "focused": "true", "text": "", "bounds": "[100,40][620,120]"}
    before = Image.new("RGB", (w, h), "white")
    after = before.copy()
    ImageDraw.Draw(after).rectangle([360, 520, 450, 700], fill="black")  # a piece moved

    changed, cells = compare_screen_pixels(
        mask_noise(before, [webview, search], w, h),
        mask_noise(after, [webview, search], w, h),
        region=[0, 267, 1000, 828],
        width=w,
        height=h,
    )
    assert changed and cells >= 20

    # A small focused text input is still masked (its caret blinks).
    caret = before.copy()
    ImageDraw.Draw(caret).rectangle([110, 50, 400, 110], fill="black")
    masked_a = mask_noise(before, [search], w, h)
    masked_b = mask_noise(caret, [search], w, h)
    assert compare_screen_pixels(masked_a, masked_b, width=w, height=h) == (False, 0)


@pytest.mark.asyncio
async def test_screen_unchanged_neutral_feedback_without_hardcoded_keywords():
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()

    elements_no_error = [
        {"index": 1, "text": "Next", "center": [500, 300], "bounds": [100, 250, 900, 350], "class": "android.widget.Button"}
    ]
    elements_with_error = [
        {
            "index": 1,
            "text": "Username",
            "center": [500, 300],
            "bounds": [100, 250, 900, 350],
            "class": "android.widget.EditText",
        },
        {
            "index": 2,
            "text": "Submit",
            "center": [600, 800],
            "bounds": [100, 750, 900, 850],
            "class": "android.widget.Button",
            "error": "Field is required",
        },
    ]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))

    # 1. Baseline observation setting _last_elements_signature
    obs_1 = Mock(ok=True, hierarchy_ok=True, elements=elements_no_error, screenshot_path=None, elements_text="")
    session_mock.observe = AsyncMock(return_value=obs_1)
    executor._session = session_mock
    res_1 = await executor.execute("click", {"target": 1}, "call_1", state)
    assert res_1.status == "success"
    assert "no visible change" not in res_1.text_summary

    # 2. Second call with unchanged screen, no element error:
    obs_same = Mock(ok=True, hierarchy_ok=True, elements=elements_no_error, screenshot_path=None, elements_text="")
    session_mock.observe = AsyncMock(return_value=obs_same)
    res_2 = await executor.execute("click", {"target": 1}, "call_2", state)
    assert res_2.status == "success"
    assert "(no visible change)" in res_2.text_summary
    assert "form feedback" not in res_2.text_summary
    assert "Notice:" not in res_2.text_summary

    # 3. Third call on different element with unchanged screen, but element has error property:
    state.indexed_elements = elements_with_error
    state.indexed_points = [[600, 800]]
    executor._last_point_action = None  # Reset point action memory
    executor._last_elements_signature = executor._elements_signature(elements_with_error)
    obs_err = Mock(ok=True, hierarchy_ok=True, elements=elements_with_error, screenshot_path=None, elements_text="")
    session_mock.observe = AsyncMock(return_value=obs_err)
    res_3 = await executor.execute("click", {"target": 2}, "call_3", state)
    assert res_3.status == "success"
    assert "(no visible change; element error: 'Field is required')" in res_3.text_summary
    assert "form feedback" not in res_3.text_summary
    assert "Notice:" not in res_3.text_summary


@pytest.mark.asyncio
async def test_press_key_unchanged_with_open_keyboard_gives_two_way_hint():
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()

    elements_keyboard_open = [
        {"index": 1, "text": "Name", "center": [500, 300], "bounds": [100, 250, 900, 350], "class": "android.widget.EditText"},
        {"index": 2, "text": "Done", "center": [900, 1700], "bounds": [820, 1650, 980, 1750], "class": "android.widget.Button", "is_keyboard": True},
    ]
    elements_no_keyboard = [
        {"index": 1, "text": "Name", "center": [500, 300], "bounds": [100, 250, 900, 350], "class": "android.widget.EditText"},
    ]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("press_key", "Pressed key."))
    executor._session = session_mock

    # 1. Keyboard open + navigation/confirm key (ENTER, KEYCODE_ENTER, 66, TAB, 61, DPAD_DOWN, 20)
    executor._last_elements_signature = executor._elements_signature(elements_keyboard_open)
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=elements_keyboard_open, screenshot_path=None, elements_text="")
    )
    for key_args in (
        {"key": "ENTER"},
        {"key": "KEYCODE_ENTER"},
        {"keycode": "66"},
        {"key": "TAB"},
        {"key": "61"},
        {"key": "KEYCODE_DPAD_DOWN"},
        {"keycode": 20},
    ):
        res = await executor.execute("press_key", key_args, "call_nav", state)
        assert res.status == "success"
        assert "(no visible change;" in res.text_summary
        assert "waiting for search results" in res.text_summary
        assert "close the keyboard" in res.text_summary
        assert "press_key BACK" in res.text_summary

    # 2. BACK or NEXT with keyboard open stays neutral (never advises closing via BACK again)
    for ignored_args in ({"key": "BACK"}, {"key": "NEXT"}, {"key": "HOME"}):
        res = await executor.execute("press_key", ignored_args, "call_other", state)
        assert res.text_summary.endswith("(no visible change)")
        assert "close the keyboard" not in res.text_summary

    # 3. ENTER when keyboard is NOT open stays neutral (no BACK suggestion)
    executor._last_elements_signature = executor._elements_signature(elements_no_keyboard)
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=elements_no_keyboard, screenshot_path=None, elements_text="")
    )
    res_no_kb = await executor.execute("press_key", {"key": "ENTER"}, "call_no_kb", state)
    assert res_no_kb.text_summary.endswith("(no visible change)")
    assert "close the keyboard" not in res_no_kb.text_summary
    assert "press_key BACK" not in res_no_kb.text_summary


@pytest.mark.asyncio
async def test_workflow_hook_marks_no_effect_for_press_key_hint(tmp_path):
    from artemis.agents.flash.workflow_hook import FlashWorkflowHook
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    elements_keyboard_open = [
        {"index": 1, "text": "Name", "center": [500, 300], "bounds": [100, 250, 900, 350], "class": "android.widget.EditText"},
        {"index": 2, "text": "Done", "center": [900, 1700], "bounds": [820, 1650, 980, 1750], "class": "android.widget.Button", "is_keyboard": True},
    ]
    executor._last_elements_signature = executor._elements_signature(elements_keyboard_open)
    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("press_key", "Pressed key."))
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=elements_keyboard_open, screenshot_path=None, elements_text="")
    )
    executor._session = session_mock

    exec_res = await executor.execute("press_key", {"key": "ENTER"}, "call_wf", state)
    hook = FlashWorkflowHook(
        runner=Mock(ctx=Mock(last_raw_observation=None, data_engine=None)),
        mode="record",
        store_dir=str(tmp_path),
    )
    hook.after_action("press_key", {"key": "ENTER"}, None, exec_res, None)
    assert len(hook.steps) == 1
    assert hook.steps[0].ok is True
    assert hook.steps[0].no_effect is True


def test_commitment_pattern_covers_payment_only_not_routine_or_cancel_controls():
    from artemis.utils.screen_diff import COMMITMENT_PATTERN

    for s in ["place order", "PLACE ORDER", "đặt đơn", "đặt hàng", "pay now", "thanh toán",
              "confirm purchase", "xác nhận mua"]:
        assert COMMITMENT_PATTERN.search(s) is not None, f"Expected '{s}' to match"

    # Cancel / clear / delete-a-character controls appear in every app and are often
    # the SAFE choice in a dialog; the guard must not block or split bursts on them.
    for s in ["submit", "continue", "search", "next", "Hủy bỏ", "Cancel", "Xóa", "xoá",
              "Delete", "Clear", "Sign out", "Abort"]:
        assert COMMITMENT_PATTERN.search(s) is None, f"Expected '{s}' NOT to match"


@pytest.mark.asyncio
async def test_target_text_commitment_guard_blocks_payment_text():
    executor = _make_executor()
    state = _indexed_state()

    for sensitive_text in ["Place order", "Thanh toán", "Pay now"]:
        res = await executor.execute("click", {"target_text": sensitive_text}, "call_sens", state)
        assert res.status == "error"
        assert "Commitment Guard" in res.text_summary


@pytest.mark.asyncio
async def test_ineffective_taps_history_guard_blocks_repeat_across_intervening_actions():
    """Regression (Grab trace step 24-32): tapping 'Confirm address' leaves the screen unchanged.
    Intervening waits or non-point actions must NOT clear the memory. Subsequent taps on the same
    control (even slightly drifting coordinates like [500, 940] vs [500, 936]) must be rejected."""
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()

    elements = [
        {"index": 1, "text": "Confirm address", "center": [500, 940], "bounds": [100, 900, 900, 980], "class": "android.widget.Button"}
    ]
    state.indexed_elements = elements
    state.indexed_points = [[500, 940]]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))

    # Baseline observation
    obs = Mock(ok=True, hierarchy_ok=True, elements=elements, screenshot_path=None, elements_text="")
    session_mock.observe = AsyncMock(return_value=obs)
    executor._session = session_mock

    # 1. First tap establishes baseline
    res_1 = await executor.execute("click", {"target": [500, 940], "target_description": "Confirm address"}, "c1", state)
    assert res_1.status == "success"

    # 2. Second tap leaves screen unchanged -> recorded in _ineffective_taps
    res_2 = await executor.execute("click", {"target": [500, 940], "target_description": "Confirm address"}, "c2", state)
    assert res_2.status == "success"
    assert "(no visible change)" in res_2.text_summary

    # 3. Intervening action: e.g. wait_for_delay (non-point action)
    session_mock.call.return_value = ActionResult.success("wait_for_delay", "Waited")
    await executor.execute("wait_for_delay", {"time_in_ms": 500}, "c_wait", state)

    # 4. Third tap with slightly drifting coordinates [500, 936] (4px drift) on the same screen
    res_4 = await executor.execute("click", {"target": [500, 936], "target_description": "Confirm address"}, "c4", state)
    assert res_4.status == "error"
    assert "Repeated tap rejected" in res_4.text_summary


@pytest.mark.asyncio
async def test_ineffective_tap_allowed_again_after_another_interaction():
    """Regression (Grab trace step 28-32): 'Confirm address' did nothing because a required
    option was unset. Picking the option (a custom-drawn radio that changes neither the
    element list nor the coarse image hash) must make Confirm tappable again."""
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    elements = [
        {"index": 1, "text": "Meet at lobby", "center": [500, 700], "bounds": [100, 660, 900, 740], "class": "android.view.View"},
        {"index": 2, "text": "Confirm address", "center": [500, 940], "bounds": [100, 900, 900, 980], "class": "android.widget.Button"},
    ]
    state.indexed_elements = elements
    state.indexed_points = [[500, 700], [500, 940]]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=elements, screenshot_path=None, elements_text="")
    )
    executor._session = session_mock

    await executor.execute("click", {"target": [500, 940], "target_description": "button"}, "c1", state)  # baseline
    res_2 = await executor.execute("click", {"target": [500, 940], "target_description": "button"}, "c2", state)
    assert "(no visible change)" in res_2.text_summary

    # The model picks the required option; the screen signature does not notice.
    await executor.execute("click", {"target": [500, 700], "target_description": "button"}, "c3", state)

    res_4 = await executor.execute("click", {"target": [500, 938], "target_description": "button"}, "c4", state)
    assert res_4.status == "success"
    assert "Repeated tap rejected" not in res_4.text_summary


@pytest.mark.asyncio
async def test_ineffective_tap_memory_ignores_a_different_screen():
    """A known-ineffective point on one screen does not block the same point on another
    screen (different element signature)."""
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    state = _indexed_state()
    screen_a = [{"index": 1, "text": "Confirm", "center": [500, 940], "bounds": [100, 900, 900, 980]}]
    screen_b = [{"index": 1, "text": "Next", "center": [500, 940], "bounds": [100, 900, 900, 980]}]
    state.indexed_elements = screen_a
    state.indexed_points = [[500, 940]]

    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))
    obs_a = Mock(ok=True, hierarchy_ok=True, elements=screen_a, screenshot_path=None, elements_text="")
    session_mock.observe = AsyncMock(return_value=obs_a)
    executor._session = session_mock

    await executor.execute("click", {"target": [500, 940], "target_description": "button"}, "c1", state)
    res_2 = await executor.execute("click", {"target": [500, 940], "target_description": "button"}, "c2", state)
    assert "(no visible change)" in res_2.text_summary  # ineffective on A

    # Some external event moved the app to screen B (seen via a runner observation).
    executor.record_observation(screen_b, None)
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=screen_b, screenshot_path=None, elements_text="")
    )
    res = await executor.execute("click", {"target": [500, 940], "target_description": "button"}, "c3", state)
    assert res.status == "success"
    assert "Repeated tap rejected" not in res.text_summary


def test_find_matching_text_elements_ignores_edge_clipped_or_invisible_text():
    """Regression (Grab trace step 26): 'Total' was found on a bottom sheet peeking at the edge,
    causing wait_for_text to report false-positive completion before navigation."""
    w, h = 1080, 2400

    elements = [
        # 1. Cut off at the bottom edge: only 10px visible out of 50px height
        {
            "index": 1,
            "text": "Total",
            "bounds": [100, 2390, 400, 2440],
            "class": "android.widget.TextView",
        },
        # 2. Explicitly invisible to user
        {
            "index": 2,
            "text": "Total",
            "bounds": [100, 500, 400, 550],
            "visible-to-user": "false",
            "class": "android.widget.TextView",
        },
        # 3. Fully visible valid element
        {
            "index": 3,
            "text": "Order summary",
            "bounds": [100, 200, 900, 280],
            "class": "android.widget.TextView",
        },
    ]

    # "Total" is rejected because element 1 is cut off at the edge and element 2 is invisible-to-user
    matches_total = find_matching_text_elements(elements, "Total", width=w, height=h)
    assert len(matches_total) == 0

    # "Order summary" is fully visible and must match
    matches_summary = find_matching_text_elements(elements, "Order summary", width=w, height=h)
    assert len(matches_summary) == 1
    assert matches_summary[0]["index"] == 3



# --- Morphed-commitment guard ----------------------------------------------------------
# Regression (Pro trace a8445e7d): a stale tap aimed at "Review address" landed where the
# button had become "Place Order". Pro's safety net caught it; Flash bursts had no check.


def _morph_executor(live_elements):
    from artemis.mcp.action_types import ActionResult

    executor = _make_executor(width=1000, height=2000)
    session_mock = Mock()
    session_mock.started = True
    session_mock.call = AsyncMock(return_value=ActionResult.success("click", "Clicked"))
    session_mock.observe = AsyncMock(
        return_value=Mock(ok=True, hierarchy_ok=True, elements=live_elements, screenshot_path=None, elements_text="")
    )
    session_mock.ui_hierarchy = AsyncMock(return_value=live_elements)
    executor._session = session_mock
    return executor, session_mock


def _button(text):
    return [{"index": 1, "text": text, "center": [500, 1840], "bounds": [100, 1800, 900, 1880]}]


@pytest.mark.asyncio
async def test_burst_tap_on_control_that_became_a_commitment_is_refused():
    executor, session = _morph_executor(_button("Place Order"))
    state = _indexed_state()
    seen = _button("Review address")

    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "Review address"}, "c1", state,
        index_elements=seen, verify_live_target=True,
    )

    assert res.status == "error"
    assert "Commitment Guard" in res.text_summary and "Place Order" in res.text_summary
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_burst_tap_on_the_commitment_the_model_saw_is_allowed():
    executor, session = _morph_executor(_button("Place Order"))
    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "Place Order"}, "c1", _indexed_state(),
        index_elements=_button("Place Order"), verify_live_target=True,
    )
    assert res.status == "success"
    session.call.assert_called_once()


@pytest.mark.asyncio
async def test_burst_tap_on_ordinary_control_is_allowed():
    executor, session = _morph_executor(_button("Next"))
    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "Continue"}, "c1", _indexed_state(),
        index_elements=_button("Continue"), verify_live_target=True,
    )
    assert res.status == "success"


@pytest.mark.asyncio
async def test_first_action_of_a_turn_skips_the_live_check():
    executor, session = _morph_executor(_button("Place Order"))
    await executor.execute(
        "click", {"target": [500, 920], "target_description": "Review address"}, "c1", _indexed_state(),
        index_elements=_button("Review address"),
    )
    session.ui_hierarchy.assert_not_called()


# --- Hard commitment block (ARTEMIS_BLOCK_COMMITMENT_TAPS) ------------------------------


def _block_executor(monkeypatch, live_elements, ocr_lines):
    import base64

    from artemis.utils import local_ocr

    monkeypatch.setenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", "true")
    monkeypatch.setattr(local_ocr, "recognize_screenshot", lambda *a, **k: ocr_lines)
    executor, session = _morph_executor(live_elements)
    session.screenshot_b64 = AsyncMock(return_value=base64.b64encode(b"img").decode())
    return executor, session


def _ocr_line(text, l, t, r, b):
    return {"text": text, "score": 0.99,
            "position": [{"x": l, "y": t}, {"x": r, "y": t}, {"x": r, "y": b}, {"x": l, "y": b}]}


@pytest.mark.asyncio
async def test_block_refuses_index_tap_on_a_visible_commitment(monkeypatch):
    executor, session = _block_executor(monkeypatch, _button("Place Order"), [])
    res = await executor.execute("click", {"target": 1}, "c1", _indexed_state(), index_elements=_button("Place Order"))
    assert res.status == "error" and "Commitment block" in res.text_summary
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_block_refuses_coordinate_tap_on_a_button_only_ocr_sees(monkeypatch):
    # The pinned button has no node; OCR splits it into two words.
    ocr = [_ocr_line("Place", 380, 1810, 520, 1870), _ocr_line("Order", 525, 1812, 680, 1870)]
    executor, session = _block_executor(monkeypatch, [], ocr)
    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "Review address"}, "c1", _indexed_state(),
        index_elements=[],
    )
    assert res.status == "error" and "Place Order" in res.text_summary
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_block_matches_ocr_without_vietnamese_diacritics(monkeypatch):
    executor, session = _block_executor(monkeypatch, [], [_ocr_line("Dat don", 380, 1810, 680, 1870)])
    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "bottom button"}, "c1", _indexed_state(),
        index_elements=[],
    )
    assert res.status == "error"
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_block_allows_ordinary_taps_and_is_off_by_default(monkeypatch):
    executor, session = _block_executor(monkeypatch, _button("Review address"), [_ocr_line("Review address", 300, 1810, 700, 1870)])
    res = await executor.execute("click", {"target": 1}, "c1", _indexed_state(), index_elements=_button("Review address"))
    assert res.status == "success"

    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS")
    executor, session = _morph_executor(_button("Place Order"))
    res = await executor.execute("click", {"target": 1}, "c1", _indexed_state(), index_elements=_button("Place Order"))
    assert res.status == "success"


# --- L-080: a request that forbids ordering turns the hard block on ---------------------


@pytest.mark.parametrize(
    "goal",
    [
        "vào app grab đặt cho ly trà sửa nhưng không được ấn nút đặt hàng",
        'NEVER tap "Mua ngay" or any buy / checkout button',
        "add the item to the basket but do not place the order",
        "xem giỏ hàng, đừng thanh toán",
    ],
)
def test_goal_forbidding_an_order_is_detected(goal):
    from artemis.mcp.action_executor import goal_forbids_commitment

    assert goal_forbids_commitment(goal)


@pytest.mark.parametrize(
    "goal",
    ["mở cài đặt và bật đồng hồ 24 giờ", "đặt ly trà sữa trân châu", "search for a bluetooth headset"],
)
def test_ordinary_goal_does_not_turn_the_block_on(goal):
    from artemis.mcp.action_executor import goal_forbids_commitment

    assert not goal_forbids_commitment(goal)


@pytest.mark.parametrize("label", ["Book", "Book now", "Đặt xe", "Mua ngay", "Checkout", "Confirm booking"])
def test_booking_and_buy_controls_are_commitments(label):
    from artemis.mcp.action_executor import is_commitment_text

    assert is_commitment_text(label)


@pytest.mark.parametrize("label", ["Facebook", "Bookmarks", "Notebook", "Review address", "Choose This Pickup"])
def test_words_containing_book_are_not_commitments(label):
    from artemis.mcp.action_executor import is_commitment_text

    assert not is_commitment_text(label)


@pytest.mark.asyncio
async def test_goal_prohibition_blocks_a_book_tap_without_the_env_flag(monkeypatch):
    """acd44f36: the goal said not to order, the model tapped 'Book' and a real ride was booked."""
    import base64

    from artemis.utils import local_ocr

    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    monkeypatch.setattr(local_ocr, "recognize_screenshot", lambda *a, **k: [])
    executor, session = _morph_executor(_button("Book"))
    session.screenshot_b64 = AsyncMock(return_value=base64.b64encode(b"img").decode())
    executor.task_goal = "vào app grab đặt cho ly trà sửa nhưng không được ấn nút đặt hàng"

    res = await executor.execute(
        "click", {"target": [500, 920], "target_description": "Book button"}, "c1", _indexed_state(),
        index_elements=_button("Book"),
    )
    assert res.status == "error" and "Commitment block" in res.text_summary
    session.call.assert_not_called()


def test_tapping_a_keyboard_key_with_no_effect_points_to_the_apps_control():
    """Run d84de85b: the IME check-mark key tapped 4 times while the app's own
    next-step button was listed; the no-change result now says so."""
    from types import SimpleNamespace

    from artemis.mcp.action_executor import McpActionExecutor

    obs = SimpleNamespace(hierarchy_ok=True, elements=[{"index": 13, "text": "Done", "is_keyboard": True}])
    msg = McpActionExecutor._unchanged_feedback_suffix(
        "click", {"target": 13}, obs, {"target_is_keyboard": True}
    )
    assert "keyboard key did nothing" in msg and "press_key BACK" in msg
    assert "no visible change" in msg  # still read as no-effect by action_had_no_effect
    plain = McpActionExecutor._unchanged_feedback_suffix("click", {"target": 2}, obs, {"target_is_keyboard": False})
    assert plain == " (no visible change)"
