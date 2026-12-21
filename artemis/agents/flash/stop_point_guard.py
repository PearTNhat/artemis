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

"""Early-stop question for FlashRunner (L-184).

"Go to the order page and stop" can end one screen too soon: the model reports done on a summary page whose main
button only opens the next step, and any text on that page (a total) passes the completion check. A separate
question compares the screen with the user's stop condition. When the last button is not there yet, the user
decides with one card: go on, or stop here. The runner never goes on by itself, and every tap that follows is
still judged by the commitment gate.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from artemis.agents.flash.user_rules import CONFIRM_TAP_KIND
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.mcp.tap_safety_judge import (
    TapSafetyJudge,
    _extract_reply_text,
    build_judge_screen_context,
    element_label,
)
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TIMEOUT_S = 15.0
_GO_ON_REMINDERS = 2


def screen_keys(elements: list[dict[str, Any]]) -> frozenset[str]:
    """The texts on a screen, to tell the same screen from the next one."""
    return frozenset(
        " ".join(str(e.get("text") or "").lower().split()) for e in elements if str(e.get("text") or "").strip()
    )


def same_screen(a: frozenset[str], b: frozenset[str]) -> bool:
    return bool(a and b) and len(a & b) >= 0.7 * len(a | b)


def go_on_text(index: Any, label: str, open_items: list[str] | None = None) -> str:
    target = f"[{index}] '{label}'" if index is not None else f"'{label}'"
    if open_items:
        # never send the model through a form it has not filled (run 4a244be7 tapped past an unanswered
        # required group because this text said "tap now", L-220)
        return (
            "Not finished yet: the user wants to go on, but the form on this screen is not complete: "
            f"{'; '.join(open_items)}. Ask the user for these first with ask_user_choice (kind='form_options'; "
            f"list text boxes in text_fields), apply the answers, then tap {target}. Report completed only when "
            "the control for the forbidden final action is visible, and never tap that one."
        )
    return (
        f"Not finished yet: the user wants to go on. This screen does not show the final button yet, and {target} "
        f"is not it: tap {target} now to reach the next step. Report completed only when the control for the "
        "forbidden final action is visible, and never tap that one."
    )


def go_on_tapped_text(index: Any, label: str) -> str:
    target = f"[{index}] '{label}'" if index is not None else f"'{label}'"
    return (
        f"Not finished yet: the user chose to go on, so the system tapped {target} for you. Look at the new "
        "screen and keep going toward the stop point. Report completed only when the control for the forbidden "
        "final action is visible, and never tap that one."
    )


def stopped_short_explanation(label: str, explanation: str) -> str:
    """The report of a run that ended before the stop point the user asked to reach (L-205)."""
    return (
        f"Chưa tới điểm dừng: bạn đã chọn đi tiếp nhưng AI không bấm '{label}', nên task dừng ở màn trước đó. "
        + (explanation or "")
    ).strip()

STOP_POINT_PROMPT = """A phone agent was told to stop just before a forbidden final action, and wants to report that it got there. Find out whether a control that triggers this final action is on the current screen.

- Judge each button by what it does, in any language. The final action is the one the user forbids (it completes, submits, sends, pays, orders or deletes). A button that only checks, reviews, edits or continues to a further step is not the final one.
- Prices, totals, a list of payment methods or an order summary are not a control and prove nothing.
- If the user only asked to open, read or find something, and no final action is involved, answer final_control_visible=true.
- If you are not sure, answer final_control_visible=true.

