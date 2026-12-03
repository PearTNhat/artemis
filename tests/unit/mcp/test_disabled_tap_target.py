"""A no-effect tap on a disabled element says so (device run fdbc0605: the 24-hour
switch row was enabled:false until another toggle changed; the model kept tapping)."""

from artemis.mcp.action_executor import _disabled_element_at

ELEMENTS = [
    {"text": "", "bounds": [0, 0, 720, 1280], "enabled": "true"},
    {"text": "Use locale default", "bounds": [47, 1020, 368, 1076], "enabled": "true"},
    {"text": "Use 24-hour format", "bounds": [47, 1140, 392, 1194], "enabled": "false"},
]


def test_disabled_innermost_element_is_reported():
    el = _disabled_element_at(ELEMENTS, [306, 912], 720, 1280)
    assert el is not None and el["text"] == "Use 24-hour format"


def test_enabled_target_or_unknown_geometry_is_not_reported():
    assert _disabled_element_at(ELEMENTS, [200, 820], 720, 1280) is None  # enabled row
    assert _disabled_element_at(ELEMENTS, [306, 912], None, 1280) is None
    assert _disabled_element_at(ELEMENTS, None, 720, 1280) is None
    assert _disabled_element_at([], [306, 912], 720, 1280) is None


def test_elements_signature_ignores_ocr_read_text():
    """Run 400d4495: an OCR-only screen read 'Use location' then 'Usellocation' from the
    same pixels, so every no-effect tap looked like a screen change."""
    from artemis.mcp.action_executor import McpActionExecutor

    sig = McpActionExecutor._elements_signature
    a = [
        {"text": "Use location", "center": [200, 1100], "is_ocr": True, "ocr_virtual": True},
        {"text": "", "center": [630, 1130], "ocr_label": True, "checked": "false"},
        {"text": "Time zone", "center": [100, 900]},
    ]
    b = [
        {"text": "Usellocation", "center": [201, 1101], "is_ocr": True, "ocr_virtual": True},
        {"text": "toggle", "center": [630, 1130], "ocr_label": True, "checked": "false"},
        {"text": "Time zone", "center": [100, 900]},
    ]
    assert sig(a) == sig(b)
    c = [dict(x) for x in b]
    c[2]["text"] = "Region"  # a real XML text change still counts
    assert sig(a) != sig(c)
    d = [dict(x) for x in a]
    d[1]["checked"] = "true"  # a state change on an OCR-labelled control still counts
    assert sig(a) != sig(d)


def test_elements_signature_sees_a_row_becoming_enabled():
    """Run aab8ace4: turning off a master toggle enabled another row; the tap was
    reported '(no visible change)' because 'enabled' was not part of the signature."""
    from artemis.mcp.action_executor import McpActionExecutor

    sig = McpActionExecutor._elements_signature
    before = [{"text": "Use 24-hour format", "center": [200, 1150], "enabled": "false"}]
    after = [{"text": "Use 24-hour format", "center": [200, 1150], "enabled": "true"}]
    assert sig(before) != sig(after)


# --- Locked-target guard: the first tap at an enabled:false element is not sent ---

import pytest  # noqa: E402
from unittest.mock import AsyncMock, Mock  # noqa: E402

from artemis.mcp.action_executor import McpActionExecutor, _unlock_condition_hints  # noqa: E402
from artemis.mcp.action_types import ActionCode  # noqa: E402

LOCKED_SCREEN = [
    {"index": 1, "text": "Use locale default", "center": [200, 1048], "bounds": [47, 1020, 368, 1076],
     "enabled": "true"},
    {"index": 2, "text": "", "center": [640, 1048], "bounds": [600, 1020, 680, 1076],
     "enabled": "true", "checkable": "true", "checked": "true", "class": "android.widget.Switch"},
    {"index": 3, "text": "Use 24-hour format", "center": [220, 1167], "bounds": [47, 1140, 392, 1194],
     "enabled": "false"},
    {"index": 4, "text": "", "center": [640, 1167], "bounds": [600, 1140, 680, 1194],
     "enabled": "false", "checkable": "true", "checked": "false"},
]


