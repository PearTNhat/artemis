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

"""Universal Multi-Model FlashRunner for Artemis.

Executes autonomous reactive mobile workflows across Google Gemini,
OpenAI GPT-4o/o3, Anthropic Claude 3.5/3.7, and OpenRouter endpoints.

Conversation shape (shared with the Pro operator, history redesign §3.2):
the prompt is built every turn from a session :class:`TranscriptLedger` —
a byte-stable system prefix, the committed earlier turns (append-only; old UI
lists stripped at depth 1, screenshots resolved to visual summaries at depth
K, long spans chunk-compressed), and a fresh tail carrying the current
observation under a ``# CURRENT OBSERVATION [T+mm:ss]`` header. Actions run
synchronously and their tool messages already carry the outcome; only a turn
whose action failed ends with an ``--- Action Execution Result (T+mm:ss) ---``
message (it carries the error). Every timestamp the model sees is a
session-relative offset — the same clock the video analyzer uses for the
session recording.

Per-turn notices on the tail (the reasoning reminder after a silent turn, the
no-tool-call nudge, the final-turn warning, the user-guidance wrapper) are
marked ephemeral: the ledger's scrub edge deletes them once the message leaves
the recent window, so they never reach the frozen history or a chunk capsule.
The verbatim body of a user instruction is the exception: it stays in the
active window until its turn is chunked, whose user lines then carry it on.
"""

import asyncio
import base64
import time
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any
import uuid

from jinja2 import Template
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from artemis.core.tool_declaration import ToolDeclaration
from artemis.agents.flash.history_context import (
    PrefixStabilityTracker,
    ScreenMemoryTracker,
    build_frozen_history_observation,
    compact_frozen_history_if_needed,
    compute_pixel_change_bbox,
    crop_changed_region_bytes,
    detect_situational_tail_hints,
    draw_missed_tap_ring,
    enrich_tool_outcome,
    estimate_message_tokens,
    extract_coordinate_tap_point,
    extract_screen_identity,
    measure_system_and_tools_tokens,
)
from artemis.agents.flash.summarizer import VisualStepSummarizer, build_focus_context
from artemis.agents.flash.loop_guard import LoopGuard
from artemis.agents.flash.workflow_hook import FlashWorkflowHook, WORKFLOW_AUTOPILOT_TOOL
from artemis.agents.flash.workflow_hook import resolve_mode as resolve_workflow_mode
from artemis.agents.flash.user_choice import (
    ASK_USER_CHOICE_TOOL,
    build_option_groups,
    choice_signature,
    comparable_items_notice,
    extract_form_groups,
    find_comparable_items,
    find_selectable_group,
    merge_form_options_across_screens,
    normalize_choice_label,
    selectable_group_notice,
    user_answer_summary,
    read_user_choice_mode,
    validate_ask_user_choice_args,
    wait_for_user_choice,
    write_user_choice_mode,
)
from artemis.agents.operator.prompts import REASONING_REMINDER, UserGuidance, render_user_guidance
from artemis.agents.flash.user_rules import (
    COMPLETION_CHECKS_PARAM,
    CONFIRM_KIND,
    CONFIRM_TAP_KIND,
    RULE_CHECK_ACTIONS,
    RULE_CHECK_PARAM,
    parse_completion_checks,
    parse_rule_check,
    verify_completion_checks,
    CONFIRM_OPTION_LABEL,
    UserRules,
    build_extract_prompt,
    parse_rules,
    render_rules_block,
    render_rules_for_user,
)
from artemis.agents.validator.tool_declarations import (
    ASK_EXPLORER_TOOL,
    CLICK_SEQUENCE_TOOL,
    LIST_NOTES_TOOL,
    READ_NOTE_TOOL,
    REPORT_TASK_STATUS_TOOL,
    VALIDATOR_TOOLS_DECLARATION,
    ToolExecutionResult,
    WAIT_FOR_SCREEN_CHANGE_TOOL,
    WAIT_FOR_TEXT_TOOL,
    WAIT_UNTIL_GONE_TOOL,
    capture_screenshot_and_parse_ui,
    prune_intermediate_screenshots,
)
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.config import (
    MemoryRuntimeConfig,
    MemoryTranscriptConfig,
    StepSummarizerConfig,
    load_agent_config,
)
from artemis.config.agent import (
    FlashHistoryConfig,
    FlashModelImageConfig,
    FlashProfileConfig,
    FlashUserChoiceConfig,
)
from artemis.config.llm import get_default_llm_config
from artemis.utils import turn_log
from artemis.context import ArtemisContext
from artemis.controllers.unified_controller import UnifiedMobileController
from artemis.data_engine.trace import trace
from artemis.graph.perception import _check_injected_instruction_file
from artemis.graph.state import State
from artemis.llm.structured import ParseFailure, parse_structured
from artemis.mcp.action_executor import McpActionExecutor
from artemis.mcp.action_types import is_device_offline_result
from artemis.mcp.screen_effect import NO_EFFECT_MARKER, action_had_no_effect
from artemis.mcp.observation import observe
from artemis.memory.transcript import PRO_UI_LIST_MARKER, TranscriptLedger, mark_ephemeral
from artemis.llm.reliability import FailureCategory, LLMPermanentError
from artemis.services.llm import (
    LLMResumedError,
    RobustChatModelWrapper,
    acomplete,
    get_google_llm,
    get_llm,
    invoke_llm_with_timeout_message,
    reobserve_on_resume,
)
from artemis.tools.history import history_tool_declarations
from artemis.tools.tool_wrapper import tool_result_messages
from artemis.utils.model_image import shrink_for_model
from artemis.utils.visualization import draw_som_marks
from artemis.utils.screen_diff import COMMITMENT_PATTERN


def _has_stale_screen_target(name: str, args: dict) -> bool:
    """Checks whether an action specifies coordinate/index targets that belong to an earlier screen."""
    if args.get("target_text"):
        return False

    # 1. Any point target (index or [x, y])
    target = args.get("target")
    if target is not None:
        return True
    if args.get("coordinates") is not None:
        return True

    # 2. click_sequence uses explicit coordinates from old screen
    if name == "click_sequence":
        return True

    # 3. focus_and_clear_text requires coordinates
    if name == "focus_and_clear_text":
        return True

    # 4. swipe with explicit start/end coordinates (direction-only swipe is safe)
    if name == "swipe":
        if args.get("start") is not None or args.get("end") is not None:
            return True

    return False


from artemis.utils.ai_io_logger import (
    log_ai_input,
    log_ai_output,
    log_android_output,
    log_diagnostic_event,
    log_session_start,
)
from artemis.utils.coordinates import (
    COORDINATE_SPACE_KEY,
    COORDINATE_SPACE_NORMALIZED,
    compute_smart_swipe_coordinates,
    parse_swipe_parameters,
)
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

# One completion probe per task: once a deferred report has shown the model the
# rest of the page, a second probe swipe rarely reveals anything new and costs a
# full extra turn (~10-15 s observed on a lichess game page).
_MAX_SCROLL_PROBES = 1
_SCROLL_CHANGE_MIN_DISTANCE = 6
_MORE_BELOW_NOTICE = (
    "Report not accepted yet: this page had more content below. The system scrolled down"
    " once and the screen changed, so part of the page was never reviewed. Look at the"
    " newly visible part (required choices, options, quantities, delivery, payment,"
    " promotions, notes, totals), keep scrolling to the end if needed, act on anything"
    " required, then report again with what you found and chose."
)

_RESUMED_NOTICE = (
    "--- Execution Resumed ---\n"
    "The task was paused (the AI provider failed) and has just been resumed. The"
    " device may have changed while it was paused: the app may have been closed or"
    " another screen opened. Judge the situation only from this fresh observation,"
    " not from the screen you saw before the pause. Your earlier history and"
    " progress still stand: if the app is no longer open, relaunch it and return to"
    " where you left off."
)

_NO_TOOL_CALL_NOTICE = (
    "You did not call any tools last turn. Please make progress by calling an"
    " action tool or 'report_task_status'."
)

_MAX_MALFORMED_REPLIES = 3
_MALFORMED_REPLY_NOTICE = (
    "[System] Your previous reply could not be parsed as a tool call (malformed JSON in"
    " the tool arguments). Reply again with exactly ONE valid tool call whose arguments"
    " are plain JSON."
)
#: Per-turn notice while a soft keyboard is open (L-084).
_KEYBOARD_OPEN_NOTICE = (
    "[Keyboard open: it hides the lower part of the screen. For the next step, use the "
    "app's own listed control if there is one. A target that is not in the list may be "
    "under the keyboard: close it with press_key BACK, then scroll. Never tap another "
    "element in its place.]"
)
_SCROLL_STREAK_NOTICE_AT = 3


def _scroll_streak_notice(count: int, edge: str | None) -> str:
    """Per-turn notice after several swipes in a row (L-084): the model judges the list."""
    at_edge = f", the {edge} edge is reached" if edge else ""
    return (
        f"[You have scrolled {count} times in a row{at_edge}. If what you are looking for "
        "has not appeared: at an edge it is not on this screen; if new items keep loading "
        "without getting closer, the list may be endless. Decide now whether to keep "
        "scrolling; otherwise ask the user (ask_user_choice, kind='stuck'). Never tap "
        "something else instead.]"
    )


_FINAL_TURN_WARNING = "[WARNING] This is your final turn; only 'report_task_status' is available."

_INTERACTION_TOOLS = frozenset(
    {"click", "click_sequence", "long_press", "swipe", "input_text", "press_key"}
)
_WAIT_ACTION_TOOLS = frozenset(
    {"wait_for_text", "wait_for_screen_change", "wait_until_gone", "wait_for_delay"}
)


@dataclass
class _TurnRecord:
    """What one reactive turn produced, for committing it into the ledger.

    ``step_keys`` are the DataEngine step ids recorded this turn (one per
    executed action; the tool_call_id stands in without a DataEngine) — the
    first keys the observation screenshot to its visual-transition summary,
    all of them feed the chunk ledger. ``actions`` collects the outcome of
    every device action so the turn's execution result can be rendered.
    """

    step_keys: list[str] = field(default_factory=list)
    actions: list[tuple[str, str, str]] = field(default_factory=list)
    interaction_tools: list[str] = field(default_factory=list)
    device_actions_called: bool = False
    backtrack_called: bool = False
    had_no_effect: bool = False
    had_ineffective_tap: bool = False
    last_recovered_screen_changed: bool = False

    def result(self) -> dict | None:
        """The turn's execution result in the validator-report shape.

        ``None`` unless an action failed: Flash executes synchronously and each
        action's tool message already carries its outcome, so a result message
        would only repeat it. A failure is worth its own message because it
        carries the error the turn ended on.
        """
        for name, status, text in self.actions:
            if status != "success":
                # Executor messages name the action themselves ("Error
                # executing click: ..."); prefix only the ones that don't.
                return {"status": "failed", "error": text if name in text else f"{name}: {text}"}
        return None


def _gemini_image_resolution(ctx: ArtemisContext) -> str | None:
    """'low' / 'medium' / 'high' when the operator node (the Flash model) is a
    Gemini model with ``media_resolution`` set; None otherwise."""
    try:
        llm_cfg = getattr(ctx, "llm_config", None) or get_default_llm_config()
        node = llm_cfg.get_agent("operator")
        level = getattr(node, "media_resolution", None)
        if level in ("low", "medium", "high") and str(getattr(node, "provider", "")) == "google":
            return level
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    return None



TEXT_ONLY_NOTE = (
    "--- No screenshot this turn (text mode): act from the element list. If the list is not "
    "enough (an unlabeled icon you cannot place, colors or a highlighted error, picture "
    "content, a control missing from the list), call look_at_screen to get the screenshot "
    "next turn. ---"
)

LOOK_AT_SCREEN_TOOL = ToolDeclaration(
    name="look_at_screen",
    description=(
        "Get the current screenshot in the next observation, when the element list alone "
        "is not enough to decide. Ends the turn; no device action."
    ),
    parameters={"type": "object", "properties": {}},
)


def _list_signature(xml_list: str | None) -> set[str]:
    """Element-list lines with indices and numbers removed."""
    if not xml_list or "Not available" in xml_list:
        return set()
    return {re.sub(r"\d+", "#", ln.strip()) for ln in xml_list.splitlines() if ln.strip()}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if (a or b) else 1.0


_action_had_no_effect = action_had_no_effect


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


