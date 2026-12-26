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
from artemis.agents.flash.dialog_consent import PICKED
from artemis.agents.flash.item_choice_guard import NOTHING_LABEL, answered_nothing
# limitations under the License.

"""Human-in-the-loop choice handling, step recording, and progress mixin."""

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING, Any
import uuid

from langchain_core.messages import BaseMessage, ToolMessage

from artemis.mcp.observation import overlay_banners_hidden
from artemis.agents.flash.preselected import cleared_note, picks_to_clear
from artemis.agents.flash.user_choice import (
    choice_signature,
    comparable_items_notice,
    extract_form_groups,
    find_comparable_items,
    find_selectable_group,
    normalize_choice_label,
    read_user_choice_mode,
    selectable_group_notice,
    user_answer_summary,
    validate_ask_user_choice_args,
    wait_for_user_choice,
    write_user_choice_mode,
)
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.graph.state import State
from artemis.mcp.observation import observe
from artemis.utils import turn_log
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

if TYPE_CHECKING:
    from artemis.agents.flash.runner import _TurnRecord

logger = get_logger(__name__)


def _runner_dep(name: str, default: Any) -> Any:
    """Resolve a dependency via ``runner`` when loaded so test monkeypatches apply."""
    mod = sys.modules.get("artemis.agents.flash.runner")
    return getattr(mod, name, default) if mod is not None else default


def _pixels_changed(before: bytes, after: bytes) -> bool:
    """64x64 grayscale comparison (status bar masked), as in wait_for_screen_change."""
    if before == after:
        return False
    try:
        from io import BytesIO

        from PIL import Image

        from artemis.utils.screen_diff import compare_screen_pixels, mask_noise

        a = Image.open(BytesIO(before))
        b = Image.open(BytesIO(after))
        if a.size != b.size:
            return True
        a = mask_noise(a.convert("L"), None, a.width, a.height)
        b = mask_noise(b.convert("L"), None, b.width, b.height)
        changed, _cells = compare_screen_pixels(a, b, width=a.width, height=a.height)
        return changed
    except Exception:
        return True


