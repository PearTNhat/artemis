"""A phone made of screens for tests of several turns: the real ``FlashRunner`` turn code and all its guards run,
only the device, the model and the user are played.

``Phone(screens, moves)``: ``screens`` maps a name to elements; ``moves`` maps ``(screen, action)`` to the next screen,
where the action is the text of the tapped element, ``"back"`` or ``"swipe down"``. What has no move changes nothing.
"""

from __future__ import annotations

from html import escape
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import zlib

from PIL import Image, ImageDraw

from artemis.agents.flash import commitment_gate, form_applier
from artemis.agents.flash.after_wait import AfterWaitMixin
from artemis.agents.flash import runner as runner_mod
from artemis.agents.flash.runner import FlashRunner, _TurnRecord
from artemis.agents.flash.user_rules import UserRules
from artemis.agents.validator.tool_declarations import ToolExecutionResult
from artemis.graph.state import State
from tests.unit.agents.test_flash_user_choice import _make_context

W, H = 1220, 2712
READ_AFTER_WAIT = AfterWaitMixin._read_after_wait


def svg_of(elements):
    rows = "".join(f'<text data-i="{e["index"]}" data-state="{e.get("data_state") or ""}">{escape(e.get("text") or "")}</text>'
                   for e in elements)
    return f'<svg width="{W}" height="{H}">{rows}</svg>'


def text(i, words, y, x=60, kind="text", **more):
    return {"index": i, "data_kind": kind, "text": words, "bounds": [x, y, x + 900, y + 60], **more}


def picture_of(elements):
    """Each text is a bar pattern of its own; a tick box is a frame, filled when checked. ``drawn``: what the screen
    really shows when ``text`` is a misreading of it."""
    im = Image.new("L", (W, H), 255)
    draw = ImageDraw.Draw(im)
    for e in elements:
        l, t, r, b = e["bounds"]
        if b - t < 18:
            continue  # a grab bar: too thin for a pattern
        if e.get("data_kind") in ("checkbox", "radio"):
            draw.rectangle((l, t, r, b), outline=90, width=4)
            if "checked" in str(e.get("data_state") or "").split():
                draw.rectangle((l + 10, t + 10, r - 10, b - 10), fill=30)
        else:
            bits = zlib.crc32((e.get("drawn") or e.get("text") or "").encode())
            for n in range(32):
                if bits >> n & 1:
                    draw.rectangle((l + n * 14, t + 8, l + n * 14 + 9, b - 8), fill=40)
    out = io.BytesIO()
    im.save(out, "PNG", compress_level=1)
    return out.getvalue()


class Phone:
    def __init__(self, tmp_path, monkeypatch, screens, moves, start, *, goal, think=None, answer=None, mode="warn"):
        self.screens, self.moves, self.at = screens, moves, start
        self.sent, self.cards = [], []  # what reached the device, what the user was asked
        self.ai = self.looks = 0
        self.think, self.answer = think, answer
        ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
        ctx.device = SimpleNamespace(device_width=W, device_height=H, device_id="fake")
        with patch("artemis.controllers.unified_controller.get_driver"):
            self.r = r = FlashRunner(ctx, goal=goal)
        r.dead_end_mode, r.user_rules, r.user_choice_enabled = mode, UserRules(), True
        r.executor.execute = self._execute
        r._capture_live_shot_bytes = self._photo
        monkeypatch.setattr(AfterWaitMixin, "_read_after_wait", READ_AFTER_WAIT)
        r._ask_pick_model = self._think
        for mod in (runner_mod, form_applier):
            monkeypatch.setattr(mod, "observe", self._observe)
        monkeypatch.setattr(runner_mod, "wait_for_user_choice", self._wait)
        monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: self._wait)
        monkeypatch.setattr("artemis.agents.flash.tap_guards._wait_for_user_choice_fn", lambda: self._wait)
        self.state = State.initial(goal)
        self.state.latest_screenshot = str(tmp_path / "shot.png")
        self.xml = self._show(self.state)

    def _show(self, state):
        self.looks += 1
        els = self.screens[self.at]
        Path(state.latest_screenshot).write_bytes(picture_of(els))
        state.indexed_elements = els
        state.indexed_points = [[500, 500] for _ in els]
        self.r.ctx.last_svg_observation = {"text": svg_of(els), "svg": svg_of(els), "elements": els, "w": W, "h": H}
        self.r.ctx.last_svg_banner = self.r.ctx.last_raw_observation = None
        self.r.ctx.last_look = (state.latest_screenshot, b"IMG", svg_of(els))
        return svg_of(els)

    def _under_finger(self, aimed):
        """What really is there now: an old list may name another row (elements with a ``hit`` name only)."""
        x, y = aimed["center"]
        return next((e["hit"] for e in self.screens[self.at] if "hit" in e
                     and e["bounds"][0] <= x <= e["bounds"][2] and e["bounds"][1] <= y <= e["bounds"][3]), "nothing")

    async def _photo(self, _state):
        return picture_of(self.screens[self.at])

    async def _observe(self, *_a, **_k):
        svg = self._show(self.state)
        return SimpleNamespace(ok=True, hierarchy_ok=True, elements=self.screens[self.at], elements_text=svg, message="",
                               screenshot_path=self.state.latest_screenshot, scrollable=True), b"IMG"

    async def _execute(self, name, args, tc_id, state, index_elements=None, skip_observe=False, **_):
        what = "back"
        if name == "swipe":
            what = f"swipe {args['direction']}"
        elif name == "click":
            listed = index_elements or state.indexed_elements
            aimed = next(e for e in listed if e["index"] == args["target"])
            what = self._under_finger(aimed) if "hit" in aimed else aimed["text"]
        self.sent.append(what)
        after = self.moves.get((self.at, what), self.at)
        moved, self.at = after != self.at, after
        svg = None if skip_observe else self._show(state)
        note = "Done." if moved else "(no visible change)"
        return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="success", text_summary=note,
                                   screenshot_bytes=None if skip_observe else b"IMG", ui_elements_text=svg,
                                   screenshot_path=state.latest_screenshot)

    async def _think(self, prompt):
        self.ai += 1
        return self.think(prompt)

    async def _wait(self, **kw):
        self.cards.append(kw)
        return self.answer(kw), 0.0

    async def turn(self, name, **args):
        """One call of the model, after what the loop prepares for every turn; the text of its reply."""
        self.r._see_screen(self.state)
        self.r._add_comparable_items_hint(self.state, [])
        msgs = []
        out = await self.r._process_tool_calls(
            [{"id": "t", "name": name, "args": args}], self.state, msgs, "", {}, b"PRE", self.xml, 0, _TurnRecord())
        self.xml = out[2]
        return "\n".join(str(m.content) for m in msgs)

    async def look(self):
        """What the loop does between two turns of the model; the notices for its next turn."""
        notices = []
        await self.r._look_between_turns(self.state, notices)
        return "\n".join(notices)

    async def tap(self, words):
        el = next(e for e in self.screens[self.at] if e["text"] == words)
        return await self.turn("click", target=el["index"], target_description=words)

    async def back(self):
        return await self.turn("press_key", key="BACK")
