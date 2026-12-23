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

"""Questions the system asks by itself, without waiting for the model to write the card (L-248).

A refusal that only tells the model to ask can be ignored, and costs a turn when it is not. When the screen already
holds the question, the tap becomes the card: the options form behind an unasked bottom button, and the buttons of a
system permission dialog. The card goes through the same path as the model's own ``ask_user_choice`` (form probe,
card, applier), so nothing is collected or ticked in a second way.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_extras import is_text_box
from artemis.agents.flash.required_field_guard import is_bottom_cta
from artemis.agents.flash.svg_choice import _box, _kind, _letters, _text
from artemis.agents.flash.user_rules import CONFIRM_TAP_KIND
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


async def system_card(
    runner: Any, question: str, labels: list[str], reason: str, state: Any = None, *, multi: bool = False,
    reread: bool = True,
) -> dict[str, Any]:
    """One card with fixed answers ("1", "2"...); waits for the user without a time limit. ``state`` is the screen of
    now when it returns (L-269), unless the caller reads it itself (``reread=False``). ``multi``: several answers."""
    from artemis.agents.flash.commitment_gate import _wait_for_user_choice_fn

    engine = getattr(getattr(runner, "ctx", None), "data_engine", None)
    session_id = getattr(engine, "current_session_id", None) if engine is not None else None
    answer, waited_s = await _wait_for_user_choice_fn()(
        trace_dir=runner._user_choice_trace_dir(),
        session_id=str(session_id) if session_id else None,
        kind="form_options" if multi else CONFIRM_TAP_KIND,
        question=question,
        options=[{"id": str(i + 1), "label": lb} for i, lb in enumerate(labels)],
        reason=reason,
        screenshot_path=getattr(state, "latest_screenshot", None),
        data_engine=engine,
        poll_interval_s=float(getattr(runner, "_user_choice_poll_interval_s", 0.5)),
        **({"multi_select": True, "allow_auto": False} if multi else {}),
    )
    read = getattr(runner, "_read_after_wait", None)
    if state is not None and reread and callable(read):
        await read(state)
    timing = getattr(runner, "_turn_timing", None)
    if isinstance(timing, dict):
        timing["user_wait_s"] = round(float(timing.get("user_wait_s") or 0.0) + waited_s, 3)
    note = getattr(runner, "_note_card_answer", None)
    if callable(note):
        note([{"label": lb} for lb in labels], answer)
    return answer


def form_ask_args(groups: list[dict[str, Any]]) -> dict[str, Any]:
    """``ask_user_choice`` arguments for the option groups read from the screen."""
    options = []
    for g in groups:
        for o in g.get("options") or []:
            row = {"label": str(o.get("label") or ""), "group": str(g.get("title") or "")}
            if g.get("rule"):
                row["group_rule"] = str(g["rule"])
            if o.get("detail"):
                row["detail"] = str(o["detail"])
            options.append(row)
    return {
        "kind": "form_options",
        "question": "Bạn muốn chọn gì trong form này?",
        "reason": "AI định bấm nút tiếp theo mà chưa hỏi bạn các lựa chọn này.",
        "multi_select": any(g.get("multi_select") for g in groups),
        "options": options,
    }


def center_inside(el: dict[str, Any], frame: dict[str, Any]) -> bool:
    a, b = _box(el), _box(frame)
    return bool(a and b) and b[0] <= (a[0] + a[2]) / 2 <= b[2] and b[1] <= (a[1] + a[3]) / 2 <= b[3]


def dialog_buttons(elements: Any) -> list[dict[str, Any]]:
    """The worded buttons (framed or filled boxes) of a dialog, top to bottom; a box around others is no button."""
    boxes = [(e, b) for e in elements or [] if isinstance(e, dict) and _kind(e) in ("block", "outline")
             and _letters(_text(e)) >= 2 and isinstance(e.get("index"), int) for b in [_box(e)] if b]
    return [e for e, b in boxes if not any(
        o is not b and o != b and b[0] <= o[0] and b[1] <= o[1] and b[2] >= o[2] and b[3] >= o[3] for _, o in boxes)]


def permission_ask_args(aimed: list[int], elements: Any) -> dict[str, Any] | None:
    """The dialog's question and buttons, or ``None`` when they are not clear: then the model writes the card."""
    buttons = dialog_buttons(elements)
    hit = next((e for e in elements or [] if isinstance(e, dict) and [e.get("index")] == aimed), None)
    if not 2 <= len(buttons) <= 5 or hit is None or not any(b is hit or center_inside(hit, b) for b in buttons):
        return None
    labels = [_text(b) for b in buttons]
    if len(set(labels)) != len(labels):
        return None
    top = min(_box(b)[1] for b in buttons)
    lines = [_text(e) for e in elements if isinstance(e, dict) and _kind(e) == "text" and _letters(_text(e)) >= 8
             and (b := _box(e)) and b[3] <= top]
    if not lines:
        return None
    return {
        "kind": "form_options",
        "question": f"Hộp thoại hệ thống: {lines[0][:220]}",
        "reason": "Quyền và cài đặt của máy do bạn quyết định.",
        "multi_select": False,
        "options": [{"label": lb, "index": b["index"]} for lb, b in zip(labels, buttons)],
    }