class FlashRunner:
    """Reactive, ultra-fast agent execution loop supporting all VLM providers."""

    def __init__(self, ctx: ArtemisContext, goal: str, max_turns: int | None = None):
        self.ctx = ctx
        self.goal = goal
        try:
            # The SDK-built ``ctx.agent_config`` (AgentConfig) carries the per-task
            # Flash profile but not the global sections (``memory`` …), so only its
            # ``flash`` section overrides the jsonc config; everything else keeps
            # coming from ``load_agent_config()``.
            cfg = load_agent_config()
            ctx_flash = getattr(getattr(self.ctx, "agent_config", None), "flash", None)
            if isinstance(ctx_flash, FlashProfileConfig):
                cfg = cfg.model_copy(update={"flash": ctx_flash})
            self.max_turns = max_turns if max_turns is not None else cfg.flash.max_turns
            self.max_silent_turns = getattr(cfg.flash, "max_silent_turns", 5)
            self.fast_burst = getattr(cfg.flash, "fast_burst", False)
            self.step_summarizer_cfg = cfg.flash.step_summarizer
            self.history_cfg = getattr(cfg.flash, "history", FlashHistoryConfig())
            self.history_mode = str(getattr(self.history_cfg, "mode", "scrub"))
            self.history_budget_tokens = int(getattr(self.history_cfg, "budget_tokens", 8000))
            self.model_image_cfg = getattr(cfg.flash, "model_image", FlashModelImageConfig())
            self.compact_list = getattr(cfg.flash, "element_list", "full") == "compact"
            self.final_summary_wait_s = float(getattr(cfg.flash, "final_summary_wait_s", 3.0))
            self.media_resolution = _gemini_image_resolution(ctx)
            self.memory_runtime_cfg = cfg.memory.runtime
            self.transcript_cfg = cfg.memory.transcript
            self.chunking_cfg = cfg.memory.chunking
            uc_cfg = getattr(cfg.flash, "user_choice", FlashUserChoiceConfig())
            self.user_choice_enabled = bool(getattr(uc_cfg, "enabled", True))
            self._default_ask_on_choice = bool(getattr(uc_cfg, "ask_on_choice", True))
            self._default_ask_when_stuck = bool(getattr(uc_cfg, "ask_when_stuck", True))
            self._user_choice_max_options = int(getattr(uc_cfg, "max_options", 8))
            self._user_choice_max_form_options = int(getattr(uc_cfg, "max_form_options", 60))
            self._stuck_after_no_progress_turns = int(
                getattr(uc_cfg, "stuck_after_no_progress_turns", 2)
            )
            self.user_rules_enabled = bool(getattr(uc_cfg, "extract_rules", True))
            self.confirm_user_rules = bool(getattr(uc_cfg, "confirm_rules", True))
            wf_cfg = getattr(cfg.flash, "workflow", None)
        except Exception:
            wf_cfg = None
            self.max_turns = max_turns if max_turns is not None else 0
            self.max_silent_turns = 5
            self.fast_burst = False
            self.step_summarizer_cfg = StepSummarizerConfig()
            self.history_cfg = FlashHistoryConfig()
            self.history_mode = self.history_cfg.mode
            self.history_budget_tokens = 8000
            self.model_image_cfg = FlashModelImageConfig()
            self.compact_list = False
            self.final_summary_wait_s = 3.0
            self.media_resolution = None
            self.memory_runtime_cfg = MemoryRuntimeConfig()
            self.transcript_cfg = MemoryTranscriptConfig()
            self.chunking_cfg = None
            self.user_choice_enabled = True
            self._default_ask_on_choice = True
            self._default_ask_when_stuck = True
            self._user_choice_max_options = 8
            self._user_choice_max_form_options = 60
            self._stuck_after_no_progress_turns = 2
            self.user_rules_enabled = True
            self.confirm_user_rules = True

        if isinstance(getattr(self.ctx, "user_choice_enabled", None), bool):
            self.user_choice_enabled = bool(self.ctx.user_choice_enabled)
        if isinstance(getattr(self.ctx, "ask_on_choice", None), bool):
            self._default_ask_on_choice = bool(self.ctx.ask_on_choice)
        if isinstance(getattr(self.ctx, "ask_when_stuck", None), bool):
            self._default_ask_when_stuck = bool(self.ctx.ask_when_stuck)
        self._user_choice_poll_interval_s = 0.5
        #: The request's rules pinned to every turn (L-082); None until extracted.
        self.user_rules: UserRules | None = None
        self._reset_user_choice_state()
        # App workflow: record successful runs, replay verified steps (off by default).
        wf_mode, wf_dir, wf_max_steps = resolve_workflow_mode(wf_cfg, ctx=self.ctx)
        self._wf = FlashWorkflowHook(self, wf_mode, wf_dir, wf_max_steps)
        # Stops a run that keeps redoing the same action on the same screen.
        self._loop_guard = LoopGuard()

        # Observations made during this run (the runner's own and the executor's)
        # format the element list in the compact form; Pro never sets the flag.
        try:
            ctx.flash_compact_list = self.compact_list
        except (AttributeError, TypeError, ValueError):
            pass
        # 'on_demand': text-first turns, screenshot only when needed (see _send_image).
        self.image_on_demand = (
            getattr(getattr(self, "model_image_cfg", None), "send", "always") == "on_demand"
        )
        try:
            ctx.flash_relation_hints = self.image_on_demand and self.compact_list
        except (AttributeError, TypeError, ValueError):
            pass
        self.controller = UnifiedMobileController(ctx)
        # ``agent_name="flash"`` makes ask_explorer follow ``explorer.flash_mode``
        # (the Flash profile knob) instead of the Pro profile's tier.
        self.executor = McpActionExecutor(ctx, self.controller, agent_name="flash")
        self.executor.task_goal = goal
        self._typed_field_history: list[dict[str, str]] = []
        self._reminded_missing_literals: bool = False
        self._prefix_tracker = PrefixStabilityTracker()
        self._screen_memory = ScreenMemoryTracker()
        self._pending_history_obs: BaseMessage | None = None
        self._pending_missed_tap: list[int] | None = None
        self._pending_diff_crop: tuple[list[int], bytes] | None = None
        self._turn_prefix_check = None
        use_summarizer = self.step_summarizer_cfg.enabled and self.history_mode != "frozen"
        self.summarizer = (
            VisualStepSummarizer(
                ctx,
                model_name=self.step_summarizer_cfg.model,
                retry_limit=self.memory_runtime_cfg.retry_limit,
                max_concurrency=self.memory_runtime_cfg.max_concurrency,
                # flush() only runs once the task has ended (final report, or the
                # context shutting down): summaries then feed no later turn, so
                # the user is not kept waiting on them for long.
                flush_timeout_s=min(self.memory_runtime_cfg.flush_timeout_s, self.final_summary_wait_s),
            )
            if use_summarizer
            else None
        )
        # Publish the service on the composition root (ctx.step_memory) so
        # any co-resident consumer shares this run's summary runtime.
        if self.summarizer is not None and getattr(ctx, "step_memory", None) is None:
            try:
                ctx.step_memory = self.summarizer
            except (AttributeError, TypeError, ValueError):
                pass

    def _reset_user_choice_state(self) -> None:
        """Reset per-run human-in-the-loop choice tracking state."""
        self._clipped_tap_rows: list[dict[str, Any]] = []
        self._under_bar_refused: set[tuple] = set()
        self._last_answered_choice_key: tuple[str, frozenset[str]] | None = None
        #: Taps the user allowed / refused after the model was unsure (L-083).
        self._rule_tap_answers: dict[str, bool] = {}
        self._last_answered_choice_summary: str = ""
        self._acted_since_last_choice: bool = True
        self._controlled_try: bool = False
        self._allowed_stuck_steps: list[str] = []
        self._try_budget: int = 0
        self._no_progress_turns: int = 0
        self._turn_ended_by_user_choice: bool = False
        self._comparable_groups_hinted: set = set()
        self._pending_comparable_pick: list[str] = []
        self._comparable_pick_refused: set = set()
        self._chosen_pick_items: set[str] = set()
        self._offered_pick_options: list[dict[str, Any]] = []
        self._pending_form_selections: list[dict[str, Any]] = []
        self._form_selection_refused: set = set()
        #: The answered form (L-100): ordered groups with their options and the
        #: user's picks. Cleared with ``_pending_form_selections``.
        self._form_memory: dict[str, Any] | None = None
        #: Screen keys at each CTA refusal for never-seen picks (L-100 step 2).
        self._form_unseen_refusals: list[frozenset[str]] = []
        #: Comparable lists whose system pick card the user answered "AI chọn / bỏ qua".
        self._pick_escape_screens: set[frozenset[str]] = set()
        self._pick_escape_request: dict[str, Any] | None = None
        self._intermediate_stop_refused: set = set()
        # A pick question the user answered without picking ("show me more"):
        # the goal's choice is still open until a later question is answered.
        self._open_choice_kind: str | None = None
        self._open_choice_rejections: int = 0
        self._forbidden_tap_blocked: bool = False
        self._completion_mismatch_seen: bool = False
        self._completion_verified: bool | None = None
        self._completion_unverified_checks: list[str] = []

    @property
    def turn_limit(self) -> int | None:
        """The reactive turn cap, or ``None`` when the loop is unbounded."""
        try:
            limit = int(self.max_turns) if self.max_turns is not None else 0
        except (TypeError, ValueError):
            return None
        return limit if limit > 0 else None

    def _video_tools_enabled(self) -> bool:
        """Same gate the Pro graph applies before binding ``video_analyzer``."""
        setup = getattr(self.ctx, "execution_setup", None)
        return getattr(setup, "video_recording_tools_enabled", False) is True

    def _get_tools(self) -> list:
        # Flash has no tool that writes notes and its prompt never teaches
        # them, so the Validator set's note readers are left out here.
        tools = [
            t
            for t in VALIDATOR_TOOLS_DECLARATION
            if t is not READ_NOTE_TOOL and t is not LIST_NOTES_TOOL
        ]
        tools.insert(1, CLICK_SEQUENCE_TOOL)
        tools.append(WAIT_FOR_SCREEN_CHANGE_TOOL)
        tools.append(WAIT_FOR_TEXT_TOOL)
        tools.append(WAIT_UNTIL_GONE_TOOL)
        tools.append(ASK_EXPLORER_TOOL)
        # Helper tools shared with the Pro operator: the history tools are
        # declared from the very same args schemas the LangChain tools bind
        # (same availability gates: a DataEngine session, recall config).
        if getattr(getattr(self, "history_cfg", None), "include_recall_tools", True):
            tools.extend(history_tool_declarations(self.ctx))
        if self._video_tools_enabled():
            from artemis.tools.video_tool import VIDEO_ANALYZER_TOOL

            tools.append(VIDEO_ANALYZER_TOOL)
        if getattr(self, "image_on_demand", False):
            tools.append(LOOK_AT_SCREEN_TOOL)
        if getattr(self, "user_choice_enabled", False):
            tools.append(ASK_USER_CHOICE_TOOL)
        if getattr(getattr(self, "_wf", None), "mode", "off") == "replay":
            tools.append(WORKFLOW_AUTOPILOT_TOOL)
        tools.append(REPORT_TASK_STATUS_TOOL)
        # With an actuator installed, drop declarations for device actions the
        # backend does not implement (and append its extension tools); without
        # one, the full historical declaration set is kept.
        actuator = getattr(self.ctx, "actuator", None)
        if actuator is not None:
            from artemis.mcp.action_manifest import filter_declarations

            tools = filter_declarations(tools, actuator, "flash")
        if self._rule_check_armed():
            tools = [self._with_rule_check(t) if t.name in RULE_CHECK_ACTIONS else t for t in tools]
        if self._completion_checks_armed():
            tools = [
                self._with_completion_checks(t) if t.name == "report_task_status" else t
                for t in tools
            ]
        return tools

    def _completion_checks_armed(self) -> bool:
        """Completed reports must verify MUST DO values & units on screen (L-088)."""
        rules = getattr(self, "user_rules", None)
        return bool(rules is not None and getattr(rules, "must_do", None))

    @staticmethod
    def _with_completion_checks(decl: ToolDeclaration) -> ToolDeclaration:
        fn = decl.get("function", {})
        params = json.loads(json.dumps(fn.get("parameters") or {"type": "object", "properties": {}}))
        params.setdefault("properties", {})["checks"] = json.loads(
            json.dumps(COMPLETION_CHECKS_PARAM)
        )
        return ToolDeclaration(fn.get("name", ""), fn.get("description", ""), params)

    def _rule_check_armed(self) -> bool:
        """Taps must declare their effect against the user's rules (L-083)."""
        rules = getattr(self, "user_rules", None)
        executor = getattr(self, "executor", None)
        return bool(
            rules is not None
            and rules.must_not
            and getattr(executor, "forbid_commitment", None) is True
        )

    @staticmethod
    def _with_rule_check(decl: ToolDeclaration) -> ToolDeclaration:
        fn = decl.get("function", {})
        params = json.loads(json.dumps(fn.get("parameters") or {"type": "object", "properties": {}}))
        params.setdefault("properties", {})["rule_check"] = json.loads(json.dumps(RULE_CHECK_PARAM))
        required = list(params.get("required") or [])
        if "rule_check" not in required:
            required.append("rule_check")
        params["required"] = required
        return ToolDeclaration(fn.get("name", ""), fn.get("description", ""), params)

    def _prune_intermediate_screenshots(self, messages: list[BaseMessage]) -> None:
        """Prunes binary screenshot blocks from intermediate observation messages."""
        prune_intermediate_screenshots(messages)

    # ------------------------------------------------------------------
    # run() setup helpers
    # ------------------------------------------------------------------

    def _build_ledger(self) -> TranscriptLedger:
        """Builds the session transcript ledger with the shared Pro history policy.

        The ``T+mm:ss`` clock is anchored to the DataEngine session start so
        the observation headers, the chunk ledger lines and the video
        analyzer's action timeline share one origin. L2/L3 chunk compression
        needs DataEngine step records; without an engine the ledger runs
        scrub-edge-only.
        """
        engine = getattr(self.ctx, "data_engine", None)
        session_start = getattr(engine, "session_start_time", None) if engine else None
        cfg = self.transcript_cfg
        is_frozen = getattr(self, "history_mode", "scrub") == "frozen"
        ledger = TranscriptLedger(
            step_memory=None if is_frozen else self.summarizer,
            prune_history_xml=False if is_frozen else self.step_summarizer_cfg.prune_history_xml,
            image_scrub_depth=getattr(cfg, "image_scrub_depth", 3),
            pending_grace_steps=getattr(cfg, "pending_grace_steps", 3),
            xml_scrub_depth=getattr(cfg, "xml_scrub_depth", 1),
            image_scrub_depth_relaxed=getattr(cfg, "image_scrub_depth_relaxed", None),
            context_budget_tokens=getattr(cfg, "context_budget_tokens", None),
            start_ratio=getattr(cfg, "start_ratio", None),
            session_start=session_start if isinstance(session_start, (int, float)) else None,
            frozen_history=is_frozen,
        )
        if engine is not None and not is_frozen:
            try:
                from artemis.memory import HistoryChunkManager

                ledger.attach_chunker(
                    HistoryChunkManager(
                        engine=engine,
                        ctx=self.ctx,
                        chunking_config=self.chunking_cfg,
                        transcript_config=cfg,
                        goal=self.goal,
                    )
                )
            except Exception as e:
                logger.error(f"History chunk manager unavailable for FlashRunner: {e}")
        try:
            self.ctx.transcript_ledger = ledger
        except (AttributeError, TypeError, ValueError):
            pass
        return ledger

    #: The model of the current run; decides how screenshot tool results travel.
    _llm = None

    def _init_llm(self):
        """Initializes the Universal LLM via the Service Layer."""
        try:
            return get_llm(self.ctx, name="operator")
        except Exception as e:
            logger.warning(f"Failed to get operator LLM from config, using default: {e}")

            return RobustChatModelWrapper(get_google_llm(model_name="gemini-2.5-flash"), self.ctx)

    def _render_system_prompt(self, tools_declaration: list) -> str:
        """Renders the system prompt from the flash_runner.md template.

        Tool-teaching segments are gated on the available tool set so an absent
        tool leaves no trace in the prompt; until an actuator is wired in, the
        full manifest set reproduces the historical prompt.
        """
        prompt_path = Path(__file__).parent / "flash_runner.md"
        prompt_template = prompt_path.read_text(encoding="utf-8")
        available_tools = frozenset(t.name for t in tools_declaration)
        return Template(prompt_template).render(
            goal=self.goal,
            available_tools=available_tools,
            compact_list=getattr(self, "compact_list", False),
            has_user_rules=bool(render_rules_block(getattr(self, "user_rules", None))),
            has_rule_check=self._rule_check_armed(),
            has_completion_checks=self._completion_checks_armed(),
            history_mode=getattr(self, "history_mode", "scrub"),
            situational_hints_in_tail=bool(
                getattr(getattr(self, "history_cfg", None), "situational_hints_in_tail", False)
            ),
        )

    # ------------------------------------------------------------------
    # Per-turn helpers (observe / think)
    # ------------------------------------------------------------------

    async def _read_injected_instruction(
        self, offset_label: str | None = None
    ) -> tuple[str | None, UserGuidance | None]:
        """Consumes this turn's injected instruction: ``(instruction, guidance)``.

        ``instruction`` is the user's text verbatim — what the step record,
        the chunk ledger and the visual-transition lens receive (the same
        shape Pro stamps). ``guidance`` is the shared user-guidance pair
        (:func:`render_user_guidance`, the Pro rendering without a plan to
        edit): the ephemeral ``--- User Guidance ---`` wrapper and the
        persistent verbatim body, both riding on the observation tail.
        ``offset_label`` stamps the body with the session offset. Both are
        None when nothing was injected.
        """
        if not (self.ctx.data_engine and self.ctx.data_engine.base_dir):
            return None, None
        try:
            injected_payload = await asyncio.to_thread(
                _check_injected_instruction_file,
                str(self.ctx.data_engine.base_dir),
            )
        except (OSError, ValueError, AttributeError) as e:
            logger.warning(f"Failed to check injected instruction in FlashRunner: {e}")
            return None, None
        if not (injected_payload and injected_payload.get("instruction")):
            return None, None
        instruction = str(injected_payload["instruction"])
        guidance = render_user_guidance(
            instruction,
            release_loop=bool(injected_payload.get("release_loop")),
            has_plan=False,
            offset_label=offset_label,
        )
        return instruction, guidance

    def _build_tail(
        self,
        ledger: TranscriptLedger,
        turns: int,
        img_bytes,
        xml_list,
        *,
        injected: UserGuidance | None = None,
        notices: list[str] | None = None,
        is_final: bool = False,
        previous_turn_silent: bool = False,
        scrollable: bool | None = None,
        elements: list[dict] | None = None,
    ) -> HumanMessage:
        """Builds this turn's observation tail (Pro observation shape).

        Header, screenshot and UI list carry the same markers as the Pro
        operator's tail so the ledger's scrub edge treats both alike. The
        objective is stated once, in the system prompt; the tail never repeats
        it. Every per-turn notice (nudges, the user-guidance wrapper, the
        final-turn warning, the reasoning reminder after a silent turn) is
        marked ephemeral so it leaves the transcript with the recent window.
        The verbatim body of an injected instruction is the one exception: it
        is a regular block, so a standing instruction stays in the active
        window until the turn is chunked (the chunk's user lines carry it on).
        """
        # ``turns`` is kept for call-site symmetry: the tail has the same shape
        # on every turn.
        obs_header = f"# CURRENT OBSERVATION [{ledger.elapsed_label()}]"
        if scrollable is True:
            edge_fn = getattr(getattr(self, "executor", None), "scroll_edge_state", None)
            edge = edge_fn() if callable(edge_fn) else None
            if edge == "top":
                obs_header += "\n[Scroll: at TOP edge (scrolling up had no effect) — use direction='down' to see content below]"
            elif edge == "bottom":
                obs_header += "\n[Scroll: at BOTTOM edge (scrolling down had no effect) — use direction='up' to go back up]"
            else:
                obs_header += "\n[Scroll: scrollable container detected]"
        elif scrollable is False:
            # The tree alone never proves a screen is fixed: WebView, Flutter,
            # games and custom views often report no scroll container (L-085).
            # Only a swipe that changed nothing on this very screen does.
            edge_fn = getattr(getattr(self, "executor", None), "scroll_edge_state", None)
            edge = edge_fn() if callable(edge_fn) else None
            if edge in ("top", "bottom"):
                obs_header += (
                    f"\n[Scroll: a swipe on this screen changed nothing (at its {edge} edge, or it does"
                    " not scroll that way)]"
                )
            else:
                obs_header += (
                    "\n[Scroll: no scroll container reported — if what you need is not on screen,"
                    " one swipe tells whether this screen scrolls]"
                )
        progress_line = self._typed_progress_line(elements)
        if progress_line:
            obs_header += f"\n{progress_line}"

        blocks: list[dict] = [
            {"type": "text", "text": obs_header}
        ]
        if img_bytes and not self._send_image(turns, img_bytes, xml_list, bool(notices)):
            img_bytes = None
            blocks.append({"type": "text", "text": TEXT_ONLY_NOTE})
        missed_tap_pt = getattr(self, "_pending_missed_tap", None)
        diff_crop = getattr(self, "_pending_diff_crop", None)
        if img_bytes:
            # Only the model's copy gets SoM marks and shrinks; OCR, guards and traces keep the original.
            image_cfg = getattr(self, "model_image_cfg", None)
            max_side = getattr(image_cfg, "max_side", 0) if image_cfg is not None else 0
            jpeg_q = getattr(image_cfg, "jpeg_quality", 75) if image_cfg is not None else 75
            marks_mode = getattr(image_cfg, "marks", "unlabeled") if image_cfg is not None else "unlabeled"
            if marks_mode == "unlabeled" and elements:
                img_bytes = draw_som_marks(img_bytes, elements, max_side=max_side, jpeg_quality=jpeg_q)
            elif max_side:
                img_bytes = shrink_for_model(img_bytes, max_side, jpeg_q)
            if missed_tap_pt:
                img_bytes = draw_missed_tap_ring(img_bytes, missed_tap_pt)
            img_b64 = base64.b64encode(img_bytes).decode("utf-8")
            blocks.append({"type": "text", "text": "--- Current Screenshot ---"})
            blocks.append(self._image_block(img_b64))
        if xml_list:
            blocks.append({"type": "text", "text": f"{PRO_UI_LIST_MARKER}\n{xml_list}"})
        ephemeral: list[int] = []
        if diff_crop and isinstance(diff_crop, tuple) and len(diff_crop) == 2:
            crop_bbox, crop_bytes = diff_crop
            ephemeral.append(len(blocks))
            blocks.append(
                {"type": "text", "text": f"--- Previous Screenshot Crop {crop_bbox} (before action) ---"}
            )
            ephemeral.append(len(blocks))
            blocks.append(self._image_block(base64.b64encode(crop_bytes).decode("utf-8")))
        # (text, ephemeral) in tail order.
        per_turn: list[tuple[str, bool]] = [(text, True) for text in (notices or [])]
        if missed_tap_pt:
            per_turn.append(
                (f"Marked ○ at {missed_tap_pt} = where your last tap landed (no effect)", True)
            )
        ctx = getattr(self, "ctx", None)
        raw_obs = getattr(ctx, "last_raw_observation", None) if ctx is not None else None
        screen_mem = getattr(self, "_screen_memory", None)
        if screen_mem is not None:
            ex = getattr(self, "executor", None)
            screen_mem.sync_from_executor_ineffective_taps(
                getattr(ex, "_ineffective_taps", None),
                raw_obs=raw_obs,
                elements=elements,
                current_sig=getattr(ex, "_last_elements_signature", None),
            )
            mem_notice = screen_mem.format_tail_notice(raw_obs, elements)
            if mem_notice:
                per_turn.append((mem_notice, True))
        if any(isinstance(el, dict) and el.get("is_keyboard") for el in elements or ()):
            per_turn.append((_KEYBOARD_OPEN_NOTICE, True))
        streak = int(getattr(self, "_scroll_streak", 0) or 0)
        if streak >= _SCROLL_STREAK_NOTICE_AT:
            edge_fn = getattr(getattr(self, "executor", None), "scroll_edge_state", None)
            edge = edge_fn() if callable(edge_fn) else None
            per_turn.append((_scroll_streak_notice(streak, edge), True))
        form_reminder = self._form_choice_reminder(elements)
        if form_reminder:
            # L-100 step 3a: per-turn only, never in the system prompt or history.
            per_turn.append((form_reminder, True))
        if getattr(getattr(self, "history_cfg", None), "situational_hints_in_tail", False):
            for hint in detect_situational_tail_hints(elements, xml_list):
                per_turn.append((hint, True))
        if injected:
            # The wrapper is per-turn; the verbatim body right after it is a
            # regular block that stays until the turn is chunked.
            per_turn.append((injected.wrapper, True))
            per_turn.append((injected.body, False))
        rules_block = render_rules_block(getattr(self, "user_rules", None))
        if rules_block:
            # Re-sent on every turn next to the current screen, never compressed.
            per_turn.append((rules_block, True))
        if is_final:
            per_turn.append((_FINAL_TURN_WARNING, True))
        if previous_turn_silent:
            per_turn.append((REASONING_REMINDER, True))
        for text, is_ephemeral in per_turn:
            if is_ephemeral:
                ephemeral.append(len(blocks))
            blocks.append({"type": "text", "text": text})
        tail = HumanMessage(content=blocks)
        if ephemeral:
            mark_ephemeral(tail, ephemeral)
        if getattr(self, "history_mode", "scrub") == "frozen":
            screen_title, pkg_name = extract_screen_identity(raw_obs, elements)
            extra_hist: list[str] = []
            if injected and getattr(injected, "body", None):
                extra_hist.append(injected.body)
            for n_txt in notices or []:
                if "autopilot" in str(n_txt).casefold():
                    extra_hist.append(str(n_txt))
            self._pending_history_obs = build_frozen_history_observation(
                turns,
                ledger.elapsed_label(),
                screen_title,
                pkg_name,
                extra_lines=extra_hist or None,
            )
        else:
            self._pending_history_obs = None
        return tail

    def _send_image(self, turn: int, img_bytes: bytes, xml_list: str | None, has_notices: bool) -> bool:
        """'on_demand' mode: whether this turn's tail carries the screenshot.

        Always for 'always'. Otherwise the screenshot goes on the first turn, when
        asked for (look_at_screen, a deferred completion), after a notice (failed or
        no-effect action, timeout handover), when the pixels changed although the
        element list did not (an error highlight, toast or spinner only the image
        shows), and after ``text_max_consecutive`` text-only turns. A re-asked turn
        keeps its first decision.
        """
        if not getattr(self, "image_on_demand", False):
            self._text_only_turn = False
            return True
        decided = getattr(self, "_image_decision", None)
        if decided and decided[0] == turn:
            return decided[1]
        cfg = getattr(self, "model_image_cfg", None)
        sig = _list_signature(xml_list)
        prev_sig = getattr(self, "_prev_list_sig", None)
        prev_bytes = getattr(self, "_prev_obs_bytes", None)
        text_turns = getattr(self, "_text_turns", 0)
        reason = ""
        if prev_bytes is None:
            reason = "first"
        elif getattr(self, "_force_image", False):
            reason = "requested"
        elif has_notices:
            reason = "notice"
        elif text_turns >= getattr(cfg, "text_max_consecutive", 4):
            reason = "cap"
        elif prev_sig is not None and _jaccard(sig, prev_sig) >= 0.9 and _pixels_changed(prev_bytes, img_bytes):
            reason = "pixel-only change"
        send = bool(reason)
        self._force_image = False
        self._text_turns = 0 if send else text_turns + 1
        self._prev_list_sig = sig
        self._prev_obs_bytes = img_bytes
        self._text_only_turn = not send
        self._image_decision = (turn, send)
        logger.info(f"Flash on_demand: turn {turn} {'image (' + reason + ')' if send else 'text only'}")
        return send

    def _extract_response_text(self, response) -> str:
        """Extracts the natural-language thought text from the model response."""
        raw_text = response.content if isinstance(response.content, str) else ""
        if isinstance(response.content, list):
            raw_text = "".join(
                b.get("text", "") for b in response.content if isinstance(b, dict) and "text" in b
            )
        return raw_text

    def _extract_response_thinking(self, response) -> str:
        """Extracts the model's native thinking blocks (thought summaries), if any.

        Providers running with ``include_thoughts`` return them as ``thinking``
        content blocks next to the ``text`` blocks; they are recorded on the step
        as ``operator_native_thinking`` and never fed back as reply text.
        """
        if not isinstance(response.content, list):
            return ""
        parts = [
            str(b.get("thinking") or "")
            for b in response.content
            if isinstance(b, dict) and b.get("type") == "thinking"
        ]
        return "\n".join(p for p in parts if p.strip())

    def _token_usage_from_response(self, response) -> dict | None:
        """Extracts token usage metadata from the model response, if present."""
        step_token_usage = None
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            u = response.usage_metadata
            pr = u.get("input_tokens") or u.get("prompt_tokens") or 0
            co = u.get("output_tokens") or u.get("completion_tokens") or 0
            to = u.get("total_tokens") or (pr + co)
            if to > 0:
                step_token_usage = {
                    "prompt_tokens": int(pr),
                    "completion_tokens": int(co),
                    "total_tokens": int(to),
                }
        elif hasattr(response, "response_metadata") and isinstance(
            response.response_metadata, dict
        ):
            u = response.response_metadata.get("usage_metadata") or response.response_metadata.get(
                "token_usage"
            )
            if isinstance(u, dict):
                pr = (
                    u.get("input_tokens")
                    or u.get("prompt_tokens")
                    or u.get("prompt_token_count")
                    or 0
                )
                co = (
                    u.get("output_tokens")
                    or u.get("completion_tokens")
                    or u.get("candidates_token_count")
                    or 0
                )
                to = u.get("total_tokens") or u.get("total_token_count") or (pr + co)
                if to > 0:
                    step_token_usage = {
                        "prompt_tokens": int(pr),
                        "completion_tokens": int(co),
                        "total_tokens": int(to),
                    }
        return step_token_usage

    def _image_block(self, img_b64: str) -> dict:
        """The screenshot content block for the model.

        With a Gemini ``media_resolution`` configured on the operator node, the
        image goes out as a standard ``image`` block carrying a per-part
        resolution (langchain-google-genai ignores the model-level setting on
        Gemini 3; per part, 'low' cuts ~1080 image tokens to ~270). Otherwise the
        historical ``image_url`` data URL, which every provider understands.
        """
        level = getattr(self, "media_resolution", None)
        if level:
            return {
                "type": "image",
                "base64": img_b64,
                "mime_type": "image/jpeg",
                "media_resolution": f"MEDIA_RESOLUTION_{level.upper()}",
            }
        return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}}

    def _estimate_token_usage(self, messages: list[BaseMessage], raw_text: str) -> dict:
        """Approximates token usage from message sizes when metadata is absent."""
        calc_prompt_chars = 0
        calc_images = 0
        for msg in messages:
            c = getattr(msg, "content", "")
            if isinstance(c, str):
                calc_prompt_chars += len(c)
            elif isinstance(c, list):
                for block in c:
                    if isinstance(block, dict):
                        if block.get("type") in ("image_url", "image") or "image_url" in block:
                            calc_images += 1
                        else:
                            calc_prompt_chars += len(str(block.get("text", "")))
                    else:
                        calc_prompt_chars += len(str(block))
        prompt_tokens = (calc_prompt_chars // 4) + (calc_images * 258)
        completion_tokens = len(raw_text) // 4
        return {
            "prompt_tokens": max(1, prompt_tokens),
            "completion_tokens": max(1, completion_tokens),
            "total_tokens": max(1, prompt_tokens + completion_tokens),
        }

    def _resolve_token_usage(
        self, response, messages: list[BaseMessage], raw_text: str
    ) -> tuple[dict, bool]:
        """Token usage for the call and whether the provider measured it.

        Falls back to an estimate when the response carries no usage
        metadata; the flag lets the caller keep an estimate out of the
        ledger's chars-per-token calibration (an estimate is itself derived
        from character counts, so calibrating on it would be circular).
        """
        step_token_usage = self._token_usage_from_response(response)
        if step_token_usage and step_token_usage.get("total_tokens", 0) > 0:
            return step_token_usage, True
        return self._estimate_token_usage(messages, raw_text), False

    def _record_llm_trace(self, step_token_usage: dict, raw_text: str) -> None:
        """Records the llm_call trace for this turn in the DataEngine."""
        if self.ctx.data_engine:
            current_step_id = getattr(self.ctx.data_engine, "current_step_id", None)
            self.ctx.data_engine.record_trace(
                type="llm_call",
                name="FlashRunner",
                payload={"token_usage": step_token_usage, "response": raw_text},
                step_id=current_step_id,
                status="success",
            )

    def _resolve_tool_calls(self, response, raw_text: str) -> list:
        """Returns native tool calls, falling back to text parsing if absent."""
        tool_calls = response.tool_calls or []

        # Fallback text parsing if tool_calls not parsed natively
        if not tool_calls and "```json" in raw_text:
            parsed = parse_structured(raw_text)
            if isinstance(parsed, ParseFailure):
                logger.warning(
                    "FlashRunner response contained a JSON block that could"
                    f" not be parsed: {parsed.error}"
                )
            elif isinstance(parsed, dict) and "name" in parsed:
                tool_calls = [
                    {
                        "name": parsed["name"],
                        "args": parsed.get("args", {}),
                        "id": str(uuid.uuid4()),
                    }
                ]
        return tool_calls

    # ------------------------------------------------------------------
    # Per-tool-call helpers (act / record / report)
    # ------------------------------------------------------------------

    async def _finalize_task_report(
        self,
        name: str,
        args: dict,
        tc_id: str,
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        messages: list[BaseMessage],
        native_text: str | None = None,
    ) -> dict:
        """Records the final step, acknowledges the tool call, and flushes."""
        final_report = dict(args)
        comp_verified = getattr(self, "_completion_verified", None)
        unverified = list(getattr(self, "_completion_unverified_checks", None) or ())
        if comp_verified is not None:
            final_report["verified"] = bool(comp_verified)
            if unverified:
                final_report["unverified_checks"] = unverified
        if self.ctx.data_engine:
            try:
                if self.ctx.data_engine.current_step_id is None:
                    self.ctx.data_engine.allocate_step_id()
                extra_metadata: dict = {"token_usage": step_token_usage}
                if comp_verified is not None:
                    extra_metadata["verified"] = bool(comp_verified)
                    if unverified:
                        extra_metadata["unverified_checks"] = unverified
                timing = self._consume_turn_timing()
                if timing:
                    extra_metadata["timing"] = timing
                elif getattr(self, "_turn_timing", None) is not None:
                    extra_metadata["timing"] = {"shared_model_call": True}
                self.ctx.data_engine.record_step(
                    pre_screenshot_bytes=pre_screenshot_bytes,
                    ui_tree=xml_list,
                    action_taken={"action": "report_task_status", "args": args},
                    operator_raw_thinking=raw_text,
                    operator_native_thinking=native_text or None,
                    last_execution_result={"result": "Task completed with final report."},
                    extra_metadata=extra_metadata,
                )
            except Exception as step_err:
                logger.warning(f"Error recording final step in FlashRunner: {step_err}")
        messages.append(
            ToolMessage(
                tool_call_id=tc_id,
                name=name,
                content=json.dumps({"status": "acknowledged"}),
                status="success",
            )
        )
        await self._flush_history_jobs()
        return final_report

    async def _flush_history_jobs(self) -> None:
        """Ends the run's background summaries within ``final_summary_wait_s``.

        Step summaries and chunk capsules only compress history for later
        turns; once the task is over they feed nothing, so the user is not
        kept waiting on them (the context's own shutdown flush then finds
        nothing left to drain).
        """
        if self.summarizer:
            await self.summarizer.flush()
        ledger = getattr(self.ctx, "transcript_ledger", None)
        chunker = getattr(ledger, "chunker", None)
        if chunker is not None and callable(getattr(chunker, "flush", None)):
            try:
                await chunker.flush(timeout_seconds=getattr(self, "final_summary_wait_s", 3.0))
            except Exception as e:
                logger.debug(f"History chunk flush failed; skipped: {e}")

    def _rebase_screen_baseline(self, obs, screenshot_bytes) -> None:
        """Tells the executor about a screen captured outside it, so its
        screen-unchanged check (repeat-tap guard, post-tap recapture) compares
        against the screen the model will actually see next."""
        record = getattr(self.executor, "record_observation", None)
        if not callable(record):
            return
        try:
            record(obs.elements if obs.hierarchy_ok else None, screenshot_bytes)
        except Exception as err:
            logger.debug(f"Could not re-base the executor's screen baseline: {err}")

    def _raise_if_device_offline(self, *, obs: Any = None, exec_result: Any = None) -> None:
        """Fail fast when observation or execution reports that the device disconnected."""
        device_id = getattr(getattr(self.ctx, "device", None), "device_id", None) or "unknown"
        if obs is not None and is_device_offline_result(obs):
            raise DeviceOfflineError(device_id, None, message=getattr(obs, "message", None))
        meta = getattr(exec_result, "metadata", None)
        if isinstance(meta, dict) and meta.get("device_offline") is True:
            raise DeviceOfflineError(
                device_id, None, message=getattr(exec_result, "text_summary", None)
            )

    async def _capture_post_screenshot(
        self, exec_result, name: str, action_names, state: State | None = None
    ):
        """Returns the post-action screenshot, capturing a fallback if needed.

        When a device action produced no observation (a failed action, an
        unknown tool, ...) the screen is observed through the very same
        pipeline the executor's success path uses (:func:`observe`), so the
        next observation tail carries the indexed minimal UI list and
        ``state`` gets the same refreshed screenshot path and indexed
        elements. Nothing is captured for non-action tools.
        """
        post_img_bytes = exec_result.screenshot_bytes
        if post_img_bytes or name not in action_names:
            return post_img_bytes
        try:
            obs, screenshot_bytes = await observe(self.ctx, self.controller, settle_ms=0)
        except DeviceOfflineError:
            raise
        except Exception as shot_err:
            logger.warning(f"Failed to capture fallback screenshot in FlashRunner: {shot_err}")
            return post_img_bytes
        self._raise_if_device_offline(obs=obs)
        if not obs.ok:
            logger.warning(f"Failed to capture fallback screenshot in FlashRunner: {obs.message}")
            return post_img_bytes
        post_img_bytes = screenshot_bytes
        self._rebase_screen_baseline(obs, screenshot_bytes)
        if not exec_result.ui_elements_text:
            exec_result.ui_elements_text = obs.elements_text
        if not exec_result.screenshot_path and obs.screenshot_path:
            exec_result.screenshot_path = obs.screenshot_path
        if state is not None:
            if obs.hierarchy_ok:
                state.indexed_points = [el["center"] for el in obs.elements]
                state.indexed_elements = obs.elements
            if obs.screenshot_path:
                state.latest_screenshot = obs.screenshot_path
        return post_img_bytes

    def _extract_normalized_coordinates(self, name: str, args: dict, resolved=None):
        """Extracts and enriches coordinate metadata for the recorded action.

        ``resolved`` is the normalized point the executor sent a point action
        to; it is the coordinate of record when the model addressed an element
        by index (the arguments then carry no point at all).
        """
        norm_coords = None
        norm_start = None
        norm_end = None
        if name in ("click", "tap", "long_press", "input_text") and (
            isinstance(resolved, (list, tuple)) and len(resolved) == 2
        ):
            return [int(resolved[0]), int(resolved[1])], None, None
        if name == "swipe":
            kind, target_val, _ = parse_swipe_parameters(args)
            if kind == "coords" and isinstance(target_val, list) and len(target_val) == 4:
                norm_coords = target_val
                norm_start = target_val[:2]
                norm_end = target_val[2:]
            elif kind == "direction" and isinstance(target_val, str):
                g_lower = target_val.lower()
                if "up" in g_lower:
                    norm_coords = [600, 700, 600, 300]
                elif "down" in g_lower:
                    norm_coords = [600, 300, 600, 700]
                elif "left" in g_lower:
                    norm_coords = [750, 500, 250, 500]
                elif "right" in g_lower:
                    norm_coords = [250, 500, 750, 500]
                if norm_coords:
                    norm_start = norm_coords[:2]
                    norm_end = norm_coords[2:]
        elif name in ("click", "tap", "long_press", "input_text"):
            target = args.get("target") or args.get("coordinates")
            if isinstance(target, (list, tuple)) and len(target) == 2:
                norm_coords = list(target)
            elif isinstance(target, str):
                nums = re.findall(r"-?\d+(?:\.\d+)?", target)
                if len(nums) == 2:
                    norm_coords = [int(float(nums[0])), int(float(nums[1]))]
        return norm_coords, norm_start, norm_end

    def _build_action_record(self, name: str, args: dict, exec_result) -> dict:
        """The action as the step record and the visual lens see it.

        Flash records the model's own 0–1000 coordinates verbatim (an index
        target records the point the executor resolved it to); the explicit
        space marker keeps every later normalization pass (agent-friendly
        steps, MCP inspector) a no-op on this record. The tool arguments ride
        along under ``args``, and the target semantics the executor validated
        (observed element fields for an index, the model's own
        ``target_description`` for a point) land top level in the shape Pro
        records.
        """
        metadata = getattr(exec_result, "metadata", None) or {}
        resolved = metadata.get("target_coordinates")
        norm_coords, norm_start, norm_end = self._extract_normalized_coordinates(
            name, args, resolved=resolved
        )
        given = args.get("target") or args.get("coordinates") or args.get("sequence")
        if isinstance(given, (int, float)) and not isinstance(given, bool):
            given = None  # An element index is not a coordinate.
        action_dict = {
            "action": name,
            "coordinates": given or norm_coords,
            COORDINATE_SPACE_KEY: COORDINATE_SPACE_NORMALIZED,
            "args": args,
        }
        if norm_coords:
            action_dict["normalized_coordinates"] = norm_coords
        if norm_start and norm_end:
            action_dict["normalized_start_coordinates"] = norm_start
            action_dict["normalized_end_coordinates"] = norm_end
        resolved_seq = metadata.get("target_sequence")
        if name == "click_sequence" and isinstance(resolved_seq, list) and resolved_seq:
            norm_seq = [
                [int(p[0]), int(p[1])]
                for p in resolved_seq
                if isinstance(p, (list, tuple)) and len(p) >= 2
            ]
            if norm_seq:
                action_dict["coordinates"] = norm_seq
                action_dict["normalized_sequence"] = norm_seq
        action_dict.update(metadata.get("target_semantics") or {})
        return action_dict

    def _record_action_step(
        self,
        name: str,
        args: dict,
        exec_result,
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        post_img_bytes,
        injected: str | None = None,
        native_text: str | None = None,
        action_dict: dict | None = None,
    ):
        """Records telemetry / step in DataEngine; returns the step id or None."""
        recorded_step_id = None
        try:
            if self.ctx.data_engine.current_step_id is None:
                self.ctx.data_engine.allocate_step_id()

            if action_dict is None:
                action_dict = self._build_action_record(name, args, exec_result)

            succeeded = exec_result.status == "success"
            last_execution_result = {
                "status": "dispatched" if succeeded else "failed",
                "result": exec_result.text_summary,
            }
            if not succeeded:
                last_execution_result["error"] = exec_result.text_summary

            extra_metadata: dict = {"token_usage": step_token_usage}
            timing = self._step_timing(exec_result)
            if timing:
                extra_metadata["timing"] = timing
            if injected:
                # Stamped verbatim on the step it reached: the chunk ledger
                # keeps it as a never-evicted line at every compression level.
                extra_metadata["injected_instruction"] = injected
            wf_hook = getattr(self, "_wf", None)
            if wf_hook is not None and getattr(wf_hook, "_in_autopilot", False):
                extra_metadata["workflow_autopilot"] = True
                extra_metadata["workflow_mode"] = wf_hook.mode
                if getattr(wf_hook, "workflow", None) is not None:
                    extra_metadata["workflow_id"] = wf_hook.workflow.workflow_id

            recorded_step_id = self.ctx.data_engine.record_step(
                pre_screenshot_bytes=pre_screenshot_bytes,
                post_screenshot_bytes=post_img_bytes,
                ui_tree=(exec_result.ui_elements_text or xml_list),
                action_taken=action_dict,
                operator_raw_thinking=raw_text,
                operator_native_thinking=native_text or None,
                last_execution_result=last_execution_result,
                extra_metadata=extra_metadata,
            )
            self._notify_history_chunker(recorded_step_id)
        except Exception as step_err:
            logger.warning(f"Error recording step in FlashRunner: {step_err}")
        return recorded_step_id

    def _notify_history_chunker(self, step_id) -> None:
        """Stamps the recorded step for the chunk manager (single segment, no plan)."""
        ledger = getattr(self.ctx, "transcript_ledger", None)
        chunker = getattr(ledger, "chunker", None) if ledger is not None else None
        if chunker is None or step_id is None:
            return
        try:
            chunker.on_step_stamped(str(step_id), None)
        except Exception as e:
            logger.warning(f"History chunker step stamp failed: {e}")

    async def _execute_and_record_action(
        self,
        name: str,
        args: dict,
        tc_id: str,
        state: State,
        messages: list[BaseMessage],
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        action_sequence: int,
        turn: _TurnRecord,
        injected: str | None = None,
        native_text: str | None = None,
        index_elements: list[dict] | None = None,
        skip_observe: bool = False,
        verify_live_target: bool = False,
    ):
        """Executes one tool call, records it, and updates loop state.

        The tool message carries the outcome text only; the post-action
        screenshot and UI list become the next turn's observation tail.
        ``index_elements`` is the turn's element snapshot index targets
        resolve against (see :meth:`_process_tool_calls`); ``None`` resolves
        against the state's current list. Returns the (possibly updated)
        pre_screenshot_bytes, xml_list, and action_sequence for the next
        iteration.
        """
        # Dynamic dispatch set: manifest device actions plus any backend
        # extension tools, so extension steps are recorded like actions.
        action_names = self.executor.action_tool_names
        wf_hook = getattr(self, "_wf", None)
        wf_pre = wf_hook.snapshot() if wf_hook is not None and wf_hook.enabled else None
        loop_guard = getattr(self, "_loop_guard", None)
        if wf_hook is not None and getattr(wf_hook, "_in_autopilot", False):
            loop_guard = None  # the autopilot only moves forward on its own
        loop_pre = getattr(self.ctx, "last_raw_observation", None) if loop_guard is not None else None
        self._last_guard_event: dict[str, Any] | None = None
        pre_raw_obs = getattr(self.ctx, "last_raw_observation", None)
        raw_pre_idx = (
            index_elements
            if isinstance(index_elements, list)
            else getattr(state, "indexed_elements", None)
        )
        pre_elements_snapshot = list(raw_pre_idx) if isinstance(raw_pre_idx, list) else []
        pre_screen = extract_screen_identity(pre_raw_obs, pre_elements_snapshot)
        shot_before_action = pre_screenshot_bytes
        try:
            if isinstance(args, dict) and "rule_check" in args:
                args = dict(args)
                rule_check_raw = args.pop("rule_check")
            else:
                rule_check_raw = None
            declined_guard_name = ""
            declined_note = await self._rule_check_tap(name, args, rule_check_raw, state)
            if declined_note:
                declined_guard_name = "rule_check_tap"
            if not declined_note:
                declined_note = self._mis_aimed_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "mis_aimed_tap"
            if not declined_note:
                declined_note = self._clipped_bottom_retap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "clipped_bottom_retap"
            if not declined_note:
                declined_note = self._declined_option_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "declined_option_tap"
            if not declined_note:
                self._pick_escape_request = None
                declined_note = self._unasked_comparable_item_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "unasked_comparable_item"
                    if getattr(self, "_pick_escape_request", None):
                        declined_note = await self._open_pick_escape_card(state)
            if not declined_note:
                declined_note = self._check_pending_form_selections_guard(
                    name, args, state, index_elements=index_elements, context="cta"
                )
                if declined_note:
                    declined_guard_name = "pending_form_selections"
            if declined_note:
                guard_info = getattr(self, "_last_guard_event", None)
                if not isinstance(guard_info, dict) or not guard_info:
                    guard_info = {
                        "guard": declined_guard_name or "local_guard",
                        "target": args.get("target") if isinstance(args, dict) else None,
                        "target_desc": args.get("target_description") if isinstance(args, dict) else None,
                    }
                sdir, sid = self._diagnostic_log_target()
                log_diagnostic_event(
                    f"Guard blocked {name} ({guard_info.get('guard')})",
                    [f"{k}={v!r}" for k, v in guard_info.items() if v is not None],
                    session_dir=sdir,
                    session_id=sid,
                )
                # A local refusal (L-081/L-083/L-084): the same result type the
                # executor returns, so the note reaches the model verbatim.
                exec_result = ToolExecutionResult(
                    tool_call_id=str(tc_id),
                    tool_name=name,
                    status="error",
                    text_summary=declined_note,
                    metadata={"guard": guard_info},
                )
            else:
                exec_result = await self.executor.execute(
                    name, args, tc_id, state, index_elements=index_elements, skip_observe=skip_observe,
                    verify_live_target=verify_live_target,
                )
            if name == "input_text" and getattr(exec_result, "status", "") == "success":
                self._record_typed_field_entry(
                    args,
                    index_elements=index_elements,
                    state=state,
                    pre_raw=loop_pre or pre_raw_obs,
                    exec_result=exec_result,
                )
            if name == "swipe":
                self._scroll_streak = int(getattr(self, "_scroll_streak", 0) or 0) + 1
            elif name in action_names:
                self._scroll_streak = 0
            turn.last_recovered_screen_changed = bool(
                (getattr(exec_result, "metadata", None) or {}).get("recovered_screen_changed")
            )
            self._raise_if_device_offline(exec_result=exec_result)

            post_img_bytes = None
            if not skip_observe:
                post_img_bytes = await self._capture_post_screenshot(
                    exec_result, name, action_names, state
                )

            # One record shape for the DataEngine step and the visual lens.
            action_dict = (
                self._build_action_record(name, args, exec_result) if name in action_names else None
            )
            if action_dict is not None and wf_hook is not None and getattr(wf_hook, "_in_autopilot", False):
                action_dict["autopilot"] = True
                if getattr(wf_hook, "workflow", None) is not None:
                    action_dict["workflow_id"] = wf_hook.workflow.workflow_id
            if wf_hook is not None and wf_hook.enabled and name in action_names:
                rec_pre = (getattr(exec_result, "metadata", None) or {}).get("recovered_pre_observation")
                if isinstance(rec_pre, dict) and rec_pre.get("elements"):
                    from artemis.workflow.recorder import RawScreen

                    wf_pre = RawScreen(
                        rec_pre.get("elements"),
                        rec_pre.get("width"),
                        rec_pre.get("height"),
                        rec_pre.get("seq"),
                    )
                wf_hook.after_action(name, args, action_dict, exec_result, wf_pre)
            if loop_guard is not None and name in action_names:
                loop_guard.note(
                    name,
                    args,
                    loop_pre,
                    (getattr(exec_result, "metadata", None) or {}).get("target_coordinates"),
                )

            # Record telemetry / step in DataEngine
            recorded_step_id = None
            if self.ctx.data_engine and name in action_names:
                recorded_step_id = self._record_action_step(
                    name,
                    args,
                    exec_result,
                    raw_text,
                    step_token_usage,
                    pre_screenshot_bytes,
                    xml_list,
                    post_img_bytes,
                    injected=injected,
                    native_text=native_text,
                    action_dict=action_dict,
                )

            rec = getattr(self, "_turn_rec", None)
            if rec is not None:
                rec["actions"].append(turn_log.action_entry(name, args, exec_result))

            if name in action_names:
                turn.step_keys.append(str(recorded_step_id) if recorded_step_id else str(tc_id))
                turn.actions.append((name, exec_result.status, exec_result.text_summary))
                if name not in _WAIT_ACTION_TOOLS:
                    turn.device_actions_called = True
                if name in _INTERACTION_TOOLS:
                    turn.interaction_tools.append(name)
                if name == "press_key" and str(args.get("key") or "").strip().upper() == "BACK":
                    turn.backtrack_called = True
                summary_text = exec_result.text_summary or ""
                meta = getattr(exec_result, "metadata", None) or {}
                if _action_had_no_effect(summary_text, meta):
                    turn.had_no_effect = True
                if meta.get("commitment_blocked") or (
                    "commitment_blocked" not in meta and "commitment block:" in summary_text.lower()
                ):
                    self._forbidden_tap_blocked = True
                if "ineffective_tap" in meta:
                    if meta.get("ineffective_tap"):
                        turn.had_ineffective_tap = True
                elif (
                    "ineffective" in summary_text.lower()
                    or "repeated" in summary_text.lower()
                ):
                    turn.had_ineffective_tap = True
                if exec_result.status == "success" and name not in _WAIT_ACTION_TOOLS:
                    self._acted_since_last_choice = True
                    self._repeat_choice_rejects = 0
                    self._declined_choice = None
                    if name != "swipe":
                        # "Show me more" means scrolling the SAME list. Any tap, typing,
                        # key or app action may lead to another list: the items offered
                        # before must not be merged into the next pick_item card.
                        self._offered_pick_options = []

            # ⚡ Non-blocking dispatch of objective visual transition summarizer
            if self.summarizer and name in action_names:
                action_sequence += 1
                self.summarizer.dispatch(
                    step_number=action_sequence,
                    action_name=name,
                    # The recorded action minus its verb: the same shape the Pro
                    # summarizer hands the lens, so the phrase renders alike.
                    action_args={k: v for k, v in action_dict.items() if k != "action"},
                    pre_img_bytes=pre_screenshot_bytes,
                    post_img_bytes=post_img_bytes,
                    exec_outcome=exec_result.text_summary,
                    action_key=str(tc_id),
                    data_engine_step_id=recorded_step_id,
                    # The model's own reasoning for this turn steers the lens's
                    # attention; the target it named rides on ``args``.
                    focus=build_focus_context(
                        intent=raw_text,
                        goal=self.goal,
                        injected_instruction=injected,
                    ),
                )

            if post_img_bytes:
                pre_screenshot_bytes = post_img_bytes
            if exec_result.ui_elements_text:
                xml_list = exec_result.ui_elements_text

            # Helper tools may return multimodal blocks (a step screenshot);
            # device actions always report text — their post screenshot is the
            # next observation tail, never a tool-message image. The image
            # carrier follows the model's provider (tool_result_messages).
            raw_blocks = exec_result.raw_result if name not in action_names else None
            if name == "get_step_screenshot" and isinstance(raw_blocks, list):
                raw_blocks = [
                    (
                        {**b, "text": b["text"].replace("--- Current Screenshot ---", "--- Historical Step Screenshot ---")}
                        if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
                        else b
                    )
                    for b in raw_blocks
                ]
            content = (
                raw_blocks
                if isinstance(raw_blocks, list) and raw_blocks
                else exec_result.text_summary or f"Action '{name}' dispatched."
            )
            post_raw_obs = getattr(self.ctx, "last_raw_observation", None)
            raw_post_idx = getattr(state, "indexed_elements", None)
            post_elements_snapshot = list(raw_post_idx) if isinstance(raw_post_idx, list) else None
            meta = getattr(exec_result, "metadata", None) or {}
            if name in action_names and isinstance(content, str):
                post_screen = extract_screen_identity(post_raw_obs, post_elements_snapshot)
                content = enrich_tool_outcome(
                    name,
                    args,
                    content,
                    target_semantics=meta.get("target_semantics"),
                    elements_before=pre_elements_snapshot,
                    elements_after=post_elements_snapshot,
                    pre_screen=pre_screen,
                    post_screen=post_screen,
                    status=exec_result.status,
                )
                overlay_note = self._post_tap_overlay_dismiss_note(
                    name, args, pre_elements_snapshot, post_elements_snapshot, exec_result, state
                )
                if overlay_note:
                    content = f"{content} {overlay_note}"
                form_sel_note = self._update_form_selection_evidence(
                    pre_elements_snapshot, post_elements_snapshot, name, args, exec_result, state
                )
                self._track_clipped_bottom_tap(
                    name, exec_result, meta, pre_elements_snapshot, post_elements_snapshot, state
                )
                if form_sel_note:
                    content = f"{content} {form_sel_note}"
            visual_hints_on = bool(
                getattr(getattr(self, "history_cfg", None), "visual_hints_enabled", False)
            )
            no_effect_flag = bool(
                _action_had_no_effect(exec_result.text_summary, meta)
            )
            if visual_hints_on and name in action_names:
                coord_pt = extract_coordinate_tap_point(name, args) if no_effect_flag else None
                if coord_pt is None and no_effect_flag and name in ("click", "long_press"):
                    # Index taps too: the ring shows the model WHERE the tap landed,
                    # so it can see a bar or sheet drawn over that spot.
                    coord_pt = self._norm_point(meta.get("target_coordinates"))
                if coord_pt is not None:
                    self._pending_missed_tap = coord_pt
                else:
                    self._pending_missed_tap = None
                self._pending_diff_crop = None
                if (
                    exec_result.status == "success"
                    and isinstance(content, str)
                    and shot_before_action
                    and post_img_bytes
                    and pre_elements_snapshot
                    and post_elements_snapshot
                ):
                    def _el_key(el_list):
                        return [
                            (
                                str(e.get("text") or ""),
                                str(e.get("content-desc") or ""),
                                tuple(e.get("bounds") or ()) if isinstance(e.get("bounds"), (list, tuple)) else str(e.get("bounds") or ""),
                                e.get("checked"),
                                e.get("selected"),
                                e.get("enabled"),
                            )
                            for e in el_list
                            if isinstance(e, dict)
                        ]

                    xml_unchanged = _el_key(pre_elements_snapshot) == _el_key(post_elements_snapshot)
                    if xml_unchanged and pre_screen == post_screen:
                        diff_res = compute_pixel_change_bbox(
                            shot_before_action, post_img_bytes, post_elements_snapshot
                        )
                        if diff_res is not None:
                            bbox_norm, area_ratio = diff_res
                            content = f"{content} (pixels changed in {bbox_norm}; element list unchanged)"
                            max_area = float(
                                getattr(
                                    getattr(self, "history_cfg", None),
                                    "visual_hint_max_area_ratio",
                                    0.15,
                                )
                            )
                            if area_ratio <= max_area:
                                img_cfg = getattr(self, "model_image_cfg", None)
                                m_side = int(getattr(img_cfg, "max_side", 0) or 0) if img_cfg is not None else 0
                                m_qual = int(getattr(img_cfg, "jpeg_quality", 80) or 80) if img_cfg is not None else 80
                                crop_bytes = crop_changed_region_bytes(
                                    shot_before_action,
                                    bbox_norm,
                                    max_side=m_side,
                                    jpeg_quality=m_qual,
                                )
                                if crop_bytes:
                                    self._pending_diff_crop = (bbox_norm, crop_bytes)
            screen_mem = getattr(self, "_screen_memory", None)
            if screen_mem is not None and name in action_names:
                screen_mem.note_action_outcome(
                    name,
                    args,
                    pre_raw=pre_raw_obs,
                    post_raw=post_raw_obs,
                    pre_elements=pre_elements_snapshot,
                    post_elements=post_elements_snapshot,
                    target_semantics=meta.get("target_semantics"),
                    no_effect=_action_had_no_effect(exec_result.text_summary, meta),
                    ineffective_tap=bool(meta.get("ineffective_tap")),
                )
            messages.extend(
                tool_result_messages(
                    tc_id, content, name=name, status=exec_result.status, llm=self._llm
                )
            )

        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.error(f"Error executing tool {name}: {e}")
            if loop_guard is not None and name in action_names:
                loop_guard.note(name, args, loop_pre)
            rec = getattr(self, "_turn_rec", None)
            if rec is not None:
                rec["actions"].append(
                    {"tool": name, "args": turn_log.compact_args(args), "status": "error", "msg": str(e)[:160]}
                )
            if name in action_names:
                turn.step_keys.append(str(tc_id))
                turn.actions.append((name, "error", f"Error executing tool {name}: {e}"))
            messages.append(
                ToolMessage(
                    tool_call_id=tc_id,
                    name=name,
                    content=f"Error executing tool {name}: {e}",
                    status="error",
                )
            )
        return pre_screenshot_bytes, xml_list, action_sequence

    async def _invoke_model(self, llm, current_tools: list, messages: list[BaseMessage]):
        """Binds the active tools and invokes the model through the LLM gateway."""
        # Bind active tools
        bound_llm = llm.bind_tools(current_tools)

        # Invoke Model. Streaming, live-token UI deltas, classified
        # retries, and pause/resume are all owned by the LLM gateway
        # (acomplete); a typed LLMCallError propagates if it gives up.
        # A resumed pause raises LLMResumedError instead of replaying this
        # request: the run loop re-observes the device and asks again.
        with reobserve_on_resume():
            return await invoke_llm_with_timeout_message(
                acomplete(bound_llm, messages), timeout_seconds=10, hard_timeout=180
            )

    async def _process_tool_calls(
        self,
        tool_calls: list,
        state: State,
        messages: list[BaseMessage],
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        action_sequence: int,
        turn: _TurnRecord,
        injected: str | None = None,
        native_text: str | None = None,
    ):
        """Dispatches the turn's tool calls.

        Every index target of the turn resolves against the element list the
        model decided on: the list of the observation this turn was built
        from, snapshotted here before the first action. Each action still
        refreshes ``state.indexed_elements`` (that refreshed list is what the
        next observation shows), so without the snapshot ``click(5)`` after
        ``click(3)`` would be resolved against the screen after the first
        click.

        The snapshot is the very list object the observation left on the
        state (not a copy), and observations replace the state's list rather
        than mutating it, so ``ask_explorer`` candidates registered before
        any action land in the snapshot by construction. When a helper tool
        appends candidates after an action has already replaced the state's
        list, the explorer numbered them against that replaced list, so the
        snapshot is re-taken from it: indices the explorer just handed out
        resolve correctly, at the cost of the pre-action numbering (mixing
        the two in one turn is the model's error, not a supported case).

        Returns (final_report, pre_screenshot_bytes, xml_list, action_sequence);
        final_report is non-None only when 'report_task_status' was called.
        """
        action_names = self.executor.action_tool_names
        index_elements = self._turn_index_snapshot(state)
        total_calls = len(tool_calls)
        has_waited = False
        # Device actions dispatched so far in this burst (point actions after the
        # first are re-checked against the live screen by the executor).
        actions_executed_in_burst = 0

        for idx, tc in enumerate(tool_calls):
            name = tc["name"].split(":")[-1] if ":" in tc["name"] else tc["name"]
            args = tc.get("args") or {}
            tc_id = tc.get("id") or str(uuid.uuid4())
            is_last = (idx == total_calls - 1)
            is_wait_tool = name in ("wait_for_text", "wait_for_screen_change", "wait_until_gone")

            # Safety check: After a wait step in a burst, actions with stale coordinates/indices are aborted.
            # Actions without targets (press_key, input_text without target, directional swipe, manage_app)
            # or actions using target_text remain valid.
            if has_waited and (name in action_names) and _has_stale_screen_target(name, args):
                logger.warning(
                    f"Action '{name}' after wait step uses stale target coordinates or index. "
                    f"Indices or coordinates from previous screen are invalid after waiting. "
                    f"Aborting burst to observe new screen."
                )
                try:
                    obs, shot_bytes = await observe(self.ctx, self.controller, settle_ms=0)
                    self._raise_if_device_offline(obs=obs)
                    if obs.ok:
                        pre_screenshot_bytes = shot_bytes
                        self._rebase_screen_baseline(obs, shot_bytes)
                        if obs.elements_text:
                            xml_list = obs.elements_text
                        if state is not None:
                            if obs.hierarchy_ok:
                                state.indexed_points = [el["center"] for el in obs.elements]
                                state.indexed_elements = obs.elements
                            if obs.screenshot_path:
                                state.latest_screenshot = obs.screenshot_path
                except DeviceOfflineError:
                    raise
                except Exception as shot_err:
                    logger.warning(f"Failed to observe screen after aborting burst: {shot_err}")

                safety_msg = (
                    f"Safety guard: Action '{name}' follows a wait step or cross-screen action and targets "
                    f"an index or coordinate from an earlier screen. Burst aborted to observe the new screen state."
                )
                if name in action_names:
                    turn.step_keys.append(str(tc_id))
                    turn.actions.append((name, "error", safety_msg))
                messages.append(
                    ToolMessage(
                        tool_call_id=tc_id,
                        name=name,
                        content=safety_msg,
                        status="error",
                    )
                )
                for rem_tc in tool_calls[idx + 1:]:
                    rem_id = rem_tc.get("id") or str(uuid.uuid4())
                    rem_name = rem_tc.get("name", "").split(":")[-1]
                    messages.append(
                        ToolMessage(
                            tool_call_id=rem_id,
                            name=rem_name,
                            content="Action skipped: Burst was aborted due to safety guard.",
                            status="error",
                        )
                    )
                break

            # Safety check: Commitment action cannot run in the middle of a burst
            target_desc = str(args.get("target_description") or args.get("text") or "")
            target_val = args.get("target")
            if not target_desc and index_elements:
                try:
                    t_idx = int(target_val) if isinstance(target_val, (int, str)) and str(target_val).isdigit() else None
                    if t_idx is not None:
                        # Visible UI elements are 1-indexed (index_elements[t_idx - 1] has index == t_idx)
                        matching_el = None
                        if 1 <= t_idx <= len(index_elements):
                            candidate = index_elements[t_idx - 1]
                            if candidate.get("index") == t_idx:
                                matching_el = candidate
                        if matching_el is None:
                            matching_el = next((el for el in index_elements if el.get("index") == t_idx), None)
                        if matching_el:
                            target_desc = str(matching_el.get("text") or matching_el.get("content_description") or "")
                except Exception:
                    pass

            is_commitment = bool(COMMITMENT_PATTERN.search(target_desc))
            if is_commitment and not is_last:
                logger.warning(
                    f"Commitment action '{name}' ('{target_desc}') detected mid-burst (call {idx+1}/{total_calls}). "
                    f"Aborting burst before executing commitment action for user safety."
                )
                try:
                    obs, shot_bytes = await observe(self.ctx, self.controller, settle_ms=0)
                    self._raise_if_device_offline(obs=obs)
                    if obs.ok:
                        pre_screenshot_bytes = shot_bytes
                        self._rebase_screen_baseline(obs, shot_bytes)
                        if obs.elements_text:
                            xml_list = obs.elements_text
                        if state is not None:
                            if obs.hierarchy_ok:
                                state.indexed_points = [el["center"] for el in obs.elements]
                                state.indexed_elements = obs.elements
                            if obs.screenshot_path:
                                state.latest_screenshot = obs.screenshot_path
                except DeviceOfflineError:
                    raise
                except Exception as shot_err:
                    logger.warning(f"Failed to observe screen after aborting burst: {shot_err}")

                safety_msg = (
                    f"Safety guard: Action '{name}' targeting commitment button '{target_desc}' cannot be "
                    f"executed in the middle of a fast burst. All remaining actions aborted. "
                    f"Please verify the screen state and execute commitment actions individually."
                )
                if name in action_names:
                    turn.step_keys.append(str(tc_id))
                    turn.actions.append((name, "error", safety_msg))
                messages.append(
                    ToolMessage(
                        tool_call_id=tc_id,
                        name=name,
                        content=safety_msg,
                        status="error",
                    )
                )
                for rem_tc in tool_calls[idx + 1:]:
                    rem_id = rem_tc.get("id") or str(uuid.uuid4())
                    rem_name = rem_tc.get("name", "").split(":")[-1]
                    messages.append(
                        ToolMessage(
                            tool_call_id=rem_id,
                            name=rem_name,
                            content="Action skipped: Burst was aborted due to safety guard.",
                            status="error",
                        )
                    )
                break

            is_wait_tool = name in ("wait_for_text", "wait_for_screen_change", "wait_until_gone")
            skip_observe = self.fast_burst and (not is_last) and (name in action_names) and (not is_wait_tool)
            logger.info(f"Executing Flash tool: {name}({args}) [skip_observe={skip_observe}]")

            defer_completion = (
                name == "report_task_status"
                and getattr(self, "image_on_demand", False)
                and getattr(self, "_text_only_turn", False)
                and str(args.get("status", "")).lower() == "completed"
            )
            if name == "look_at_screen" or defer_completion:
                # Text mode: the next observation carries the screenshot. A completion
                # report from a turn that saw no screenshot is checked on it first.
                self._force_image = True
                content = (
                    "The next observation includes the screenshot."
                    if name == "look_at_screen"
                    else "Completion not accepted yet: this turn had no screenshot. The next observation "
                    "includes it; verify the goal on it, then report again."
                )
                messages.append(
                    ToolMessage(
                        tool_call_id=tc_id,
                        name=name,
                        content=content,
                        status="success" if name == "look_at_screen" else "error",
                    )
                )
                for rem_tc in tool_calls[idx + 1:]:
                    messages.append(
                        ToolMessage(
                            tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                            name=rem_tc.get("name", "").split(":")[-1],
                            content="Action skipped: the turn ended to show the screenshot.",
                            status="error",
                        )
                    )
                return None, pre_screenshot_bytes, xml_list, action_sequence

            if name == "workflow_autopilot":
                wf_hook = getattr(self, "_wf", None)
                decision = str(args.get("decision") or "").strip().lower()
                if wf_hook is None or decision not in ("proceed", "manual"):
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name=name,
                            content="Invalid workflow_autopilot decision. Use 'proceed' or 'manual'.",
                            status="error",
                        )
                    )
                    continue
                wf_hook.set_deviation_decision(decision)
                if decision == "proceed":
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name=name,
                            content="Workflow autopilot approved; resuming recorded steps on the next check.",
                            status="success",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        rem_id = rem_tc.get("id") or str(uuid.uuid4())
                        rem_name = rem_tc.get("name", "").split(":")[-1]
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_id,
                                name=rem_name,
                                content="Action skipped: handing over immediately to approved workflow autopilot.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence
                messages.append(
                    ToolMessage(
                        tool_call_id=tc_id,
                        name=name,
                        content="Workflow autopilot disabled for this run; continuing in manual AI mode.",
                        status="success",
                    )
                )
                continue

            if name == "ask_user_choice":
                ended_turn, pre_screenshot_bytes, xml_list = await self._handle_ask_user_choice(
                    args=args,
                    tc_id=tc_id,
                    tool_calls=tool_calls,
                    idx=idx,
                    state=state,
                    messages=messages,
                    raw_text=raw_text,
                    step_token_usage=step_token_usage,
                    pre_screenshot_bytes=pre_screenshot_bytes,
                    xml_list=xml_list,
                    turn=turn,
                    native_text=native_text,
                )
                if ended_turn:
                    return None, pre_screenshot_bytes, xml_list, action_sequence
                if not is_last:
                    logger.warning(
                        "ask_user_choice rejected mid-burst (call "
                        f"{idx + 1}/{total_calls}); aborting remaining burst actions."
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        rem_id = rem_tc.get("id") or str(uuid.uuid4())
                        rem_name = rem_tc.get("name", "").split(":")[-1]
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_id,
                                name=rem_name,
                                content="Action skipped: Burst was aborted due to previous action failure.",
                                status="error",
                            )
                        )
                    break
                continue

            if name == "report_task_status" and self._reject_completion_with_open_choice(args, tc_id, tool_calls, idx, messages):
                return None, pre_screenshot_bytes, xml_list, action_sequence

            if name == "report_task_status" and str(args.get("status", "")).lower() == "completed":
                consume_mm = getattr(self.executor, "consume_unfixed_typed_mismatches", None)
                unfixed = consume_mm() if callable(consume_mm) else []
                if unfixed:
                    details = "; ".join(
                        f"field '{m.get('label') or 'input'}' holds '{m['actual']}' instead of '{m['expected']}'"
                        for m in unfixed
                    )
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=(
                                f"Completion not accepted yet (L-051): {details}. "
                                "Fix the field by clearing it (clear_exist=true) and typing the right value, "
                                "or explain why the current value is intended and report again."
                            ),
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        rem_id = rem_tc.get("id") or str(uuid.uuid4())
                        rem_name = rem_tc.get("name", "").split(":")[-1]
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_id,
                                name=rem_name,
                                content="Action skipped: fix or confirm the mismatched field before completing.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence

                missing_literals = self._consume_missing_requested_literals(state, xml_list)
                if missing_literals:
                    missing_desc = ", ".join(repr(v) for v in missing_literals[:4])
                    first_missing = missing_literals[0]
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=(
                                f"Completion not accepted yet (L-058): the task asks for '{first_missing}' "
                                f"(missing: {missing_desc}) which is not on the screen and was never typed; "
                                "finish entering it or explain why it is not needed and report again."
                            ),
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        rem_id = rem_tc.get("id") or str(uuid.uuid4())
                        rem_name = rem_tc.get("name", "").split(":")[-1]
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_id,
                                name=rem_name,
                                content="Action skipped: complete or explain missing requested data before finishing.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence

                missing_quoted = self._consume_missing_requested_literals(state, xml_list, quoted=True)
                if missing_quoted:
                    quoted_desc = ", ".join(repr(v) for v in missing_quoted[:5])
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=(
                                f"Completion not accepted yet (L-078): the task quotes {quoted_desc}, which"
                                " is neither on the current screen nor typed in this run. If it is data the"
                                " task asked you to enter (a name, a value), check whether it was entered and"
                                " enter it if not. If it only names a button, screen or option, ignore this"
                                " and report again. This reminder is given once."
                            ),
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                                name=rem_tc.get("name", "").split(":")[-1],
                                content="Action skipped: check the quoted values before finishing.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence

                check_outcome = self._check_completion_verification(args, state, xml_list)
                if check_outcome is not None:
                    err_msg = check_outcome
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=err_msg,
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                                name=rem_tc.get("name", "").split(":")[-1],
                                content="Action skipped: verify and fix the mismatched MUST DO items first.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence

            if name == "report_task_status":
                probed = await self._probe_unseen_content(
                    args,
                    tc_id,
                    state,
                    messages,
                    raw_text,
                    step_token_usage,
                    pre_screenshot_bytes,
                    xml_list,
                    action_sequence,
                    turn,
                    native_text=native_text,
                )
                if probed is not None:
                    # More content was below: the report is deferred and the
                    # model continues from the scrolled screen.
                    pre_screenshot_bytes, xml_list, action_sequence = probed
                    return None, pre_screenshot_bytes, xml_list, action_sequence
                self._last_guard_event = None
                pending_form_err = self._check_pending_form_selections_guard(
                    "report_task_status", args, state, context="complete"
                )
                if pending_form_err is not None:
                    guard_info = getattr(self, "_last_guard_event", None)
                    rec = getattr(self, "_turn_rec", None)
                    if rec is not None:
                        entry = {
                            "tool": "report_task_status",
                            "args": turn_log.compact_args(args),
                            "status": "error",
                            "msg": turn_log._short(pending_form_err),
                        }
                        if isinstance(guard_info, dict) and guard_info:
                            entry["guard"] = guard_info
                        rec["actions"].append(entry)
                    if isinstance(guard_info, dict) and guard_info:
                        sdir, sid = self._diagnostic_log_target()
                        log_diagnostic_event(
                            "Guard blocked report_task_status (pending_form_selections)",
                            [f"{k}={v!r}" for k, v in guard_info.items() if v is not None],
                            session_dir=sdir,
                            session_id=sid,
                        )
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=pending_form_err,
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                                name=rem_tc.get("name", "").split(":")[-1],
                                content="Action skipped: finish user's form selections before completing.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence
                intermediate_err = self._check_intermediate_commitment_stop(args, state)
                if intermediate_err is not None:
                    guard_info = getattr(self, "_last_guard_event", None)
                    rec = getattr(self, "_turn_rec", None)
                    if rec is not None:
                        entry = {
                            "tool": "report_task_status",
                            "args": turn_log.compact_args(args),
                            "status": "error",
                            "msg": turn_log._short(intermediate_err),
                        }
                        if isinstance(guard_info, dict) and guard_info:
                            entry["guard"] = guard_info
                        rec["actions"].append(entry)
                    if isinstance(guard_info, dict) and guard_info:
                        sdir, sid = self._diagnostic_log_target()
                        log_diagnostic_event(
                            "Guard blocked report_task_status (intermediate_commitment_stop)",
                            [f"{k}={v!r}" for k, v in guard_info.items() if v is not None],
                            session_dir=sdir,
                            session_id=sid,
                        )
                    messages.append(
                        ToolMessage(
                            tool_call_id=tc_id,
                            name="report_task_status",
                            content=intermediate_err,
                            status="error",
                        )
                    )
                    for rem_tc in tool_calls[idx + 1:]:
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                                name=rem_tc.get("name", "").split(":")[-1],
                                content="Action skipped: advance past intermediate screen before completing.",
                                status="error",
                            )
                        )
                    return None, pre_screenshot_bytes, xml_list, action_sequence
                final_report = await self._finalize_task_report(
                    name,
                    args,
                    tc_id,
                    raw_text,
                    step_token_usage,
                    pre_screenshot_bytes,
                    xml_list,
                    messages,
                    native_text=native_text,
                )
                return final_report, pre_screenshot_bytes, xml_list, action_sequence

            elements_before = getattr(state, "indexed_elements", None)
            before_len = len(elements_before) if isinstance(elements_before, list) else 0
            pre_screenshot_bytes, xml_list, action_sequence = await self._execute_and_record_action(
                name,
                args,
                tc_id,
                state,
                messages,
                raw_text,
                step_token_usage,
                pre_screenshot_bytes,
                xml_list,
                action_sequence,
                turn,
                injected=injected,
                native_text=native_text,
                index_elements=index_elements,
                skip_observe=skip_observe,
                # Point taps after the burst's first device action re-check the live
                # target: the screen may have changed under the turn's screenshot.
                verify_live_target=actions_executed_in_burst > 0,
            )
            if is_wait_tool:
                has_waited = True
                index_elements = getattr(state, "indexed_elements", None) or index_elements
                actions_executed_in_burst = 0
                last_wait_text = str(turn.actions[-1][2]) if turn.actions else ""
                timed_out_signal = "[TIMEOUT_REACHED]" in last_wait_text
                # The shared action server skipped the wait because this turn's own
                # actions changed nothing (artemis/mcp/screen_effect.py): whatever
                # the burst planned next assumed an effect that did not happen.
                no_effect_signal = NO_EFFECT_MARKER in last_wait_text
                if (timed_out_signal or no_effect_signal) and not is_last:
                    reason = (
                        "the preceding action(s) had no visible effect"
                        if no_effect_signal
                        else "the previous wait reached its timeout without the event"
                    )
                    logger.info(f"Wait tool '{name}': {reason}. Aborting remaining burst actions.")
                    for rem_tc in tool_calls[idx + 1:]:
                        rem_id = rem_tc.get("id") or str(uuid.uuid4())
                        rem_name = rem_tc.get("name", "").split(":")[-1]
                        messages.append(
                            ToolMessage(
                                tool_call_id=rem_id,
                                name=rem_name,
                                content=f"Action not executed: {reason}; returning to AI for evaluation.",
                                status="error" if no_effect_signal else "success",
                            )
                        )
                    break
            elif name in action_names:
                actions_executed_in_burst += 1
                wf_hook = getattr(self, "_wf", None)
                if wf_hook is not None and hasattr(wf_hook, "note_ai_manual_override"):
                    wf_hook.note_ai_manual_override()
                if args.get("target_text") or getattr(turn, "last_recovered_screen_changed", False):
                    # target_text or L-043 keyboard dismissal altered the screen;
                    # mark has_waited so subsequent actions with stale indices/coords stop.
                    has_waited = True
                    index_elements = getattr(state, "indexed_elements", None) or index_elements
            elif name not in action_names:
                index_elements = self._extend_index_snapshot(state, index_elements, before_len)

            # Safety check: if action failed mid-burst, abort remaining actions to prevent blind execution
            if turn.actions and turn.actions[-1][1] in ("error", "failure") and not is_last:
                logger.warning(
                    f"Action '{name}' failed mid-burst (call {idx+1}/{total_calls}). "
                    f"Aborting remaining burst actions to prevent blind execution."
                )
                if skip_observe:
                    try:
                        obs, shot_bytes = await observe(self.ctx, self.controller, settle_ms=0)
                        self._raise_if_device_offline(obs=obs)
                        if obs.ok:
                            pre_screenshot_bytes = shot_bytes
                            self._rebase_screen_baseline(obs, shot_bytes)
                            if obs.elements_text:
                                xml_list = obs.elements_text
                            if state is not None:
                                if obs.hierarchy_ok:
                                    state.indexed_points = [el["center"] for el in obs.elements]
                                    state.indexed_elements = obs.elements
                                if obs.screenshot_path:
                                    state.latest_screenshot = obs.screenshot_path
                    except DeviceOfflineError:
                        raise
                    except Exception as shot_err:
                        logger.warning(f"Failed to capture fallback screen after failed burst action: {shot_err}")

                for rem_tc in tool_calls[idx + 1:]:
                    rem_id = rem_tc.get("id") or str(uuid.uuid4())
                    rem_name = rem_tc.get("name", "").split(":")[-1]
                    messages.append(
                        ToolMessage(
                            tool_call_id=rem_id,
                            name=rem_name,
                            content="Action skipped: Burst was aborted due to previous action failure.",
                            status="error",
                        )
                    )
                break
        return None, pre_screenshot_bytes, xml_list, action_sequence

    @staticmethod
    def _turn_index_snapshot(state: State) -> list[dict]:
        """The element list this turn's index targets resolve against.

        The state's list object itself, so in-place appends (explorer
        candidates) before any action join the snapshot; an empty list is
        installed on the state when there is none, for the same reason.
        """
        elements = getattr(state, "indexed_elements", None)
        if not isinstance(elements, list):
            elements = []
            try:
                state.indexed_elements = elements
            except (AttributeError, TypeError, ValueError):
                pass
        return elements

    @staticmethod
    def _extend_index_snapshot(state: State, snapshot: list[dict], before_len: int) -> list[dict]:
        """Re-takes the snapshot after a helper tool appended candidates to a
        list that is no longer the snapshot (an action replaced it first).

        Appends into the snapshot itself need nothing: the explorer numbered
        them against the snapshot. Only growth of a different list object
        moves the snapshot, since that is the list the new numbers refer to.
        """
        current = getattr(state, "indexed_elements", None)
        if not isinstance(current, list) or current is snapshot:
            return snapshot
        if len(current) > before_len:
            return current
        return snapshot

    async def _probe_unseen_content(
        self,
        args: dict,
        tc_id: str,
        state: State,
        messages: list[BaseMessage],
        raw_text: str,
        step_token_usage: dict,
        pre_screenshot_bytes,
        xml_list,
        action_sequence: int,
        turn: "_TurnRecord",
        native_text: str | None = None,
    ):
        """Before accepting "completed" on a scrollable screen, scroll once.

        Prompt rules alone do not make a model read a whole form or checkout
        page: a pinned bottom button looks like the end of it. So the system
        swipes the page up once itself. If the screen changes, there was unseen
        content: the report is deferred (returns the new screen state) and the
        model reviews it. If nothing moves, the page was already at its end and
        the swipe is dropped from the conversation (returns None).
        """
        if str(args.get("status", "")).lower() != "completed":
            return None
        if getattr(state, "screen_scrollable", None) is not True:
            return None
        probes = getattr(self, "_scroll_probes", 0)
        if probes >= _MAX_SCROLL_PROBES:
            return None
        self._scroll_probes = probes + 1

        from artemis.utils.image_hash import dhash_hex, hamming_distance_hex

        before_hash = dhash_hex(pre_screenshot_bytes)
        mark = len(messages)
        new_bytes, new_xml, new_sequence = await self._execute_and_record_action(
            "swipe",
            {"direction": "down"},
            tc_id,
            state,
            messages,
            "[system] Checking for unseen content below before accepting completion.",
            step_token_usage,
            pre_screenshot_bytes,
            xml_list,
            action_sequence,
            turn,
            native_text=native_text,
        )
        outcome = " ".join(
            str(getattr(m, "content", "")) for m in messages[mark:] if isinstance(m, ToolMessage)
        )
        del messages[mark:]
        distance = hamming_distance_hex(before_hash, dhash_hex(new_bytes))
        if distance is None or distance < _SCROLL_CHANGE_MIN_DISTANCE:
            logger.info("Scroll probe: page already at its end; accepting the report.")
            return None
        logger.info(
            f"Scroll probe: more content below (screen hash distance {distance}); deferring report."
        )
        messages.append(
            ToolMessage(
                tool_call_id=tc_id,
                name="report_task_status",
                content=f"{_MORE_BELOW_NOTICE} ({outcome.strip()})",
                status="error",
            )
        )
        return new_bytes, new_xml, new_sequence

    def _check_intermediate_commitment_stop(self, args: dict, state: State | None) -> str | None:
        """Warn once if completing on an intermediate checkout/summary screen when no_commitment is armed."""
        if str((args or {}).get("status", "")).lower() != "completed":
            return None
        forbid = getattr(getattr(self, "executor", None), "forbid_commitment", None)
        if forbid is not True and not getattr(getattr(self, "user_rules", None), "no_commitment", False):
            return None
        listed = getattr(state, "indexed_elements", None) if state is not None else None
        if not isinstance(listed, list) or not listed:
            return None

        from artemis.mcp.action_executor import is_commitment_text

        def _el_text(el: dict) -> str:
            return " ".join(
                str(el.get("text") or el.get("content_desc") or el.get("hint") or "").split()
            )

        for el in listed:
            if not isinstance(el, dict) or el.get("is_keyboard"):
                continue
            txt = _el_text(el)
            if txt and is_commitment_text(txt):
                return None

        boxes = [
            el["bounds"]
            for el in listed
            if isinstance(el, dict)
            and isinstance(el.get("bounds"), (list, tuple))
            and len(el["bounds"]) == 4
        ]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)

        bottom_rows: list[list[tuple[float, float, dict, str]]] = []
        for el in listed:
            if not isinstance(el, dict) or el.get("is_keyboard"):
                continue
            b = el.get("bounds")
            if not (isinstance(b, (list, tuple)) and len(b) == 4):
                continue
            txt = _el_text(el)
            if not txt or b[1] < sh * 0.85:
                continue
            cy = (b[1] + b[3]) / 2
            placed = False
            for row in bottom_rows:
                if abs(row[0][0] - cy) <= max(b[3] - b[1], sh * 0.03):
                    row.append((cy, (b[0] + b[2]) / 2, el, txt))
                    placed = True
                    break
            if not placed:
                bottom_rows.append([(cy, (b[0] + b[2]) / 2, el, txt)])

        candidates: list[tuple[float, bool, str]] = []
        for row in bottom_rows:
            # Skip bottom navigation / tab bars (>= 3 horizontally aligned items).
            if len(row) >= 3:
                continue
            for cy, cx, el, txt in row:
                b = el["bounds"]
                if el.get("is_hint") or len(txt) > 32 or sum(ch.isalpha() for ch in txt) < 3:
                    continue
                if sw * 0.20 <= cx <= sw * 0.85 and (b[2] - b[0]) >= sw * 0.28:
                    candidates.append((cy, bool(el.get("is_ocr")), txt))
        if not candidates:
            return None

        # Prefer the lowest non-OCR CTA (fallback OCR CTA like 'Reviewaddress' at the very bottom).
        candidates.sort(key=lambda item: (-item[0], item[1]))
        bottom_labels = [txt for _, _, txt in candidates]

        sig = "|".join(sorted(set(bottom_labels))).lower()
        refused = getattr(self, "_intermediate_stop_refused", None)
        if not isinstance(refused, set):
            refused = self._intermediate_stop_refused = set()
        if sig in refused:
            return None
        refused.add(sig)
        cta = bottom_labels[0]
        self._last_guard_event = {
            "guard": "intermediate_commitment_stop",
            "reason": "missing_commitment_button",
            "bottom_cta": cta,
            "bottom_candidates": bottom_labels[:4],
        }
        return (
            "Report not accepted yet: this run asks to stop at the final screen where the "
            "forbidden commitment step (place order, pay, confirm, submit) could be taken, "
            f"but no final commitment button is visible here — the bottom primary control is '{cta}'. "
            f"If '{cta}' only leads to address/checkout/payment steps, tap it first to reach the "
            "final screen before stopping; if this is already the intended stop screen, report again."
        )

    def _record_typed_field_entry(
        self,
        args: dict,
        *,
        index_elements: list[dict] | None = None,
        state: State | None = None,
        pre_raw: dict | None = None,
        exec_result: Any = None,
    ) -> None:
        """Records ``(field_label, typed_text)`` after a successful ``input_text`` (L-059)."""
        raw_val = str((args or {}).get("text") or "").strip()
        if not raw_val:
            return
        from artemis.workflow.fingerprint import normalize
        from artemis.workflow.targets import fold, is_editable, node_label, normalize_field_value, visible_app_nodes

        meta = getattr(exec_result, "metadata", None) or {}
        pts = meta.get("target_coordinates")
        sem = meta.get("target_semantics") or {}

        label = ""
        field_key = ""
        els = index_elements if index_elements is not None else getattr(state, "indexed_elements", None)
        raw_target = (args or {}).get("target")
        target_el: dict | None = None
        if isinstance(raw_target, (int, str)) and str(raw_target).isdigit() and isinstance(els, list):
            t_idx = int(raw_target)
            if 1 <= t_idx <= len(els):
                target_el = els[t_idx - 1]
                cand_lbl = str(
                    target_el.get("nearby_label") or target_el.get("hint") or target_el.get("text") or ""
                ).strip()
                if cand_lbl and cand_lbl != "input field" and fold(cand_lbl) != fold(raw_val):
                    label = cand_lbl

        if not label and sem.get("target_text"):
            cand_s = str(sem.get("target_text")).strip()
            if cand_s and fold(cand_s) != fold(raw_val):
                label = cand_s

        def _locate_in_raw(raw_obs: dict | None) -> dict | None:
            if not isinstance(raw_obs, dict) or not raw_obs.get("elements"):
                return None
            norm = normalize(raw_obs["elements"], width=raw_obs.get("width"), height=raw_obs.get("height"))
            fields = [n for n in visible_app_nodes(norm) if is_editable(n)]
            if not fields:
                return None
            if isinstance(pts, (list, tuple)) and len(pts) == 2:
                x, y = int(pts[0]), int(pts[1])
                hits = [
                    f for f in fields
                    if f["bounds"][0] - 10 <= x <= f["bounds"][2] + 10 and f["bounds"][1] - 10 <= y <= f["bounds"][3] + 10
                ]
                if hits:
                    return min(hits, key=lambda f: (f["bounds"][2] - f["bounds"][0]) * (f["bounds"][3] - f["bounds"][1]))
            if target_el and isinstance(target_el.get("center"), (list, tuple)) and len(target_el["center"]) == 2:
                w = raw_obs.get("width") or 1000
                h = raw_obs.get("height") or 1000
                cx = int(target_el["center"][0] * 1000.0 / w)
                cy = int(target_el["center"][1] * 1000.0 / h)
                hits = [
                    f for f in fields
                    if f["bounds"][0] - 10 <= cx <= f["bounds"][2] + 10 and f["bounds"][1] - 10 <= cy <= f["bounds"][3] + 10
                ]
                if hits:
                    return min(hits, key=lambda f: (f["bounds"][2] - f["bounds"][0]) * (f["bounds"][3] - f["bounds"][1]))
            focused = [f for f in fields if f.get("focused")]
            return focused[0] if len(focused) == 1 else (fields[0] if len(fields) == 1 else None)

        post_raw = getattr(getattr(self, "ctx", None), "last_raw_observation", None)
        live_node = _locate_in_raw(post_raw) or _locate_in_raw(pre_raw)
        is_pw = bool(live_node and live_node.get("password"))
        stored_text = raw_val
        if live_node is not None:
            rid = str(live_node.get("resource-id") or "").strip()
            hint = str(live_node.get("hint") or "").strip()
            nl = str(node_label(live_node) or "").strip()
            if not label:
                label = hint or (nl if fold(nl) != fold(raw_val) else "") or (rid.rsplit("/", 1)[-1] if rid else "")
            field_key = f"rid:{rid}|hint:{hint}" if (rid or hint) else f"bounds:{tuple(live_node.get('bounds') or ())}"
            if not is_pw:
                live_txt = str(live_node.get("text") or "").strip()
                if live_txt and (not hint or fold(live_txt) != fold(hint)):
                    stored_text = live_txt
        elif target_el is not None:
            rid = str(target_el.get("resource_id") or "").strip()
            field_key = f"idx:{rid or label or tuple(target_el.get('bounds') or ())}"
        if not label:
            label = "input"
        if not field_key:
            field_key = f"lbl:{label}|{normalize_field_value(raw_val)}"

        history = getattr(self, "_typed_field_history", None)
        if not isinstance(history, list):
            history = []
            self._typed_field_history = history
        entry = {"key": field_key, "label": label, "text": stored_text, "password": "1" if is_pw else ""}
        replaced = False
        for i, prev in enumerate(history):
            if prev.get("key") == field_key:
                history[i] = entry
                replaced = True
                break
        if not replaced:
            history.append(entry)
            del history[:-12]

    @staticmethod
    def _literal_in_blob(expected: str, blob: str) -> bool:
        from artemis.workflow.targets import normalize_field_value

        exp_norm = normalize_field_value(expected)
        if not exp_norm or not blob:
            return False
        if exp_norm in blob:
            return True
        if exp_norm.isdigit() and exp_norm.startswith("0") and len(exp_norm) >= 8:
            return exp_norm[1:] in blob
        return False

    def _screen_text_blob(self, state: State | None, xml_list: str | None = None, *, editable_ok: bool = True) -> str:
        from artemis.workflow.targets import normalize_field_value

        parts: list[str] = []
        els = getattr(state, "indexed_elements", None) if state is not None else None
        if isinstance(els, list):
            for el in els:
                if not isinstance(el, dict) or el.get("is_keyboard"):
                    continue
                if not editable_ok and (
                    "EditText" in str(el.get("class") or "")
                    or str(el.get("editable") or "").lower() == "true"
                ):
                    continue
                for k in ("text", "hint", "nearby_label"):
                    v = str(el.get(k) or "").strip()
                    if v:
                        parts.append(normalize_field_value(v))
        raw_obs = getattr(getattr(self, "ctx", None), "last_raw_observation", None)
        if isinstance(raw_obs, dict) and isinstance(raw_obs.get("elements"), list):
            for n in raw_obs["elements"]:
                if not isinstance(n, dict):
                    continue
                if not editable_ok and ("EditText" in str(n.get("class") or "") or str(n.get("editable") or "").lower() == "true"):
                    continue
                for k in ("text", "content-desc"):
                    v = str(n.get(k) or "").strip()
                    if v:
                        parts.append(normalize_field_value(v))
        if xml_list:
            parts.append(normalize_field_value(xml_list))
        return "".join(p for p in parts if p)

    def _consume_missing_requested_literals(
        self, state: State | None, xml_list: str | None, *, quoted: bool = False
    ) -> list[str]:
        """Checks once before ``completed`` whether any explicit numeric/email
        literal from the goal was neither typed nor visible on screen (L-058).

        ``quoted=True`` checks the goal's quoted strings instead (L-078), once and
        separately: they may be data ("Last name 'Pham'") or control labels
        ("do not tap 'Place Order'", L-061), so the caller only reminds.
        """
        flag = "_reminded_missing_quoted" if quoted else "_reminded_missing_literals"
        if getattr(self, flag, False):
            return []
        from artemis.workflow.targets import extract_requested_literals, normalize_field_value, resolve_slot_value

        goal_text = getattr(self, "goal", "") or ""
        literals = extract_requested_literals(goal_text)
        all_norms = [normalize_field_value(v) for v in extract_requested_literals(goal_text, include_quoted=True)]
        if quoted:
            base = {normalize_field_value(v) for v in literals}
            literals = [
                v for v in extract_requested_literals(goal_text, include_quoted=True)
                if normalize_field_value(v) not in base
            ]
        if not literals:
            return []

        screen_blob = self._screen_text_blob(state, xml_list, editable_ok=True)
        typed_items: list[str] = [
            str(v or "") for v in getattr(getattr(self, "executor", None), "_typed_values", []) or []
        ]
        typed_items.extend(
            str(e.get("text") or "") for e in getattr(self, "_typed_field_history", []) or []
        )
        wf_hook = getattr(self, "_wf", None)
        ap = getattr(wf_hook, "_autopilot", None) if wf_hook is not None else None
        if ap is not None and getattr(wf_hook, "slot_values", None):
            for s in getattr(ap, "_typed_ok", ()) or ():
                sv = resolve_slot_value(s, wf_hook.slot_values)
                if sv:
                    typed_items.append(sv)
        typed_norms = [normalize_field_value(v) for v in typed_items if v]
        typed_blob = "".join(n for n in typed_norms if n)

        lit_norms = {lit: normalize_field_value(lit) for lit in literals}
        missing: list[str] = []
        for lit in literals:
            lit_norm = lit_norms[lit]
            if not lit_norm:
                continue
            # A literal that is part of another requested one ("Pham" inside
            # "tuan.pham@example.com", run e60b1cec) must not count as present
            # through that other value: strip the containing values first.
            shadows = [
                n for n in set(lit_norms.values()) | set(all_norms) if n and n != lit_norm and lit_norm in n
            ]
            scr, tblob, tnorms = screen_blob, typed_blob, typed_norms
            for sh in shadows:
                scr = scr.replace(sh, "|")
                tblob = tblob.replace(sh, "|")
                tnorms = [tn.replace(sh, "|") for tn in tnorms]
            in_screen = self._literal_in_blob(lit, scr)
            in_typed = any(lit_norm == tn or lit_norm in tn for tn in tnorms) or (
                bool(tblob) and lit_norm in tblob
            )
            if not in_screen and not in_typed:
                missing.append(lit)

        if missing:
            setattr(self, flag, True)
        return missing

    def _typed_progress_line(self, elements: list[dict] | None = None) -> str:
        """Builds a compact status line of typed fields and requested literals
        for the current turn's observation header (L-059)."""
        from artemis.workflow.targets import extract_requested_literals, fold, normalize_field_value

        literals = extract_requested_literals(getattr(self, "goal", "") or "")
        history = list(getattr(self, "_typed_field_history", None) or ())
        if not literals and not history:
            return ""

        # Refresh recorded field values against live editable nodes when still on a form.
        live_by_key: dict[str, str] = {}
        raw_obs = getattr(getattr(self, "ctx", None), "last_raw_observation", None)
        if isinstance(raw_obs, dict) and raw_obs.get("elements"):
            try:
                from artemis.workflow.fingerprint import normalize
                from artemis.workflow.targets import is_editable, visible_app_nodes

                norm = normalize(raw_obs["elements"], width=raw_obs.get("width"), height=raw_obs.get("height"))
                for n in visible_app_nodes(norm):
                    if not is_editable(n) or n.get("password"):
                        continue
                    rid = str(n.get("resource-id") or "").strip()
                    hint = str(n.get("hint") or "").strip()
                    fk = f"rid:{rid}|hint:{hint}" if (rid or hint) else f"bounds:{tuple(n.get('bounds') or ())}"
                    txt = str(n.get("text") or "").strip()
                    if hint and fold(txt) == fold(hint):
                        txt = ""
                    live_by_key[fk] = txt
            except Exception:
                pass

        active_entries: list[dict[str, str]] = []
        for entry in history:
            fk = entry.get("key") or ""
            item = dict(entry)
            if fk in live_by_key and not item.get("password"):
                if not live_by_key[fk]:
                    continue  # field on current form was cleared
                item["text"] = live_by_key[fk]
            active_entries.append(item)

        if not literals and not active_entries:
            return ""

        sections: list[str] = []
        if active_entries:
            typed_parts = [
                f"{'\"••••\"' if e.get('password') else repr(e['text'])} → {e.get('label') or 'input'}"
                for e in active_entries[-6:]
            ]
            sections.append("Typed so far: " + " · ".join(typed_parts))

        if literals:
            # Build screen non-editable text from elements / raw_obs for "✓ on screen"
            disp_parts: list[str] = []
            if isinstance(elements, list):
                for el in elements:
                    if not isinstance(el, dict) or el.get("is_keyboard"):
                        continue
                    v = str(el.get("text") or "").strip()
                    if v:
                        disp_parts.append(normalize_field_value(v))
            disp_blob = "".join(p for p in disp_parts if p)

            lit_parts: list[str] = []
            for lit in literals[:6]:
                lit_norm = normalize_field_value(lit)
                matched_entry = next(
                    (
                        e for e in active_entries
                        if not e.get("password")
                        and (
                            lit_norm in normalize_field_value(e.get("text") or "")
                            or normalize_field_value(e.get("text") or "") == lit_norm
                        )
                    ),
                    None,
                )
                if matched_entry is not None:
                    lit_parts.append(f'"{lit}" ✓ typed ({matched_entry.get("label") or "input"})')
                elif any(e.get("password") and normalize_field_value(e.get("text") or "") == lit_norm for e in active_entries):
                    lit_parts.append(f'"{lit}" ✓ typed (password)')
                elif disp_blob and self._literal_in_blob(lit, disp_blob):
                    lit_parts.append(f'"{lit}" ✓ on screen')
                else:
                    lit_parts.append(f'"{lit}" ✗ not entered yet')
            sections.append("Requested values: " + " · ".join(lit_parts))

        return "[" + " | ".join(sections) + "]"

    def _consume_turn_timing(self) -> dict[str, Any]:
        """Returns the current turn's model/prep timing once, marking it consumed."""
        if getattr(self, "_turn_timing_pending", False):
            self._turn_timing_pending = False
            return dict(getattr(self, "_turn_timing", {}) or {})
        return {}

    def _step_timing(self, exec_result) -> dict:
        """Timing for one recorded step: the turn's model time goes on the
        turn's first step only (several actions can share one model call)."""
        meta = getattr(exec_result, "metadata", None) or {}
        timing = {
            k: meta.get(k) for k in ("action_s", "observe_s") if meta.get(k) is not None
        }
        consumed = self._consume_turn_timing()
        if consumed:
            timing.update(consumed)
        else:
            timing["shared_model_call"] = True
        self._turn_action_s = getattr(self, "_turn_action_s", 0.0) + float(
            timing.get("action_s") or 0.0
        )
        self._turn_observe_s = getattr(self, "_turn_observe_s", 0.0) + float(
            timing.get("observe_s") or 0.0
        )
        return timing

    def _start_turn_record(self, turn: int, response, xml_list: str | None) -> None:
        """Opens this turn's ``turns.jsonl`` record (no-op unless enabled)."""
        self._turn_rec = None
        if not turn_log.turn_log_enabled():
            return
        t = getattr(self, "_turn_timing", {}) or {}
        model = getattr(self._llm, "model", None) or getattr(self._llm, "model_name", None)
        if not isinstance(model, str):
            try:
                model = (getattr(self.ctx, "llm_config", None) or get_default_llm_config()).get_agent("operator").model
            except Exception:  # pylint: disable=broad-exception-caught
                model = None
        self._turn_rec = {
            "turn": turn,
            "model": model,
            "llm_s": t.get("llm_s"),
            "prep_s": t.get("prep_s"),
            **turn_log.usage_fields(response),
            "list_chars": len(xml_list or ""),
            "list_format": "compact" if getattr(self, "compact_list", False) else "full",
            "image_max_side": getattr(getattr(self, "model_image_cfg", None), "max_side", None),
            "media_resolution": getattr(self, "media_resolution", None),
            "actions": [],
        }
        pcheck = getattr(self, "_turn_prefix_check", None)
        if pcheck is not None:
            self._turn_rec["prefix_stable_msgs"] = pcheck.ratio_label
            self._turn_rec["prefix_status"] = pcheck.status
            if pcheck.first_diff_idx is not None:
                self._turn_rec["prefix_first_diff_idx"] = pcheck.first_diff_idx

    def _write_turn_record(self, timing: dict, total_s: float, action_s: float, observe_s: float) -> None:
        """Closes and appends this turn's record."""
        rec = getattr(self, "_turn_rec", None)
        self._turn_rec = None
        if rec is None:
            return
        rec.update(
            total_s=round(total_s, 3),
            action_s=round(action_s, 3),
            observe_s=round(observe_s, 3),
            other_s=round(
                max(
                    0.0,
                    total_s
                    - (timing.get("llm_s") or 0)
                    - action_s
                    - observe_s
                    - (timing.get("prep_s") or 0)
                    - (timing.get("user_wait_s") or 0),
                ),
                3,
            ),
        )
        if timing.get("user_wait_s") is not None:
            rec["user_wait_s"] = round(float(timing["user_wait_s"]), 3)
        engine = getattr(self.ctx, "data_engine", None)
        directory = getattr(engine, "base_dir", None) if engine is not None else None
        if directory is None:
            from artemis.config.paths import get_traces_dir

            directory = get_traces_dir() / "flash_turns"
        path = turn_log.append_turn(directory, rec)
        if path and rec.get("turn") == 1:
            logger.info(f"Turn log: {path}")

    def _log_turn_timing(self, turn: int, total_s: float) -> None:
        """One log line per turn: where the time went."""
        t = getattr(self, "_turn_timing", {}) or {}
        action_s = getattr(self, "_turn_action_s", 0.0)
        observe_s = getattr(self, "_turn_observe_s", 0.0)
        self._turn_action_s = self._turn_observe_s = 0.0
        self._write_turn_record(t, total_s, action_s, observe_s)
        agy = t.get("agy") or {}
        agy_note = (
            f" (agy: {agy.get('model_calls')} model calls,"
            f" screenshot {'opened' if agy.get('opened_screenshot') else 'skipped'})"
            if agy
            else ""
        )
        silent_note = (
            f" + empty turns {t.get('silent_llm_s', 0):.1f}s ({t.get('silent_turns', 0)}x)"
            if t.get("silent_llm_s")
            else ""
        )
        logger.info(
            f"⏱ Turn {turn}: total {total_s:.1f}s = model {t.get('llm_s', 0):.1f}s{agy_note}"
            f"{silent_note} + actions {action_s:.1f}s + screen capture {observe_s:.1f}s"
            f" + prompt prep {t.get('prep_s', 0):.1f}s"
        )

    def _diagnostic_log_target(self) -> tuple[Path | str | None, str | None]:
        """Return ``(session_dir, session_id)`` when backed by real string/Path values."""
        ctx = getattr(self, "ctx", None)
        engine = getattr(ctx, "data_engine", None) if ctx is not None else None
        base = getattr(engine, "base_dir", None) if engine is not None else None
        sid = getattr(engine, "current_session_id", None) if engine is not None else None
        session_dir = base if isinstance(base, (str, Path)) else None
        session_id = sid if isinstance(sid, str) and sid else None
        return session_dir, session_id

    def _user_choice_trace_dir(self) -> Path:
        engine = getattr(self.ctx, "data_engine", None)
        base = getattr(engine, "base_dir", None) if engine is not None else None
        if base is not None:
            return Path(base)
        from artemis.config.paths import get_traces_dir

        return get_traces_dir() / "flash_user_choice"

    @staticmethod
    def _elements_share_row(el_a: dict, el_b: dict) -> bool:
        """True when two elements overlap vertically enough to belong to the same UI row."""
        b1 = el_a.get("bounds")
        b2 = el_b.get("bounds")
        if not (isinstance(b1, (list, tuple)) and len(b1) == 4 and isinstance(b2, (list, tuple)) and len(b2) == 4):
            return False
        h1, h2 = b1[3] - b1[1], b2[3] - b2[1]
        if h1 <= 0 or h2 <= 0:
            return False
        overlap = min(b1[3], b2[3]) - max(b1[1], b2[1])
        return overlap > 0 and overlap >= 0.4 * min(h1, h2)

    @staticmethod
    def _strip_price_suffix(label: str) -> str:
        """Strip trailing price fragment like ', 33.000' without naming currencies."""
        return re.sub(r"\s*,\s*[\d.,]+[^\w\s]*\s*$", "", str(label or "")).strip()

    @staticmethod
    def _is_input_el(el: dict) -> bool:
        cls_low = str(el.get("class") or "").lower()
        return bool(
            el.get("editable")
            or el.get("is_hint")
            or el.get("hint")
            or el.get("nearby_label")
            or "edittext" in cls_low
            or "autocompletetextview" in cls_low
        )

    @staticmethod
    def _point_inside_box(target_el: dict, box_el: dict, pad: int = 16) -> bool:
        tb = target_el.get("bounds")
        ob = box_el.get("bounds")
        if not (isinstance(tb, (list, tuple)) and len(tb) == 4 and isinstance(ob, (list, tuple)) and len(ob) == 4):
            return False
        cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
        return ob[0] - pad <= cx <= ob[2] + pad and ob[1] - pad <= cy <= ob[3] + pad

    def _post_tap_overlay_dismiss_note(
        self,
        name: str,
        args: dict,
        pre_elements: list[dict],
        post_elements: list[dict] | None,
        exec_result: Any,
        state: Any,
    ) -> str | None:
        """Detect when tapping an OCR-only background target merely dismissed an overlay."""
        if name not in ("click", "long_press") or not isinstance(post_elements, list):
            return None
        if getattr(exec_result, "status", "") != "success":
            return None
        meta = getattr(exec_result, "metadata", None) or {}
        if _action_had_no_effect(getattr(exec_result, "text_summary", ""), meta):
            return None
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        pre_el = None
        if isinstance(target, int) and not isinstance(target, bool):
            pre_el = next((e for e in pre_elements if isinstance(e, dict) and e.get("index") == target), None)
        if pre_el is None or not pre_el.get("is_ocr"):
            return None
        from artemis.mcp.action_executor import _fold

        lbl = _fold(str(pre_el.get("text") or "")).strip()
        tb = pre_el.get("bounds")
        if len(lbl) < 4 or not (isinstance(tb, (list, tuple)) and len(tb) == 4):
            return None
        # The tap opened text entry (keyboard up): the target worked, no overlay story.
        # Indexed elements carry no `focused` flag, so the keyboard is the signal.
        if any(isinstance(e, dict) and e.get("is_keyboard") for e in post_elements):
            return None
        pcx, pcy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
        boxes = [e["bounds"] for e in post_elements if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)
        for el in post_elements:
            if not isinstance(el, dict) or el.get("is_ocr") or el.get("is_keyboard"):
                continue
            eb = el.get("bounds")
            if not (isinstance(eb, (list, tuple)) and len(eb) == 4):
                continue
            if self._is_input_el(el):
                # A search/input page opened with the same placeholder near the same
                # spot: the tap reached its target, it did not just close an overlay.
                continue
            plbl = _fold(str(el.get("text") or el.get("hint") or el.get("content_desc") or "")).strip()
            if not plbl or (lbl not in plbl and plbl not in lbl):
                continue
            ecx, ecy = (eb[0] + eb[2]) / 2, (eb[1] + eb[3]) / 2
            if abs(ecx - pcx) <= sw * 0.15 and abs(ecy - pcy) <= sh * 0.15:
                shown = str(el.get("text") or pre_el.get("text") or "").strip()
                return (
                    f"Note: that tap dismissed an overlay/popup covering the screen; "
                    f"'{shown}' is now uncovered in the UI tree — tap it again to open it."
                )
        return None

    #: Taps whose point lies below this share of the height may land on a bar or
    #: sheet pinned over the bottom of a scrolling page.
    _CLIPPED_BAND_NORM = 780
    #: Half-height of the row band a recorded no-effect tap blocks (0-1000).
    _CLIPPED_ROW_HALF_NORM = 22
    #: CTA refusals for never-seen form picks on an unchanged screen before the
    #: guard gives up (L-100): keeps a form with unreadable rows from trapping.
    _FORM_UNSEEN_MAX_REFUSALS = 4

    @staticmethod
    def _norm_point(pt: Any) -> list[int] | None:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                return [max(0, min(1000, int(round(float(pt[0]))))), max(0, min(1000, int(round(float(pt[1])))))]
            except (TypeError, ValueError):
                return None
        return None

    @staticmethod
    def _screen_text_keys(elements: list[dict] | None) -> set[str]:
        return {
            str(e.get("text") or "").strip().lower()
            for e in (elements or [])
            if isinstance(e, dict) and str(e.get("text") or "").strip()
        }

    def _track_clipped_bottom_tap(
        self,
        name: str,
        exec_result: Any,
        meta: dict,
        pre_elements: list[dict] | None,
        post_elements: list[dict] | None,
        state: Any,
    ) -> None:
        """L-098: remember a no-effect tap in the bottom band of a scrolling page.

        A sheet or bar pinned over the page bottom (often absent from the
        accessibility tree) eats taps on the rows it covers while the tree still
        lists those rows. Rows are remembered by their vertical band, so a retap
        through another index or x on the same row is caught. The memory goes
        when the screen moves (scroll, new screen); waits keep it.
        """
        rows = getattr(self, "_clipped_tap_rows", None)
        if rows is None:
            rows = self._clipped_tap_rows = []
        if name.startswith("wait"):
            return
        post_keys = self._screen_text_keys(post_elements)
        if rows:
            ref = rows[-1].get("keys") or set()
            moved = name in ("swipe", "scroll", "press_key", "manage_app") and getattr(exec_result, "status", "") == "success"
            union = ref | post_keys
            if moved or not union or len(ref & post_keys) / len(union) < 0.8:
                rows.clear()
        if name not in ("click", "long_press") or getattr(exec_result, "status", "") != "success":
            return
        if not _action_had_no_effect(getattr(exec_result, "text_summary", "") or "", meta or {}):
            return
        pt = self._norm_point((meta or {}).get("target_coordinates"))
        if pt is None or pt[1] < self._CLIPPED_BAND_NORM:
            return
        if not getattr(state, "screen_scrollable", False):
            return  # nothing to scroll: a bottom button that does nothing is the executor's business
        rows.append({"y": pt[1], "keys": post_keys or self._screen_text_keys(pre_elements), "refused": False})
        del rows[:-6]

    def _clipped_bottom_retap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-098/L-099: refuse once a tap on a row a pinned bottom bar covers.

        Known up front when the list marks the target ``under_bar`` (the bar is
        in the tree, L-099); otherwise learned from a bottom-band tap that did
        nothing (L-098).
        """
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        under = self._under_bar_target(name, args, listed)
        if under is not None:
            seen = getattr(self, "_under_bar_refused", None)
            if seen is None:
                seen = self._under_bar_refused = set()
            key = (str(under.get("text") or ""), tuple(under.get("bounds") or ()))
            if key not in seen:
                seen.add(key)
                self._last_guard_event = {
                    "guard": "under_bottom_bar",
                    "target": args.get("target") or args.get("targets") or args.get("sequence"),
                    "target_desc": args.get("target_description") or args.get("target_descriptions"),
                    "under_bar": under.get("index"),
                }
                label = str(under.get("text") or "").strip()
                named = f" [{under.get('index')}] '{label}'" if label else f" [{under.get('index')}]"
                return (
                    f"Tap not sent:{named} lies under a bar pinned to the bottom of the screen "
                    "(marked 'under bottom bar' in the list), so the tap would land on the bar "
                    "instead. Scroll gently first (swipe direction='down') to lift it above the "
                    "bar, then tap it by its NEW index. Repeat this exact tap only if the "
                    "screenshot shows it clearly uncovered."
                )
        rows = getattr(self, "_clipped_tap_rows", None)
        if not rows:
            return None
        if name == "click_sequence":
            # L-100: every tap of a sequence, not only single taps (L-098 gap).
            points = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            points = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0)
        y_norms: list[float] = []
        for target in points:
            if isinstance(target, list) and len(target) == 1 and isinstance(target[0], int):
                target = target[0]
            if isinstance(target, int) and not isinstance(target, bool):
                el = next((e for e in (listed or []) if isinstance(e, dict) and e.get("index") == target), None)
                b = el.get("bounds") if isinstance(el, dict) else None
                if isinstance(b, (list, tuple)) and len(b) == 4 and sh > 0:
                    y_norms.append((b[1] + b[3]) / 2 * 1000.0 / sh)
            else:
                pt = self._norm_point(target)
                if pt is not None:
                    y_norms.append(pt[1])
        if not y_norms:
            return None
        keys = self._screen_text_keys(listed)
        for row in rows:
            if row["refused"] or all(abs(y - row["y"]) > self._CLIPPED_ROW_HALF_NORM for y in y_norms):
                continue
            ref = row.get("keys") or set()
            union = ref | keys
            if union and len(ref & keys) / len(union) < 0.8:
                continue
            row["refused"] = True
            self._last_guard_event = {
                "guard": "clipped_bottom_retap",
                "target": args.get("target") or args.get("targets") or args.get("sequence"),
                "target_desc": args.get("target_description"),
                "row_y": row["y"],
            }
            return (
                f"Tap not sent: a tap on this row (y\u2248{row['y']}) near the screen bottom already did nothing, "
                "and the screen has not moved since. Look at the screenshot around the \u25cb mark: a bar, "
                "sheet or button pinned to the bottom is probably drawn over this row, so taps land on it "
                "instead. Scroll gently first (swipe direction='down') to lift the row clear of the bottom "
                "bar, then tap it again on the new screen. If the target IS the bottom bar's own button, it "
                "is disabled: a required option is still unset. Repeat this exact tap only if you are sure "
                "nothing covers it."
            )
        return None

    def _under_bar_target(self, name: str, args: dict, listed: list[dict] | None) -> dict | None:
        """The listed element marked ``under_bar`` that this tap would hit, if any."""
        if not isinstance(listed, list):
            return None
        by_idx = {e.get("index"): e for e in listed if isinstance(e, dict)}
        targets: list[Any] = []
        if name == "click_sequence":
            targets = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            targets = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        for t in targets:
            if isinstance(t, list) and len(t) == 1:
                t = t[0]
            if isinstance(t, int) and not isinstance(t, bool):
                el = by_idx.get(t)
                if isinstance(el, dict) and el.get("under_bar"):
                    return el
                continue
            pt = self._norm_point(t)
            if pt is None or sw <= 0 or sh <= 0:
                continue
            px, py = pt[0] * sw / 1000.0, pt[1] * sh / 1000.0
            hits = [
                e for e in listed
                if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
                and e["bounds"][0] <= px <= e["bounds"][2] and e["bounds"][1] <= py <= e["bounds"][3]
            ]
            # A point on the bar's own content (its button, an OCR line) is a real bar tap.
            if hits and all(e.get("under_bar") for e in hits):
                return min(hits, key=lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1]))
        return None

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

    @staticmethod
    def _tap_in_bottom_band(args: dict, elements: list[dict], screen_h: int) -> bool:
        """True when a tap lands in the bottom 15% of the screen (primary CTA band)."""
        targ = (args or {}).get("target")
        if isinstance(targ, list) and len(targ) == 1:
            targ = targ[0]
        if isinstance(targ, int) and not isinstance(targ, bool):
            el = next((e for e in elements if isinstance(e, dict) and e.get("index") == targ), None)
            b = el.get("bounds") if isinstance(el, dict) else None
            return bool(isinstance(b, (list, tuple)) and len(b) == 4 and b[1] >= screen_h * 0.85)
        if isinstance(targ, (list, tuple)) and len(targ) >= 2:
            try:
                return float(targ[1]) >= 850  # normalized 0-1000
            except (TypeError, ValueError):
                return False
        seq = (args or {}).get("sequence") or []
        if seq and isinstance(seq[-1], (list, tuple)) and len(seq[-1]) >= 2:
            try:
                return float(seq[-1][1]) >= 850
            except (TypeError, ValueError):
                return False
        return False

    def _update_form_selection_evidence(
        self,
        pre_elements: list[dict],
        post_elements: list[dict] | None,
        name: str,
        args: dict,
        exec_result: Any,
        state: Any,
    ) -> str | None:
        """Track whether user-selected form options appear checked after actions."""
        pending = getattr(self, "_pending_form_selections", None)
        if not pending or not isinstance(post_elements, list):
            return None
        from artemis.mcp.action_executor import _fold

        meta = getattr(exec_result, "metadata", None) or {}
        no_effect = _action_had_no_effect(getattr(exec_result, "text_summary", ""), meta)
        boxes = [e["bounds"] for e in post_elements if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)

        tap_action = name in ("click", "click_sequence", "long_press")
        action_ok = getattr(exec_result, "status", "") == "success"

        def _txt(e: dict) -> str:
            return _fold(self._strip_price_suffix(str(e.get("text") or e.get("content_desc") or ""))).strip()

        def _box(e: dict) -> tuple[int, int, int, int] | None:
            b = e.get("bounds") if isinstance(e, dict) else None
            if isinstance(b, (list, tuple)) and len(b) == 4:
                return int(b[0]), int(b[1]), int(b[2]), int(b[3])
            return None

        pre_list = [e for e in (pre_elements or []) if isinstance(e, dict) and not e.get("is_keyboard")]
        post_list = [e for e in post_elements if isinstance(e, dict) and not e.get("is_keyboard")]
        pending_folds = {
            _fold(self._strip_price_suffix(sel.get("label", ""))).strip() for sel in pending
        } - {""}

        # The form was left (CTA succeeded, BACK, sheet closed): the selections
        # belong to a screen that no longer exists, so stop guarding them. Only a
        # successful tap/BACK that REPLACED the screen counts; a scroll that hides
        # the labels is not leaving the form.
        if action_ok and (tap_action or name == "press_key"):
            pre_texts = {_txt(e) for e in pre_list} - {""}
            post_texts = {_txt(e) for e in post_list} - {""}
            pre_had = bool(pending_folds & pre_texts)
            post_has = bool(pending_folds & post_texts)
            # The CTA is often tapped while the chosen rows are scrolled out of
            # view, so a tap in the bottom bar band (or BACK) counts as leaving the
            # form even when no chosen label was visible right before it.
            left_via_bottom = name == "press_key" or self._tap_in_bottom_band(args, pre_list, sh)
            if (pre_had or left_via_bottom) and pre_texts:
                shared = len(pre_texts & post_texts) / max(1, len(pre_texts))
                # L-100: a CTA tap that makes the app jump to a group still
                # missing a pick changes most of the screen too; that is the
                # same form. With the form remembered, its titles / unpicked
                # options decide (a cart may repeat the picked labels);
                # otherwise a picked label still on screen means the form.
                shows = self._screen_shows_form(post_list) if shared < 0.3 else True
                if shows is False or (shows is None and not post_has):
                    self._clear_form_memory()
                    return None

        # Small non-OCR nodes before the action, keyed by position. A node counts
        # as a NEW tick indicator only when the option label itself did not move
        # (a scroll shifts every node and must never verify anything).
        pre_small_sigs = {
            b
            for e in pre_list
            if not e.get("is_ocr")
            and (b := _box(e)) is not None
            and (b[2] - b[0]) <= sw * 0.12
            and (b[3] - b[1]) <= sh * 0.08
        }
        pre_label_boxes: dict[str, list[tuple[int, int, int, int]]] = {}
        for e in pre_list:
            t = _txt(e)
            b = _box(e)
            if t and b is not None and t in pending_folds:
                pre_label_boxes.setdefault(t, []).append(b)
        tol = max(6, int(sh * 0.004))

        tap_desc = _fold(str(args.get("target_description") or ""))
        target_el = None
        targ = args.get("target")
        if isinstance(targ, list) and len(targ) == 1:
            targ = targ[0]
        if isinstance(targ, int) and not isinstance(targ, bool):
            target_el = next((e for e in pre_list if e.get("index") == targ), None)

        bottom_note: str | None = None
        for sel in pending:
            lbl_fold = _fold(self._strip_price_suffix(sel.get("label", ""))).strip()
            if not lbl_fold:
                continue
            label_els = [e for e in post_list if _txt(e) == lbl_fold]
            if not label_els:
                continue
            sel["seen"] = True
            for le in label_els:
                lb = _box(le)
                if lb is None:
                    continue
                # Accessibility state is evidence on any screen.
                if str(le.get("checked") or "").strip().lower() == "true" or str(le.get("selected") or "").strip().lower() == "true":
                    sel["verified"] = True
                row_els = [e for e in post_list if e is not le and self._elements_share_row(le, e)]
                for rc in row_els:
                    if str(rc.get("checked") or "").strip().lower() == "true" or str(rc.get("selected") or "").strip().lower() == "true":
                        sel["verified"] = True
                label_still = any(
                    all(abs(a - b) <= tol for a, b in zip(pb, lb)) for pb in pre_label_boxes.get(lbl_fold, [])
                )
                if tap_action and action_ok and label_still:
                    row_top, row_bot = lb[1] - int(sh * 0.015), lb[3] + int(sh * 0.015)
                    for rc in row_els:
                        rb = _box(rc)
                        if (
                            rb is not None
                            and not rc.get("is_ocr")
                            and (rb[2] - rb[0]) <= sw * 0.12
                            and (rb[3] - rb[1]) <= sh * 0.08
                            and rb[2] <= lb[0] + sw * 0.05
                            and rb[1] >= row_top
                            and rb[3] <= row_bot
                            and rb not in pre_small_sigs
                        ):
                            # A small indicator appeared beside this unmoved label after a tap.
                            sel["verified"] = True
                if no_effect and name in ("click", "long_press"):
                    tapped_this = (lbl_fold in tap_desc) or (target_el is not None and self._elements_share_row(target_el, le))
                    if tapped_this and lb[3] >= sh * 0.82:
                        sel["no_effect_near_bottom"] = True
                        bottom_note = (
                            f"Note: '{sel['label']}' sits close to the bottom bar where taps can be clipped; "
                            "scroll gently (direction='down') to lift it clear of the bottom bar before tapping again."
                        )
        return bottom_note

    def _check_pending_form_selections_guard(
        self,
        name: str,
        args: dict,
        state: Any,
        *,
        index_elements: list[dict] | None = None,
        context: str = "cta",
    ) -> str | None:
        """Refuse once if user-selected form options were never seen or failed near bottom bar."""
        pending = getattr(self, "_pending_form_selections", None)
        if not pending:
            return None
        if context == "complete":
            if str((args or {}).get("status", "")).lower() != "completed":
                return None
        elif name not in ("click", "click_sequence"):
            return None

        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list) or not listed:
            return None
        boxes = [e["bounds"] for e in listed if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)

        if context == "cta":
            # Only guard when clicking a primary bottom bar CTA (never interfere with normal scrolling/picking).
            is_bottom_cta = False
            if name == "click":
                targ = args.get("target")
                if isinstance(targ, list) and len(targ) == 1:
                    targ = targ[0]
                if isinstance(targ, int) and not isinstance(targ, bool):
                    tel = next((e for e in listed if isinstance(e, dict) and e.get("index") == targ), None)
                    tb = tel.get("bounds") if isinstance(tel, dict) else None
                    if isinstance(tb, (list, tuple)) and len(tb) == 4 and tb[1] >= sh * 0.85 and (tb[2] - tb[0]) >= sw * 0.25:
                        is_bottom_cta = True
                elif isinstance(targ, (list, tuple)) and len(targ) >= 2 and float(targ[1]) >= 850:
                    is_bottom_cta = True
            elif name == "click_sequence":
                seq = args.get("sequence") or []
                if seq and isinstance(seq[-1], (list, tuple)) and len(seq[-1]) >= 2 and float(seq[-1][1]) >= 850:
                    is_bottom_cta = True
            if not is_bottom_cta:
                return None

        # Any user pick without evidence of being applied: never seen (below the
        # fold), seen but not tapped, or tapped without effect. Refused once per
        # set, so an app that exposes no tick signal at all costs one turn only.
        missing = [sel for sel in pending if not sel.get("verified")]
        if not missing:
            return None

        sig = frozenset(sel["label"] for sel in missing)
        refused = getattr(self, "_form_selection_refused", None)
        if not isinstance(refused, set):
            refused = self._form_selection_refused = set()
        unseen_now = [sel for sel in missing if not sel.get("seen")]
        if unseen_now:
            # L-100 step 2: a pick never seen on screen is refused up to twice; the
            # third try passes only when the screen changed between refusals (the
            # model looked for it), so resending the CTA alone cannot skip it. A
            # hard cap keeps a form whose rows are never readable from trapping.
            hist = getattr(self, "_form_unseen_refusals", None)
            if not isinstance(hist, list):
                hist = self._form_unseen_refusals = []
            keys = frozenset(self._screen_text_keys(listed))
            if len(hist) >= 2:
                moved = any(k != hist[0] for k in [*hist[1:], keys])
                if moved or len(hist) >= self._FORM_UNSEEN_MAX_REFUSALS:
                    return None
            hist.append(keys)
        elif sig in refused:
            return None
        else:
            # Only the seen-but-unticked refusal is once per set: a refusal for a
            # never-seen pick must not use up the later "no tick seen" one.
            refused.add(sig)
        self._last_guard_event = {
            "guard": "pending_form_selections",
            "context": context,
            "unverified": [sel["label"] for sel in missing],
            "reasons": [
                "no_effect_near_bottom"
                if sel.get("no_effect_near_bottom")
                else ("seen_not_confirmed" if sel.get("seen") else "not_seen_yet")
                for sel in missing
            ],
        }
        unconfirmed = [sel["label"] for sel in missing if sel.get("seen")]
        parts = []
        if unseen_now:
            parts.append(
                "not on screen yet (scroll to them): "
                + ", ".join(self._form_pick_phrase(sel, listed, with_direction=True) for sel in unseen_now[:4])
            )
        if unconfirmed:
            parts.append(
                "visible but no tick seen after a tap (tap each one; if it sits under a bottom bar, "
                "scroll gently first): " + ", ".join(f"'{t}'" for t in unconfirmed[:4])
            )
        return (
            "Action paused: the user's form choices are not all applied yet - "
            + "; ".join(parts)
            + ". Check the screenshot: if they already show as selected, repeat this action."
        )

    # --- L-100: memory of an answered form (groups, order, picks) ---

    def _clear_form_memory(self) -> None:
        """The form was left: forget its picks, groups and refusal history."""
        self._pending_form_selections = []
        self._form_selection_refused = set()
        self._form_memory = None
        self._form_unseen_refusals = []

    def _label_fold(self, text: Any) -> str:
        from artemis.mcp.action_executor import _fold

        return _fold(self._strip_price_suffix(str(text or ""))).strip()

    def _remember_form_answer(self, norm_args: dict[str, Any], answer: dict[str, Any]) -> None:
        """Keep the answered form's groups in screen order with the user's picks."""
        chosen_by_title: dict[str, list[str]] = {}
        for gs in answer.get("group_selections") or []:
            if isinstance(gs, dict):
                chosen_by_title[str(gs.get("title") or "")] = [
                    str(x) for x in (gs.get("labels") or []) if str(x or "").strip()
                ]
        groups: list[dict[str, Any]] = []
        by_title: dict[str, dict[str, Any]] = {}
        for opt in norm_args.get("options") or []:
            if not isinstance(opt, dict) or "kind" in opt or not opt.get("label"):
                continue
            title = str(opt.get("group") or "").strip()
            g = by_title.get(title)
            if g is None:
                new_g: dict[str, Any] = {"title": title, "options": [], "chosen": []}
                g = by_title[title] = new_g
                groups.append(g)
            g["options"].append(str(opt["label"]))
        if not groups:
            self._form_memory = None
            return
        if chosen_by_title:
            for g in groups:
                g["chosen"] = list(chosen_by_title.get(g["title"], []))
        else:
            picked = [str(x) for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else []))]
            for g in groups:
                g["chosen"] = [lb for lb in picked if lb in g["options"]]
        self._form_memory = {"groups": groups, "auto_answered": set()}
        self._form_unseen_refusals = []

    def _visible_text_folds(self, elements: list[dict] | None) -> set[str]:
        return {
            t
            for e in (elements or [])
            if isinstance(e, dict) and not e.get("is_keyboard")
            and (t := self._label_fold(e.get("text") or e.get("content_desc")))
        }

    def _screen_shows_form(self, elements: list[dict] | None) -> bool | None:
        """Whether the answered form is on screen; ``None`` when no form is remembered.

        On the form: an element whose FULL text is one of its group titles, or at
        least two of its options the user did NOT pick (a cart or checkout repeats
        only the picked ones). Exact matches only: substrings would count summary
        lines that quote an option.
        """
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not mem.get("groups"):
            return None
        texts = self._visible_text_folds(elements)
        titles = {self._label_fold(g.get("title")) for g in mem["groups"]} - {""}
        if titles & texts:
            return True
        unpicked: set[str] = set()
        for g in mem["groups"]:
            chosen = {self._label_fold(c) for c in g.get("chosen") or []}
            unpicked |= {self._label_fold(o) for o in g.get("options") or []} - chosen
        unpicked.discard("")
        return len(unpicked & texts) >= 2

    def _form_group_direction(self, group_title: str, elements: list[dict] | None) -> str | None:
        """'below' / 'above' when ``group_title`` lies past the groups on screen."""
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not group_title:
            return None
        groups = mem.get("groups") or []
        want = self._label_fold(group_title)
        pos = next((i for i, g in enumerate(groups) if self._label_fold(g.get("title")) == want), None)
        if pos is None:
            return None
        texts = self._visible_text_folds(elements)
        visible = [
            i
            for i, g in enumerate(groups)
            if (self._label_fold(g.get("title")) in texts)
            or ({self._label_fold(o) for o in g.get("options") or []} & texts)
        ]
        if not visible or pos in visible:
            return None
        if pos > max(visible):
            return "below"
        if pos < min(visible):
            return "above"
        return None

    def _form_pick_phrase(self, sel: dict, elements: list[dict] | None, *, with_direction: bool) -> str:
        group = str(sel.get("group") or "").strip()
        text = f"{group} → '{sel['label']}'" if group else f"'{sel['label']}'"
        if with_direction:
            where = self._form_group_direction(group, elements)
            if where == "below":
                text += " (below: swipe direction='down')"
            elif where == "above":
                text += " (above: swipe direction='up')"
        return text

    def _form_choice_reminder(self, elements: list[dict] | None) -> str | None:
        """Per-turn tail line: the user's form picks not confirmed on screen yet."""
        pending = getattr(self, "_pending_form_selections", None) or []
        todo = [s for s in pending if isinstance(s, dict) and not s.get("verified")]
        if not todo:
            return None
        shows = self._screen_shows_form(elements)
        if shows is False:
            return None
        if shows is None:
            texts = self._visible_text_folds(elements)
            if not any(self._label_fold(s.get("label")) in texts for s in pending):
                return None
        # Direction only for picks never seen: a seen row the model did not tick
        # gets no scroll-back hint (it may already be ticked without a signal).
        items = "; ".join(
            self._form_pick_phrase(s, elements, with_direction=not s.get("seen")) for s in todo[:6]
        )
        return (
            f"User's form choices still to apply: {items}. Check the screenshot first: "
            "leave any that already shows as selected."
        )

    def _form_reask_decision(
        self, norm_args: dict[str, Any], elements: list[dict] | None
    ) -> tuple[str, str]:
        """How to handle a ``form_options`` question about an already answered form.

        Returns ``("new", "")`` for a question about other groups, ``("card", reason)``
        to show the card again, or ``("auto", tool_msg)`` to hand the model the
        user's earlier answer without asking.
        """
        mem = getattr(self, "_form_memory", None)
        if norm_args.get("kind") != "form_options" or not isinstance(mem, dict) or not mem.get("groups"):
            return "new", ""
        asked: dict[str, list[str]] = {}
        for opt in norm_args.get("options") or []:
            if isinstance(opt, dict) and "kind" not in opt and opt.get("label"):
                asked.setdefault(str(opt.get("group") or "").strip(), []).append(str(opt["label"]))
        if not asked:
            return "new", ""
        mem_groups = mem["groups"]
        matched: list[dict[str, Any]] = []
        for title, labels in asked.items():
            tf = self._label_fold(title)
            hit = next((g for g in mem_groups if tf and self._label_fold(g.get("title")) == tf), None)
            if hit is None:
                lf = {self._label_fold(x) for x in labels} - {""}
                need = min(2, len(lf)) or 1
                counts = [len(lf & {self._label_fold(o) for o in g.get("options") or []}) for g in mem_groups]
                best_n = max(counts, default=0)
                # Groups sharing one option set (a topping list per cup) tie: no guess.
                if best_n >= need and counts.count(best_n) == 1:
                    hit = mem_groups[counts.index(best_n)]
            if hit is None:
                return "new", ""
            if hit not in matched:
                matched.append(hit)
        if any(not g.get("chosen") for g in matched):
            return "card", "group_left_empty"
        from artemis.mcp.action_executor import _is_false

        chosen_folds = {self._label_fold(c) for g in matched for c in g.get("chosen") or []}
        for e in elements or []:
            if (
                isinstance(e, dict)
                and _is_false(e.get("enabled"))
                and self._label_fold(e.get("text") or e.get("content_desc")) in chosen_folds
            ):
                return "card", "chosen_option_disabled"
        done = mem.get("auto_answered")
        if not isinstance(done, set):
            done = mem["auto_answered"] = set()
        keys = {mem_groups.index(g) for g in matched}
        if keys & done:
            return "card", "already_auto_answered"
        done.update(keys)
        parts = "; ".join(
            f"{g.get('title') or 'Options'} -> " + ", ".join(repr(c) for c in g.get("chosen") or [])
            for g in matched
        )
        return "auto", (
            f"Not asked again: the user already answered these groups: {parts}. Apply those exact "
            "choices on the current screen (scroll inside the form to reach each group). The app "
            "may have jumped to a group that still lacks a pick: that is where to tap, not a reason "
            "to ask again."
        )

    def _mis_aimed_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-084: refuse once a tap whose description names another listed element.

        The model sends an index plus its own description; only the index decides
        where the tap lands. When the description names a different element of
        the same list ("Food") and not the one at the index ("Car"), the tap is
        not sent and the model gets both indices. An unlabeled target, or a
        description naming nothing in the list, is left alone: wording may differ
        from the app's language, so only an exact label match counts.
        """
        if name not in ("click", "long_press", "input_text"):
            return None
        desc = str(args.get("target_description") or "").strip()
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if not desc or not isinstance(target, int) or isinstance(target, bool):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        from artemis.mcp.action_executor import _fold

        def _label(el: dict) -> str:
            return " ".join(
                str(
                    el.get("text")
                    or el.get("content_desc")
                    or el.get("hint")
                    or el.get("nearby_label")
                    or ""
                ).split()
            )

        target_el = next(
            (el for el in listed if isinstance(el, dict) and el.get("index") == target), None
        )
        if target_el is None:
            logger.debug(f"Mis-aim check: index {target} not in the turn's list ({len(listed)} items)")
            return None
        own = _fold(_label(target_el))
        aimed = _fold(desc)
        if own and own in aimed:
            return None
        # A filled input's text is its value, not its name: its hint / nearby
        # label names it (run 14f76ca1 refused "Phone number field" on a field
        # holding "0912000333"). Any of the element's names matching passes.
        names = [
            _fold(" ".join(str(target_el.get(k) or "").split()))
            for k in ("text", "content_desc", "hint", "nearby_label", "resource_id")
        ]
        aimed_nospace = re.sub(r"\s+", "", aimed)
        name_words = set()
        for nm in names:
            if len(nm) >= 2 and nm in aimed:
                return None
            nm_nospace = re.sub(r"\s+", "", nm)
            if len(nm_nospace) >= 4 and (nm_nospace in aimed_nospace or aimed_nospace in nm_nospace):
                return None
            name_words |= set(re.findall(r"[^\W_]{3,}", nm))
        if name_words & set(re.findall(r"[^\W_]{3,}", aimed)):
            return None
        best: tuple[int, dict] | None = None
        for el in listed:
            if not isinstance(el, dict) or el is target_el or el.get("is_keyboard"):
                continue
            if name != "input_text" and self._is_input_el(el):
                continue  # Never redirect a tap onto an input/search field (b95ea0d0 Turns 15-16)
            lab = _fold(_label(el))
            lab_no_price = _fold(self._strip_price_suffix(_label(el)))
            candidates_lab = [lab] + ([lab_no_price] if lab_no_price and lab_no_price != lab else [])
            for cand_lab in candidates_lab:
                if len(cand_lab) < 3 or cand_lab == own:
                    continue
                if re.search(r"(?<!\w)" + re.escape(cand_lab) + r"(?!\w)", aimed):
                    if best is None or len(cand_lab) > best[0]:
                        best = (len(cand_lab), el)
        if best is None:
            return self._unseen_target_tap(
                desc, target, target_el, listed, state, aimed, own, _label, action_name=name
            )
        if not own and (
            self._elements_share_row(target_el, best[1])
            or self._point_inside_box(target_el, best[1])
        ):
            return None  # adjacent or enclosed label names this unlabeled option/add button
        if not own and any(
            not self._is_input_el(el)
            and self._point_inside_box(target_el, el)
            and (
                len(_fold(self._strip_price_suffix(_label(el)))) >= 3
                and re.search(
                    r"(?<!\w)" + re.escape(_fold(self._strip_price_suffix(_label(el)))) + r"(?!\w)",
                    aimed,
                )
            )
            for el in listed
            if isinstance(el, dict) and el is not target_el and not el.get("is_keyboard")
        ):
            return None
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None  # said twice: the model insists, never trap it
        refused.add(key)
        other = best[1]
        what = f"'{_label(target_el)}'" if own else "an unlabeled control"
        extra_hint = "Send the index of the element you mean."
        tb = target_el.get("bounds")
        ob = other.get("bounds")
        if (
            isinstance(tb, (list, tuple))
            and len(tb) == 4
            and isinstance(ob, (list, tuple))
            and len(ob) == 4
        ):
            boxes = [
                el["bounds"]
                for el in listed
                if isinstance(el, dict)
                and isinstance(el.get("bounds"), (list, tuple))
                and len(el["bounds"]) == 4
            ]
            dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
            sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
            sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)
            h_ov = min(tb[2], ob[2]) - max(tb[0], ob[0])
            same_row = self._elements_share_row(target_el, other)
            if not own and not same_row and h_ov < -sw * 0.12:
                extra_hint = (
                    f"[{target}] is in a different column/card from [{other.get('index')}]. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') if its own button is covered or cut off."
                )
            elif own and h_ov > 0 and abs((tb[1] + tb[3]) / 2 - (ob[1] + ob[3]) / 2) < sh * 0.14:
                extra_hint = (
                    f"[{target}] may be covering part of [{other.get('index')}]'s card. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') to uncover it."
                )
        self._last_guard_event = {
            "guard": "mis_aimed_tap",
            "reason": "named_other_element",
            "target": target,
            "target_desc": desc,
            "matched_index": other.get("index"),
            "matched_text": _label(other),
            "matched_bounds": other.get("bounds"),
        }
        return (
            f"Tap not sent: you described the target as '{desc}', but [{target}] is "
            f"{what}. '{_label(other)}' is [{other.get('index')}]. {extra_hint}"
        )

    def _unseen_target_tap(
        self,
        desc: str,
        target: int,
        target_el: dict,
        listed: list,
        state: Any,
        aimed: str,
        own: str,
        label_fn: Any,
        action_name: str = "",
    ) -> str | None:
        """L-084: the description names something this screen does not show.

        Only while more of the screen may be hidden (scrollable, or a keyboard
        open): the model is about to use another element in place of a target
        it cannot see (run 561ca3db: "Phone field" sent to [10] "Company", then
        to [8], an unlabeled picture). Refused once; the same call goes through.
        """
        keyboard_open = any(isinstance(el, dict) and el.get("is_keyboard") for el in listed)
        logger.debug(
            f"Unseen-target check [{target}] '{desc}': own={own!r} keyboard={keyboard_open} "
            f"scrollable={getattr(state, 'screen_scrollable', None)} listed={len(listed)}"
        )
        if not keyboard_open and getattr(state, "screen_scrollable", None) is not True:
            return None
        words = {w for w in re.findall(r"\w{3,}", aimed)}
        if not words:
            return None
        from artemis.mcp.action_executor import _fold

        screen_text = " ".join(
            _fold(label_fn(el)) for el in listed if isinstance(el, dict) and not el.get("is_keyboard")
        )
        # While the keyboard is open, input_text targets the active field: skip
        # unseen-word checks when the target is already focused or when the UI tree
        # exposed no editable form fields (e.g. a search box read only via OCR), so
        # multi-field forms with XML input nodes ("Phone" vs "Company") stay protected.
        if action_name == "input_text" and keyboard_open:
            has_xml_input = any(
                isinstance(el, dict)
                and not el.get("is_keyboard")
                and (bool(el.get("editable")) or "edittext" in str(el.get("class") or "").lower())
                for el in listed
            )
            if bool(target_el.get("focused")) or not has_xml_input:
                return None
        # input_text aimed at something that is not an input field (a search "bar"
        # drawn as text): the executor taps it once and types only if an input
        # field takes focus (L-093), so the wording check would only cost a turn
        # (db7586c2 turn 3: "search bar" vs "What shall we deliver?"). Input
        # fields themselves stay checked ("Phone" typed into "Company", 561ca3db).
        if action_name == "input_text" and not (
            bool(target_el.get("editable"))
            or "edittext" in str(target_el.get("class") or "").lower()
            or "autocompletetextview" in str(target_el.get("class") or "").lower()
            or target_el.get("is_ocr")
            or target_el.get("hint")
        ):
            return None
        unseen = sorted(w for w in words if w not in screen_text)
        if not unseen:
            return None
        if own:
            if words & set(re.findall(r"\w{3,}", own)):
                return None
            what = f"[{target}] is '{label_fn(target_el)}'"
        else:
            bounds = target_el.get("bounds")
            width = getattr(getattr(self.ctx, "device", None), "device_width", None) or 0
            if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and width):
                return None
            if (bounds[2] - bounds[0]) < 0.2 * width:
                return None  # a small icon: described by its purpose, not checkable here
            what = f"[{target}] is an unlabeled control (check the screenshot: is it really that?)"
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None
        refused.add(key)
        self._last_guard_event = {
            "guard": "unseen_target_tap",
            "reason": "words_not_on_screen",
            "target": target,
            "target_desc": desc,
            "unseen_words": unseen[:6],
        }
        how = "close the keyboard (press_key BACK) and scroll" if keyboard_open else "scroll"
        return (
            f"Tap not sent: you described the target as '{desc}', but {what}, and nothing on "
            f"this screen is called that. If it is not on screen yet, find it first: {how} "
            "(direction='down'), then use its index. Do not use another element in its place. "
            "If this element really is what you mean, send the same action again."
        )

    async def _rule_check_tap(
        self, name: str, args: dict, raw: Any, state: Any
    ) -> str | None:
        """The model's own rule declaration on a tap (L-083); a refusal note, or None to tap.

        'yes' cancels the tap, 'unsure' asks the user on a card (answer remembered
        for the same target and effect), 'no' lets it through. No extra model call.
        """
        if name not in RULE_CHECK_ACTIONS or not self._rule_check_armed():
            return None
        parsed = parse_rule_check(raw)
        target = str(args.get("target_description") or args.get("target_text") or args.get("target") or "")
        self._log_rule_check(name, target, raw, parsed)
        if parsed is None:
            return (
                "Tap not sent: while the USER RULES forbid something, every tap carries "
                "rule_check={effect: what this tap will do, violates: 'no'|'unsure'|'yes'}. "
                "Add it and send the tap again."
            )
        effect, verdict = parsed
        if verdict == "no":
            return None
        key = f"{target.casefold()}|{effect.casefold()}"
        if not isinstance(getattr(self, "_rule_tap_answers", None), dict):
            self._rule_tap_answers = {}
        if not isinstance(getattr(self, "_rule_tap_refusals", None), dict):
            self._rule_tap_refusals = {}
        known = self._rule_tap_answers.get(key)
        if verdict == "yes" and known is not True:
            self._rule_tap_refusals[key] = self._rule_tap_refusals.get(key, 0) + 1
            if self._rule_tap_refusals[key] == 1 or known is False:
                self._forbidden_tap_blocked = True
                return (
                    f"Tap not sent: you declared that this tap ('{effect}') breaks the USER RULES. "
                    "Do not tap it. If the task cannot go further without it, stop here with "
                    "report_task_status and say which step the user must do themselves."
                )
            # Asked for the same forbidden tap again: the rules and a later user
            # instruction may conflict, so the user decides instead of a loop.
        if known is True:
            return None
        if known is False:
            self._forbidden_tap_blocked = True
            return f"Tap not sent: the user already refused '{effect}'. Do not tap it; continue another way or report."
        if not getattr(self, "user_choice_enabled", False):
            self._forbidden_tap_blocked = True
            return (
                f"Tap not sent: you are unsure whether '{effect}' breaks the USER RULES and the "
                "user cannot be asked. Do not tap it; report what is left for the user."
            )
        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        rules_text = "; ".join((getattr(self.user_rules, "must_not", None) or [])[:4])
        answer, _ = await wait_for_user_choice(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind=CONFIRM_TAP_KIND,
            question=(
                f"AI muốn bấm '{target or effect}' ({effect}) dù tự nhận là vi phạm luật của bạn. Cho bấm?"
                if verdict == "yes"
                else f"AI không chắc có được bấm '{target or effect}' không ({effect}). Cho bấm?"
            ),
            options=[
                {"id": "1", "label": "Cho bấm"},
                {"id": "2", "label": "Không bấm"},
            ],
            reason=f"Luật của bạn: {rules_text}",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            self._rule_tap_answers[key] = True
            return None
        if answer.get("type") == "custom":
            text = str(answer.get("text") or "").strip()
            ledger_ = getattr(self.ctx, "transcript_ledger", None)
            self._note_user_instruction(text, ledger_.elapsed_label() if ledger_ is not None else "")
            return f'Tap not sent. The user answered: "{text}". Do what the user said.'
        self._rule_tap_answers[key] = False
        self._forbidden_tap_blocked = True
        return (
            f"Tap not sent: the user refused '{effect}'. Do not tap it; continue another way "
            "or stop with report_task_status."
        )

    def _log_rule_check(self, name: str, target: str, raw: Any, parsed: tuple[str, str] | None) -> None:
        """Appends every declaration to rule_checks.jsonl: measures how the model judges taps."""
        engine = getattr(self.ctx, "data_engine", None)
        base = getattr(engine, "base_dir", None) if engine is not None else None
        if not base:
            return
        try:
            line = json.dumps(
                {
                    "t": time.time(),
                    "action": name,
                    "target": target,
                    "effect": parsed[0] if parsed else None,
                    "violates": parsed[1] if parsed else None,
                    "raw": raw if parsed is None else None,
                },
                ensure_ascii=False,
                default=str,
            )
            with open(Path(base) / "rule_checks.jsonl", "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def _note_user_instruction(self, text: str, offset_label: str = "") -> None:
        """Pins an instruction the user typed during the run to every later turn (L-082)."""
        text = (text or "").strip()
        if not text:
            return
        if getattr(self, "user_rules", None) is None:
            self.user_rules = UserRules()
        self.user_rules.add_note(text, offset_label)

    def _check_completion_verification(
        self, args: dict, state: State | None, xml_list: str | None
    ) -> str | None:
        """Verifies ``report_task_status(checks=...)`` against MUST DO (L-088).

        Returns an error string to reject completion on first mismatch / ungrounded
        claims; when the model persists with a mismatch on a follow-up report,
        rewrites ``args`` in-place to ``status='failed'`` and returns None.
        When repeated ``ungrounded`` reports occur without any ``match='no'`` or
        blocked forbidden tap, allows completion marked ``verified=False``.
        """
        if not self._completion_checks_armed():
            return None
        rules = getattr(self, "user_rules", None)
        must_do = list(getattr(rules, "must_do", None) or ())
        if not must_do:
            return None
        ctx = getattr(self, "ctx", None)
        raw_obs = getattr(ctx, "last_raw_observation", None) if ctx is not None else None
        checks_raw = args.get("checks")
        parsed_any = parse_completion_checks(checks_raw)
        if parsed_any and any(c["match"] == "no" for c in parsed_any):
            self._completion_mismatch_seen = True
        verdict = verify_completion_checks(
            checks_raw,
            must_do,
            xml_list=xml_list,
            state=state,
            raw_obs=raw_obs,
            typed_history=getattr(self, "_typed_field_history", None),
            executor=getattr(self, "executor", None),
        )
        if verdict is None:
            self._completion_verified = True
            self._completion_unverified_checks = []
            return None
        kind, detail = verdict
        if kind == "mismatch":
            self._completion_mismatch_seen = True
            attempts = int(getattr(self, "_completion_mismatch_attempts", 0) or 0) + 1
            self._completion_mismatch_attempts = attempts
            if attempts == 1:
                return (
                    f"Completion not accepted yet (L-088): {detail}. Fix the mismatched value "
                    "or unit on the device before reporting completed."
                )
            self._completion_verified = False
            args["status"] = "failed"
            orig_exp = str(args.get("explanation") or "").strip()
            fail_line = f"Completion failed verification ({detail})."
            args["explanation"] = f"{fail_line}\n\n{orig_exp}".strip() if orig_exp else fail_line
            return None
        refusals = int(getattr(self, "_completion_check_refusals", 0) or 0) + 1
        self._completion_check_refusals = refusals
        if refusals >= 3:
            parsed = parsed_any
            has_mismatch = bool(
                (parsed and any(c["match"] == "no" for c in parsed))
                or getattr(self, "_completion_mismatch_seen", False)
            )
            forbidden_blocked = bool(getattr(self, "_forbidden_tap_blocked", False))
            if kind == "ungrounded" and not has_mismatch and not forbidden_blocked:
                unverified = [
                    str(c.get("on_screen") or "").strip()
                    for c in (parsed or ())
                    if str(c.get("on_screen") or "").strip()
                    and str(c.get("on_screen") or "").strip().casefold() != "not_on_screen"
                ]
                self._completion_verified = False
                self._completion_unverified_checks = unverified
                unverified_label = ", ".join(unverified) if unverified else detail
                orig_exp = str(args.get("explanation") or "").strip()
                note_line = f"Chưa xác minh được: {unverified_label}"
                args["explanation"] = (
                    f"{orig_exp}\n\n{note_line}".strip() if orig_exp else note_line
                )
                return None
            self._completion_verified = False
            args["status"] = "failed"
            orig_exp = str(args.get("explanation") or "").strip()
            fail_line = f"Completion check failed after repeated unverified reports ({detail})."
            args["explanation"] = f"{fail_line}\n\n{orig_exp}".strip() if orig_exp else fail_line
            return None
        return detail

    async def _extract_user_rules(self, llm: Any, corrections: list[str]) -> UserRules | None:
        prompt = build_extract_prompt(self.goal, corrections)
        try:
            resp = await asyncio.wait_for(llm.ainvoke([HumanMessage(content=prompt)]), timeout=120)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"User rules extraction failed: {e}")
            return None
        raw_reply = self._extract_response_text(resp)
        logger.info(f"User rules extraction reply: {raw_reply[:800]}")
        rules = parse_rules(raw_reply)
        if rules is None:
            logger.warning("User rules extraction returned no usable JSON.")
        return rules

    async def _prepare_user_rules(self, llm: Any) -> None:
        """Restates the request as rules, has the user confirm them, arms the gate (L-082).

        The rules ride on every observation tail. ``no_commitment`` arms the hard
        commitment block for this run; when extraction fails the executor falls
        back to reading the goal itself.
        """
        if not getattr(self, "user_rules_enabled", True) or not (self.goal or "").strip():
            return
        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        can_ask = bool(
            getattr(self, "confirm_user_rules", True)
            and getattr(self, "user_choice_enabled", False)
            and getattr(engine, "base_dir", None)
        )
        corrections: list[str] = []
        rules: UserRules | None = None
        for attempt in range(4):
            fresh = await self._extract_user_rules(llm, corrections)
            if fresh is None:
                break
            rules = fresh
            for corr in corrections:
                rules.add_note(corr, "before start")
            if not can_ask or attempt == 3:
                break
            answer, _ = await wait_for_user_choice(
                trace_dir=self._user_choice_trace_dir(),
                session_id=str(session_id) if session_id else None,
                kind=CONFIRM_KIND,
                question="Kiểm tra lại yêu cầu trước khi chạy: AI hiểu như sau, đúng chưa?",
                options=[{"id": "1", "label": CONFIRM_OPTION_LABEL}],
                reason=render_rules_for_user(rules),
                data_engine=engine,
                poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            )
            text = str(answer.get("text") or "").strip()
            if answer.get("type") == "custom" and text:
                corrections.append(text)
                continue
            rules.confirmed = True
            break
        if rules is None and corrections:
            rules = UserRules()
            for corr in corrections:
                rules.add_note(corr, "before start")
        self.user_rules = rules
        executor = getattr(self, "executor", None)
        if executor is not None:
            # On: always trusted. Off: trusted only when the user confirmed it;
            # otherwise the executor keeps its own reading of the goal.
            if rules is not None and (rules.no_commitment or rules.confirmed):
                executor.forbid_commitment = rules.no_commitment
            else:
                executor.forbid_commitment = None
        if rules is not None:
            logger.info(
                f"User rules ({'confirmed' if rules.confirmed else 'unconfirmed'}): "
                f"{render_rules_block(rules)} | no_commitment={rules.no_commitment}"
            )
            base = getattr(engine, "base_dir", None) if engine is not None else None
            if base:
                try:
                    (Path(base) / "user_rules.json").write_text(
                        json.dumps(
                            {
                                "plan": rules.plan,
                                "must_do": rules.must_do,
                                "must_not": rules.must_not,
                                "stop_when": rules.stop_when,
                                "no_commitment": rules.no_commitment,
                                "notes": rules.notes,
                                "confirmed": rules.confirmed,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                except OSError as e:
                    logger.debug(f"Could not save user_rules.json: {e}")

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

    def _declined_option_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-081: refuse once a tap on an option the user just declined.

        After a free-text answer to an ``ask_user_choice`` card, the user has not
        picked any of its options. The first action that taps one of them is not
        sent; the model gets the user's words back. An option the instruction
        itself names (its label, or its number) stays tappable.
        """
        pending = getattr(self, "_declined_choice", None)
        if not pending or pending.get("refused") or name not in ("click", "long_press", "click_sequence"):
            return None
        from artemis.mcp.action_executor import _fold

        said = _fold(pending.get("text") or "")
        said_numbers = set(re.findall(r"\d+", said))
        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if isinstance(target, int) and not isinstance(target, bool):
            listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
            for el in listed or []:
                if isinstance(el, dict) and el.get("index") == target:
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        for opt in pending.get("options") or []:
            label = _fold(opt.get("label") or "").strip()
            if len(label) < 3 or label not in aimed:
                continue
            if label in said or (opt.get("id") and opt["id"] in said_numbers):
                return None  # the user's own words point at this option
            pending["refused"] = True
            return (
                f"Tap not sent: '{opt.get('label')}' is one of the options you asked about, and the "
                f'user did not pick it. The user said: "{pending.get("text")}". Do what the user '
                "said first (going back is press_key('BACK'))."
            )
        return None

    def _unasked_comparable_item_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """Refuse once when picking a comparable item on screen without asking the user."""
        if name not in ("click", "long_press", "click_sequence"):
            return None
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return None
        ask_on_choice, _ = self._current_user_choice_mode()
        if not ask_on_choice:
            return None
        items = getattr(self, "_pending_comparable_pick", None) or []
        if not items:
            return None
        from artemis.mcp.action_executor import _fold

        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = None
        if isinstance(target, int) and not isinstance(target, bool) and isinstance(listed, list):
            for el in listed:
                if isinstance(el, dict) and el.get("index") == target:
                    target_el = el
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        matched_item = None
        matched_reason = "description_match"
        matched_row_el = None
        for item in items:
            it_fold = _fold(item).strip()
            # Strip trailing price if comma-joined (e.g. "Trà Sữa Kem Trứng Khè M, 33.000")
            head = it_fold.split(",")[0].strip()
            if len(head) >= 4 and (head in aimed or any(tok in aimed for tok in [head] if len(tok) >= 4)):
                matched_item = item
                break
        if matched_item is None and target_el is not None and isinstance(listed, list):
            # Only infer adjacent row item when the tapped control is actually unlabeled
            # (e.g. an icon '+' button); a labeled control like 'Basket' is not an item button.
            target_own_text = str(target_el.get("text") or target_el.get("content_desc") or "").strip()
            target_is_unlabeled = not target_own_text or bool(target_el.get("ocr_label"))
            tb = target_el.get("bounds")
            if target_is_unlabeled and isinstance(tb, (list, tuple)) and len(tb) == 4:
                for el in listed:
                    if not isinstance(el, dict) or el is target_el:
                        continue
                    eb = el.get("bounds")
                    et = _fold(str(el.get("text") or ""))
                    if not (isinstance(eb, (list, tuple)) and len(eb) == 4) or len(et) < 4:
                        continue
                    if not any(_fold(it).split(",")[0].strip() in et or et in _fold(it) for it in items):
                        continue
                    if self._elements_share_row(target_el, el) or self._point_inside_box(target_el, el) or (
                        abs((tb[0] + tb[2]) / 2 - (eb[0] + eb[2]) / 2) <= max(150, abs(eb[2] - eb[0]))
                        and abs(eb[1] - tb[3]) <= 120
                    ):
                        matched_item = str(el.get("text") or "")
                        matched_reason = "adjacent_row_match"
                        matched_row_el = el
                        break
        if matched_item is None:
            return None

        chosen_items = getattr(self, "_chosen_pick_items", None) or set()
        if chosen_items:
            m_clean = _fold(self._strip_price_suffix(matched_item)).strip()
            m_head = m_clean.split(",")[0].strip()
            if m_clean in chosen_items or (m_head and m_head in chosen_items):
                return None  # User already chose this item via pick_item (b95ea0d0 Step 17)

        list_key = frozenset(_fold(it).strip() for it in items)
        if list_key in (getattr(self, "_pick_escape_screens", None) or set()):
            return None  # the user let the AI choose / skip on this list (L-100)

        refused = getattr(self, "_comparable_pick_refused", None)
        if not isinstance(refused, set):
            refused = self._comparable_pick_refused = set()
        sig = (frozenset(items), _fold(matched_item))
        if sig in refused:
            # L-100 step 1: resending the refused tap used to slip past the
            # question; now the system shows the user the list itself.
            self._pick_escape_request = {"items": list(items), "matched": matched_item, "list_key": list_key}
            self._last_guard_event = {
                "guard": "unasked_comparable_item",
                "reason": "resend_opens_pick_card",
                "target": target,
                "matched_item": matched_item,
                "candidate_count": len(items),
            }
            return "Tap not sent: the user is choosing from these items."
        refused.add(sig)
        self._last_guard_event = {
            "guard": "unasked_comparable_item",
            "reason": matched_reason,
            "target": target,
            "target_desc": args.get("target_description"),
            "matched_item": matched_item,
            "matched_index": matched_row_el.get("index") if isinstance(matched_row_el, dict) else None,
            "candidate_count": len(items),
        }
        examples = ", ".join(f"'{it[:40]}'" for it in items[:4])
        return (
            f"Tap not sent: comparable options ({examples}) are visible and you have not asked the user yet. "
            "Call ask_user_choice(kind='pick_item') so the user can choose, unless these are an unrelated "
            "feed on the way or the goal already names this exact item/selection rule (in which case send the tap again)."
        )

    async def _open_pick_escape_card(self, state: Any) -> str:
        """Show the user the comparable items the model tried to tap unasked (L-100 step 1).

        Returns the tool note for the refused tap. "Để AI tự chọn" (``auto``), or a
        typed instruction that names none of the items, frees this list for good.
        """
        req = getattr(self, "_pick_escape_request", None) or {}
        self._pick_escape_request = None
        items = [str(it) for it in req.get("items") or [] if str(it).strip()]
        list_key = req.get("list_key") or frozenset()
        if not items:
            return "Tap not sent: ask the user first with ask_user_choice(kind='pick_item')."
        cap = max(8, getattr(self, "_user_choice_max_options", 8) * 2)
        options = [{"id": str(i + 1), "label": it} for i, it in enumerate(items[:cap])]
        matched = str(req.get("matched") or "")
        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, waited_s = await wait_for_user_choice(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind="pick_item",
            question="Chọn mục nào trong danh sách này?",
            options=options,
            reason=f"AI định bấm '{matched[:60]}' mà chưa hỏi bạn.",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        timing = getattr(self, "_turn_timing", None)
        if isinstance(timing, dict):
            timing["user_wait_s"] = round(float(timing.get("user_wait_s") or 0.0) + waited_s, 3)
        if getattr(self, "_wf", None) is not None:
            self._wf.note_user_choice()
        self._force_image = True

        ans_type = answer.get("type")
        labels: list[str] = []
        if ans_type in ("option", "options"):
            labels = [str(x) for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else [])) if x]
        elif ans_type == "custom":
            hit = self._match_custom_pick(self._label_fold(answer.get("text")), options)
            if hit:
                labels = [hit]
        if labels:
            chosen = getattr(self, "_chosen_pick_items", None)
            if not isinstance(chosen, set):
                chosen = self._chosen_pick_items = set()
            chosen.update(self._label_fold(lb) for lb in labels)
            note = (
                "Tap not sent: the user was shown these items and chose "
                + ", ".join(f"'{lb}'" for lb in labels)
                + ". Tap that item on the current screen (re-locate it by its name)."
            )
        else:
            escaped = getattr(self, "_pick_escape_screens", None)
            if not isinstance(escaped, set):
                escaped = self._pick_escape_screens = set()
            escaped.add(list_key)
            if ans_type == "custom":
                text = str(answer.get("text") or "").strip()
                ledger_ = getattr(self.ctx, "transcript_ledger", None)
                self._note_user_instruction(text, ledger_.elapsed_label() if ledger_ is not None else "")
                note = f"Tap not sent: the user answered instead: '{text}'. Follow that."
            elif ans_type == "manual":
                note = "Tap not sent: the user is operating the phone; look at the new screen before acting."
            else:
                note = (
                    "Tap not sent: the user lets you choose here. Pick what best fits the goal, state "
                    "the deciding criterion in your thought, then tap it."
                )
        sdir, sid = self._diagnostic_log_target()
        log_diagnostic_event(
            "Pick escape card",
            [f"matched={matched!r}", f"answer={ans_type}", f"labels={labels!r}", f"n_items={len(items)}"],
            session_dir=sdir,
            session_id=sid,
        )
        return note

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
                ui_tree=(post_xml_list or xml_list),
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

    async def _collect_form_groups_across_scrolls(
        self,
        state: State,
        norm_args: dict[str, Any],
        tc_id: str,
        *,
        max_swipes: int = 6,
    ) -> None:
        """Swipe down a scrollable option sheet up to ``max_swipes`` times to collect all groups.

        Runs at zero extra LLM cost before showing the choice card; merges newly
        revealed below-the-fold groups and options into ``norm_args`` and leaves
        ``state.indexed_elements`` pointing at the live post-scroll screen.
        """
        self._form_probe_note = None
        if norm_args.get("kind") != "form_options":
            return
        if getattr(state, "screen_scrollable", None) is not True:
            return
        executor = getattr(self, "executor", None)
        if executor is None or not hasattr(executor, "execute"):
            return

        device = getattr(self.ctx, "device", None)
        dev_w = getattr(device, "device_width", None)
        dev_h = getattr(device, "device_height", None)

        accum: list[dict[str, Any]] = []
        seen_by_key: dict[tuple[str, str], dict[str, Any]] = {}

        def _merge_batch(batch: list[dict[str, Any]], decisions: list[dict[str, Any]] | None = None) -> int:
            added = 0
            all_headerless_prefix = True
            for pos, g in enumerate(batch):
                title = str(g.get("title") or "").strip()
                rule = str(g.get("rule") or "").strip()
                nt = normalize_choice_label(title)
                nr = normalize_choice_label(rule)
                if nt or nr:
                    all_headerless_prefix = False
                key = (nt, nr)
                decision = ""
                target = seen_by_key.get(key) if (nt or nr) else None
                if target is not None:
                    decision = "matched_key"
                if target is None and nt and accum:
                    # Merge same-titled groups when one side scrolled/clipped its rule text
                    # (e.g. "Đá" with "Optional, max 1" then "Đá" with empty rule).
                    if normalize_choice_label(accum[-1].get("title")) == nt:
                        target = accum[-1]
                        decision = "merged_same_title_prev"
                    elif not nr:
                        for prev_g in reversed(accum):
                            if normalize_choice_label(prev_g.get("title")) == nt:
                                target = prev_g
                                decision = "merged_same_title_missing_rule"
                                break
                    elif not any(normalize_choice_label(prev_g.get("rule")) for prev_g in accum if normalize_choice_label(prev_g.get("title")) == nt):
                        for prev_g in reversed(accum):
                            if normalize_choice_label(prev_g.get("title")) == nt:
                                target = prev_g
                                decision = "merged_same_title_filled_rule"
                                break
                cand_labels_list = [
                    normalize_choice_label(o.get("label", ""))
                    for o in (g.get("options") or [])
                    if o.get("label")
                ]
                cand_labels_set = set(cand_labels_list)
                if target is None and all_headerless_prefix and not nt and not nr and accum and cand_labels_set:
                    # For headerless top-of-screen clusters, compare only against the
                    # latest group accum[-1]: if every option is already in accum[-1] it
                    # is scroll overlap (drop so it cannot spawn a blank-title group);
                    # otherwise it is accum[-1]'s trailing options (merge into accum[-1]
                    # even if an earlier group shared identical option labels).
                    last_labels = {
                        normalize_choice_label(o.get("label", ""))
                        for o in (accum[-1].get("options") or [])
                        if o.get("label")
                    }
                    if cand_labels_set.issubset(last_labels):
                        if decisions is not None:
                            decisions.append(
                                {
                                    "title": title,
                                    "opts": len(cand_labels_list),
                                    "action": "dropped_subset_of_last",
                                    "target_title": str(accum[-1].get("title") or ""),
                                    "added": 0,
                                }
                            )
                        continue
                    target = accum[-1]
                    decision = "merged_into_last_headerless"
                if target is None and not nt and not nr and accum:
                    if cand_labels_set and any(
                        cand_labels_set.issubset(
                            {
                                normalize_choice_label(o.get("label", ""))
                                for o in (prev_g.get("options") or [])
                                if o.get("label")
                            }
                        )
                        for prev_g in accum
                    ):
                        if decisions is not None:
                            decisions.append(
                                {
                                    "title": title,
                                    "opts": len(cand_labels_list),
                                    "action": "dropped_subset_of_earlier",
                                    "target_title": "",
                                    "added": 0,
                                }
                            )
                        continue
                    for prev_g in accum:
                        prev_labels = {normalize_choice_label(o.get("label", "")) for o in (prev_g.get("options") or [])}
                        if cand_labels_set & prev_labels:
                            target = prev_g
                            decision = "merged_overlapping_headerless"
                            break
                if target is None:
                    new_entry = {
                        "title": title,
                        "rule": rule,
                        "multi_select": g.get("multi_select"),
                        "max_select": g.get("max_select"),
                        "options": [dict(o) for o in (g.get("options") or []) if o.get("label")],
                    }
                    accum.append(new_entry)
                    if nt or nr:
                        seen_by_key[key] = new_entry
                    added += len(new_entry["options"])
                    if decisions is not None:
                        decisions.append(
                            {
                                "title": title,
                                "opts": len(new_entry["options"]),
                                "action": "new_group",
                                "target_title": title,
                                "added": len(new_entry["options"]),
                            }
                        )
                else:
                    existing_labels = {
                        normalize_choice_label(o.get("label", "")) for o in target["options"]
                    }
                    step_added = 0
                    for o in g.get("options") or []:
                        lbl = str(o.get("label") or "").strip()
                        nl = normalize_choice_label(lbl)
                        if lbl and nl not in existing_labels:
                            existing_labels.add(nl)
                            target["options"].append(dict(o))
                            added += 1
                            step_added += 1
                    if not target.get("rule") and rule:
                        target["rule"] = rule
                    if target.get("multi_select") is None and isinstance(g.get("multi_select"), bool):
                        target["multi_select"] = g["multi_select"]
                    if target.get("max_select") is None and isinstance(g.get("max_select"), int):
                        target["max_select"] = g["max_select"]
                    if decisions is not None:
                        decisions.append(
                            {
                                "title": title,
                                "opts": len(cand_labels_list),
                                "action": decision or "merged",
                                "target_title": str(target.get("title") or ""),
                                "added": step_added,
                            }
                        )
            return added

        self._last_form_probe_summary: dict[str, Any] | None = None
        sdir, sid = self._diagnostic_log_target()
        safe_probe_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(tc_id or "probe")).strip("_")[:64] or "probe"
        probe_dir: Path | None = None
        if sdir is not None:
            try:
                probe_dir = Path(sdir) / "form_probe" / safe_probe_id
                probe_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                probe_dir = None

        def _compact_els(els: Any) -> list[dict[str, Any]]:
            if not isinstance(els, list):
                return []
            keep_keys = ("index", "text", "bounds", "class", "is_icon", "is_ocr", "ocr_label", "checked", "checkable", "selected", "is_hint")
            return [
                {k: e[k] for k in keep_keys if k in e and e[k] not in (None, False)}
                for e in els
                if isinstance(e, dict)
            ]

        def _snapshot_shot(tag: str, res: Any) -> str | None:
            spath = getattr(res, "screenshot_path", None) if res is not None else None
            if isinstance(spath, (str, Path)) and spath:
                try:
                    if Path(spath).is_file():
                        return str(spath)
                except OSError:
                    pass
            else:
                state_shot = getattr(state, "latest_screenshot", None)
                if res is None and isinstance(state_shot, (str, Path)) and state_shot:
                    try:
                        if Path(state_shot).is_file():
                            return str(state_shot)
                    except OSError:
                        pass
            raw_bytes = getattr(res, "screenshot_bytes", None) if res is not None else None
            if probe_dir is not None and isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
                try:
                    out_file = probe_dir / f"step_{tag}.jpg"
                    out_file.write_bytes(bytes(raw_bytes))
                    return str(out_file)
                except OSError:
                    pass
            return str(spath) if isinstance(spath, (str, Path)) and spath else None

        def _batch_summary(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [
                {
                    "title": str(g.get("title") or ""),
                    "rule": str(g.get("rule") or ""),
                    "options": [str(o.get("label") or "") for o in (g.get("options") or []) if o.get("label")],
                }
                for g in batch
            ]

        init_els = getattr(state, "indexed_elements", None)
        init_batch = extract_form_groups(init_els, width=dev_w, height=dev_h)
        init_decisions: list[dict[str, Any]] = []
        _merge_batch(init_batch, init_decisions)
        probe_steps: list[dict[str, Any]] = [
            {
                "step": "initial",
                "direction": None,
                "status": "ok",
                "changed": True,
                "msg": "initial_screen",
                "screenshot_path": _snapshot_shot("initial", None),
                "groups": _batch_summary(init_batch),
                "merge_decisions": init_decisions,
                "elements": _compact_els(init_els),
            }
        ]

        def _sig(els: Any) -> tuple[tuple[str, tuple[int, ...] | None], ...]:
            if not isinstance(els, list):
                return ()
            return tuple(
                (str(e.get("text") or ""), tuple(e.get("bounds") or ()))
                for e in els
                if isinstance(e, dict)
            )

        prev_sig = _sig(getattr(state, "indexed_elements", None))
        stale_swipes = 0
        scrolled = 0
        stop_reason = "max_swipes"
        for step_idx in range(1, max_swipes + 1):
            try:
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {"max_span_norm": 360, "duration": 550}
                try:
                    res = await executor.execute(
                        "swipe", {"direction": "down"}, f"{tc_id}_form_probe_{step_idx}", state
                    )
                finally:
                    if self.ctx is not None:
                        self.ctx._form_probe_swipe_override = None
            except DeviceOfflineError:
                raise
            except Exception as exc:
                logger.debug(f"Form probe swipe {step_idx} skipped: {exc}")
                stop_reason = f"exception:{type(exc).__name__}"
                break
            self._raise_if_device_offline(exec_result=res)
            summary = str(getattr(res, "text_summary", "") or "")
            status_val = str(getattr(res, "status", "") or "")
            curr_els = getattr(state, "indexed_elements", None)
            curr_sig = _sig(curr_els)
            changed = (
                status_val == "success"
                and "no visible change" not in summary
                and "did not move when swiped" not in summary
                and curr_sig != prev_sig
            )
            shot_ref = _snapshot_shot(f"down_{step_idx}", res)
            res_meta = getattr(res, "metadata", None) or {}
            swipe_dbg = res_meta.get("swipe_debug") if isinstance(res_meta.get("swipe_debug"), dict) else None
            if not changed:
                if "did not move when swiped" in summary:
                    stop_reason = "did_not_move"
                elif "no visible change" in summary:
                    stop_reason = "no_visible_change"
                elif status_val != "success":
                    stop_reason = f"status_{status_val}"
                else:
                    stop_reason = "unchanged_sig"
                probe_steps.append(
                    {
                        "step": f"down_{step_idx}",
                        "direction": "down",
                        "status": status_val,
                        "changed": False,
                        "msg": summary,
                        **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                        "screenshot_path": shot_ref,
                        "groups": [],
                        "merge_decisions": [],
                        "elements": _compact_els(curr_els),
                    }
                )
                break
            # Elements in the top/bottom chrome that keep identical (text, bounds)
            # across a real scroll are genuinely pinned chrome (e.g. Back button, sticky title/CTA).
            pinned_chrome = set(prev_sig) & set(curr_sig)
            prev_sig = curr_sig
            scrolled += 1
            sh_eff = int(dev_h or 0) or max(
                (int(e["bounds"][3]) for e in (curr_els or []) if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4),
                default=1000,
            )
            probe_els = [
                e for e in (curr_els or [])
                if not (
                    isinstance(e, dict)
                    and isinstance(e.get("bounds"), (list, tuple))
                    and len(e["bounds"]) == 4
                    and (str(e.get("text") or ""), tuple(e.get("bounds") or ())) in pinned_chrome
                    and (e["bounds"][1] < sh_eff * 0.18 or e["bounds"][3] > sh_eff * 0.85)
                )
            ]
            batch = extract_form_groups(probe_els, width=dev_w, height=dev_h)
            step_decisions: list[dict[str, Any]] = []
            added = _merge_batch(batch, step_decisions)
            probe_steps.append(
                {
                    "step": f"down_{step_idx}",
                    "direction": "down",
                    "status": status_val,
                    "changed": True,
                    "msg": summary,
                    **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                    "screenshot_path": shot_ref,
                    "groups": _batch_summary(batch),
                    "merge_decisions": step_decisions,
                    "added_options": added,
                    "elements": _compact_els(curr_els),
                }
            )
            if added == 0:
                stale_swipes += 1
                if stale_swipes >= 2:
                    stop_reason = "stale_swipes"
                    break
            else:
                stale_swipes = 0

        back_steps: list[dict[str, Any]] = []
        if scrolled:
            back_steps = await self._scroll_form_probe_back(
                state,
                scrolled,
                str(tc_id),
                snapshot_fn=_snapshot_shot,
                compact_fn=_compact_els,
            )
        else:
            self._form_probe_note = (
                " Note: the form could not be scrolled; groups below may be missing from this card."
            )

        all_steps = probe_steps + back_steps
        back_count = sum(1 for s in back_steps if s.get("changed"))
        summary_steps = [
            {
                "step": s["step"],
                "dir": s.get("direction"),
                "changed": s.get("changed"),
                "msg": str(s.get("msg") or "")[:120],
                **({"swipe_debug": s["swipe_debug"]} if s.get("swipe_debug") else {}),
                **({"merge_decisions": s["merge_decisions"]} if s.get("merge_decisions") else {}),
                "groups": [
                    {"title": g["title"], "rule": g["rule"], "n": len(g["options"])}
                    for g in (s.get("groups") or [])
                ],
                **({"screenshot_path": s["screenshot_path"]} if s.get("screenshot_path") else {}),
            }
            for s in all_steps
        ]
        probe_payload = {
            "tc_id": str(tc_id),
            "scrolled": scrolled,
            "back": back_count,
            "stop_reason": stop_reason,
            "steps": summary_steps,
        }
        if probe_dir is not None:
            try:
                probe_file = probe_dir / "probe.json"
                probe_file.write_text(
                    json.dumps(
                        {
                            "tc_id": str(tc_id),
                            "scrolled": scrolled,
                            "back": back_count,
                            "stop_reason": stop_reason,
                            "merged_groups": [
                                {"title": g.get("title"), "rule": g.get("rule"), "n": len(g.get("options") or [])}
                                for g in accum
                            ],
                            "steps": all_steps,
                        },
                        ensure_ascii=False,
                        default=str,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                probe_payload["trace_file"] = str(probe_file)
            except OSError:
                pass
        self._last_form_probe_summary = probe_payload
        diag_lines = [
            f"scrolled={scrolled}, back={back_count}, stop_reason={stop_reason}",
            *[
                f"{s['step']} ({s.get('dir') or '-'}): changed={s['changed']} | msg={s['msg']!r}"
                + (
                    f" | swipe={s['swipe_debug'].get('start')}->{s['swipe_debug'].get('end')} adj={s['swipe_debug'].get('adjustments')}"
                    if s.get("swipe_debug")
                    else ""
                )
                + (f" | groups={[g['title'] or '<none>' for g in s['groups']]}" if s.get("groups") else "")
                + (
                    f" | merge={[d['action'] + ':' + (d.get('target_title') or '<none>') + '(+' + str(d['added']) + ')' for d in s['merge_decisions']]}"
                    if s.get("merge_decisions")
                    else ""
                )
                for s in summary_steps
            ],
        ]
        if probe_payload.get("trace_file"):
            diag_lines.append(f"trace_file={probe_payload['trace_file']}")
        log_diagnostic_event(
            f"Form Probe ({tc_id})",
            diag_lines,
            session_dir=sdir,
            session_id=sid,
        )

        if not accum:
            return
        max_form = getattr(self, "_user_choice_max_form_options", 60)
        ai_base_snapshot = [
            {
                "id": o.get("id"),
                "label": o.get("label"),
                "group": o.get("group"),
                "group_rule": o.get("group_rule"),
            }
            for o in (norm_args.get("options") or [])
            if isinstance(o, dict)
        ]
        merged_opts = merge_form_options_across_screens(
            norm_args["options"], accum, max_options=max_form
        )
        groups = build_option_groups(merged_opts)
        norm_args["options"] = merged_opts
        if groups:
            norm_args["groups"] = groups
            norm_args["multi_select"] = bool(
                norm_args.get("multi_select") or len(groups) > 1 or any(g.get("multi_select") for g in groups)
            )
            if len(groups) == 1 and groups[0].get("max_select"):
                norm_args["max_select"] = groups[0]["max_select"]
            elif len(groups) > 1:
                norm_args.pop("max_select", None)
        merged_snapshot = [
            {
                "id": o.get("id"),
                "label": o.get("label"),
                "group": o.get("group"),
                "group_rule": o.get("group_rule"),
            }
            for o in merged_opts
        ]
        if probe_dir is not None:
            try:
                (probe_dir / "choice_merge.json").write_text(
                    json.dumps(
                        {
                            "ai_options": ai_base_snapshot,
                            "extracted_groups": [
                                {"title": g.get("title"), "rule": g.get("rule"), "options": [o.get("label") for o in (g.get("options") or [])]}
                                for g in accum
                            ],
                            "final_options": merged_snapshot,
                            "final_groups": norm_args.get("groups"),
                        },
                        ensure_ascii=False,
                        default=str,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass
        log_diagnostic_event(
            f"Choice Merge ({tc_id})",
            [
                f"ai_options={[(o.get('id'), o.get('group'), o.get('label')) for o in ai_base_snapshot]}",
                f"extracted={[(g.get('title'), g.get('rule'), len(g.get('options') or [])) for g in accum]}",
                f"final={[(o.get('id'), o.get('group'), o.get('label')) for o in merged_snapshot]}",
            ],
            session_dir=sdir,
            session_id=sid,
        )

    async def _scroll_form_probe_back(
        self,
        state: State,
        scrolled: int,
        tc_id: str,
        *,
        snapshot_fn: Any = None,
        compact_fn: Any = None,
    ) -> list[dict[str, Any]]:
        """Swipes back up as many times as the form probe swiped down (L-092).

        Not pixel-exact (fling momentum differs), only back near the top of the
        form so the model applies the first groups without hunting for them; the
        answer tells the model the system scrolled.
        """
        executor = getattr(self, "executor", None)
        back = 0
        back_steps: list[dict[str, Any]] = []

        def _back_sig() -> tuple[tuple[str, tuple[int, ...] | None], ...]:
            els = getattr(state, "indexed_elements", None)
            if not isinstance(els, list):
                return ()
            return tuple(
                (str(e.get("text") or ""), tuple(e.get("bounds") or ()))
                for e in els
                if isinstance(e, dict)
            )

        prev_back_sig = _back_sig()
        for step_idx in range(1, scrolled + 1):
            try:
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {"max_span_norm": 380, "duration": 550}
                try:
                    res = await executor.execute(
                        "swipe", {"direction": "up"}, f"{tc_id}_form_probe_back_{step_idx}", state
                    )
                finally:
                    if self.ctx is not None:
                        self.ctx._form_probe_swipe_override = None
            except DeviceOfflineError:
                raise
            except Exception as exc:
                logger.debug(f"Form probe swipe-back {step_idx} skipped: {exc}")
                break
            self._raise_if_device_offline(exec_result=res)
            summary = str(getattr(res, "text_summary", "") or "")
            status_val = str(getattr(res, "status", "") or "")
            curr_back_sig = _back_sig()
            changed = (
                status_val == "success"
                and curr_back_sig != prev_back_sig
                and "did not move when swiped" not in summary
                and "no visible change" not in summary
            )
            back_steps.append(
                {
                    "step": f"back_{step_idx}",
                    "direction": "up",
                    "status": status_val,
                    "changed": changed,
                    "msg": summary,
                    "screenshot_path": snapshot_fn(f"back_{step_idx}", res) if snapshot_fn else None,
                    "groups": [],
                    "elements": compact_fn(getattr(state, "indexed_elements", None)) if compact_fn else [],
                }
            )
            if not changed:
                break
            prev_back_sig = curr_back_sig
            back += 1
        self._form_probe_note = (
            f" Before asking, the system scrolled this form down {scrolled} time(s) to collect "
            f"every option group and scrolled back up {back} time(s); the screen may not sit "
            "exactly where it was, so locate each group by its header on the current screen."
        )
        return back_steps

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
        turn: _TurnRecord,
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

        ok, val_err, norm_args = validate_ask_user_choice_args(
            args,
            max_options=getattr(self, "_user_choice_max_options", 8),
            max_form_options=getattr(self, "_user_choice_max_form_options", 60),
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
            card_obs, _ = await observe(self.ctx, self.controller, settle_ms=1200)
            if getattr(card_obs, "ok", False) and getattr(card_obs, "screenshot_path", None):
                card_screenshot = card_obs.screenshot_path
        except DeviceOfflineError:
            raise
        except Exception as shot_err:
            logger.debug(f"Fresh screenshot for the choice card failed: {shot_err}")
        await self._collect_form_groups_across_scrolls(state, norm_args, str(tc_id))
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
            self._offered_pick_options = [dict(o) for o in (norm_args.get("options") or []) if isinstance(o, dict)]
        answer, waited_s = await wait_for_user_choice(
            trace_dir=trace_dir,
            session_id=str(session_id) if session_id else None,
            kind=norm_args["kind"],
            question=norm_args["question"],
            options=norm_args["options"],
            reason=norm_args.get("reason", ""),
            screenshot_path=card_screenshot,
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            multi_select=bool(norm_args.get("multi_select", False)),
            max_select=norm_args.get("max_select"),
            groups=norm_args.get("groups"),
        )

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

        new_img_bytes, new_xml_list = await self._reobserve_after_resume(state)
        self._force_image = True

        tool_msg, injected_summary, short_summary = self._format_user_choice_outcome(
            kind=norm_args["kind"],
            question=norm_args["question"],
            options=norm_args["options"],
            answer=answer,
        )
        probe_note = getattr(self, "_form_probe_note", None)
        if probe_note:
            tool_msg = f"{tool_msg}{probe_note}"
            self._form_probe_note = None
        matched_custom_pick = None
        if norm_args["kind"] == "pick_item" and answer.get("type") == "custom":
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
            self._pending_form_selections = tracked
            self._form_selection_refused = set()
            self._remember_form_answer(norm_args, answer)

        self._last_answered_choice_summary = short_summary
        self._declined_choice = None
        if answer.get("type") == "custom" and matched_custom_pick is None:
            ledger_ = getattr(self.ctx, "transcript_ledger", None)
            label = ledger_.elapsed_label() if ledger_ is not None else ""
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
            if answer.get("type") in ("custom", "manual") and matched_custom_pick is None:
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
            }
            if isinstance(probe_summary, dict) and probe_summary:
                choice_entry["form_probe"] = probe_summary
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
        turn: _TurnRecord,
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
        group = frozenset(texts)
        hinted = getattr(self, "_comparable_groups_hinted", set())
        if any(len(group & (seen[1] if isinstance(seen, tuple) else seen)) >= 2 for seen in hinted):
            return
        hinted.add(group)
        self._comparable_groups_hinted = hinted
        pending_notices.append(comparable_items_notice(texts))

    async def _reobserve_after_resume(self, state: State):
        """Captures the live screen after a paused LLM call was resumed."""
        shot_path, img_bytes, xml_list = await capture_screenshot_and_parse_ui(
            self.ctx, state, self.controller, skip_settling=False
        )
        state.latest_screenshot = shot_path
        return img_bytes, xml_list

    async def _prepare_conversation(self, state: State, tools_declaration: list):
        """Installs the static prefix and captures the initial device state."""
        ledger = self._build_ledger()
        ledger.set_static_prefix(
            [SystemMessage(content=self._render_system_prompt(tools_declaration))]
        )

        # Capture Initial State (Screenshot + UI Tree)
        shot_path, img_bytes, xml_list = await capture_screenshot_and_parse_ui(
            self.ctx, state, self.controller, skip_settling=False
        )
        state.latest_screenshot = shot_path
        return ledger, img_bytes, xml_list

    @staticmethod
    def _commit_turn(ledger: TranscriptLedger, turn: _TurnRecord | None) -> None:
        """Commits the previous turn once its step ids and outcomes are known."""
        if turn is None:
            return
        ledger.commit_staged(
            step_key=turn.step_keys[0] if turn.step_keys else None,
            validator_result=turn.result(),
            extra_step_keys=turn.step_keys[1:],
        )

    def _stage_committed_turn(
        self,
        ledger: TranscriptLedger,
        messages: list[BaseMessage],
        turn_base: int,
    ) -> None:
        """Stages the finished turn, swapping tail observation when in frozen mode."""
        history_obs = getattr(self, "_pending_history_obs", None)
        self._pending_history_obs = None
        if getattr(self, "history_mode", "scrub") == "frozen" and history_obs is not None:
            ledger.stage_turn(messages[turn_base:], history_observation=history_obs)
        else:
            ledger.stage_turn(messages[turn_base:])

    @trace(type="agent", name="FlashRunner")
    async def run(self, state: State) -> dict:
        limit = self.turn_limit
        logger.info(
            f"Starting Artemis Flash reactive loop for goal: {self.goal}"
            f" (turn limit: {limit if limit else 'unlimited'})"
        )

        session_id = getattr(getattr(self.ctx, "data_engine", None), "current_session_id", None)
        session_dir = getattr(getattr(self.ctx, "data_engine", None), "base_dir", None)
        log_session_start(
            session_id=str(session_id) if session_id else None,
            goal=self.goal,
            session_dir=session_dir,
        )

        # 1. Initialize Universal LLM via Service Layer
        llm = self._init_llm()
        self._llm = llm

        # Rules first: while they forbid something, tap tools carry rule_check.
        await self._prepare_user_rules(llm)

        tools_declaration = self._get_tools()
        report_only_tools = [t for t in tools_declaration if t.name == "report_task_status"]

        try:
            result = await self._run_reactive_loop(
                state, llm, tools_declaration, report_only_tools, limit
            )
            wf_hook = getattr(self, "_wf", None)
            if wf_hook is not None and wf_hook.enabled:
                await wf_hook.finish(result)
            return result
        except DeviceOfflineError as offline_err:
            logger.error(f"FlashRunner stopping due to device disconnect: {offline_err}")
            await self._flush_history_jobs()
            return {"status": "failed", "explanation": str(offline_err)}

    async def _run_reactive_loop(
        self,
        state: State,
        llm: Any,
        tools_declaration: list,
        report_only_tools: list,
        limit: int | None,
    ) -> dict:
        ledger, img_bytes, xml_list = await self._prepare_conversation(state, tools_declaration)
        self._reset_user_choice_state()
        self._init_user_choice_mode_file()

        turns = 0
        counted_turns = 0
        action_sequence = 0
        final_report = None
        current_pre_screenshot_bytes = img_bytes
        current_xml_list = xml_list
        previous_turn: _TurnRecord | None = None
        pending_notices: list[str] = []
        silent_turns = 0
        silent_carry = {"llm_s": 0.0, "prep_s": 0.0, "turns": 0, "resumes": 0}
        malformed_replies = 0
        malformed_give_up = False

        while limit is None or counted_turns < limit:
            turns += 1
            logger.info(f"--- Artemis Flash Turn {turns}{f'/{limit}' if limit else ''} ---")

            turn_started = time.monotonic()
            if self.ctx.data_engine:
                self.ctx.data_engine.allocate_step_id()

            # Commit the previous turn: its step ids and outcomes exist now.
            self._commit_turn(ledger, previous_turn)
            previous_turn = None
            if getattr(self, "history_mode", "scrub") == "frozen":
                if compact_frozen_history_if_needed(
                    ledger, budget_tokens=getattr(self, "history_budget_tokens", 8000)
                ):
                    logger.info("Frozen history compacted oldest turns under token budget.")

            # App workflow autopilot: replay recorded, verifiable steps before
            # asking the model; the next tail carries the hand-over notice.
            wf_hook = getattr(self, "_wf", None)
            if wf_hook is not None and wf_hook.mode == "replay":
                handed = await wf_hook.maybe_autopilot(
                    state, current_pre_screenshot_bytes, current_xml_list
                )
                if handed is not None:
                    current_pre_screenshot_bytes, current_xml_list, wf_notice = handed
                    pending_notices.append(wf_notice)

            # Tool restriction on the final turn (bounded loops only)
            is_final = limit is not None and (counted_turns + 1) == limit
            current_tools = report_only_tools if is_final else tools_declaration
            previous_turn_silent = bool(getattr(ledger, "last_turn_silent", False))
            injected: str | None = None
            injected_texts: list[str] = []
            guidance = None
            llm_s = 0.0
            prep_s = 0.0
            resumes = 0

            while True:
                prep_started = time.monotonic()
                # Check for real-time injected instructions: the verbatim text
                # is stamped on the step, the guidance pair goes to the tail.
                new_injected, injected_guidance = await self._read_injected_instruction(
                    ledger.elapsed_label()
                )
                if new_injected:
                    injected_texts.append(new_injected)
                    injected = "\n".join(injected_texts)
                    self._note_user_instruction(new_injected, ledger.elapsed_label())
                # Guidance read before a pause still applies to the re-asked turn.
                guidance = injected_guidance or guidance

                tail = self._build_tail(
                    ledger,
                    turns,
                    current_pre_screenshot_bytes,
                    current_xml_list,
                    injected=guidance,
                    notices=pending_notices,
                    is_final=is_final,
                    # The ledger judged the turn it just committed: a bare tool
                    # call (or thinking only) earns a one-line reminder, no bounce.
                    previous_turn_silent=previous_turn_silent,
                    scrollable=getattr(state, "screen_scrollable", None),
                    elements=getattr(state, "indexed_elements", None),
                )
                turn_notices = [n for n in pending_notices if n != _MALFORMED_REPLY_NOTICE]
                pending_notices = []

                # S + F + A + tail: chunk compression and the scrub edge advance here.
                tail_msgs = [tail]
                messages = ledger.render(tail_msgs)
                turn_base = len(messages) - len(tail_msgs)

                if getattr(self, "_prefix_tracker", None) is None:
                    self._prefix_tracker = PrefixStabilityTracker()
                # Check S + H only (up to turn_base) so ephemeral tail changes never
                # register as a false prefix_broken under frozen history mode.
                pcheck = self._prefix_tracker.check(messages[:turn_base])
                self._turn_prefix_check = pcheck
                prefix_note = f"{pcheck.ratio_label} ({pcheck.status})"
                if pcheck.first_diff_idx is not None:
                    prefix_note += f" diff@{pcheck.first_diff_idx}({pcheck.first_diff_role})"
                if turns == 1:
                    sys_text = getattr(messages[0], "content", "") if messages else ""
                    s_stats = measure_system_and_tools_tokens(str(sys_text), current_tools)
                    logger.info(
                        f"Flash static prefix [S]: ~{s_stats['static_prefix_tokens_est']} tokens "
                        f"(system ~{s_stats['system_tokens_est']}, tools[{s_stats['tools_count']}] "
                        f"~{s_stats['tools_tokens_est']})"
                    )
                else:
                    logger.info(f"Prefix stability Turn {turns}: {prefix_note}")
                num_ctx_warn = int(getattr(getattr(self, "history_cfg", None), "num_ctx_warning", 0) or 0)
                if num_ctx_warn > 0:
                    est_tok = estimate_message_tokens(messages)
                    if est_tok >= int(num_ctx_warn * 0.85):
                        logger.warning(
                            f"Estimated prompt tokens (~{est_tok}) approaching num_ctx={num_ctx_warn}; "
                            "eviction may slide KV cache."
                        )

                # Log Android Output & AI Input if ARTEMIS_DEBUG_AI_IO is enabled
                session_id = getattr(getattr(self.ctx, "data_engine", None), "current_session_id", None)
                session_dir = getattr(getattr(self.ctx, "data_engine", None), "base_dir", None)
                log_android_output(
                    width=getattr(getattr(self.ctx, "device", None), "device_width", None),
                    height=getattr(getattr(self.ctx, "device", None), "device_height", None),
                    screenshot_bytes=current_pre_screenshot_bytes,
                    xml_list=current_xml_list,
                    scrollable=getattr(state, "screen_scrollable", None),
                    turn=turns,
                    session_id=str(session_id) if session_id else None,
                    session_dir=session_dir,
                )
                log_ai_input(
                    messages=messages,
                    tools=current_tools,
                    turn=turns,
                    session_id=str(session_id) if session_id else None,
                    session_dir=session_dir,
                    prefix_note=prefix_note,
                )

                llm_started = time.monotonic()
                prep_s += llm_started - prep_started
                try:
                    response = await self._invoke_model(llm, current_tools, messages)
                    llm_s += time.monotonic() - llm_started
                    malformed_replies = 0
                    break
                except LLMPermanentError as malformed:
                    failure = getattr(malformed, "failure", None)
                    if getattr(failure, "category", None) is not FailureCategory.MALFORMED_OUTPUT:
                        raise
                    # The server could not parse the reply as a tool call. The
                    # same prompt would regenerate it: re-ask with a note
                    # (a changed prompt), and give up after a few in a row.
                    llm_s += time.monotonic() - llm_started
                    malformed_replies += 1
                    logger.warning(
                        f"Model reply was not a valid tool call ({malformed_replies}/"
                        f"{_MAX_MALFORMED_REPLIES}): {str(malformed)[:160]}"
                    )
                    if malformed_replies >= _MAX_MALFORMED_REPLIES:
                        response = None
                        malformed_give_up = True
                        break
                    # Re-ask with this turn's notices kept (e.g. an autopilot hand-over).
                    pending_notices = turn_notices + [_MALFORMED_REPLY_NOTICE]
                    continue
                except LLMResumedError:
                    llm_s += time.monotonic() - llm_started
                    resumes += 1
                    # The task sat paused: the device may have moved on (app
                    # closed, another screen). Observe it again and re-ask
                    # instead of acting on the pre-pause screenshot.
                    logger.info("Resumed after LLM pause; re-observing the device.")
                    self._pending_missed_tap = None
                    self._pending_diff_crop = None
                    (
                        current_pre_screenshot_bytes,
                        current_xml_list,
                    ) = await self._reobserve_after_resume(state)
                    pending_notices = [_RESUMED_NOTICE]

            if response is None:
                if malformed_give_up:
                    final_report = {
                        "status": "failed",
                        "explanation": (
                            f"The model returned {_MAX_MALFORMED_REPLIES} replies in a row that the"
                            " server could not parse as a tool call (malformed JSON); stopped"
                            " instead of retrying the same request."
                        ),
                    }
                break

            # Where this turn's time went; stamped on the turn's first step.
            self._turn_timing = {
                "prep_s": round(prep_s, 3),
                "llm_s": round(llm_s, 3),
                "llm_resumes": resumes,
            }
            agy_profile = (getattr(response, "response_metadata", None) or {}).get("agy")
            if agy_profile:
                self._turn_timing["agy"] = agy_profile
            self._turn_timing_pending = True

            messages.append(response)

            # Extract thought and tool calls
            raw_text = self._extract_response_text(response)
            native_text = self._extract_response_thinking(response)

            # Extract token usage metadata from response
            step_token_usage, measured = self._resolve_token_usage(response, messages, raw_text)

            # Log AI Output if ARTEMIS_DEBUG_AI_IO is enabled
            session_id = getattr(getattr(self.ctx, "data_engine", None), "current_session_id", None)
            session_dir = getattr(getattr(self.ctx, "data_engine", None), "base_dir", None)
            log_ai_output(
                response=response,
                latency_s=self._turn_timing.get("llm_s"),
                turn=turns,
                session_id=str(session_id) if session_id else None,
                session_dir=session_dir,
                token_usage=step_token_usage,
            )
            # The ledger's compaction thresholds read the runner's own prompt
            # size, never the session-wide meter (which any agent overwrites).
            # The prompt as sent (``messages`` minus the just-appended reply)
            # rides along so the ledger can calibrate its chars-per-token
            # ratio — only from a provider measurement, never from the
            # estimate (same as the Pro operator).
            ledger.record_prompt_tokens(
                step_token_usage.get("prompt_tokens"),
                messages=messages[:-1] if measured else None,
            )

            self._record_llm_trace(step_token_usage, raw_text)
            self._start_turn_record(turns, response, current_xml_list)

            tool_calls = self._resolve_tool_calls(response, raw_text)

            if not tool_calls:
                logger.info(
                    f"FlashRunner received response without tool calls at turn {turns}:"
                    f" {raw_text[:100]}..."
                )
                if getattr(self, "_turn_rec", None) is not None:
                    self._turn_rec["silent"] = True
                self._log_turn_timing(turns, time.monotonic() - turn_started)
                self._turn_timing_pending = False
                if is_final:
                    final_report = {"status": "failed", "explanation": raw_text}
                    break
                silent_turns += 1
                max_silent = getattr(self, "max_silent_turns", 5) or 0
                if max_silent and silent_turns >= max_silent:
                    stop_reason = (getattr(response, "response_metadata", None) or {}).get(
                        "stop_reason"
                    )
                    logger.warning(
                        f"FlashRunner stopping: {silent_turns} consecutive turns without a tool call"
                        f" (last stop_reason={stop_reason!r})."
                    )
                    final_report = {
                        "status": "failed",
                        "explanation": (
                            f"The model called no tool for {silent_turns} consecutive turns"
                            f" (last stop_reason={stop_reason!r}, last reply {raw_text[:200]!r});"
                            " stopped instead of looping."
                        ),
                    }
                    break
                silent_carry["llm_s"] += llm_s
                silent_carry["prep_s"] += prep_s
                silent_carry["turns"] += 1
                silent_carry["resumes"] += resumes
                pending_notices.append(_NO_TOOL_CALL_NOTICE)
                self._pending_missed_tap = None
                self._pending_diff_crop = None
                self._stage_committed_turn(ledger, messages, turn_base)
                previous_turn = _TurnRecord()
                counted_turns += 1
                continue

            if silent_carry["turns"] > 0:
                self._turn_timing["silent_llm_s"] = round(silent_carry["llm_s"], 3)
                self._turn_timing["silent_prep_s"] = round(silent_carry["prep_s"], 3)
                self._turn_timing["silent_turns"] = silent_carry["turns"]
                if silent_carry["resumes"]:
                    self._turn_timing["llm_resumes"] = (
                        self._turn_timing.get("llm_resumes", 0) + silent_carry["resumes"]
                    )
                silent_carry = {"llm_s": 0.0, "prep_s": 0.0, "turns": 0, "resumes": 0}

            silent_turns = 0
            # Process tool calls (clear prior turn's visual hints before executing new actions)
            self._pending_missed_tap = None
            self._pending_diff_crop = None
            turn = _TurnRecord()
            self._turn_ended_by_user_choice = False
            before_turn_bytes = current_pre_screenshot_bytes
            before_turn_xml = current_xml_list
            (
                final_report_from_calls,
                current_pre_screenshot_bytes,
                current_xml_list,
                action_sequence,
            ) = await self._process_tool_calls(
                tool_calls,
                state,
                messages,
                raw_text,
                step_token_usage,
                current_pre_screenshot_bytes,
                current_xml_list,
                action_sequence,
                turn,
                injected=injected,
                native_text=native_text,
            )
            if not self._turn_ended_by_user_choice:
                counted_turns += 1
                if final_report_from_calls is None:
                    self._update_turn_choice_progress(
                        turn=turn,
                        before_bytes=before_turn_bytes,
                        before_xml=before_turn_xml,
                        after_bytes=current_pre_screenshot_bytes,
                        after_xml=current_xml_list,
                        pending_notices=pending_notices,
                    )
                    self._add_comparable_items_hint(state, pending_notices)
            self._stage_committed_turn(ledger, messages, turn_base)
            previous_turn = turn
            self._log_turn_timing(turns, time.monotonic() - turn_started)
            if final_report_from_calls is not None:
                return final_report_from_calls
            loop_guard = getattr(self, "_loop_guard", None)
            if loop_guard is not None:
                if loop_guard.stop_reason:
                    logger.warning(f"FlashRunner stopping: {loop_guard.stop_reason}")
                    self._commit_turn(ledger, previous_turn)
                    await self._flush_history_jobs()
                    return {"status": "failed", "explanation": loop_guard.stop_reason}
                loop_notice = loop_guard.pop_notice()
                if loop_notice:
                    pending_notices.append(loop_notice)

        await self._flush_history_jobs()

        if final_report is None:
            explanation = (
                "Max turns reached without final status report."
                if limit is not None and counted_turns >= limit
                else "The model returned no response; the reactive loop stopped."
            )
            final_report = {"status": "failed", "explanation": explanation}
        return final_report
