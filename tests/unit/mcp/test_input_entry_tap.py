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
"""L-093: input_text on a search "bar" drawn as text taps it, then types.

Real dumps from run db7586c2 (tests/fixtures/flash_form_screens): the Grab Food
home lists "What shall we deliver?" as a TextView and no input field; tapping it
opens a search page whose field has no accessibility node while the soft keyboard
is up. The run lost two turns to refusals before the model tapped it itself.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from artemis.mcp.action_executor import McpActionExecutor
from artemis.mcp.action_types import ActionResult
from artemis.utils.visualization import format_minimal_list_with_elements

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens"
W, H = 1280, 2772


def _screen(name: str) -> tuple[list[dict], list[dict], str]:
    tree = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["ui_tree"]
    text, elements, _ = format_minimal_list_with_elements(tree, W, H, compact=True)
    return tree, elements, text


class _Session:
    started = True

    def __init__(self, ctx, after: str | None):
        self.ctx = ctx
        self.after = after
        self.calls: list[tuple[str, dict]] = []

    async def call(self, name, args):
        self.calls.append((name, dict(args)))
        return ActionResult.success(name, "ok")

    async def observe(self, settle_ms=0, include_image=False, persist=True):
        tree, elements, text = _screen(self.after) if self.after else (
            self.ctx.last_raw_observation["elements"],
            [],
            "",
        )
        self.ctx.last_raw_observation = {"elements": tree, "width": W, "height": H, "seq": 2}
        return SimpleNamespace(
            ok=True, hierarchy_ok=True, elements=elements, elements_text=text, width=W, height=H,
            screenshot_path=None, scrollable=False, message="ok", timed_out=False,
        )


def _executor(after: str | None):
    tree, elements, _ = _screen("grab_food_home_search_entry")
    ctx = SimpleNamespace(
        last_raw_observation={"elements": tree, "width": W, "height": H, "seq": 1},
        data_engine=None,
        device=SimpleNamespace(device_width=W, device_height=H),
    )
    ex = McpActionExecutor(ctx, actuator=SimpleNamespace(extensions=lambda: (), controller=None), agent_name="flash")
    ex._session = _Session(ctx, after)
    state = SimpleNamespace(
        indexed_elements=elements,
        indexed_points=[e["center"] for e in elements],
        latest_screenshot=None,
        screen_scrollable=True,
    )
    entry = next(e["index"] for e in elements if e.get("text") == "What shall we deliver?")
    return ex, state, elements, entry


def test_search_entry_is_tapped_then_text_goes_into_the_focused_field():
    ex, state, elements, entry = _executor("grab_search_page_keyboard_no_field")
    res = asyncio.run(
        ex.execute(
            "input_text",
            {"target": entry, "text": "trà sữa", "target_description": "search bar"},
            "tc1",
            state,
            index_elements=elements,
        )
    )
    assert res.status == "success", res.text_summary
    names = [c[0] for c in ex._session.calls]
    assert names == ["click", "input_text"]
    assert "target" not in ex._session.calls[1][1]  # no node for the field: type into focus
    assert "Tapped [" in res.text_summary and "What shall we deliver?" in res.text_summary
    assert res.metadata.get("recovered_screen_changed") is True


def test_no_field_and_no_keyboard_after_the_tap_types_nothing():
    ex, state, elements, entry = _executor(None)  # the tap changed nothing useful
    res = asyncio.run(
        ex.execute("input_text", {"target": entry, "text": "trà sữa"}, "tc2", state, index_elements=elements)
    )
    assert res.status == "error"
    assert "nothing was typed" in res.text_summary
    assert [c[0] for c in ex._session.calls] == ["click"]