def button_over_keyboard(name: str, args: Any, elements: Any, width: int, height: int) -> dict[str, Any] | None:
    """The tapped main button of a form, when it sits where an open keyboard would have pushed it: wide, last on the
    page, above the bottom band, under a text box. A box in the top bar is a search: its page has no such button."""
    target = args.get("target") if isinstance(args, dict) else None
    if isinstance(target, list) and len(target) == 1:
        target = target[0]
    els = [(e, b) for e in elements or [] if isinstance(e, dict) and (b := _box(e))]
    hit, box = next(((e, b) for e, b in els if e.get("index") == target), (None, None))
    if name != "click" or hit is None or _kind(hit) not in ("block", "outline") or is_text_box(hit):
        return None
    if box[2] - box[0] < 0.45 * width or box[1] >= 0.8 * height or any(b[1] >= box[3] for _, b in els):
        return None
    return hit if any(is_text_box(e) and 0.15 * height <= b[1] and b[3] <= box[1] for e, b in els) else None


class SystemAskMixin:
    """Turns a tap that needs the user's choice into the card itself."""

    async def _look_under_keyboard(
        self, name: str, args: Any, state: Any, listed: Any, tc_id: str
    ) -> tuple[dict[str, Any], list, bytes, str] | None:
        """Closes the keyboard before a form is sent, so the checks of that button see the whole form (L-271). The
        same tap on the new screen with its elements, picture and text; ``None``: go on with the tap as it was, and
        the executor drops it when its target is gone."""
        w, h = self._screen_size(listed)
        button = button_over_keyboard(name, args, listed, w, h)
        if button is None:
            return None
        from artemis.mcp.actuators.adb import _keyboard_shown

        if await _keyboard_shown(self.controller) is not True:  # Back would leave the page
            return None
        logger.info(f"'{_text(button)}' is over the keyboard: closing it to see the rest of the form")
        res = await self.executor.execute("press_key", {"key": "back"}, f"{tc_id}_kb", state)
        self._raise_if_device_offline(exec_result=res)
        now = getattr(state, "indexed_elements", None) or []
        same = [e for e in now if is_bottom_cta(e, w, h) and _text(e) == _text(button)]
        shot, seen = getattr(res, "screenshot_bytes", None), getattr(res, "ui_elements_text", None)
        if len(same) != 1 or not shot or not seen:
            return None
        return {**args, "target": same[0]["index"]}, now, shot, seen

    async def _system_ask_args(self, name: str, args: Any, state: Any, listed: Any) -> dict[str, Any] | None:
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        if not getattr(self, "user_choice_enabled", False):
            return None
        if await self._system_permission_tap(name, args, state):
            if self._last_guard_event.get("picked") is not None:
                return None  # answered already: the refusal names the button, a second card would ask again
            return permission_ask_args(self._aimed_indexes(name, args, listed), listed)
        groups = self._unasked_form_groups(name, args, listed)
        return form_ask_args(groups) if groups else None

    def _finish_system_ask(self, ask: dict[str, Any], name: str, messages: list, mark: int) -> None:
        """The card answered another tool's call: its reply must carry that tool's name (one reply per call)."""
        for m in messages[mark:]:
            if getattr(m, "name", None) == "ask_user_choice":
                m.name = name
                m.content = f"Tap not sent: the system asked the user first. {m.content}"
                if getattr(m, "status", "") == "success":
                    self._note_form_asked(ask["options"])
                break