Return ONLY one JSON object:
{"final_control_visible": true|false, "next_control": <when false: the [number] of the main button that leads on to the next step, usually the one at the bottom of the screen; null only if there is none>, "reason": "<one short sentence>"}"""


def parse_stop_point(raw: str, elements: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """The element that leads on when the reply says the final control is not there yet; ``None`` otherwise.

    ``None`` too for an unreadable reply or a control that is not on the screen: the report is then accepted.
    """
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("final_control_visible") is not False:
        return None
    idx = data.get("next_control")
    if isinstance(idx, bool) or not isinstance(idx, int):
        return None
    el = next((e for e in elements or [] if isinstance(e, dict) and e.get("index") == idx), None)
    return el if el is not None and element_label(el) else None


class StopPointGuardMixin:
    """Asks the user before accepting a completion that stops short of the user's stop point."""

    async def _stopped_short_refusal(self, args: dict[str, Any], state: Any) -> str | None:
        """The text refusing this report because the user wants to go on, or ``None`` to accept it."""
        rules = getattr(self, "user_rules", None)
        stop_when = [str(s) for s in getattr(rules, "stop_when", None) or [] if str(s).strip()]
        if (
            str(args.get("status", "")).lower() != "completed"
            or not stop_when
            or not (getattr(rules, "no_commitment", False) or getattr(rules, "must_not", None))
            or not getattr(self, "user_choice_enabled", False)
        ):
            return None
        if getattr(self, "_stop_point_settled", False):
            # settled before (a later report, after another check refused the last one): still not done if the
            # user asked to go on and the model never did (L-207)
            self._mark_stopped_short(args)
            return None
        elements = getattr(state, "indexed_elements", None) or []
        llm = self._resolve_safety_judge_llm()
        if not elements or llm is None:
            return None
        again = self._go_on_already_answered(elements)
        if again is not None:
            return again
        if getattr(self, "_stop_point_settled", False):
            self._mark_stopped_short(args)
            return None
        from artemis.workflow.targets import split_goal_and_chat_context

        screen, _ = build_judge_screen_context(elements, None)
        raw_goal, _ = split_goal_and_chat_context(getattr(self, "goal", "") or "")
        body = (
            f"USER REQUEST: {raw_goal[:800]}\n"
            "FORBIDDEN:\n" + "\n".join(f"- {s}" for s in getattr(rules, "must_not", None) or stop_when)
            + f"\n\nVISIBLE SCREEN ELEMENTS (top to bottom):\n{screen}"
        )
        try:
            reply = await asyncio.wait_for(
                llm.ainvoke([SystemMessage(content=STOP_POINT_PROMPT), HumanMessage(content=body)]), _TIMEOUT_S
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Stop point question skipped: {exc}")
            return None
        next_el = parse_stop_point(_extract_reply_text(reply), elements)
        if next_el is None:
            return None
        # Never offer to go on through the forbidden button itself: the safety judge must call it safe.
        verdict = await TapSafetyJudge(timeout_s=_TIMEOUT_S).evaluate(
            llm=llm,
            must_not=[str(s) for s in getattr(rules, "must_not", None) or []] or stop_when,
            stop_when=stop_when,
            action_name="click",
            action_desc=f"click '{element_label(next_el)}'",
            target_el=next_el,
            elements=elements,
            ctx=getattr(self, "ctx", None),
        )
        if verdict.verdict == "forbid":
            return None  # the button that leads on is the forbidden one: the stop point is reached
        # "unsure" (the judge timed out, run 37370bba) does not make the report true: the user still decides, but
        # the system taps only a button the judge called safe; otherwise the model taps it and the commitment gate
        # judges that tap
        return await self._ask_go_on(next_el, state, auto_tap=verdict.verdict == "safe")

    async def _tap_go_on(self, next_el: dict[str, Any], label: str, state: Any) -> bool:
        """The user said "go on" through ``next_el``: the system taps it, the model does not get to report "done"
        again first (run 900accb5: two more reports, then a second card for the same button, L-221). The control
        was called safe by the safety judge before the card was shown."""
        idx = next_el.get("index")
        click = getattr(self, "_system_click", None)
        if not isinstance(idx, int) or isinstance(idx, bool) or not callable(click):
            return False
        try:
            return bool(await click(idx, label, None, "stop_point_go_on", state))
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Go-on tap skipped: {exc}")
            return False

    def _go_on_already_answered(self, elements: list[dict[str, Any]]) -> str | None:
        """The user already said "go on" on this screen: say it again without a new card (run 06fb4b07 asked 3
        times). After two reminders on the same screen the report is accepted, so a stuck run still ends."""
        prev = getattr(self, "_stop_point_go_on", None)
        if not isinstance(prev, dict) or not same_screen(prev["keys"], screen_keys(elements)):
            self._stop_point_go_on = None
            return None
        if prev["repeats"] >= _GO_ON_REMINDERS:
            # the run ends, but not as done: the user asked to go on and the model never did (run a97e3859
            # reported "completed" 4 times on the screen before the stop point and the 4th was accepted)
            self._stop_point_settled = True
            self._stop_point_unreached = prev["label"]
            return None
        prev["repeats"] += 1
        el = next((e for e in elements if element_label(e) == prev["label"]), None)
        from artemis.agents.flash.form_errors import open_required_items

        return go_on_text(el.get("index") if el else None, prev["label"], open_required_items(elements))

    def _mark_stopped_short(self, args: dict[str, Any]) -> None:
        """Turn the accepted report of a run that stopped before the user's stop point into a failure."""
        label = getattr(self, "_stop_point_unreached", None)
        if not label or not isinstance(args, dict):
            return
        args["status"] = "failed"
        args["explanation"] = stopped_short_explanation(label, str(args.get("explanation") or ""))

    async def _ask_go_on(self, next_el: dict[str, Any], state: Any, auto_tap: bool = True) -> str | None:
        from artemis.agents.flash.commitment_gate import _wait_for_user_choice_fn

        label = element_label(next_el)
        engine = getattr(getattr(self, "ctx", None), "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, _ = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind=CONFIRM_TAP_KIND,
            question=f"Màn này chưa có nút của bước cuối. Nút kế tiếp là '{label}'. Bạn muốn đi tiếp không?",
            options=[
                {"id": "1", "label": "Đi tiếp, dừng khi thấy nút cuối"},
                {"id": "2", "label": "Dừng ở đây"},
            ],
            reason="Bước cuối vẫn không được bấm nếu bạn đã cấm.",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        if answer.get("type") == "custom":
            text = str(answer.get("text") or "").strip()
            if text:
                ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
                await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
                return f'Not finished yet: the user answered "{text}". Do what the user said.'
        from artemis.agents.flash.form_errors import open_required_items

        open_items = open_required_items(getattr(state, "indexed_elements", None) or [])
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            self._stop_point_go_on = {
                "keys": screen_keys(getattr(state, "indexed_elements", None) or []), "label": label, "repeats": 0}
            tapped = await self._tap_go_on(next_el, label, state) if (auto_tap and not open_items) else False
            # pinned to the tail of every later prompt, where the model reads the user's words (the tool reply
            # alone sat above a long screen and was ignored 3 times, run a97e3859)
            rules = getattr(self, "user_rules", None)
            if hasattr(self, "_note_user_instruction") and (rules is None or hasattr(rules, "add_note")):
                from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION

                from artemis.agents.flash.user_rules import unpack_note

                ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
                text = (f"Go on: fill what the form on this screen still asks (ask the user for it), then tap '{label}' "
                        "(it is not the final button), and stop only when the final button shows.")
                if not open_items:
                    text = (f"Go on: tap '{label}' (it is not the final button), and stop only when the final "
                            "button shows.")
                if tapped:
                    text = (f"Go on: the system already tapped '{label}' for the user; keep going and stop only "
                            "when the final button shows.")
                system = getattr(self, "_system_note_texts", None)
                if not isinstance(system, set):
                    system = self._system_note_texts = set()
                # one go-on line at a time: the one of an earlier screen is done
                if rules is not None and system:
                    rules.notes[:] = [n for n in rules.notes if unpack_note(n)[1] not in system]
                system.add(text)
                self._note_user_instruction(text, ledger.elapsed_label() if ledger else "", kind=NOTE_KIND_INSTRUCTION)
            if tapped:
                self._stop_point_tapped = True
                return go_on_tapped_text(next_el.get("index"), label)
            return go_on_text(next_el.get("index"), label, open_items)
        self._stop_point_settled = True
        return None