class ChoiceHandlerMixin:
    """Handles ``ask_user_choice``, user choice mode files, outcome formatting, and progress."""

    def _match_custom_pick(self, typed_folded: str, pool: list[Any]) -> str | None:
        """The offered option a typed pick_item answer names, or None (L-096).

        Exact name (price stripped) wins; otherwise the typed text must be a
        whole-word part of exactly ONE option's name. A sentence that merely
        contains an option name ("not X, show others") is an instruction, and a
        partial name shared by several options (sizes M / L) is ambiguous: both
        stay a free-text instruction for the model.
        """
        from artemis.mcp.action_executor import _fold

        typed_key = re.sub(r"[^\w]+", " ", str(typed_folded or "")).strip()
        if len(typed_key) < 4:
            return None
        exact: list[str] = []
        partial: list[str] = []
        for opt in pool or []:
            if not isinstance(opt, dict) or not opt.get("label"):
                continue
            label = str(opt["label"]).strip()
            ok_key = re.sub(r"[^\w]+", " ", _fold(self._strip_price_suffix(label)).strip()).strip()
            if not ok_key:
                continue
            if typed_key == ok_key:
                if label not in exact:
                    exact.append(label)
            elif re.search(r"(?<!\w)" + re.escape(typed_key) + r"(?!\w)", ok_key):
                if label not in partial:
                    partial.append(label)
        if len(exact) == 1:
            return exact[0]
        if not exact and len(partial) == 1:
            return partial[0]
        return None

    def _current_user_choice_mode(self) -> tuple[bool, bool]:
        engine = getattr(self.ctx, "data_engine", None)
        trace_dir = getattr(engine, "base_dir", None) if engine is not None else None
        return read_user_choice_mode(
            trace_dir,
            default_ask_on_choice=getattr(self, "_default_ask_on_choice", True),
            default_ask_when_stuck=getattr(self, "_default_ask_when_stuck", True),
        )

    def _init_user_choice_mode_file(self) -> None:
        if not getattr(self, "user_choice_enabled", False):
            return
        engine = getattr(self.ctx, "data_engine", None)
        base = getattr(engine, "base_dir", None) if engine is not None else None
        if base is None:
            return
        mode_path = Path(base) / "user_choice_mode.json"
        if not mode_path.exists():
            try:
                write_user_choice_mode(
                    base,
                    ask_on_choice=getattr(self, "_default_ask_on_choice", True),
                    ask_when_stuck=getattr(self, "_default_ask_when_stuck", True),
                )
            except OSError as exc:
                logger.debug(f"Could not initialize user_choice_mode.json: {exc}")

    def _format_user_choice_outcome(
        self,
        *,
        kind: str,
        question: str,
        options: list[dict[str, Any]],
        answer: dict[str, Any],
    ) -> tuple[str, str, str]:
        """Return ``(tool_msg_text, injected_instruction_summary, short_summary)``."""
        visual_tick_note = (
            " Inspect the screenshot visually to verify whether any option already has a "
            "checkmark or filled dot before tapping it (many custom controls report checked=false "
            "in XML even when selected), so you never untick an option that is already selected."
        )
        ans_type = answer.get("type")
        group_selections = answer.get("group_selections")
        if (
            kind == "form_options"
            and isinstance(group_selections, list)
            and ans_type in ("option", "options")
            and any(isinstance(g, dict) for g in group_selections)
        ):
            per_group_parts: list[str] = []
            for g in group_selections:
                if not isinstance(g, dict):
                    continue
                title = str(g.get("title") or g.get("id") or "Group").strip()
                g_labels = [str(x) for x in (g.get("labels") or []) if str(x).strip()]
                if g_labels:
                    per_group_parts.append(
                        f"{title} -> {', '.join(repr(lbl) for lbl in g_labels)}"
                    )
                else:
                    per_group_parts.append(f"{title} -> (none chosen: leave unselected)")
            summary_line = "; ".join(per_group_parts)
            tool_msg = (
                f"User selections by group: {summary_line}. Apply each group's exact choice on "
                "the current screen (indices from before the question are stale: match each option "
                "under its group header and scroll inside the form if needed). For groups marked "
                "'none chosen', leave them untouched unless required."
                + visual_tick_note
            )
            short = user_answer_summary(answer)
            injected = f'Asked user ({kind}): "{question}" -> {short}'
            return tool_msg, injected, short

        if ans_type == "option":
            opt_id = str(answer.get("option_id") or "")
            label = str(answer.get("label") or "")
            detail = str(answer.get("detail") or "")
            detail_part = f" ({detail})" if detail else ""
            if kind == "pick_item":
                detail_hint = (
                    f" and use its details '{detail}' to tell it apart if several items share that name or the name is truncated."
                    if detail
                    else "."
                )
                tool_msg = (
                    f"User chose option {opt_id}: '{label}'{detail_part}. "
                    f"Indices from before the question are stale: re-locate it on the current screen "
                    f"by matching '{label}'{detail_hint} Scroll if needed."
                )
            elif kind == "form_options":
                tool_msg = (
                    f"User picked '{label}'{detail_part} in this option group. Select exactly that "
                    "option on the current screen (indices from before the question are stale: "
                    "re-locate it by its label, scroll inside the form if needed), then check that "
                    "it now shows as selected/checked and that no other option of a radio group is."
                    + visual_tick_note
                )
            else:
                tool_msg = f"User chose: '{label}'. Do that next on the current screen."
            injected = (
                f'Asked user ({kind}): "{question}" -> User chose option {opt_id}: "{label}"{detail_part}'
            )
            short = f"option {opt_id}: '{label}'"
            return tool_msg, injected, short

        if ans_type == "options":
            labels = [str(x) for x in (answer.get("labels") or [])]
            ids = [str(x) for x in (answer.get("option_ids") or [])]
            chosen = "; ".join(f"'{lbl}'" for lbl in labels)
            all_labels = [str(o.get("label") or "") for o in options if o.get("label")]
            not_chosen = "; ".join(f"'{lbl}'" for lbl in all_labels if lbl not in labels)
            tool_msg = (
                f"User picked these options in the group: {chosen}. Make the group match exactly: "
                "tick every picked option that is not yet checked, and untick any option that is "
                f"checked but not picked{(' (' + not_chosen + ')') if not_chosen else ''}. Indices from "
                "before the question are stale: re-locate each option by its label and scroll inside "
                "the form if needed. Tick them one per action or in one burst using target_text, then "
                "verify the checked states on the next observation."
                + visual_tick_note
            )
            injected = (
                f'Asked user ({kind}): "{question}" -> User picked options {", ".join(ids)}: {chosen}'
            )
            short = f"options {', '.join(ids)}: {chosen}"
            return tool_msg, injected, short

        if ans_type == "auto":
            if kind == "stuck":
                labels = [str(o.get("label") or "") for o in options if o.get("label")]
                budget = 2 * len(labels)
                label_list = "; ".join(f"'{lbl}'" for lbl in labels)
                tool_msg = (
                    f"User allowed you to try the steps you listed, and ONLY those: {label_list}. "
                    "Try them one at a time, safest first, each at most once. Only reversible steps "
                    "(open, scroll, back, search); never a commitment, never editing user data, "
                    "settings or permissions. After each try check the screen; if it did not help, "
                    f"go back and try the next. You have {budget} turns for this. When the list is "
                    "used up and you are still stuck, ask again (kind='stuck', say what you tried) "
                    "or stop with report_task_status(failed). Do not invent new steps to tap."
                )
                injected = (
                    f'Asked user (stuck): "{question}" -> User allowed trying only the listed steps: {label_list}'
                )
                short = f"try only listed steps: {label_list}"
                return tool_msg, injected, short

            tool_msg = (
                "User let you decide. Pick the option that best fits the goal and state "
                "the deciding criterion in your thought."
            )
            injected = f'Asked user (pick_item): "{question}" -> User let the AI decide'
            short = "let AI decide"
            return tool_msg, injected, short

        if ans_type == "custom":
            text = str(answer.get("text") or "").strip()
            if answer.get("release_loop"):
                tool_msg = (
                    f'User instruction: "{text}". '
                    "The user also signaled to stop any continuous/monitoring loop and wrap up the task. Follow it."
                )
                injected = (
                    f'Asked user ({kind}): "{question}" -> User instructed: "{text}" [release_loop]'
                )
            elif kind == "pick_item":
                # the typed text is usually the name of an item not on the card (further down the list):
                # it IS the pick. The generic message below said "ask again", so after opening the named
                # item the model asked once more (run 61c12550)
                tool_msg = (
                    f'User answer: "{text}". None of the listed options; if this names an item, that item is '
                    "the user's pick: find it (the app's search box if it has one, otherwise scroll this list) "
                    "and open it. Opening it makes the choice: do not ask which item again. If the text is "
                    "an instruction instead, carry it out first. If the named item cannot be found, ask the "
                    "user (ask_user_choice) with what you can see, saying it was not found."
                )
                injected = f'Asked user ({kind}): "{question}" -> User answered: "{text}"'
            else:
                tool_msg = (
                    f'User instruction: "{text}". The user did NOT pick any of the options you '
                    "listed: do not tap them. This instruction overrides your current plan: carry "
                    "it out first, starting with your next action (if it says to go back, "
                    "press_key('BACK') now). Only after that continue toward the original goal, "
                    "and if the choice is still open, ask again (ask_user_choice) with the options "
                    "you can see then. Do not report the task completed while the goal's choice "
                    "has not been made."
                )
                injected = f'Asked user ({kind}): "{question}" -> User instructed: "{text}"'
            short = f'custom instruction: "{text}"'
            return tool_msg, injected, short

        # manual
        tool_msg = (
            "The user operated the phone themselves and pressed Continue. "
            "The screen may be very different now: read the current observation and continue the goal from here."
        )
        injected = (
            f'Asked user ({kind}): "{question}" -> User operated the phone themselves, then pressed Continue'
        )
        short = "user operated the phone manually"
        return tool_msg, injected, short

    def _record_user_choice_step(
        self,
        *,
        norm_args: dict[str, Any],
        answer: dict[str, Any],
        injected_summary: str,
        waited_s: float,
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        post_img_bytes,
        post_xml_list,
        native_text: str | None = None,
    ) -> Any:
        engine = getattr(self.ctx, "data_engine", None)
        if engine is None:
            return None
        try:
            if engine.current_step_id is None:
                engine.allocate_step_id()
            extra_metadata: dict[str, Any] = {
                "token_usage": step_token_usage,
                "injected_instruction": injected_summary,
                "user_choice": {
                    "choice_id": answer.get("choice_id"),
                    "kind": norm_args["kind"],
                    "question": norm_args["question"],
                    "reason": norm_args.get("reason", ""),
                    "options": norm_args["options"],
                    **({"extras": norm_args["extras"]} if norm_args.get("extras") else {}),
                    "answer": answer,
                    "user_wait_s": waited_s,
                },
            }
            timing = self._consume_turn_timing()
            if timing:
                extra_metadata["timing"] = timing
            recorded_step_id = engine.record_step(
                pre_screenshot_bytes=pre_screenshot_bytes,
                post_screenshot_bytes=post_img_bytes,
                ui_tree=xml_list,
                post_ui_tree=post_xml_list or None,
                action_taken={
                    "action": "ask_user_choice",
                    "args": norm_args,
                    # Shown on the step card so the Q&A stays visible in the history.
                    "question": norm_args.get("question", ""),
                    "answer_summary": user_answer_summary(answer),
                },
                operator_raw_thinking=raw_text,
                operator_native_thinking=native_text or None,
                last_execution_result={"status": "dispatched", "result": injected_summary},
                extra_metadata=extra_metadata,
            )
            self._notify_history_chunker(recorded_step_id)
            return recorded_step_id
        except Exception as exc:
            logger.warning(f"Error recording ask_user_choice step in FlashRunner: {exc}")
            return None

    def _verify_card_text_fields(self, norm_args: dict[str, Any], state: Any) -> None:
        """Keep only the text boxes the probed screens show (L-186). Switches stay options (L-189)."""
        from artemis.agents.flash.form_extras import verify_text_fields

        probe = getattr(self, "_form_probe_map", None) or {}
        pages = [s.get("els") for s in probe.get("screens") or [] if isinstance(s, dict)]
        pages.append(getattr(state, "indexed_elements", None) or [])
        extras = dict(norm_args.get("extras") or {})
        kept = verify_text_fields(extras.get("fields") or [], pages, extras)
        dropped = [f.get("label") for f in extras.get("fields") or [] if f.get("label") not in {k["label"] for k in kept}]
        if dropped:
            logger.info(f"[CardFields] not on the page or already the note box, dropped: {dropped}")
        if kept:
            extras["fields"] = kept
        else:
            extras.pop("fields", None)
        norm_args["extras"] = extras
        if not extras:
            norm_args.pop("extras")

    def _trim_form_card(self, norm_args: dict[str, Any], args: dict[str, Any], boxes: list[Any], state: Any) -> None:
        from artemis.agents.flash.form_card_trim import without_answered_groups, without_box_options

        extras = norm_args.get("extras") or {}
        if not extras.get("note") and not extras.get("fields"):
            return
        probe = getattr(self, "_form_probe_map", None) or {}
        pages = [s.get("els") for s in probe.get("screens") or [] if isinstance(s, dict)]
        pages.append(getattr(state, "indexed_elements", None) or [])
        without_box_options(norm_args, [*boxes, (extras.get("note") or {}).get("title")], pages)
        asked = [o.get("label") for o in args.get("options") or [] if isinstance(o, dict)]
        memory = getattr(self, "_form_memory", None) or {}
        without_answered_groups(norm_args, asked, memory.get("groups") or [], pages)

    async def _handle_ask_user_choice(
        self,
        *,
        args: dict[str, Any],
        tc_id: str,
        tool_calls: list,
        idx: int,
        state: State,
        messages: list[BaseMessage],
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        turn: "_TurnRecord",
        native_text: str | None = None,
    ) -> tuple[bool, Any, Any]:
        """Validate, wait for user input, re-observe, and record ``ask_user_choice``.

        Returns ``(ended_turn, screenshot_bytes, xml_list)``. When ``ended_turn``
        is False, a validation/mode/anti-repeat error ToolMessage was appended
        and the caller should handle remaining burst calls as an error.
        """
        if not getattr(self, "user_choice_enabled", False):
            err_msg = "ask_user_choice is disabled for this run. Proceed using the available tools."
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=err_msg, status="error"))
            turn.actions.append(("ask_user_choice", "error", err_msg))
            return False, pre_screenshot_bytes, xml_list

        kind_raw = str(args.get("kind") or "").strip().lower()
        ask_on_choice, ask_when_stuck = self._current_user_choice_mode()
        if kind_raw == "pick_item" and not ask_on_choice:
            err_msg = (
                "Asking is turned off by the user. Choose yourself: pick what best fits "
                "the goal and state the deciding criterion in your thought."
            )
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=err_msg, status="error"))
            turn.actions.append(("ask_user_choice", "error", err_msg))
            return False, pre_screenshot_bytes, xml_list
        if kind_raw == "stuck" and not ask_when_stuck:
            err_msg = (
                "Asking is turned off by the user. Do not tap at random: if you truly cannot "
                "continue, call report_task_status with status='failed' and describe the current "
                "screen and the options you considered."
            )
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=err_msg, status="error"))
            turn.actions.append(("ask_user_choice", "error", err_msg))
            return False, pre_screenshot_bytes, xml_list

        if getattr(self, "image_on_demand", False) and getattr(self, "_text_only_turn", False):
            self._force_image = True
            err_msg = (
                "You have not seen the screenshot this turn. The next observation includes it; "
                "check it, then ask again if still needed."
            )
            messages.append(
                ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=err_msg, status="error")
            )
            turn.actions.append(("ask_user_choice", "error", err_msg))
            for rem_tc in tool_calls[idx + 1:]:
                messages.append(
                    ToolMessage(
                        tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                        name=rem_tc.get("name", "").split(":")[-1],
                        content="Action skipped: the turn ended to show the screenshot.",
                        status="error",
                    )
                )
            return True, pre_screenshot_bytes, xml_list

        if kind_raw == "pick_item" and (offer := await self._offer_panel_note(getattr(state, "indexed_elements", None), state)):
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=offer, status="error"))
            turn.actions.append(("ask_user_choice", "error", offer))
            return False, pre_screenshot_bytes, xml_list
        if kind_raw == "pick_item" and (told := self._left_to_ai(args.get("options"))):
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=told, status="error"))
            turn.actions.append(("ask_user_choice", "error", told))
            return False, pre_screenshot_bytes, xml_list
        args = await self._fill_pick_args(args, getattr(state, "indexed_elements", None))
        ok, val_err, norm_args = validate_ask_user_choice_args(
            args,
            max_options=getattr(self, "_user_choice_max_options", 8),
            max_form_options=getattr(self, "_user_choice_max_form_options", 100),
        )
        if not ok:
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=val_err, status="error"))
            turn.actions.append(("ask_user_choice", "error", val_err))
            return False, pre_screenshot_bytes, xml_list

        # L-100 step 3b: the same form asked again (often after the app jumped to
        # a group when its bottom button was tapped) gets the user's earlier
        # answer once; the card shows again when a group was left empty, a pick
        # became unavailable, or the earlier answer was already handed back.
        reask, reask_info = self._form_reask_decision(
            norm_args, getattr(state, "indexed_elements", None)
        )
        if reask != "new":
            sdir, sid = self._diagnostic_log_target()
            log_diagnostic_event(
                f"Form re-ask ({tc_id})",
                [f"decision={reask}", f"info={reask_info[:160]!r}"],
                session_dir=sdir,
                session_id=sid,
            )
        if reask == "auto":
            if done := await self._reapply_pending_form_selections(state, f"{tc_id}_reask"):
                reask_info = f"{reask_info} {done} The screen may have moved: look at it again."
            messages.append(ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=reask_info, status="success"))
            turn.actions.append(("ask_user_choice", "success", reask_info))
            return False, pre_screenshot_bytes, xml_list

        sig = choice_signature(norm_args["kind"], norm_args["options"])
        if (
            reask != "card"
            and getattr(self, "_last_answered_choice_key", None) == sig
            and not getattr(self, "_acted_since_last_choice", True)
        ):
            rejects = int(getattr(self, "_repeat_choice_rejects", 0)) + 1
            self._repeat_choice_rejects = rejects
            if rejects <= 2:
                prev_summary = getattr(self, "_last_answered_choice_summary", "")
                repeat_msg = (
                    f"You just asked this and the user answered: '{prev_summary}'. Asking the"
                    " same question again is refused: call a device action tool now (swipe,"
                    " click, input_text, press_key, ...) that carries out that answer on the"
                    " current screen."
                )
                messages.append(
                    ToolMessage(tool_call_id=tc_id, name="ask_user_choice", content=repeat_msg, status="error")
                )
                turn.actions.append(("ask_user_choice", "error", repeat_msg))
                return False, pre_screenshot_bytes, xml_list
            # Still asking after two refusals (run d312b243 looped 10 turns): the model
            # could not turn the answer into an action, so the user sees the card again
            # and can answer more concretely or operate the phone ("manual").
            self._repeat_choice_rejects = 0
            note = "The agent could not act on your previous answer; please give a more concrete step."
            norm_args["reason"] = f"{note} {norm_args.get('reason', '')}".strip()

        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        trace_dir = self._user_choice_trace_dir()
        # The card shows the user a fresh, settled screenshot: the turn's own
        # screenshot may have been taken mid-load (skeleton placeholders).
        card_screenshot = getattr(state, "latest_screenshot", None)
        try:
            card_obs, _ = await _runner_dep("observe", observe)(self.ctx, self.controller, settle_ms=1200)
            if getattr(card_obs, "ok", False) and getattr(card_obs, "screenshot_path", None):
                card_screenshot = card_obs.screenshot_path
        except DeviceOfflineError:
            raise
        except Exception as shot_err:
            logger.debug(f"Fresh screenshot for the choice card failed: {shot_err}")
        record_titles = getattr(self, "_record_screen_title_evidence", None)
        if callable(record_titles):
            # the screen the user is asked about, before the probe scrolls it: its heading is what the goal
            # quotes ("'MUA 1 MÓN MỚI…'"); later screens show it cut short on a pinned bar (run f932fa37)
            record_titles(getattr(state, "indexed_elements", None))
        with overlay_banners_hidden(self.ctx):
            await self._collect_form_groups_across_scrolls(
                state, norm_args, str(tc_id), keep_at_bottom=(norm_args["kind"] == "form_options")
            )
        boxes = [f.get("label") for f in (norm_args.get("extras") or {}).get("fields") or []]
        if boxes:
            self._verify_card_text_fields(norm_args, state)
            await self._mark_box_alternatives(norm_args, state)
        if norm_args["kind"] == "form_options":
            self._trim_form_card(norm_args, args, boxes, state)
        if norm_args["kind"] == "pick_item":
            from artemis.mcp.action_executor import _fold

            prior_offered = getattr(self, "_offered_pick_options", None) or []
            if prior_offered and getattr(self, "_open_choice_kind", None) == "pick_item":
                merged_pick: list[dict[str, Any]] = []
                seen_pick: set[str] = set()
                max_pick_cap = max(8, getattr(self, "_user_choice_max_options", 8) * 2)
                for src_opt in [*prior_offered, *(norm_args.get("options") or [])]:
                    if not isinstance(src_opt, dict) or not src_opt.get("label"):
                        continue
                    pk = _fold(self._strip_price_suffix(str(src_opt["label"]))).strip()
                    if pk and pk in seen_pick:
                        continue
                    if pk:
                        seen_pick.add(pk)
                    item_copy = {k: v for k, v in src_opt.items() if k != "id"}
                    item_copy["id"] = str(len(merged_pick) + 1)
                    merged_pick.append(item_copy)
                    if len(merged_pick) >= max_pick_cap:
                        break
                if merged_pick:
                    norm_args["options"] = merged_pick
            norm_args["options"] = self._complete_pick_options(norm_args["options"])
            self._offered_pick_options = [dict(o) for o in (norm_args.get("options") or []) if isinstance(o, dict)]
            self._note_seen_items([o.get("label") for o in self._offered_pick_options])

        dialog = await self._open_dialog(state)

        async def show_card(options: list[dict[str, Any]], question: str, screenshot: Any) -> tuple[dict[str, Any], float]:
            return await _runner_dep("wait_for_user_choice", wait_for_user_choice)(
                trace_dir=trace_dir,
                session_id=str(session_id) if session_id else None,
                kind=norm_args["kind"],
                question=question,
                options=options,
                reason=norm_args.get("reason", ""),
                screenshot_path=screenshot,
                data_engine=engine,
                poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
                multi_select=bool(norm_args.get("multi_select", False)),
                max_select=norm_args.get("max_select"),
                groups=norm_args.get("groups"),
                **({"extras": norm_args["extras"]} if norm_args.get("extras") else {}),
                **({"allow_auto": False} if dialog else {}),
            )

        if norm_args["kind"] == "pick_item":
            with overlay_banners_hidden(self.ctx):
                answer, waited_s = await self._ask_from_list(show_card, norm_args, state, str(tc_id), card_screenshot)
        else:
            answer, waited_s = await show_card(norm_args["options"], norm_args["question"], card_screenshot)
        asked_on = getattr(state, "indexed_elements", None)
        moved = (
            norm_args["kind"] in ("form_options", "pick_item") and answer.get("type") in ("option", "options", "custom")
            and hasattr(self, "_read_after_wait") and await self._read_after_wait(state)
        )
        if norm_args["kind"] == "form_options":
            answer = answered_nothing(answer)
        if dialog and dialog.asked_by(norm_args.get("options")):  # a card about something else allows nothing (L-248)
            dialog.answer(answer, self._user_notes())

        timing = getattr(self, "_turn_timing", None)
        if isinstance(timing, dict):
            timing["user_wait_s"] = round(float(timing.get("user_wait_s") or 0.0) + waited_s, 3)

        # Reset progress/retry counters on fresh answer; re-enable controlled-try only if stuck+auto.
        self._no_progress_turns = 0
        self._acted_since_last_choice = False
        self._last_answered_choice_key = sig
        self._controlled_try = False
        self._allowed_stuck_steps = []
        self._try_budget = 0
        self._pending_comparable_pick = []

        apply_summary: dict[str, Any] | None = None
        pick_apply_res: dict[str, Any] | None = None
        pick_apply_label: str | None = None
        extras_note = ""
        typed_fields: dict[str, Any] = {}
        if dialog and norm_args["kind"] == "form_options":
            if dialog.kind == PICKED:
                extras_note = " " + await self._carry_out(dialog, answer, state, str(tc_id))
        elif norm_args["kind"] == "form_options" and answer.get("type") in ("option", "options"):
            tracked: list[dict[str, Any]] = []
            group_sels = answer.get("group_selections")
            if isinstance(group_sels, list) and group_sels:
                for gs in group_sels:
                    gtitle = str(gs.get("title") or "")
                    for lbl in gs.get("labels") or []:
                        lbl_s = str(lbl or "").strip()
                        if lbl_s:
                            tracked.append({"group": gtitle, "label": lbl_s, "verified": False, "seen": False, "no_effect_near_bottom": False})
            else:
                for lbl in answer.get("labels") or ([answer.get("label")] if answer.get("label") else []):
                    lbl_s = str(lbl or "").strip()
                    if lbl_s:
                        tracked.append({"group": "", "label": lbl_s, "verified": False, "seen": False, "no_effect_near_bottom": False})
            to_clear = picks_to_clear(answer)
            self._pending_form_selections = tracked + to_clear
            self._form_reapply_tries = 0
            self._form_selection_refused = set()
            self._remember_form_answer(norm_args, answer)
            self._note_options_left(norm_args, answer)
            if moved and not self._form_still_open(state):
                state.indexed_elements = []  # another page: nothing of this card may be typed or ticked there (L-269)
            if hasattr(self, "_apply_form_selections"):
                with overlay_banners_hidden(self.ctx):
                    # first: the probe left the page at the end of the form, where the note / quantity are
                    if answer.get("note") or answer.get("quantity"):
                        extras_note = await self._apply_form_extras(answer, state, str(tc_id))
                    if tracked or to_clear:
                        apply_summary = await self._apply_form_selections(
                            state, str(tc_id), skip_final_observe=True
                        )
                        if hasattr(self, "_look_up_hidden_ticks"):
                            await self._look_up_hidden_ticks(apply_summary, state, str(tc_id))
            self._pending_form_selections = tracked
            extras_note += cleared_note(to_clear)
            # a page the system could not finish ticking is the model's to walk through
            if not (apply_summary or {}).get("remaining") and hasattr(self, "_fill_card_fields"):
                from artemis.agents.flash.form_answer_scope import card_context

                self._card_form_context = card_context(norm_args)
                saved = getattr(self, "_form_probe_map", None) or {}
                with overlay_banners_hidden(self.ctx):
                    typed_fields = await self._fill_card_fields(
                        answer.get("fields") or [], state, str(tc_id),
                        [asked_on, *(sc.get("els") for sc in saved.get("screens") or [])])
        elif hasattr(self, "_restore_probe_top_if_at_bottom"):
            with overlay_banners_hidden(self.ctx):
                await self._restore_probe_top_if_at_bottom(state, str(tc_id))

        # Single concrete pick_item selection: auto-open the chosen item on the current screen (never '+')
        # before the single post-resume re-observe, and record causal page identity afterwards.
        typed_item: str | None = None
        mind_item = await self._change_of_mind(norm_args["kind"], answer)
        if norm_args["kind"] == "pick_item" or mind_item:
            picked_labels: list[str] = []
            chosen_opt_idx: int | None = None
            if mind_item:
                picked_labels = [mind_item[0]] if mind_item[0] else []
            elif answer.get("type") in ("option", "options"):
                picked_labels = [
                    str(x).strip()
                    for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else []))
                    if str(x or "").strip()
                ]
                opt_id = str(answer.get("option_id") or "")
                if opt_id:
                    matched_opt = next(
                        (o for o in (norm_args.get("options") or []) if isinstance(o, dict) and str(o.get("id") or "") == opt_id),
                        None,
                    )
                    if isinstance(matched_opt, dict) and isinstance(matched_opt.get("index"), int):
                        chosen_opt_idx = matched_opt["index"]
            elif answer.get("type") == "custom":
                from artemis.mcp.action_executor import _fold

                typed_pre = _fold(self._strip_price_suffix(str(answer.get("text") or ""))).strip()
                pool_pre = [*(getattr(self, "_offered_pick_options", None) or []), *(norm_args.get("options") or [])]
                hit_pre = self._match_custom_pick(typed_pre, pool_pre)
                if not hit_pre and not answer.get("more") and not norm_args.get("multi_select"):
                    typed_item = await self._item_chosen_by_text(str(answer.get("text") or ""))
                if hit_pre or typed_item:
                    picked_labels = [hit_pre or typed_item]
            if picked_labels and not mind_item:
                pool = [*(getattr(self, "_offered_pick_options", None) or []), *(norm_args.get("options") or [])]
                back = await self._settle_goal_lines(picked_labels[0], [o.get("label") for o in norm_args["options"]])
                if back:
                    from artemis.mcp.action_executor import _fold

                    earlier = self._match_custom_pick(_fold(str(back["item"])).strip(), pool) if back["item"] else None
                    picked_labels, chosen_opt_idx, typed_item = ([earlier] if earlier else []), None, None
                    answer = {"choice_id": answer.get("choice_id"), "type": "custom",
                              "text": earlier or back["text"], **({} if earlier else {"back": True})}
                    if not earlier:
                        self._last_answered_choice_key = None  # the same list is asked again on purpose
            if len(picked_labels) == 1 and not norm_args.get("multi_select") and hasattr(self, "_apply_pick_selection"):
                pick_apply_label = self._strip_price_suffix(picked_labels[0]) or picked_labels[0]
                with overlay_banners_hidden(self.ctx):
                    pick_apply_res = await self._apply_pick_selection(
                        pick_apply_label,
                        state,
                        str(tc_id),
                        option_index=chosen_opt_idx,
                        skip_observe=False,
                    )

        if (
            isinstance(pick_apply_res, dict)
            and pick_apply_res.get("applied")
            and pick_apply_res.get("screenshot_bytes")
            and pick_apply_res.get("ui_elements_text")
        ):
            new_img_bytes = pick_apply_res["screenshot_bytes"]
            new_xml_list = pick_apply_res["ui_elements_text"]
        else:
            new_img_bytes, new_xml_list = await self._reobserve_after_resume(state)
        self._force_image = True

        tool_msg, injected_summary, short_summary = self._format_user_choice_outcome(
            kind=norm_args["kind"],
            question=norm_args["question"],
            options=norm_args["options"],
            answer=answer,
        )
        if answer.get("nothing"):
            short_summary = NOTHING_LABEL
            tool_msg += (
                " The user wants none of these options: tick nothing and do not ask again, "
                "unless the app itself then says that a choice is required."
            )
        if answer.get("more"):
            tool_msg = (
                "The user wants to see more items of this list. Scroll it down a few screens, then call "
                "ask_user_choice(kind='pick_item') again; the system keeps the items already seen on the card."
            )
        if answer.get("back"):
            tool_msg = answer["text"]
        if mind_item:
            tool_msg += mind_item[1]
        if isinstance(apply_summary, dict) and any(
            apply_summary.get(k) for k in ("applied", "unconfirmed", "remaining")
        ):
            a_cnt = int(apply_summary.get("applied_count") or 0)
            t_cnt = int(apply_summary.get("total_count") or 0)
            a_list = ", ".join(apply_summary.get("applied") or [])
            raw_rem = list(apply_summary.get("remaining") or [])
            unavail_rem = [r for r in raw_rem if "(unavailable)" in str(r)]
            actionable_rem = [r for r in raw_rem if "(unavailable)" not in str(r)]
            rem_list = "; ".join(actionable_rem)
            unavail_part = (
                f" Skipped because locked/unavailable on the app: {'; '.join(unavail_rem)} "
                "(do not try to tap locked options)."
                if unavail_rem
                else ""
            )
            empty_groups = [
                f"{str(g.get('title') or g.get('id') or 'Group').strip()} -> (none chosen: leave unselected)"
                for g in (answer.get("group_selections") or [])
                if isinstance(g, dict) and not any(str(x).strip() for x in (g.get("labels") or []))
            ]
            empty_part = f" Unselected groups: {'; '.join(empty_groups)}." if empty_groups else ""
            unconfirmed = apply_summary.get("unconfirmed") or []
            if unconfirmed:
                empty_part += (
                    f" Tapped but no tick seen, so NOT confirmed: {', '.join(unconfirmed)}. Find each row and tap it "
                    "only if it shows as not selected."
                )
            if apply_summary.get("extra"):
                empty_part += (
                    f" Turned on meanwhile, though the user did not pick it: {', '.join(apply_summary['extra'])}. "
                    "Clear it before going on, unless the app selects it by itself."
                )
            if not rem_list:
                applied_part = f" ({a_list})" if a_list else ""
                verb = "all " if not unavail_rem and not unconfirmed else ""
                tool_msg = (
                    f"System applied {verb}{a_cnt}/{t_cnt} user form selections{applied_part}.{empty_part}{unavail_part} "
                    "Verify the current screen and proceed with the next step "
                    "(do not press any forbidden final submit button)."
                )
            else:
                reason = apply_summary.get("stop_reason") or "incomplete"
                if reason in ("timeout", "no_progress"):
                    reason += f", last progress {apply_summary.get('idle_s', 0):.0f}s ago"
                applied_part = f" ({a_list})" if a_list else ""
                tool_msg = (
                    f"System applied {a_cnt}/{t_cnt} user form selections{applied_part}.{empty_part}{unavail_part} "
                    f"Remaining not yet applied ({reason}): {rem_list}. "
                    "Handle only the remaining items before proceeding. The line \"User's form choices still to "
                    "apply\" under each screen says where each one is from that screen (its row, or the way to "
                    "swipe). Tap a row only under its own group's title: other groups may list the same names."
                )
        tool_msg += extras_note
        offered_fields = (norm_args.get("extras") or {}).get("fields") or []
        if norm_args.get("kind") == "form_options":
            self._set_left_empty([])
            offered_note = (norm_args.get("extras") or {}).get("note")
            # the note box of the card the user answered: an app error under it later is asked about (L-235)
            self._card_note_offer = (
                {"title": str(offered_note.get("title") or ""), "hint": str(offered_note.get("hint") or ""),
                 "given": str(answer.get("note") or ""),
                 "seen": bool(answer.get("note")) and "note" not in (getattr(self, "_pending_form_extras", None) or {})}
                if isinstance(offered_note, dict) and answer.get("type") in ("option", "options") else None
            )
            self._card_fields_seen = set()
            self._card_field_values = {
                str(f.get("label") or ""): str(f.get("text") or "") for f in answer.get("fields") or []
                if isinstance(f, dict) and f.get("label") and f.get("text")
            }
            from artemis.agents.flash.form_answer_scope import card_context

            self._card_form_context = card_context(norm_args)
            self._form_fields_answered = bool(offered_fields) and answer.get("type") in ("option", "options")
        if offered_fields and answer.get("type") in ("option", "options"):
            tool_msg += self._card_fields_note(answer.get("fields") or [], offered_fields, typed_fields)
            for f in answer.get("fields") or []:
                if (done := typed_fields.get(f.get("id"))) and done.ok:
                    self._mark_card_text_seen(str(f.get("label") or ""), None)
        left_empty: list[str] = []
        if norm_args.get("kind") == "form_options":
            from artemis.agents.flash.form_extras import left_empty_labels

            # boxes the user chose to leave empty: typing into them is refused with that reason (L-198, L-237)
            left_empty = left_empty_labels(offered_fields, answer, getattr(self, "_card_note_offer", None))
        if left_empty:
            self._fields_left_empty = left_empty
            if hasattr(self, "_note_user_instruction"):
                # the card answer outranks a MUST DO such as "fill the empty boxes" (device run b793b108, L-198)
                from artemis.agents.flash.form_extras import left_empty_note
                from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION

                self._note_user_instruction(left_empty_note(left_empty), "card", kind=NOTE_KIND_INSTRUCTION)
        if hasattr(self, "_remember_user_text"):
            self._remember_user_text(
                answer.get("text") if answer.get("type") == "custom" else "",
                answer.get("note") or "",
                *[f.get("text") or "" for f in answer.get("fields") or []],
            )
        probe_note = getattr(self, "_form_probe_note", None)
        if probe_note:
            tool_msg = f"{tool_msg}{probe_note}"
            self._form_probe_note = None
        matched_custom_pick = None
        if norm_args["kind"] == "pick_item" and answer.get("type") == "custom" and not answer.get("back"):
            from artemis.mcp.action_executor import _fold

            typed_clean = _fold(self._strip_price_suffix(str(answer.get("text") or ""))).strip()
            pool = [*(getattr(self, "_offered_pick_options", None) or []), *(norm_args.get("options") or [])]
            matched_custom_pick = self._match_custom_pick(typed_clean, pool)

        if matched_custom_pick is not None:
            from artemis.mcp.action_executor import _fold

            chosen_set = getattr(self, "_chosen_pick_items", None)
            if not isinstance(chosen_set, set):
                chosen_set = self._chosen_pick_items = set()
            chosen_set.add(_fold(self._strip_price_suffix(matched_custom_pick)).strip())
            chosen_set.add(_fold(self._strip_price_suffix(str(answer.get("text") or ""))).strip())
            self._offered_pick_options = []
            if hasattr(self, "_remember_pick_answer"):
                self._remember_pick_answer([matched_custom_pick])
            tool_msg = (
                f"User selected '{matched_custom_pick}' (chosen from previously displayed options). "
                "Find it on the current screen or scroll up/down in this list to select it directly — "
                "do not run a new search for it."
            )
            short_summary = f"Picked: {matched_custom_pick}"
            injected_summary = f"User picked '{matched_custom_pick}'."
        elif norm_args["kind"] == "pick_item" and answer.get("type") in ("option", "options"):
            from artemis.mcp.action_executor import _fold

            chosen_set = getattr(self, "_chosen_pick_items", None)
            if not isinstance(chosen_set, set):
                chosen_set = self._chosen_pick_items = set()
            for lbl in answer.get("labels") or ([answer.get("label")] if answer.get("label") else []):
                cleaned = _fold(self._strip_price_suffix(str(lbl or ""))).strip()
                if cleaned:
                    chosen_set.add(cleaned)
            self._offered_pick_options = []
            if hasattr(self, "_remember_pick_answer"):
                self._remember_pick_answer(
                    [str(x) for x in answer.get("labels") or ([answer.get("label")] if answer.get("label") else [])]
                )
        elif norm_args["kind"] == "pick_item" and answer.get("type") == "auto":
            self._pick_escape_screens = {
                *(getattr(self, "_pick_escape_screens", None) or ()),
                frozenset(self._label_fold(o.get("label")) for o in norm_args["options"] if o.get("label")),
            }

        if isinstance(pick_apply_res, dict) and pick_apply_res.get("applied") and pick_apply_label:
            from artemis.agents.flash.pick_applier import opened_note, same_screen

            before_els = pick_apply_res.get("before")
            if not (pick_apply_res.get("screenshot_bytes") and pick_apply_res.get("ui_elements_text")):
                # Fallback when executor did not return a fresh observation (e.g. mocked executor in tests).
                if hasattr(self, "_refresh_live_state"):
                    try:
                        await self._refresh_live_state(state)
                    except Exception as e:  # pylint: disable=broad-exception-caught
                        logger.warning(f"Pick applier: re-observe after the tap failed: {e}")
            still_same = before_els is not None and same_screen(before_els, getattr(state, "indexed_elements", None))
            if still_same and not pick_apply_res.get("by_user"):
                tool_msg = (
                    f"User picked '{pick_apply_label}'. The system tapped [{pick_apply_res['target']}], "
                    "but the screen did not visibly change — tap its picture or card directly to open it."
                )
            else:
                self._pick_applied_this_turn = True
                tool_msg = opened_note(pick_apply_res)

        if norm_args["kind"] == "pick_item" and answer.get("type") == "custom" and matched_custom_pick is None:
            # the user named an item that was not on the card ("Món khác", an item further down the list): it is
            # their pick, so the unasked-item guard must let the tap on it through (run 2bb503e0 re-asked)
            from artemis.mcp.action_executor import _fold

            if typed_item:  # "show me more" is no pick (run a082a63b, L-246)
                chosen_set = getattr(self, "_chosen_pick_items", None)
                if not isinstance(chosen_set, set):
                    chosen_set = self._chosen_pick_items = set()
                chosen_set.add(_fold(self._strip_price_suffix(typed_item)).strip())
                if hasattr(self, "_remember_pick_answer"):
                    self._remember_pick_answer([typed_item])
                    self._pick_note_text = str(answer.get("text") or "").strip()

        if answer.get("type") not in (None, "", "manual") and hasattr(self, "_add_evidence"):
            from artemis.agents.flash.user_rules import ASKED_EVIDENCE

            self._add_evidence("_acted_evidence", [f"{ASKED_EVIDENCE} {norm_args['kind']}: {short_summary}"])

        self._last_answered_choice_summary = short_summary
        self._declined_choice = None
        if norm_args["kind"] == "form_options":
            self._note_form_asked(norm_args.get("options"))
            # names the card offered, kept past the next action: a later tap described by one of them
            # names an option, even when that option is not on screen (run a1c38791, L-178)
            from artemis.mcp.action_executor import _fold

            self._card_option_labels = {
                _fold(str(o.get("label") or "")).strip()
                for o in (norm_args.get("options") or [])
                if len(str(o.get("label") or "").strip()) >= 3
            }
        if (answer.get("type") == "custom" and matched_custom_pick is None
                and not answer.get("more") and not answer.get("back")):
            ledger_ = getattr(self.ctx, "transcript_ledger", None)
            label = ledger_.elapsed_label() if ledger_ is not None else ""
            if hasattr(self, "_classify_and_note_user_instruction"):
                await self._classify_and_note_user_instruction(str(answer.get("text") or ""), label)
            else:
                self._note_user_instruction(str(answer.get("text") or ""), label)
        if answer.get("type") == "custom" and not answer.get("release_loop") and matched_custom_pick is None:
            self._declined_choice = {
                "text": str(answer.get("text") or "").strip(),
                "options": [
                    {"id": str(o.get("id") or ""), "label": str(o.get("label") or "")}
                    for o in (norm_args.get("options") or [])
                    if o.get("label")
                ],
                "refused": False,
            }
        if norm_args["kind"] in ("pick_item", "form_options"):
            typed_pick = (
                # a name typed on a pick_item card is the pick (run 538f1b51: refused "user has not picked")
                norm_args["kind"] == "pick_item" and answer.get("type") == "custom" and bool(typed_item)
            )
            if answer.get("type") in ("custom", "manual") and matched_custom_pick is None and not typed_pick:
                self._open_choice_kind = norm_args["kind"]
                self._open_choice_rejections = 0
                # New items will appear: let the structural hint fire for them again.
                self._comparable_groups_hinted = set()
            else:
                self._open_choice_kind = None

        if norm_args["kind"] == "stuck" and answer.get("type") == "auto":
            labels = [str(o.get("label") or "") for o in norm_args["options"] if o.get("label")]
            self._controlled_try = True
            self._allowed_stuck_steps = labels
            self._try_budget = 2 * len(labels)

        if getattr(self, "_wf", None) is not None:
            self._wf.note_user_choice()
        recorded_step_id = self._record_user_choice_step(
            norm_args=norm_args,
            answer=answer,
            injected_summary=injected_summary,
            waited_s=waited_s,
            raw_text=raw_text,
            step_token_usage=step_token_usage,
            pre_screenshot_bytes=pre_screenshot_bytes,
            xml_list=xml_list,
            post_img_bytes=new_img_bytes,
            post_xml_list=new_xml_list,
            native_text=native_text,
        )
        turn.step_keys.append(str(recorded_step_id) if recorded_step_id else str(tc_id))
        turn.actions.append(("ask_user_choice", "success", injected_summary))

        rec = getattr(self, "_turn_rec", None)
        probe_summary = getattr(self, "_last_form_probe_summary", None)
        self._last_form_probe_summary = None
        if rec is not None:
            choice_entry = {
                "tool": "ask_user_choice",
                "args": turn_log.compact_args(norm_args),
                "status": "success",
                "msg": short_summary,
                "call": tc_id,
                "step": recorded_step_id,
            }
            if isinstance(probe_summary, dict) and probe_summary:
                choice_entry["form_probe"] = probe_summary
            if isinstance(apply_summary, dict) and apply_summary:
                choice_entry["form_apply"] = {
                    k: apply_summary[k]
                    for k in ("stop_reason", "applied_count", "total_count", "taps", "swipes", "elapsed_s")
                    if k in apply_summary
                }
            rec["actions"].append(choice_entry)

        messages.append(
            ToolMessage(
                tool_call_id=tc_id,
                name="ask_user_choice",
                content=tool_msg,
                status="success",
            )
        )
        for rem_tc in tool_calls[idx + 1:]:
            messages.append(
                ToolMessage(
                    tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                    name=rem_tc.get("name", "").split(":")[-1],
                    content="Action skipped: the turn ended to ask the user.",
                    status="error",
                )
            )
        self._turn_ended_by_user_choice = True
        return True, new_img_bytes, new_xml_list

    def _update_turn_choice_progress(
        self,
        *,
        turn: "_TurnRecord",
        before_bytes,
        before_xml: str | None,
        after_bytes,
        after_xml: str | None,
        pending_notices: list[str],
    ) -> None:
        """Update controlled-try budget and no-progress detector after a normal turn."""
        if not getattr(self, "user_choice_enabled", False):
            return

        _, ask_when_stuck = self._current_user_choice_mode()

        # 1. Controlled-try budget for stuck + auto (only device action turns consume budget)
        budget_exhausted_now = False
        if getattr(self, "_controlled_try", False) and turn.device_actions_called:
            self._try_budget = max(0, getattr(self, "_try_budget", 0) - 1)
            if self._try_budget == 0:
                allowed_n = 2 * len(getattr(self, "_allowed_stuck_steps", []))
                self._controlled_try = False
                self._allowed_stuck_steps = []
                budget_exhausted_now = True
                if ask_when_stuck:
                    pending_notices.append(
                        f"The {allowed_n} turns the user allowed for trying the listed steps are used up. "
                        "If you are not yet clearly on the way to the goal, do not tap anything else: "
                        "ask the user again (kind='stuck', list what you tried) or stop with report_task_status(failed)."
                    )
                else:
                    pending_notices.append(
                        f"The {allowed_n} turns the user allowed for trying the listed steps are used up. "
                        "If you are not yet clearly on the way to the goal, do not tap anything else: "
                        "stop with report_task_status(failed)."
                    )

        # 2. No-progress counter (only turns with interaction tools; ignore pure helper/wait turns)
        if not turn.interaction_tools:
            return

        screen_changed = False
        if not turn.had_no_effect and not turn.had_ineffective_tap and not turn.backtrack_called:
            if before_bytes and after_bytes and _pixels_changed(before_bytes, after_bytes):
                screen_changed = True
            elif (before_xml or "").strip() != (after_xml or "").strip():
                screen_changed = True

        if turn.backtrack_called or not screen_changed:
            self._no_progress_turns = getattr(self, "_no_progress_turns", 0) + 1
        else:
            self._no_progress_turns = 0

        threshold = int(getattr(self, "_stuck_after_no_progress_turns", 2) or 0)
        if threshold > 0 and self._no_progress_turns >= threshold and not budget_exhausted_now:
            if getattr(self, "_controlled_try", False):
                if ask_when_stuck:
                    pending_notices.append(
                        "The steps the user allowed did not help. Do not tap anything else: "
                        "ask the user again (kind='stuck', list what you tried) or stop with report_task_status(failed)."
                    )
                else:
                    pending_notices.append(
                        "The steps the user allowed did not help. Do not tap anything else: "
                        "stop with report_task_status(failed)."
                    )
            elif ask_when_stuck:
                pending_notices.append(
                    f"No progress for {self._no_progress_turns} turns. If you cannot tell what to do next, "
                    "ask the user (kind='stuck') instead of trying random taps."
                )
            else:
                pending_notices.append(
                    f"No progress for {self._no_progress_turns} turns. If you cannot tell what to do next, "
                    "stop and report failed instead of trying random taps."
                )

    def _reject_completion_with_open_choice(
        self, args: dict, tc_id: str, tool_calls: list, idx: int, messages: list[BaseMessage]
    ) -> bool:
        """Refuse a 'completed' report while the user's pick is still open.

        The user answered a pick question without picking (e.g. "show me more");
        reporting completion then would skip their decision. Refused at most twice,
        so a model that truly cannot continue is never trapped.
        """
        if not getattr(self, "_open_choice_kind", None):
            return False
        if str(args.get("status", "")).lower() != "completed":
            return False
        if getattr(self, "_open_choice_rejections", 0) >= 2:
            return False
        self._open_choice_rejections = getattr(self, "_open_choice_rejections", 0) + 1
        messages.append(
            ToolMessage(
                tool_call_id=tc_id,
                name="report_task_status",
                content=(
                    "Completion not accepted: the user has not picked yet. They answered your "
                    "last question with an instruction instead of a choice, so the choice is "
                    "still theirs. Do what they asked, then call ask_user_choice again "
                    f"(kind='{self._open_choice_kind}') with the options you can see now. "
                    "Do not pick for them."
                ),
                status="error",
            )
        )
        for rem_tc in tool_calls[idx + 1:]:
            messages.append(
                ToolMessage(
                    tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                    name=rem_tc.get("name", "").split(":")[-1],
                    content="Action skipped: the completion report was refused.",
                    status="error",
                )
            )
        return True

    def _add_comparable_items_hint(self, state: State, pending_notices: list[str]) -> None:
        """Nudge Flash to ask when several same-layout items are on screen.

        Structural only (no app or text rules). Fires once per item group, only
        while the user's "ask on choice" switch is on and no controlled try is
        running; small models follow a per-turn hint far better than the rule
        in the system prompt.
        """
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return
        ask_on_choice, _ = self._current_user_choice_mode()
        if not ask_on_choice:
            return
        elements = getattr(state, "indexed_elements", None)
        device = getattr(self.ctx, "device", None)
        dev_w = getattr(device, "device_width", None)
        dev_h = getattr(device, "device_height", None)
        form_groups = extract_form_groups(elements, width=dev_w, height=dev_h)
        multi, group_labels = find_selectable_group(
            elements,
            width=dev_w,
            height=dev_h,
        )
        if not group_labels and form_groups:
            group_labels = [
                str(o.get("label") or "")
                for g in form_groups
                for o in (g.get("options") or [])
                if o.get("label")
            ]
            multi = len(form_groups) > 1 or any(g.get("multi_select") for g in form_groups)
        if group_labels:
            key = frozenset(lbl.replace(" (selected)", "") for lbl in group_labels)
            title_key = frozenset(
                normalize_choice_label(str(g.get("title") or ""))
                for g in form_groups
                if str(g.get("title") or "").strip()
            )
            seen_groups = getattr(self, "_comparable_groups_hinted", set())
            already_hinted = any(
                (
                    isinstance(seen, tuple)
                    and seen[0] == title_key
                    and len(key & seen[1]) >= 2
                )
                if title_key
                else (
                    len(key & (seen[1] if isinstance(seen, tuple) else seen)) >= 2
                )
                for seen in seen_groups
            )
            if not already_hinted:
                seen_groups.add((title_key, key) if title_key else key)
                self._comparable_groups_hinted = seen_groups
                pending_notices.append(
                    selectable_group_notice(multi, group_labels, groups=form_groups)
                )
            return
        device = getattr(self.ctx, "device", None)
        texts = find_comparable_items(
            getattr(state, "indexed_elements", None),
            getattr(device, "device_width", None),
            getattr(device, "device_height", None),
        )
        if not texts:
            self._pending_comparable_pick = []
            return
        self._pending_comparable_pick = list(texts)
        self._note_seen_items(texts)
        if self._list_is_left_to_ai(texts):
            return  # the note would ask for the card the user just answered (L-343)
        group = frozenset(texts)
        hinted = getattr(self, "_comparable_groups_hinted", set())
        if any(len(group & (seen[1] if isinstance(seen, tuple) else seen)) >= 2 for seen in hinted):
            return
        hinted.add(group)
        self._comparable_groups_hinted = hinted
        pending_notices.append(comparable_items_notice(texts))