def _executor_on(elements):
    ctx = Mock()
    ctx.device.device_width = 720
    ctx.device.device_height = 1280
    actuator = Mock()
    actuator.controller = Mock()
    actuator.extensions.return_value = []
    executor = McpActionExecutor(ctx, actuator=actuator)
    state = Mock()
    state.indexed_elements = elements
    state.indexed_points = [el["center"] for el in elements]
    state.latest_ui_hierarchy = None
    session = Mock()
    session.started = True
    res = Mock()
    res.ok = True
    res.message = "Tapped"
    res.code = ActionCode.OK
    session.call = AsyncMock(return_value=res)
    obs = Mock()
    obs.ok = True
    obs.hierarchy_ok = True
    obs.elements = elements
    obs.screenshot_path = None
    obs.elements_text = ""
    obs.scrollable = None
    obs.width = 720
    obs.height = 1280
    session.observe = AsyncMock(return_value=obs)
    executor._session = session
    return executor, state, session


def test_unlock_hints_point_at_the_enabled_toggle_above():
    hints = _unlock_condition_hints(LOCKED_SCREEN, LOCKED_SCREEN[2])
    assert hints and hints[0].startswith("[2] toggle 'Use locale default'")
    assert "checked:true" in hints[0]
    # the locked row's own (disabled) switch is never suggested
    assert not any(h.startswith("[4]") for h in hints)


def test_unlock_hints_list_empty_required_fields():
    form = [
        {"index": 1, "text": "", "hint": "Name", "editable": "true", "bounds": [0, 100, 700, 160]},
        {"index": 2, "text": "Ann", "editable": "true", "bounds": [0, 200, 700, 260]},
        {"index": 3, "text": "Save", "enabled": "false", "bounds": [0, 1200, 700, 1260]},
    ]
    hints = _unlock_condition_hints(form, form[2])
    assert hints == ["[1] empty field 'Name'"]


@pytest.mark.asyncio
async def test_first_tap_on_locked_element_is_not_sent_second_is():
    executor, state, session = _executor_on(LOCKED_SCREEN)
    first = await executor.execute("click", {"target": 3}, "c1", state)
    assert first.status == "error"
    assert "Tap not sent" in first.text_summary
    assert "[2] toggle 'Use locale default'" in first.text_summary
    session.call.assert_not_called()

    second = await executor.execute("click", {"target": 3}, "c2", state)
    assert "Tap not sent" not in second.text_summary
    session.call.assert_called_once()


@pytest.mark.asyncio
async def test_enabled_target_is_tapped_without_guard():
    executor, state, session = _executor_on(LOCKED_SCREEN)
    res = await executor.execute("click", {"target": 1}, "c1", state)
    assert res.status == "success"
    session.call.assert_called_once()


@pytest.mark.asyncio
async def test_locked_element_guard_rearms_after_it_unlocks_and_locks_again():
    executor, state, session = _executor_on(LOCKED_SCREEN)
    await executor.execute("click", {"target": 3}, "c1", state)
    unlocked = [dict(e) for e in LOCKED_SCREEN]
    unlocked[2]["enabled"] = "true"
    state.indexed_elements = unlocked
    session.observe.return_value.elements = unlocked
    res = await executor.execute("click", {"target": 3}, "c2", state)
    assert "Tap not sent" not in res.text_summary
    session.call.assert_called_once()


def test_text_rows_with_checked_false_are_not_called_toggles():
    """Run 56f78a48: every TextView carries checked="false"; the switch itself is folded
    into its label row, so the hint must not claim a toggle state it cannot see."""
    rows = [
        {"index": 10, "text": "Time format", "bounds": [48, 904, 688, 942],
         "enabled": "true", "checkable": "false", "checked": "false"},
        {"index": 11, "text": "Use locale default", "bounds": [48, 990, 368, 1044],
         "enabled": "true", "checkable": "false", "checked": "false"},
        {"index": 12, "text": "Use 24-hour format", "bounds": [48, 1108, 393, 1162],
         "enabled": "false", "checkable": "false", "checked": "false"},
    ]
    hints = _unlock_condition_hints(rows, rows[2])
    assert hints == ["[11] 'Use locale default' just above it"]


