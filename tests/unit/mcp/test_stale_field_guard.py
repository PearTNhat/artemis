"""L-179 / L-181: nothing is sent when the target is no longer where the model saw it (run bb54c25d step 9)."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock

import cv2
import numpy as np
import pytest

from artemis.agents.flash.user_rules import UserRules
from artemis.mcp.action_types import ActionResult

W, H = 720, 1280
FIELD = {"index": 1, "text": "Search", "data_kind": "block", "bounds": [20, 300, 700, 400], "center": [360, 350]}


def _png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def _page(hint="Search food"):
    img = np.full((H, W, 3), 255, np.uint8)
    cv2.rectangle(img, (20, 300), (700, 400), (200, 200, 200), 3)
    cv2.circle(img, (60, 350), 14, (120, 120, 120), 3)
    cv2.putText(img, hint, (110, 365), cv2.FONT_HERSHEY_SIMPLEX, 1, (120, 120, 120), 2)
    return _png(img)


def _promo():
    img = np.full((H, W, 3), 255, np.uint8)
    cv2.rectangle(img, (0, 290), (W, 600), (40, 120, 230), -1)
    return _png(img)


class _Session:
    """``frames``: live screens in order, the last one stays; None is a failed screenshot."""

    started = True

    def __init__(self, *frames):
        self.frames, self.shots, self.observed = list(frames), 0, 0
        self.call = AsyncMock(return_value=ActionResult.success("click", "sent"))

    async def screenshot_b64(self, timeout=8.0):
        frame = self.frames[min(self.shots, len(self.frames) - 1)]
        self.shots += 1
        if frame is None:
            raise RuntimeError("no frame")
        return base64.b64encode(frame).decode()

    async def observe(self, settle_ms=0, **_):
        self.observed += 1
        return SimpleNamespace(
            ok=True, hierarchy_ok=True, screenshot_path=None, scrollable=None, elements_text="NEW SCREEN",
            elements=[{"index": 1, "center": [360, 100], "bounds": [0, 50, 720, 150]}], timings={}, height=H, width=W,
        )


class _Judge:
    model_name = "Qwen4-35B-A3B"

    def __init__(self, verdict="safe"):
        self.calls, self.verdict = 0, verdict

    async def ainvoke(self, *_a, **_k):
        self.calls += 1
        return SimpleNamespace(content='{"verdict": "%s", "irreversible": false, "reason": "r"}' % self.verdict)


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    monkeypatch.setattr("artemis.mcp.commitment_gate._LIVE_RETRY_DELAY_S", 0)
    monkeypatch.setattr("artemis.mcp.stale_field_guard.JUST_CHECKED_S", 0)


def _executor(session, *, judge=None):
    from tests.unit.mcp.test_commitment_gate import _make_executor

    ex, _ = _make_executor([_page()])
    ex._session = session
    ex.ctx.device = SimpleNamespace(device_width=W, device_height=H)
    ex.pre_screenshot_bytes = _page()
    if judge:
        ex.commitment_mode = "forbid"
        ex.safety_judge_rules = UserRules(must_not=["no milk"], confirmed=True)
        ex.safety_judge_llm = judge
    return ex


def _do(ex, name="click", **extra):
    args = {"target": 1, "text": "tea"} if name == "input_text" else {"target": 1}
    state = SimpleNamespace(indexed_elements=[FIELD], indexed_points=[[360, 350]], screen_scrollable=False)
    res = asyncio.run(ex.execute(name, {**args, **extra}, "c1", state, index_elements=[FIELD], skip_observe=True))
    return res, state


@pytest.mark.parametrize("name", ["click", "long_press", "input_text"])
def test_moved_target_is_refused_once_with_the_new_screen(name):
    session = _Session(_promo())
    ex = _executor(session)
    res, state = _do(ex, name)
    assert res.status == "error" and "changed on the live screen" in res.text_summary
    assert res.ui_elements_text == "NEW SCREEN" and state.indexed_points == [[360, 100]]
    assert not res.metadata.get("commitment_blocked") and res.metadata["guard"]["guard"] == "target_moved"
    session.call.assert_not_called()
    assert _do(ex, name)[0].status == "success"  # insisted on the same spot
    assert _do(ex, name)[0].status == "error"  # only the very next action passes unchecked


@pytest.mark.parametrize("name", ["click", "input_text"])
def test_unchanged_target_is_used(name):
    assert _do(_executor(_Session(_page())), name)[0].status == "success"


def test_rotating_hint_is_typed_into_even_with_rules_armed():
    hint = _page("Milk tea near you")
    assert _do(_executor(_Session(hint)), "input_text")[0].status == "success"
    assert _do(_executor(_Session(hint), judge=_Judge()), "input_text")[0].status == "success"


def test_a_tap_on_a_search_box_ignores_its_rotating_hint():
    session = _Session(_page("Find a shop"))
    assert _do(_executor(session))[0].status == "success"


def _button(label, ink):
    img = np.full((H, W, 3), 255, np.uint8)
    cv2.rectangle(img, (20, 300), (700, 400), (200, 200, 200), 3)
    cv2.putText(img, label, (250, 365), cv2.FONT_HERSHEY_SIMPLEX, 1, ink, 2)
    return _png(img)


def test_a_tap_on_a_button_whose_label_changed_is_still_refused():
    session = _Session(_button("Place order", (20, 20, 20)))
    ex = _executor(session)
    ex.pre_screenshot_bytes = _button("Check address", (20, 20, 20))
    assert _do(ex)[0].status != "success"


@pytest.mark.parametrize("name, same_field", [("search_box", True), ("add_button", False), ("note_box", False)])
def test_only_a_search_box_whose_icon_stayed_is_a_rotating_hint(name, same_field):
    """Real crops: a dimmed main button whose price changed and a note box that scrolled are not hints (L-268)."""
    from pathlib import Path

    from artemis.mcp.commitment_gate import only_hint_changed, region_pixels_changed

    before, after = (
        cv2.imread(str(Path(__file__).parents[2] / "fixtures" / "rotating_hint" / f"{name}_{when}.png"))
        for when in ("before", "after")
    )
    box = (0, 0, before.shape[1], before.shape[0])
    assert region_pixels_changed(_png(before), _png(after), box)
    assert only_hint_changed(_png(before), _png(after), box) is same_field


def test_failed_screenshot_lets_an_ordinary_step_through():
    assert _do(_executor(_Session(None)))[0].status == "success"


def test_target_replaced_while_the_judge_was_thinking_is_refused():
    session, judge = _Session(_page(), _promo()), _Judge()
    res, _ = _do(_executor(session, judge=judge))
    assert judge.calls == 1 and res.status == "error" and res.ui_elements_text == "NEW SCREEN"
    assert not res.metadata.get("commitment_blocked")
    session.call.assert_not_called()


def test_judged_step_fails_closed_without_a_screenshot():
    session = _Session(_page(), None)
    assert _do(_executor(session, judge=_Judge()))[0].status == "error"
    session.call.assert_not_called()


def test_judged_step_is_never_let_through_by_insisting():
    session = _Session(_promo())
    ex = _executor(session, judge=_Judge())
    assert [_do(ex)[0].status for _ in range(3)] == ["error"] * 3
    session.call.assert_not_called()


def test_form_applier_taps_keep_their_own_check():
    session = _Session(_promo())
    ex = _executor(session)
    ex.applier_tap = True
    assert _do(ex)[0].status == "success"
    ex = _executor(session, judge=_Judge())
    ex.applier_tap = True
    assert _do(ex)[0].status == "error" and session.observed == 0


# --- L-215: a page swipe planned on a frame the page no longer shows (run 28e8879e step 14) ---------------

def _fixture_page():
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "grab_shop_preview_strip.jpg"
    return cv2.imread(str(path))


def _scrolled(img, dy):
    out = img.copy()
    top = int(img.shape[0] * 0.12)
    out[top: img.shape[0] - dy] = img[top + dy:]
    return out


def _with_carousel(img):
    out = img.copy()
    h = img.shape[0]
    cv2.rectangle(out, (0, int(h * 0.3)), (img.shape[1], int(h * 0.48)), (60, 60, 200), -1)
    return out


def _skeleton_of(img):
    h, w = img.shape[:2]
    out = np.full_like(img, 255)
    out[: int(h * 0.12)] = img[: int(h * 0.12)]
    for i in range(7):
        y = int(h * 0.2) + i * int(h * 0.1)
        cv2.rectangle(out, (40, y), (int(w * 0.73), y + int(h * 0.03)), (235, 235, 235), -1)
    return out


def test_page_share_tells_a_moved_page_from_a_carousel():
    from artemis.mcp.stale_field_guard import PAGE_MOVED_SHARE, page_moved_share

    page = _fixture_page()
    assert page_moved_share(_png(page), _png(page)) == 0.0
    assert page_moved_share(_png(page), _png(_with_carousel(page))) < PAGE_MOVED_SHARE
    assert page_moved_share(_png(page), _png(_scrolled(page, page.shape[0] // 8))) >= PAGE_MOVED_SHARE
    assert page_moved_share(_png(page), _png(_scrolled(page, page.shape[0] // 30))) >= PAGE_MOVED_SHARE
    assert page_moved_share(_png(_skeleton_of(page)), _png(page)) >= PAGE_MOVED_SHARE
    assert page_moved_share(None, _png(page)) is None


def _swipe_executor(pre, live):
    async def capture(_session):
        return live

    return SimpleNamespace(pre_screenshot_bytes=pre, _capture_live_bytes=capture, applier_tap=False, ctx=None)


def test_swipe_on_a_page_that_loaded_meanwhile_is_not_sent_once():
    from artemis.mcp.stale_field_guard import PageMovedError, ensure_page_unmoved

    page = _fixture_page()
    ex = _swipe_executor(_png(_skeleton_of(page)), _png(page))
    with pytest.raises(PageMovedError) as err:
        asyncio.run(ensure_page_unmoved(ex, None, "swipe", {"direction": "down"}))
    assert "finished loading" in str(err.value) and not err.value.hard
    # the model swipes again on the same picture: let it through (a page that never stops moving)
    asyncio.run(ensure_page_unmoved(ex, None, "swipe", {"direction": "down"}))


def test_swipe_is_not_checked_for_a_carousel_targets_bursts_or_system_swipes():
    from artemis.mcp.stale_field_guard import ensure_page_unmoved

    page = _fixture_page()
    asyncio.run(ensure_page_unmoved(_swipe_executor(_png(page), _png(_with_carousel(page))), None, "swipe",
                                    {"direction": "down"}))
    moved = (_png(_skeleton_of(page)), _png(page))
    asyncio.run(ensure_page_unmoved(_swipe_executor(*moved), None, "swipe", {"direction": "down", "target": 5}))
    asyncio.run(ensure_page_unmoved(_swipe_executor(*moved), None, "click", {"target": 5}))
    burst = _swipe_executor(*moved)
    burst._acted_unobserved = True  # an earlier step of this burst changed the page on purpose
    asyncio.run(ensure_page_unmoved(burst, None, "swipe", {"direction": "down"}))
    applier = _swipe_executor(*moved)
    applier.applier_tap = True
    asyncio.run(ensure_page_unmoved(applier, None, "swipe", {"direction": "up"}))


def test_swipe_refusal_flag_resets_after_other_model_action():
    from artemis.mcp.stale_field_guard import PageMovedError, ensure_page_unmoved

    page = _fixture_page()
    ex = _swipe_executor(_png(_skeleton_of(page)), _png(page))
    with pytest.raises(PageMovedError):
        asyncio.run(ensure_page_unmoved(ex, None, "swipe", {"direction": "down"}))
    # Another model action (click) between two swipes clears the consecutive-refusal bypass.
    asyncio.run(ensure_page_unmoved(ex, None, "click", {"target": 3}))
    with pytest.raises(PageMovedError):
        asyncio.run(ensure_page_unmoved(ex, None, "swipe", {"direction": "down"}))


def test_observe_after_move_waits_out_skeleton_loading_page():
    from pathlib import Path
    from artemis.mcp.stale_field_guard import observe_after_move

    fix = Path(__file__).resolve().parents[2] / "fixtures" / "loading_pages"
    skeleton_svg = (fix / "search_results_skeleton_28e8879e.svg").read_text(encoding="utf-8")
    loaded_svg = (fix / "store_menu_loaded_28e8879e.svg").read_text(encoding="utf-8")
    skeleton = SimpleNamespace(
        ok=True, hierarchy_ok=True, width=1280, height=2772, elements_text=skeleton_svg,
        elements=[{"index": 2, "text": "trà sữa maycha", "center": [719, 258]}],
        scrollable=True, screenshot_path=None,
    )
    loaded = SimpleNamespace(
        ok=True, hierarchy_ok=True, width=1280, height=2772, elements_text=loaded_svg,
        elements=[
            {"index": 7, "text": "Trà Sữa MoonChaa", "center": [670, 660]},
            {"index": 28, "text": "Trà sữa hạnh nhân", "center": [650, 1650]},
        ],
        scrollable=True, screenshot_path=None,
    )

    class _Sess:
        def __init__(self):
            self.frames = [skeleton, loaded]
            self.calls = 0

        async def observe(self, settle_ms=0):
            self.calls += 1
            return self.frames.pop(0)

    sess = _Sess()
    ex = SimpleNamespace(record_observation=lambda *_a, **_kw: None)
    state = SimpleNamespace(indexed_points=[], indexed_elements=[], screen_scrollable=False, latest_screenshot=None)
    obs, _ = asyncio.run(observe_after_move(ex, sess, state))
    assert obs is loaded and sess.calls == 2 and state.indexed_elements == loaded.elements
