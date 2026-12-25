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

from artemis.agents.flash.form_answer_scope import page_texts, same_page
from artemis.agents.flash.go_on_consent import GoOnConsent
from artemis.agents.flash.svg_choice import _box, _flag, _kind, _text
from artemis.agents.flash.system_ask import center_inside, system_card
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
_ATTEMPTS = 2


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
- Name the control you mean by its [number]. Without a number on the screen it does not count.
- request_has_final_step is about the USER REQUEST, not about this screen: true when the user wants to arrive at the step of the final action and stop there, also while that step is still screens away. It is false only when the user just wants something opened, read or found; then give stop_evidence: the [number] of the element that shows this stop is reached.
- If you are not sure, answer final_control_visible=null. Do not guess.

Return ONLY one JSON object:
{"final_control_visible": true|false|null, "final_control": <when true: the [number] of that control>, "request_has_final_step": true|false, "stop_evidence": <when request_has_final_step is false: the [number] of that element>, "next_control": <when false: the [number] of the main button that leads on to the next step, usually the one at the bottom of the screen; null only if there is none>, "reason": "<one short sentence>"}"""


REACHED, NOT_REACHED, UNKNOWN = "reached", "not_reached", "unknown"


def is_control(el: dict[str, Any], elements: list[dict[str, Any]] | None) -> bool:
    """The element is drawn as a button: an icon, a frame that holds its own label only, or the label in such a
    frame. A frame around other lines is a summary. The image carries no ``clickable`` (L-250)."""
    els = [e for e in elements or [] if isinstance(e, dict)]
    if _kind(el) == "icon":
        return True
    if _kind(el) in ("block", "outline"):
        own = _text(el)
        return _flag(el, "pinned_bar") or not any(
            _kind(e) == "text" and _text(e) and _text(e) not in own and center_inside(e, el) for e in els if e is not el)
    if _kind(el) != "text":
        return False
    frames = [e for e in els if _kind(e) in ("block", "outline") and _box(e) and center_inside(el, e)]
    if not frames:
        return False
    return is_control(min(frames, key=lambda e: (_box(e)[2] - _box(e)[0]) * (_box(e)[3] - _box(e)[1])), els)


def parse_stop_point(raw: str, elements: list[dict[str, Any]] | None) -> tuple[str, dict[str, Any] | None]:
    """``(REACHED | NOT_REACHED | UNKNOWN, the final button, or the one that leads on)``. "Reached" needs a control that is on the
    screen; whatever proves nothing is ``UNKNOWN``, never "reached" (L-248)."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    start = text.find("{")
    if start < 0:
        return UNKNOWN, None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return UNKNOWN, None
    if not isinstance(data, dict):
        return UNKNOWN, None

    def listed(key: str) -> dict[str, Any] | None:
        idx = data.get(key)
        if isinstance(idx, bool) or not isinstance(idx, int):
            return None
        el = next((e for e in elements or [] if isinstance(e, dict) and e.get("index") == idx), None)
        return el if el is not None and element_label(el) else None

    if data.get("request_has_final_step") is False:
        if data.get("final_control_visible") is not True and (onward := listed("next_control")):
            return NOT_REACHED, onward  # it names a way on, so it did not mean "nothing left to do"
        return (REACHED if listed("stop_evidence") else UNKNOWN), None
    if data.get("final_control_visible") is True:
        control = listed("final_control")
        return (REACHED, control) if control and is_control(control, elements) else (UNKNOWN, None)
    if data.get("final_control_visible") is False:
        return NOT_REACHED, listed("next_control")
    return UNKNOWN, None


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
        await self._look_again(state)  # the page may have finished loading since the model read it (run 5737f914)
        elements = getattr(state, "indexed_elements", None) or []
        again = self._go_on_already_answered(elements)
        if again is not None:
            return again
        if getattr(self, "_stop_point_settled", False):
            self._mark_stopped_short(args)
            return None
        llm = self._resolve_safety_judge_llm()
        if not elements or llm is None:
            return await self._ask_unchecked_stop("Chưa kiểm tra được màn này đã tới bước cuối chưa.", state)
        from artemis.workflow.targets import split_goal_and_chat_context

        screen, _ = build_judge_screen_context(elements, None)
        raw_goal, _ = split_goal_and_chat_context(getattr(self, "goal", "") or "")
        body = (
            f"USER REQUEST: {raw_goal[:800]}\n"
            "FORBIDDEN:\n" + "\n".join(f"- {s}" for s in getattr(rules, "must_not", None) or stop_when)
            + "\nSTOP WHEN:\n" + "\n".join(f"- {s}" for s in stop_when)
            + f"\n\nVISIBLE SCREEN ELEMENTS (top to bottom):\n{screen}"
        )
        status, next_el = await self._stop_point_status(llm, body, elements)
        doubt = status == REACHED and (known := self._went_on_through(elements)) and next_el in (None, known)
        if doubt:
            # the user already went on through this button of this form, so it is hardly the final one (run 2755d873
            # was accepted as done in front of it, L-259): the user settles it, after the judge below looked at it
            status, next_el = NOT_REACHED, known
        if status == REACHED:
            return self._dimmed_final_note(next_el, args)
        ask_list = getattr(self, "_ask_unchosen_list", None)
        if status == NOT_REACHED and not doubt and callable(ask_list) and (choice := await ask_list(state)):
            return choice
        if next_el is None:
            return await self._ask_unchecked_stop(
                "Màn này chưa có nút của bước cuối." if status == NOT_REACHED
                else "Chưa kiểm tra được màn này đã tới bước cuối chưa.", state)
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
            return self._dimmed_final_note(next_el, args)  # the button that leads on is the forbidden one: reached
        # "unsure" (the judge timed out, run 37370bba) does not make the report true: the user still decides, but
        # the system taps only a button the judge called safe; otherwise the model taps it and the commitment gate
        # judges that tap
        return await self._ask_go_on(next_el, state, auto_tap=verdict.verdict == "safe", ask=bool(doubt))

    def _may_go_on(self, label: str, elements: list[dict[str, Any]]) -> bool:
        """The user said "go on" through this button of this very step, and what held it back is settled."""
        consent = getattr(self, "_go_on_consent", None)
        return isinstance(consent, GoOnConsent) and consent.label == label and consent.covers(elements)

    def _went_on_through(self, elements: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The one button on screen that the user already chose to go on through."""
        consent = getattr(self, "_go_on_consent", None)
        if not isinstance(consent, GoOnConsent) or not consent.same_step(elements):
            return None
        hits = [e for e in elements if element_label(e) == consent.label and is_control(e, elements)]
        return hits[0] if len(hits) == 1 else None

    async def _error_after_go_on(self, idx: int, before: list[dict[str, Any]], state: Any) -> str:
        """The app may reject the form over a box: the same question as after a tap of the model (L-235)."""
        consent, ask = self._go_on_consent, getattr(self, "_ask_after_form_error", None)
        if not await self._look_again(state):
            return ""
        after = getattr(state, "indexed_elements", None) or []
        if consent is not None and consent.held_back(after, next((e for e in before if e.get("index") == idx), None)):
            consent.hold(after)
        elif consent is not None and not consent.same_step(after):
            self._go_on_consent = None  # it led on: the yes is used up
        if not callable(ask) or not same_page(page_texts(before), after, None, ""):
            return ""
        note = await ask("click", {"target": idx}, before, after, ("", ""), ("", ""), success=True, fresh=True,
                         state=state, tc_id="stop_point_go_on")
        self._form_error_handover = False  # there is no burst to cut short here
        return note

    def _dimmed_final_note(self, control: dict[str, Any] | None, args: dict[str, Any]) -> str | None:
        """The stop point is reached, but its button is greyed out: the report must say so and why (L-251). The model
        is asked once for the reason, since the app may have given it on an earlier screen."""
        if not control or not _flag(control, "unavailable"):
            return None
        label = element_label(control)
        if not getattr(self, "_dimmed_final_told", False):
            self._dimmed_final_told = True
            return (
                f"The stop point is reached, but '{label}' looks greyed out. Do not tap anything to fix it: that is the "
                "user's to do. Report completed again and say in explanation, in the user's language, why the button "
                "cannot be used, as the app told it (a dialog or message on this or an earlier screen); if the app gave "
                "no reason, say that."
            )
        note = f"Lưu ý: nút '{label}' đang mờ, có thể chưa bấm được."
        args["explanation"] = f"{str(args.get('explanation') or '').strip()}\n\n{note}".strip()
        return None

    async def _stop_point_status(self, llm: Any, body: str, elements: list[dict[str, Any]]) -> tuple[str, Any]:
        """The model's verdict, asked again once when it proves nothing."""
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                reply = await asyncio.wait_for(
                    llm.ainvoke([SystemMessage(content=STOP_POINT_PROMPT), HumanMessage(content=body)]), _TIMEOUT_S
                )
                raw = _extract_reply_text(reply)
                status, next_el = parse_stop_point(raw, elements)
                if callable(note := getattr(self, "_note_event", None)):
                    note("stop_point_checked", status=status, reply=str(raw)[:400])
                if status != UNKNOWN:
                    return status, next_el
                logger.warning(f"Stop point question {attempt}/{_ATTEMPTS} proved nothing: {str(raw)[:200]!r}")
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(f"Stop point question {attempt}/{_ATTEMPTS} got no answer: {exc!r}")
        return UNKNOWN, None

    async def _ask_unchecked_stop(self, what: str, state: Any) -> str | None:
        """No proof that the final button is here, and no known way on: the user decides (run ea1d0137 was
        accepted as done after a silent timeout, L-245)."""
        answer = await self._stop_card(
            f"{what} Bạn muốn đi tiếp hay dừng ở đây?", ["Chưa tới, đi tiếp", "Đã tới, dừng ở đây"], state)
        if answer.get("type") == "custom" and str(answer.get("text") or "").strip():
            return await self._stop_card_instruction(str(answer["text"]).strip())
        if answer.get("type") == "manual":
            return "Not finished yet: the user is operating the phone. Look at the new screen before acting."
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            return (
                "Not finished yet: the user says the stop point is not reached. Go on with the main button of this "
                "screen, unless it is the forbidden final action itself. Report completed only when the control for "
                "the forbidden final action is visible, and never tap that one."
            )
        self._stop_point_settled = True
        return None

    async def _stop_card_instruction(self, text: str) -> str:
        ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
        await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
        return f'Not finished yet: the user answered "{text}". Do what the user said.'

    async def _look_again(self, state: Any) -> bool:
        """Read the screen now; ``False`` when that failed and ``state`` still holds an older screen."""
        look = getattr(self, "_refresh_live_state", None)
        if not callable(look):
            return False
        try:
            return bool(await look(state))
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Stop point: could not read the screen again: {exc}")
            return False

    async def _stop_card(self, question: str, labels: list[str], state: Any) -> dict[str, Any]:
        self._stop_point_tapped = True  # the user took their time: the next turn needs a new look, tapped or not
        return await system_card(self, question, labels, "Bước cuối vẫn không được bấm nếu bạn đã cấm.", state, reread=False)

    async def _tap_go_on(self, next_el: dict[str, Any], label: str, state: Any) -> bool:
        """The user said "go on" through ``next_el``: the system taps it, the model does not get to report "done"
        again first (run 900accb5: two more reports, then a second card for the same button, L-221). ``next_el`` is
        from a look taken after the answer, and the tap goes through every check: while the card was open the order
        button can take the place of the one the user saw (L-255)."""
        idx = next_el.get("index")
        click = getattr(self, "_system_click", None)
        if not isinstance(idx, int) or isinstance(idx, bool) or not callable(click):
            return False
        try:
            shot = getattr(state, "latest_screenshot", None)
            return bool(await click(idx, label, shot, "stop_point_go_on", state, trusted=False))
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
        if not any(element_label(e) == prev["label"] for e in elements):
            self._stop_point_go_on = None  # the page looks the same but its button is another one now (L-266)
            return None
        if self._may_go_on(prev["label"], elements):
            self._stop_point_go_on = None  # the system taps it again itself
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

    async def _ask_go_on(self, next_el: dict[str, Any], state: Any, auto_tap: bool = True, ask: bool = False) -> str | None:
        label = element_label(next_el)
        shown = list(getattr(state, "indexed_elements", None) or [])
        consent = getattr(self, "_go_on_consent", None)
        again = auto_tap and not ask and self._may_go_on(label, shown)
        if not again:
            consent = GoOnConsent(label, shown, self._screen_size(shown)[1])
        if again:
            answer = {"type": "option", "option_id": "1"}  # the user said so for this very button
            self._stop_point_tapped = True
        else:
            answer = await self._stop_card(
                f"Màn này chưa có nút của bước cuối. Nút kế tiếp là '{label}'. Bạn muốn đi tiếp không?",
                ["Đi tiếp, dừng khi thấy nút cuối", "Dừng ở đây"], state,
            )
        if answer.get("type") == "custom" and str(answer.get("text") or "").strip():
            return await self._stop_card_instruction(str(answer["text"]).strip())
        from artemis.agents.flash.form_errors import open_required_items

        open_items = open_required_items(getattr(state, "indexed_elements", None) or [])
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            seen = await self._look_again(state)
            now = [e for e in getattr(state, "indexed_elements", None) or [] if element_label(e) == label]
            if not seen or len(now) != 1 or not consent.same_step(state.indexed_elements):
                return (
                    f"Not finished yet: the user wants to go on, but the screen may have changed since: '{label}' of "
                    "the page they saw was not found on it again, and nothing was tapped. Look at the new screen. If the control for the "
                    "forbidden final action is visible, report completed and never tap that one; otherwise go on."
                )
            next_el = now[0]
            open_items = open_required_items(getattr(state, "indexed_elements", None) or [])
            self._stop_point_go_on = {
                "keys": screen_keys(getattr(state, "indexed_elements", None) or []), "label": label, "repeats": 0}
            before = list(getattr(state, "indexed_elements", None) or [])
            self._go_on_consent, consent.held = consent, None
            consent.taps += 1
            unasked = self._unasked_form_tap("click", {"target": next_el["index"]}, before, state)
            if unasked or open_items:
                consent.hold(before)
            if unasked:
                return f"Not finished yet: the user wants to go on. {unasked}"
            screen = self._screen_now()
            tapped = await self._tap_go_on(next_el, label, state) if (auto_tap and not open_items) else False
            form_note = await self._error_after_go_on(next_el["index"], before, state) if tapped else ""
            if tapped:
                self._note_system_tap("stop_point_go_on", next_el, before, screen)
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
                return go_on_tapped_text(next_el.get("index"), label) + form_note
            return go_on_text(next_el.get("index"), label, open_items)
        self._stop_point_settled = True
        return None