@pytest.mark.asyncio
async def test_scroll_up_noop_reverses_only_on_fresh_screen():
    """Tight L-073: swipe(direction='up') that did not move at either point reverses
    once ONLY when the page was just opened (_fresh_screen_unscrolled=True); once
    interacted/swiped, it stays neutral and is never reversed."""
    from artemis.agents.validator.tool_declarations import ToolExecutionResult

    executor, state, _ = _executor_on(LOCKED_SCREEN)
    calls = []

    async def fake_device_action(raw_name, name, args, tool_call_id, state, **kw):
        d = args.get("direction")
        calls.append(d)
        if d == "up":
            executor._fresh_screen_unscrolled = False
            return ToolExecutionResult(
                tool_call_id=tool_call_id,
                tool_name=name,
                status="success",
                text_summary="The screen did not move when swiped from [600,200] and [250,450].",
                metadata={"screen_unchanged": True, "tried_swipe_starts": [[600, 200], [250, 450]]},
            )
        return ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=name,
            status="success",
            text_summary='Scrolled down: the page moved toward its BOTTOM. New: "Bold text".',
            metadata={"screen_unchanged": False},
        )

    executor._execute_device_action = fake_device_action
    # 1) Freshly opened screen -> reverses once with truthful wording
    executor._fresh_screen_unscrolled = True
    res = await executor.execute("swipe", {"direction": "up"}, "s1", state)
    assert calls == ["up", "down"]
    assert res.text_summary.startswith(
        "This page was just opened and did not move up from [600,200] or [250,450]"
    )
    assert "Bold text" in res.text_summary

    # 2) Already swiped / non-fresh screen -> NOT reversed
    calls.clear()
    res2 = await executor.execute("swipe", {"direction": "up"}, "s2", state)
    assert calls == ["up"]
    assert "did not move when swiped" in res2.text_summary


def test_scroll_direction_maps_to_the_opposite_finger_movement():
    from artemis.utils.coordinates import finger_direction_for_scroll

    assert finger_direction_for_scroll("down") == "up"
    assert finger_direction_for_scroll("UP") == "down"
    assert finger_direction_for_scroll("right") == "left"
    assert finger_direction_for_scroll("left") == "right"


@pytest.mark.asyncio
async def test_first_tap_on_ocr_row_cut_by_bottom_edge_asks_to_scroll():
    """Run adcbce03: 'Bold text' was read by OCR at y 966-999 (under the navigation bar)
    and tapped 3 times without effect; the first tap now asks to scroll it higher."""
    screen = [
        {"index": 1, "text": "Font size", "center": [200, 600], "bounds": [40, 580, 500, 620],
         "enabled": "true"},
        {"index": 2, "text": "Bold text", "center": [130, 1258], "bounds": [47, 1236, 211, 1279],
         "ocr_virtual": True, "is_ocr": True},
    ]
    executor, state, session = _executor_on(screen)
    state.screen_scrollable = True
    first = await executor.execute("click", {"target": 2}, "c1", state)
    assert first.status == "error" and "cut off at the bottom edge" in first.text_summary
    session.call.assert_not_called()
    await executor.execute("click", {"target": 2}, "c2", state)
    session.call.assert_called_once()
    # an XML row (not OCR) is not affected
    executor2, state2, session2 = _executor_on(screen[:1])
    await executor2.execute("click", {"target": 1}, "c3", state2)
    session2.call.assert_called_once()


@pytest.mark.asyncio
async def test_first_scroll_on_a_fixed_screen_is_not_sent():
    """Run 48564f66: on the launcher (nothing scrollable) Flash Lite sent direction='up'
    by habit; under the scroll convention that pulls the notification shade down."""
    executor, state, session = _executor_on(LOCKED_SCREEN)
    executor._foreground_is_home_launcher = lambda: True
    state.screen_scrollable = False
    state.latest_ui_hierarchy = None
    first = await executor.execute("swipe", {"direction": "up"}, "s1", state)
    assert first.status == "error" and "Scroll not sent" in first.text_summary
    assert "manage_app" in first.text_summary
    session.call.assert_not_called()
    await executor.execute("swipe", {"direction": "up"}, "s2", state)
    session.call.assert_called_once()
    # a scrollable (or unknown) screen is never held back
    executor2, state2, session2 = _executor_on(LOCKED_SCREEN)
    state2.screen_scrollable = None
    state2.latest_ui_hierarchy = None
    await executor2.execute("swipe", {"direction": "down"}, "s3", state2)
    session2.call.assert_called_once()


@pytest.mark.asyncio
async def test_typing_into_a_field_just_tapped_is_not_a_repeated_tap():
    """Run 9d3867b1: click on the Phone field had no visible change, the following
    input_text on the same field was rejected as 'Repeated tap' three times."""
    field = [{"index": 1, "text": "", "hint": "Phone", "center": [360, 670], "bounds": [60, 640, 660, 700],
              "editable": "true", "class": "android.widget.EditText", "enabled": "true"}]
    executor, state, session = _executor_on(field)
    executor.record_observation(field, None)  # the screen the model saw
    await executor.execute("click", {"target": 1}, "c1", state)
    assert executor._last_point_action and executor._last_point_action["screen_unchanged"]
    res = await executor.execute("input_text", {"target": 1, "text": "0987654321"}, "c2", state)
    assert "Repeated tap rejected" not in res.text_summary
    again = await executor.execute("click", {"target": 1}, "c3", state)
    assert "Repeated tap rejected" in again.text_summary


def test_tapping_a_text_field_waits_for_the_keyboard():
    executor, _, _ = _executor_on(LOCKED_SCREEN)
    assert executor._determine_settle_ms("click", {}, {"target_class": "android.widget.EditText"}) == 900
    assert executor._determine_settle_ms("click", {}, {"target_class": "android.widget.Button"}) == 400


@pytest.mark.asyncio
async def test_scroll_on_an_app_screen_reported_fixed_is_sent():
    """Run b7d37ee7: a Compose contact form reported "fixed" still scrolls; only the
    launcher is held back."""
    executor, state, session = _executor_on(LOCKED_SCREEN)
    executor._foreground_is_home_launcher = lambda: False
    state.screen_scrollable = False
    state.latest_ui_hierarchy = None
    await executor.execute("swipe", {"direction": "down"}, "s1", state)
    session.call.assert_called_once()


def test_vertical_scroll_is_kept_above_an_open_keyboard():
    """Run 7e7a8f39: scrolling across the keyboard was read as glide typing ("Hi")."""
    from artemis.mcp.action_executor import _keep_vertical_swipe_above_keyboard

    W, H = 720, 1280
    app = [
        {"package": "com.example.app", "bounds": "[0,80][720,160]", "text": "Create contact", "clickable": "true"},
        {"package": "com.example.app", "bounds": "[60,300][660,380]", "class": "android.widget.EditText",
         "text": "Tuan Pham"},
    ]
    keys = [
        {"package": "com.example.keyboard", "bounds": f"[{x},{y}][{x + 70},{y + 90}]", "text": ch, "clickable": "true"}
        for y in (760, 850, 940) for x, ch in zip(range(0, 720, 72), "QWERTYUIOP")
    ]
    y1, y2 = _keep_vertical_swipe_above_keyboard(1000, 300, app + keys, W, H)
    assert y1 > y2 and max(y1, y2) < 760
    # no keyboard: untouched
    assert _keep_vertical_swipe_above_keyboard(1000, 300, app, W, H) == (1000, 300)


@pytest.mark.asyncio
async def test_vertical_scroll_on_launcher_is_held_even_when_reported_scrollable():
    """Run e04c6934: since L-085 keeps untitled scroll containers, the launcher's
    page strip makes the home screen read as scrollable; a vertical scroll there
    still opens the notification shade, so it is held back once. Sideways page
    swipes on a scrollable home screen go through."""
    executor, state, session = _executor_on(LOCKED_SCREEN)
    executor._foreground_is_home_launcher = lambda: True
    state.screen_scrollable = True
    state.latest_ui_hierarchy = None
    first = await executor.execute("swipe", {"direction": "up"}, "s1", state)
    assert first.status == "error" and "Scroll not sent" in first.text_summary
    session.call.assert_not_called()
    await executor.execute("swipe", {"direction": "left"}, "s2", state)
    session.call.assert_called_once()
