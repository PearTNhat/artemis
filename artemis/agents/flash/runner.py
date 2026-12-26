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
import time
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any
from types import SimpleNamespace
import uuid

from jinja2 import Template
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from artemis.core.tool_declaration import ToolDeclaration
from artemis.agents.flash.completion_evidence import CompletionEvidenceMixin
from artemis.agents.flash.app_consent import AppConsentMixin
from artemis.agents.flash.choice_handler import ChoiceHandlerMixin, _pixels_changed
from artemis.agents.flash.after_wait import AfterWaitMixin
from artemis.agents.flash.block_notice import publish_report_refusals, step_notice
from artemis.agents.flash.form_applier import FormApplierMixin
from artemis.agents.flash.pick_applier import PickApplierMixin
from artemis.agents.flash.form_memory import FormMemoryMixin
from artemis.agents.flash.form_probe import FormProbeMixin
from artemis.agents.flash.banner_guard import BannerGuardMixin
from artemis.agents.flash.nameless_card_guard import NamelessCardGuardMixin
from artemis.agents.flash.form_extras import FormExtrasMixin
from artemis.agents.flash.tap_targets import from_pixels
from artemis.agents.flash.step_note import (
    NOTE_ACTIONS, has_no_missing_note, text_with_note, with_step_note, without_step_note)
from artemis.agents.flash.typed_source_guard import TypedSourceGuardMixin
from artemis.agents.flash.stop_point_guard import StopPointGuardMixin
from artemis.agents.flash.dead_end_guard import DeadEndGuardMixin
from artemis.agents.flash.form_answer_scope import FormAnswerScopeMixin
from artemis.agents.flash.card_fields import CardFieldsMixin
from artemis.agents.flash.form_error_ask import FormErrorAskMixin
from artemis.agents.flash.item_choice_guard import ItemChoiceGuardMixin
from artemis.agents.flash.form_either_or import FormEitherOrMixin
from artemis.agents.flash.list_choice import ListChoiceMixin
from artemis.agents.flash.offer_panel import OfferPanelMixin
from artemis.agents.flash.goal_pick import GoalPickMixin
from artemis.agents.flash.list_memory import ListMemoryMixin
from artemis.agents.flash.twin_items import TwinItemsMixin
from artemis.agents.flash.pick_change import PickChangeMixin
from artemis.agents.flash.system_ask import SystemAskMixin
from artemis.agents.flash.unconfirmed_picks import UnconfirmedPicksMixin
from artemis.agents.flash.fresh_start import FreshStartMixin
from artemis.agents.flash.guard_policy import GuardPolicyMixin
from artemis.agents.flash.required_field_guard import RequiredFieldGuardMixin
from artemis.agents.flash.user_pick_guard import UserPickGuardMixin
from artemis.agents.flash.tap_guards import TapGuardsMixin
from artemis.agents.flash.guard_replay import guard_memory
from artemis.agents.flash.history_context import (
    PrefixStabilityTracker,
    ScreenMemoryTracker,
    build_frozen_history_observation,
    compact_frozen_history_if_needed,
    compute_pixel_change_bbox,
    crop_changed_region_bytes,
    detect_situational_tail_hints,
    enrich_tool_outcome,
    estimate_message_tokens,
    extract_coordinate_tap_point,
    extract_screen_identity,
    measure_system_and_tools_tokens,
)
from artemis.agents.flash.summarizer import VisualStepSummarizer, build_focus_context
from artemis.agents.flash.loop_guard import LoopGuard, guard_screen
from artemis.agents.flash.scroll_anchor import own_scroll_step
from artemis.agents.flash.permission_guard import PermissionGuardMixin
from artemis.agents.flash.workflow_hook import FlashWorkflowHook, WORKFLOW_AUTOPILOT_TOOL
from artemis.agents.flash.workflow_hook import resolve_mode as resolve_workflow_mode
from artemis.agents.flash.user_choice import (
    ASK_USER_CHOICE_TOOL,
    wait_for_user_choice,
    write_user_choice_mode,
)
from artemis.agents.operator.prompts import REASONING_REMINDER, UserGuidance, render_user_guidance
from artemis.agents.flash.user_rules import (
    unpack_note,
    COMPLETION_CHECKS_PARAM,
    CONFIRM_KIND,
    CONFIRM_TAP_KIND,
    NOTE_KIND_PROHIBITION,
    RULE_CHECK_ACTIONS,
    RULE_CHECK_PARAM,
    classify_user_note,
    parse_completion_checks,
    parse_rule_check,
    verify_completion_checks,
    CONFIRM_OPTION_LABEL,
    UserRules,
    build_extract_prompt,
    parse_rules,
    foreign_scripts,
    rules_text,
    strip_foreign_scripts,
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
from artemis.utils import turn_capture, turn_log
from artemis.context import ArtemisContext
from artemis.controllers.unified_controller import UnifiedMobileController
from artemis.data_engine.trace import trace
from artemis.graph.perception import _check_injected_instruction_file
from artemis.graph.state import State
from artemis.llm.google import get_key_pool, is_google_provider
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
from artemis.agents.flash.commitment_gate import CommitmentGateRunnerMixin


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
    " newly visible part (required fields, options, values, messages), keep scrolling to the end if needed, act on anything"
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
_GEMINI_TURN_TIMEOUT_S = 30.0  # L-287
_TURN_TIME_LIMIT_S = 180.0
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


def _folded_in(text: str, folded_blob: str) -> bool:
    """``text`` without marks, spaces or punctuation is in ``folded_blob`` (quoted-text reminder only)."""
    from artemis.agents.flash.user_rules import _compact_alnum, _fold_text

    want = _compact_alnum(_fold_text(text))
    return len(want) >= 4 and want in folded_blob


def _turn_time_limit(llm: Any) -> float:
    """Long enough for every Gemini key to get its try before the turn is given up (L-287)."""
    if not is_google_provider(getattr(getattr(llm, "endpoint", None), "provider", None)):
        return _TURN_TIME_LIMIT_S
    return max(_TURN_TIME_LIMIT_S, _GEMINI_TURN_TIMEOUT_S * (get_key_pool().usable_key_count() + 2))


class FlashRunner(
    GuardPolicyMixin,
    ChoiceHandlerMixin,
    PermissionGuardMixin,
    CommitmentGateRunnerMixin,
    AfterWaitMixin,
    FormApplierMixin,
    PickApplierMixin,
    FormMemoryMixin,
    TapGuardsMixin,
    NamelessCardGuardMixin,
    BannerGuardMixin,
    StopPointGuardMixin,
    FormExtrasMixin,
    TypedSourceGuardMixin,
    FormProbeMixin,
    CompletionEvidenceMixin,
    UserPickGuardMixin,
    RequiredFieldGuardMixin,
    FreshStartMixin,
    DeadEndGuardMixin,
    FormAnswerScopeMixin,
    CardFieldsMixin,
    FormErrorAskMixin,
    PickChangeMixin,
    ItemChoiceGuardMixin,
    ListChoiceMixin,
    OfferPanelMixin,
    AppConsentMixin,
    ListMemoryMixin,
    TwinItemsMixin,
    GoalPickMixin,
    FormEitherOrMixin,
    SystemAskMixin,
    UnconfirmedPicksMixin,
):
    """Reactive, ultra-fast agent execution loop supporting all VLM providers."""

    #: Silent turns in a row that still get the progress-note reminder.
    _SILENT_REMINDER_MAX = 2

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
            self.fresh_start_app = bool(getattr(cfg.flash, "fresh_start_app", True))
            self.dead_end_mode = str(getattr(cfg.flash, "dead_end_guard", "shadow") or "shadow")
            self.media_resolution = _gemini_image_resolution(ctx)
            self.memory_runtime_cfg = cfg.memory.runtime
            self.transcript_cfg = cfg.memory.transcript
            self.chunking_cfg = cfg.memory.chunking
            uc_cfg = getattr(cfg.flash, "user_choice", FlashUserChoiceConfig())
            self.user_choice_enabled = bool(getattr(uc_cfg, "enabled", True))
            self._default_ask_on_choice = bool(getattr(uc_cfg, "ask_on_choice", True))
            self._default_ask_when_stuck = bool(getattr(uc_cfg, "ask_when_stuck", True))
            self._user_choice_max_options = int(getattr(uc_cfg, "max_options", 8))
            self._user_choice_max_form_options = int(getattr(uc_cfg, "max_form_options", 100))
            self._stuck_after_no_progress_turns = int(
                getattr(uc_cfg, "stuck_after_no_progress_turns", 2)
            )
            self.user_rules_enabled = bool(getattr(uc_cfg, "extract_rules", True))
            self.confirm_user_rules = bool(getattr(uc_cfg, "confirm_rules", False))
            self.commitment_mode_cfg = str(getattr(uc_cfg, "commitment_mode", "auto") or "auto")
            self.safety_judge_timeout_s = float(getattr(uc_cfg, "safety_judge_timeout_s", 30.0) or 30.0)
            self._form_grouping = str(getattr(uc_cfg, "form_grouping", "stitch") or "stitch")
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
            self.fresh_start_app = True
            self.dead_end_mode = "shadow"
            self.media_resolution = None
            self.memory_runtime_cfg = MemoryRuntimeConfig()
            self.transcript_cfg = MemoryTranscriptConfig()
            self.chunking_cfg = None
            self.user_choice_enabled = True
            self._default_ask_on_choice = True
            self._default_ask_when_stuck = True
            self._user_choice_max_options = 8
            self._user_choice_max_form_options = 100
            self._stuck_after_no_progress_turns = 2
            self.user_rules_enabled = True
            self.confirm_user_rules = False
            self.commitment_mode_cfg = "auto"
            self.safety_judge_timeout_s = 30.0
            self._form_grouping = "stitch"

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
        self._judged_lists: list[tuple[set[str], int, str, Any]] = []
        self._goal_pick: Any = None
        self._goal_pick_failures = 0
        self._goal_pick_opened: set[str] = set()
        self._opened_items: list[tuple[str, list[str]]] = []
        self._go_on_consent: Any = None
        self._not_list_items: set[str] = set()
        self._wrong_titles: set[str] = set()
        self._picked_cards: dict[str, dict[str, Any]] = {}
        self._plain_names: dict[str, str] = {}
        self._twin_refusals: dict[tuple[str, str], int] = {}
        self._nameless_add_refusals = 0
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
        self._pick_applied_this_turn: bool = False
        self._comparable_groups_hinted: set = set()
        self._pending_comparable_pick: list[str] = []
        self._chosen_pick_items: set[str] = set()
        self._offered_pick_options: list[dict[str, Any]] = []
        self._pending_form_selections: list[dict[str, Any]] = []
        self._form_selection_refused: set = set()
        #: The answered form (L-100): ordered groups with their options and the
        #: user's picks. Cleared with ``_pending_form_selections``.
        self._form_memory: dict[str, Any] | None = None
        #: Independent counters for device actions and completion reports (L-226).
        self._form_unseen_refusals: dict[str, int] = {}
        #: Comparable lists whose system pick card the user answered "AI chọn / bỏ qua".
        self._pick_escape_screens: set[frozenset[str]] = set()
        self._pick_escape_request: dict[str, Any] | None = None
        self._card_note_offer: dict[str, Any] | None = None
        self._card_field_values: dict[str, str] = {}
        self._card_form_context: dict[str, list[str]] = {}
        self._card_fields_seen: set[str] = set()
        self._waiting_card_texts: list[tuple[list[str], str]] = []
        self._form_error_handover = False
        self._pick_escape_applied: dict[str, Any] | None = None
        #: Taps on another item of a list the user already answered, per list (L-204).
        self._contrary_pick_taps: dict[frozenset[str], int] = {}
        #: The user's latest pick and its MUST DO line (L-205).
        self._latest_pick: str | None = None
        self._pick_must_do: str | None = None
        #: Notes the system pinned itself ("go on"): not the user's words (L-207).
        self._system_note_texts: set[str] = set()
        self._named_option_refused: set[tuple[str, str]] = set()
        self._intermediate_stop_refused: dict = {}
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
        if self._step_note_armed():
            tools = [with_step_note(t) if t.name in NOTE_ACTIONS else t for t in tools]
        if self._rule_check_armed():
            tools = [self._with_rule_check(t) if t.name in RULE_CHECK_ACTIONS else t for t in tools]
        if self._completion_checks_armed():
            tools = [
                self._with_completion_checks(t) if t.name == "report_task_status" else t
                for t in tools
            ]
        return tools

    def _step_note_armed(self) -> bool:
        return getattr(getattr(self, "history_cfg", None), "require_step_note", False) is True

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
        if rules is None or not rules.must_not or executor is None:
            return False
        if hasattr(executor, "_commitment_gate_armed"):
            armed = executor._commitment_gate_armed()
            if isinstance(armed, bool):
                return armed
        mode = str(getattr(executor, "commitment_mode", "") or "").strip().lower()
        return mode in ("ask", "forbid")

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
            return get_llm(self.ctx, name="operator", gemini_timeout=_GEMINI_TURN_TIMEOUT_S)
        except Exception as e:
            logger.warning(f"Failed to get operator LLM from config, using default: {e}")

            return RobustChatModelWrapper(get_google_llm(model_name="gemini-2.5-flash"), self.ctx)

    def _render_system_prompt(self, tools_declaration: list) -> str:
        """Renders the system prompt from the flash_runner.md template.

        Tool-teaching segments are gated on the available tool set so an absent
        tool leaves no trace in the prompt; until an actuator is wired in, the
        full manifest set reproduces the historical prompt.
        """
        from artemis.workflow.targets import split_goal_and_chat_context

        prompt_path = Path(__file__).parent / "flash_runner.md"
        prompt_template = prompt_path.read_text(encoding="utf-8")
        available_tools = frozenset(t.name for t in tools_declaration)
        raw_goal, chat_context = split_goal_and_chat_context(self.goal or "")
        return Template(prompt_template).render(
            goal=raw_goal,
            chat_context=chat_context,
            available_tools=available_tools,
            compact_list=getattr(self, "compact_list", False),
            has_user_rules=bool(render_rules_block(getattr(self, "user_rules", None))),
            has_rule_check=self._rule_check_armed(),
            has_step_note=self._step_note_armed(),
            has_completion_checks=self._completion_checks_armed(),
            **self._prompt_modes(),
        )

    def _prompt_modes(self) -> dict:
        return {
            "history_mode": getattr(self, "history_mode", "scrub"),
            "situational_hints_in_tail": bool(
                getattr(getattr(self, "history_cfg", None), "situational_hints_in_tail", False)
            ),
        }

    def _capture_request(self, turn: int, messages: list[BaseMessage], tools: list, state: Any = None,
                         screenshot: bytes | None = None) -> None:
        """Keeps this turn's request and how it was built, so a replay can build today's version the same way."""
        if not turn_log.turn_log_enabled():
            return
        turn_capture.save_request(self._turn_log_dir(), turn, messages, tools, {
            "has_step_note": self._step_note_armed(),
            "has_rule_check": self._rule_check_armed(),
            "has_completion_checks": self._completion_checks_armed(),
            **self._prompt_modes(),
            "model": getattr(self._llm, "model", None) or getattr(self._llm, "model_name", None),
        }, {
            "image": turn_capture.picture_name(screenshot),
            "elements": getattr(state, "indexed_elements", None),
            "memory": guard_memory(self, state),
        })
        self._note_event("model_requested", turn=turn, image=turn_capture.picture_name(screenshot))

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
        # The model reads only the SVG wireframe, never the screenshot.
        missed_tap_pt = getattr(self, "_pending_missed_tap", None)
        if xml_list:
            from artemis.vision.svg_observation import strip_base_svg_legend

            display_ui = strip_base_svg_legend(xml_list)
            blocks.append({"type": "text", "text": f"{PRO_UI_LIST_MARKER}\n{display_ui}"})
        ephemeral: list[int] = []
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
        self, exec_result, name: str, action_names, state: State | None = None, *, refresh: bool = False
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
        if (post_img_bytes and not refresh) or name not in action_names:
            return post_img_bytes
        try:
            settle_ms = 0
            if refresh:
                settle_ms = await self._control_refresh_delay(name)
            obs, screenshot_bytes = await observe(self.ctx, self.controller, settle_ms=settle_ms)
        except DeviceOfflineError:
            raise
        except Exception as shot_err:
            logger.warning(f"Failed to capture fallback screenshot in FlashRunner: {shot_err}")
            return post_img_bytes
        self._raise_if_device_offline(obs=obs)
        if not obs.ok:
            logger.warning(f"Failed to capture fallback screenshot in FlashRunner: {obs.message}")
            return post_img_bytes
        if refresh:
            if not obs.hierarchy_ok or not screenshot_bytes or not obs.elements:
                return post_img_bytes
            exec_result.screenshot_bytes = screenshot_bytes
            exec_result.ui_elements_text = obs.elements_text
            exec_result.screenshot_path = obs.screenshot_path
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
            if notice := step_notice(exec_result, name, args):
                extra_metadata["system_notice"] = notice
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
                ui_tree=xml_list,
                post_ui_tree=exec_result.ui_elements_text or None,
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
        loop_pre = guard_screen(self.ctx) if loop_guard is not None else None
        self._last_guard_event: dict[str, Any] | None = None
        self._guard_advice = {}
        pre_raw_obs = getattr(self.ctx, "last_raw_observation", None)
        raw_pre_idx = (
            index_elements
            if isinstance(index_elements, list)
            else getattr(state, "indexed_elements", None)
        )
        pre_elements_snapshot = list(raw_pre_idx) if isinstance(raw_pre_idx, list) else []
        self._resolve_late_control(pre_elements_snapshot)
        pre_screen = extract_screen_identity(pre_raw_obs, pre_elements_snapshot)
        shot_before_action = pre_screenshot_bytes
        try:
            if isinstance(args, dict) and "rule_check" in args:
                args = dict(args)
                rule_check_raw = args.pop("rule_check")
            else:
                rule_check_raw = None
            declined_guard_name = ""
            args = self._fresh_start_args(name, args)  # first launch of the run opens the app fresh (L-222)
            self._redirect_note = None  # set by a guard that moves the tap to the element meant (L-219, L-272)
            declined_note = await self._rule_check_tap(name, args, rule_check_raw, state)
            if declined_note:
                declined_guard_name = "rule_check_tap"
            if not declined_note:
                declined_note = await self._tap_under_banner(name, args, index_elements, state, str(tc_id))
                if declined_note:
                    declined_guard_name = "tap_under_banner"
            if not declined_note:
                from artemis.agents.flash.typed_field_guard import typing_target_note

                dev = getattr(getattr(self, "ctx", None), "device", None)
                declined_note = typing_target_note(
                    name, args, index_elements if isinstance(index_elements, list) else None,
                    int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0),
                )
                if declined_note:
                    declined_guard_name = "typing_target"
            if not declined_note:
                declined_note = await self._typing_behind_offer(name, args, state)
                if declined_note:
                    declined_guard_name = "typing_behind_offer"
            if not declined_note:
                declined_note = await self._unsourced_text(name, args, state, index_elements)
                if declined_note:
                    declined_guard_name = "unsourced_text"
            if not declined_note:
                declined_note = await self._system_permission_tap(name, args, state)
                if declined_note:
                    declined_guard_name = "system_permission_tap"
            if not declined_note:
                declined_note = self._mis_aimed_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "mis_aimed_tap"
            if not declined_note:
                declined_note = self._named_option_mismatch_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "mis_aimed_tap"
            if not declined_note:
                declined_note = self._unpicked_form_option_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "unpicked_form_option"
            if not declined_note:
                declined_note = self._own_query_field_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "own_query_field_tap"
            if not declined_note:
                declined_note = self._query_drift_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "query_drift_tap"
            if not declined_note:
                declined_note = self._clipped_bottom_retap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "clipped_bottom_retap"
                    lifted = await self._lift_covered_row(name, args, index_elements, state, str(tc_id))
                    if lifted:
                        declined_note = lifted
            if not declined_note:
                declined_note = self._wrong_group_pick_tap(name, args, index_elements, state)
                declined_note = self._guard_response(declined_note, name, args, pre_elements_snapshot, xml_list)
                if declined_note:
                    declined_guard_name = "wrong_group_pick_tap"
            if not declined_note:
                declined_note = self._declined_option_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "declined_option_tap"
            if not declined_note:
                declined_note = self._nameless_card_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "nameless_card_tap"
            if not declined_note:
                declined_note = self._only_readable_card_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "only_readable_card"
            if not declined_note:
                self._pick_escape_request = None
                self._pick_escape_applied = None
                declined_note = await self._unasked_add_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "unasked_add_tap"
            if not declined_note:
                declined_note = await self._unasked_item_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "unasked_comparable_item"
            if not declined_note:
                declined_note = await self._pending_picks_tap(
                    name, args, state, index_elements, pre_elements_snapshot, xml_list
                )
                if declined_note:
                    declined_guard_name = "pending_form_selections"
            if not declined_note:
                declined_note = self._pending_extras_tap(name, args, index_elements)
                if declined_note:
                    declined_guard_name = "pending_form_extras"
            if not declined_note:
                declined_note = self._required_field_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "required_field_tap"
            if not declined_note:
                declined_note = self._unasked_form_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "unasked_form_tap"
            if not declined_note:
                declined_note = await self._old_cart_tap(name, args, index_elements, state)
                if declined_note:
                    declined_guard_name = "old_cart_tap"
            if not declined_note:
                declined_note = self._dead_end_tap(name, args, index_elements, xml_list)
                if declined_note:
                    declined_guard_name = "dead_end_tap"
            if declined_note:
                pick_applied = getattr(self, "_pick_escape_applied", None)
                self._pick_escape_applied = None
                if isinstance(pick_applied, dict) and pick_applied.get("applied"):
                    # the system scrolled before it tapped: the step shows the tapped screen, not the turn's (L-268)
                    pre_screenshot_bytes = shot_before_action = (
                        pick_applied.get("pre_screenshot_bytes") or shot_before_action
                    )
                    # System pick card + pick_applier already opened the user's chosen item: reuse its
                    # observation so _capture_post_screenshot does not trigger a second redundant capture.
                    exec_result = ToolExecutionResult(
                        tool_call_id=str(tc_id),
                        tool_name=name,
                        status="success",
                        text_summary=declined_note,
                        screenshot_bytes=pick_applied.get("screenshot_bytes"),
                        screenshot_path=pick_applied.get("screenshot_path"),
                        ui_elements_text=pick_applied.get("ui_elements_text"),
                        metadata={"pick_applied": {k: v for k, v in pick_applied.items() if k not in ("screenshot_bytes", "pre_screenshot_bytes", "ui_elements_text")},
                                  "guard": getattr(self, "_last_guard_event", None)},
                    )
                else:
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
                drift_redirect = getattr(self, "_redirect_note", None)
                self._redirect_note = None
                form_swipe = self._form_swipe_override(name, args, index_elements)
                if form_swipe:
                    self.ctx._form_probe_swipe_override = form_swipe
                self.executor.pre_screenshot_bytes = shot_before_action
                try:
                    exec_result = await self.executor.execute(
                        name, args, tc_id, state, index_elements=index_elements, skip_observe=skip_observe,
                    )
                finally:
                    if form_swipe:
                        self.ctx._form_probe_swipe_override = None
                if exec_result.status == "success":
                    self._note_item_added(name, args, pre_elements_snapshot)
                if (not skip_observe and exec_result.status == "success"
                        and self._control_page_loading(name, args, pre_elements_snapshot, state)):
                    await self._capture_post_screenshot(exec_result, name, action_names, state, refresh=True)
                overshoot = self._form_swipe_overshoot_note(
                    form_swipe, getattr(state, "indexed_elements", None)
                ) if form_swipe and getattr(exec_result, "status", "") == "success" else None
                if self._guard_advice:
                    advice = " ".join(self._guard_advice.values())
                    exec_result.metadata["guard_advice"] = list(self._guard_advice)
                    exec_result.text_summary = f"{exec_result.text_summary or ''}\n{advice}".strip()
                if overshoot:
                    exec_result.text_summary = f"{exec_result.text_summary or ''}\n{overshoot}".strip()
                if drift_redirect and getattr(exec_result, "status", "") == "success":
                    exec_result.text_summary = f"{drift_redirect}\n{exec_result.text_summary or ''}".strip()
                    exec_result.metadata["corrected"] = self._redirect
                if getattr(exec_result, "status", "") == "success":
                    route_note = self._dead_end_after(
                        name, args, index_elements, xml_list, getattr(exec_result, "ui_elements_text", None),
                        getattr(state, "indexed_elements", None),
                    )
                    if route_note:
                        exec_result.text_summary = f"{exec_result.text_summary or ''}\n{route_note}".strip()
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
                # net scrolls down the model made itself on this page: the form probe first undoes them, so
                # a card asked after the model scrolled still starts at the top groups (run 665aac6d)
                step = own_scroll_step(args, exec_result)  # page scrolls only, not a sheet/slider drag (L-168)
                self._record_page_scroll(pre_elements_snapshot, getattr(state, "indexed_elements", None) or [], step)
                if getattr(exec_result, "status", "") == "success" and not skip_observe:
                    self._see_list(getattr(state, "indexed_elements", None), step, getattr(state, "latest_screenshot", None))
            elif name in action_names:
                self._scroll_streak = 0
                if name not in ("click", "tap", "input_text", "wait_for_screen_change", "wait_for_delay"):
                    self._own_scroll_down = 0  # a new page (back, open app): its scroll is not ours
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
            # A tap a local guard refused never reached the device: it is not a
            # repeated action on the screen. Count only dispatched actions (L-106).
            declined_locally = bool(declined_note)  # executor guards (commitment block) still count
            if loop_guard is not None and name in action_names and not declined_locally:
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
                rec["actions"].append({
                    **turn_log.action_entry(name, args, exec_result), "call": tc_id, "step": recorded_step_id,
                })
            self._note_event(
                "action_done", call=tc_id, step=recorded_step_id, tool=name, status=exec_result.status,
                **turn_log.guard_field(exec_result),
            )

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
                        self._forget_list()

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
                dev = getattr(self.ctx, "device", None)
                screen_size = (int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0))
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
                    fresh_after=not skip_observe,
                    screen_size=screen_size,
                )
                self._record_control_result(
                    name, args, pre_elements_snapshot, post_elements_snapshot, screen_size,
                    success=exec_result.status == "success", fresh=not skip_observe,
                )
                overlay_note = self._post_tap_overlay_dismiss_note(
                    name, args, pre_elements_snapshot, post_elements_snapshot, exec_result, state
                )
                if overlay_note:
                    content = f"{content} {overlay_note}"
                # L-109: record what this action proves before the form memory may clear.
                self._record_action_evidence(pre_elements_snapshot, name, args, exec_result)
                form_sel_note = self._update_form_selection_evidence(
                    pre_elements_snapshot, post_elements_snapshot, name, args, exec_result, state,
                    pre_shot=shot_before_action, post_shot=post_img_bytes,
                )
                self._record_form_pick_evidence()
                self._track_clipped_bottom_tap(
                    name, exec_result, meta, pre_elements_snapshot, post_elements_snapshot, state
                )
                if form_sel_note:
                    content = f"{content} {form_sel_note}"
                self._track_card_form(
                    name, args, pre_elements_snapshot, post_elements_snapshot, screen_size,
                    success=exec_result.status == "success", fresh=not skip_observe,
                )
                content += await self._ask_after_form_error(
                    name, args, pre_elements_snapshot, post_elements_snapshot, pre_screen, post_screen,
                    success=exec_result.status == "success", fresh=not skip_observe, state=state, tc_id=str(tc_id),
                )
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
                acomplete(bound_llm, messages), timeout_seconds=10, hard_timeout=_turn_time_limit(llm)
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

        turn_text = raw_text
        for idx, tc in enumerate(tool_calls):
            name = tc["name"].split(":")[-1] if ":" in tc["name"] else tc["name"]
            raw_text = text_with_note(turn_text, tc)  # each step shows its own note
            args = from_pixels(name, without_step_note(name, tc.get("args") or {}), index_elements, *self._screen_size(index_elements))
            tc_id = tc.get("id") or str(uuid.uuid4())
            if idx == 0:  # later calls in this burst were chosen before the model saw any new note
                self._dead_end_follow(name, args, index_elements)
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

            # Safety check: non-harmless action after an earlier burst action cannot run blind mid-burst
            target_desc = str(args.get("target_description") or args.get("text") or "")
            is_commitment = idx > 0 and self._should_break_burst_for_commitment(name, args, index_elements)
            if is_commitment and not is_last:
                logger.warning(
                    f"Guarded action '{name}' ('{target_desc}') detected mid-burst (call {idx+1}/{total_calls}). "
                    f"Aborting burst so the safety judge and live pixel check inspect it individually."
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

            if is_last and (whole := await self._look_under_keyboard(name, args, state, index_elements, str(tc_id))):
                args, index_elements, pre_screenshot_bytes, xml_list = whole
            asked_instead_of, ask_mark = None, len(messages)
            system_ask = await self._system_ask_args(name, args, state, index_elements)
            if system_ask:
                asked_instead_of, name, args = name, "ask_user_choice", system_ask
            if name == "ask_user_choice":
                self._guard_policy = None
                self._dead_end_user_turn()  # no dead-end route is counted across the user's answer (L-222)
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
                if asked_instead_of:
                    self._finish_system_ask(args, asked_instead_of, messages, ask_mark)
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
                pending_form_err = await self._pending_picks_refusal(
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
                self._stop_point_tapped = False
                stopped_short = await self._stopped_short_refusal(args, state)
                if stopped_short is not None and getattr(self, "_stop_point_tapped", False):
                    # the system tapped the user's "go on" button: the next turn must see the new screen, not
                    # the one before the tap (L-221)
                    self._stop_point_tapped = False
                    pre_screenshot_bytes, xml_list = await self._reobserve_after_resume(state)
                if stopped_short is not None:
                    for t_call, text in [(tc_id, stopped_short)] + [
                        (rem.get("id") or str(uuid.uuid4()), "Action skipped: the task goes on.")
                        for rem in tool_calls[idx + 1:]
                    ]:
                        messages.append(
                            ToolMessage(
                                tool_call_id=t_call,
                                name=name if t_call == tc_id else "skipped",
                                content=text,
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
            )
            if is_wait_tool:
                has_waited = True
                index_elements = getattr(state, "indexed_elements", None) or index_elements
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

            if self._form_error_handover:
                # the user was just asked about a rejected form: the rest of the burst was planned before that
                self._form_error_handover = False
                if not is_last:
                    for rem_tc in tool_calls[idx + 1:]:
                        messages.append(ToolMessage(
                            tool_call_id=rem_tc.get("id") or str(uuid.uuid4()),
                            name=rem_tc.get("name", "").split(":")[-1],
                            content="Action not executed: the user was asked about the form the app rejected; "
                                    "returning to AI to read the screen again.",
                            status="error",
                        ))
                    break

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
        scrollable = getattr(state, "screen_scrollable", None)
        if scrollable is False:
            return None
        if scrollable is None:
            # unknown (SVG mode, L-135): probe, unless a big picture area (map, canvas, launcher
            # wallpaper) would take the swipe and move itself
            from artemis.vision.svg_scrollable import has_large_canvas

            device = getattr(self.ctx, "device", None)
            if has_large_canvas(
                getattr(state, "indexed_elements", None),
                int(getattr(device, "device_width", 0) or 0),
                int(getattr(device, "device_height", 0) or 0),
            ):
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
        post_node = _locate_in_raw(post_raw)
        meta_node = post_node or _locate_in_raw(pre_raw)
        is_pw = bool(meta_node and meta_node.get("password"))
        stored_text = raw_val
        if meta_node is not None:
            rid = str(meta_node.get("resource-id") or "").strip()
            hint = str(meta_node.get("hint") or "").strip()
            nl = str(node_label(meta_node) or "").strip()
            if not label:
                label = hint or (nl if fold(nl) != fold(raw_val) else "") or (rid.rsplit("/", 1)[-1] if rid else "")
            field_key = f"rid:{rid}|hint:{hint}" if (rid or hint) else f"bounds:{tuple(meta_node.get('bounds') or ())}"
            if post_node is not None and not is_pw:
                live_txt = str(post_node.get("text") or "").strip()
                if (
                    live_txt
                    and (not hint or fold(live_txt) != fold(hint))
                    and (not label or fold(live_txt) != fold(label))
                ):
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
        from artemis.workflow.targets import (
            extract_requested_literals,
            normalize_field_value,
            resolve_slot_value,
            split_goal_and_chat_context,
        )

        goal_text, _ = split_goal_and_chat_context(getattr(self, "goal", "") or "")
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
        if quoted:
            # A quoted control label the agent already tapped is not missing (L-109).
            typed_items.extend(getattr(self, "_tapped_labels", None) or ())
        wf_hook = getattr(self, "_wf", None)
        ap = getattr(wf_hook, "_autopilot", None) if wf_hook is not None else None
        if ap is not None and getattr(wf_hook, "slot_values", None):
            for s in getattr(ap, "_typed_ok", ()) or ():
                sv = resolve_slot_value(s, wf_hook.slot_values)
                if sv:
                    typed_items.append(sv)
        typed_norms = [normalize_field_value(v) for v in typed_items if v]
        typed_blob = "".join(n for n in typed_norms if n)

        seen_blob = ""
        if quoted:
            from artemis.agents.flash.user_rules import _compact_alnum, _fold_text

            # folded (no marks, no spaces): OCR reads "Đã chọn" as "Đã chon", "BEST SELLER" as "BESTSELLER"
            seen_blob = "|".join(
                [_compact_alnum(_fold_text(str(t or ""))) for t in getattr(self, "_acted_screen_titles", None) or ()]
                + sorted(getattr(self, "_seen_text_folds", None) or ())
            )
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
            scr, tblob, tnorms, sblob = screen_blob, typed_blob, typed_norms, seen_blob
            for sh_raw in [v for v in set(literals) | set(extract_requested_literals(goal_text, include_quoted=True))
                           if normalize_field_value(v) in shadows] if seen_blob else []:
                sblob = sblob.replace(_compact_alnum(_fold_text(sh_raw)), "|")
            for sh in shadows:
                scr = scr.replace(sh, "|")
                tblob = tblob.replace(sh, "|")
                tnorms = [tn.replace(sh, "|") for tn in tnorms]
            placeholder = r"<[^<>]+>|\.{3,}|…"
            if quoted and re.search(placeholder, lit):
                # a template with a placeholder ("Đã mở: <tên sản phẩm>", run 538f1b51; "Đã chọn: ...", run
                # b78cbd10): its fixed parts must be on screen; the placeholder stands for whatever the run
                # filled in
                parts = [p for p in re.split(placeholder, lit) if normalize_field_value(p)]
                if parts and all(
                    self._literal_in_blob(p.strip(), scr) or _folded_in(p, sblob) for p in parts
                ):
                    continue
            in_screen = self._literal_in_blob(lit, scr) or (
                # a quoted heading seen whole on a screen the agent acted on, now cut short by the app ("…" on
                # a pinned bar) or scrolled away; the system recorded it, the model did not (run b78cbd10)
                quoted and _folded_in(lit, sblob)
            )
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
        from artemis.workflow.targets import (
            extract_requested_literals,
            fold,
            normalize_field_value,
            split_goal_and_chat_context,
        )

        raw_goal, _ = split_goal_and_chat_context(getattr(self, "goal", "") or "")
        literals = extract_requested_literals(raw_goal)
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
                live_val = live_by_key[fk]
                if not live_val:
                    continue  # field on current form was cleared
                lbl = item.get("label") or ""
                if not (lbl and fold(live_val) == fold(lbl)):
                    item["text"] = live_val
            active_entries.append(item)

        if not literals and not active_entries:
            return ""

        sections: list[str] = []
        if active_entries:
            dedup_entries: list[dict[str, str]] = []
            seen_pairs: set[tuple[str, str]] = set()
            for e in reversed(active_entries):
                sig = (
                    fold(e.get("label") or "input"),
                    "__pw__" if e.get("password") else fold(e.get("text") or ""),
                )
                if sig in seen_pairs:
                    continue
                seen_pairs.add(sig)
                dedup_entries.append(e)
            dedup_entries.reverse()
            typed_parts = [
                f"{'\"••••\"' if e.get('password') else repr(e['text'])} → {e.get('label') or 'input'}"
                for e in dedup_entries[-6:]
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

    def _turn_log_dir(self):
        directory = getattr(getattr(self.ctx, "data_engine", None), "base_dir", None)
        if directory is None:
            from artemis.config.paths import get_traces_dir

            directory = get_traces_dir() / "flash_turns"
        return directory

    def _note_event(self, event: str, *, turn: int | None = None, **fields) -> None:
        """Written as it happens: a run that is cancelled mid-turn still shows how far it got."""
        if not turn_log.turn_log_enabled():
            return
        if turn is None:
            turn = (getattr(self, "_turn_rec", None) or {}).get("turn")
        if event == "action_done":
            self._calls_done = {*(getattr(self, "_calls_done", None) or ()), fields.get("call")}
        turn_log.append_event(self._turn_log_dir(), {"turn": turn, "event": event, **fields})

    def _note_unrecorded_results(self, turn_messages: list[BaseMessage]) -> None:
        """Every call is answered by one ``ToolMessage``: the answers that took another way out (a question to the user,
        a guard in the middle of a burst, an exception) are recorded here."""
        done = getattr(self, "_calls_done", None) or set()
        self._calls_done = set()
        for m in turn_messages:
            if isinstance(m, ToolMessage) and m.tool_call_id not in done:
                self._note_event("action_done", call=m.tool_call_id, tool=m.name, status=m.status,
                                 msg=str(m.content)[:200])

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
        path = turn_log.append_turn(self._turn_log_dir(), rec)
        self._note_event("turn_finished", turn=rec.get("turn"))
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
            f"{silent_note} + actions {action_s:.1f}s + settle, capture and read screen {observe_s:.1f}s"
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
        return re.sub(r"(?:\s*,\s+|(?<!\d)\s*,)[\d.,]+[^\w\s]*\s*$", "", str(label or "")).strip()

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
        # Review Point 5 (L-132): when Prompt 1 declares 'unsure' and the independent
        # Prompt-2 safety judge is armed with an LLM, let Prompt 2 evaluate first so
        # obviously safe taps do not interrupt the user with an unnecessary card.
        executor = getattr(self, "executor", None)
        if (
            verdict == "unsure"
            and executor is not None
            and hasattr(getattr(executor, "safety_judge_llm", None), "ainvoke")
            and hasattr(executor, "_commitment_gate_armed")
            and executor._commitment_gate_armed() is True
        ):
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
                {"id": "1", "label": "Cho bấm lần này"},
                {"id": "2", "label": "Không bấm"},
            ],
            reason=f"Luật của bạn: {rules_text}",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            if await self._moved_since_asked(state):
                return "Tap not sent: the user allowed it, but the screen has changed since. Look at it, then go on."
            self._rule_tap_answers[key] = True
            return None
        if answer.get("type") == "custom":
            text = str(answer.get("text") or "").strip()
            ledger_ = getattr(self.ctx, "transcript_ledger", None)
            await self._classify_and_note_user_instruction(
                text, ledger_.elapsed_label() if ledger_ is not None else ""
            )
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

    def _note_user_instruction(
        self, text: str, offset_label: str = "", *, kind: str = NOTE_KIND_PROHIBITION
    ) -> None:
        """Pins an instruction the user typed during the run to every later turn (L-082)."""
        text = (text or "").strip()
        if not text:
            return
        if getattr(self, "user_rules", None) is None:
            self.user_rules = UserRules()
        self.user_rules.add_note(text, offset_label, kind=kind)
        # Re-evaluate commitment gate (prohibition notes arm it; operational instructions do not).
        if hasattr(self, "_configure_commitment_gate"):
            self._configure_commitment_gate()

    async def _classify_and_note_user_instruction(
        self, text: str, offset_label: str = ""
    ) -> str:
        """Classifies a mid-run user note once (fail-closed) and pins it to user rules."""
        text = (text or "").strip()
        if not text:
            return NOTE_KIND_PROHIBITION
        kind = await classify_user_note(getattr(self, "_llm", None), text)
        try:
            self._note_user_instruction(text, offset_label, kind=kind)
        except TypeError:
            self._note_user_instruction(text, offset_label)
        return kind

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
        self._resolve_late_control(getattr(state, "indexed_elements", None))
        verdict = verify_completion_checks(
            checks_raw,
            must_do,
            xml_list=xml_list,
            state=state,
            raw_obs=raw_obs,
            typed_history=getattr(self, "_typed_field_history", None),
            executor=getattr(self, "executor", None),
            past_evidence=self._completion_evidence(),
            seen_text_folds=getattr(self, "_seen_text_folds", None),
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
        # counted per screen: refusals on the cart screen must not end the run on the next screen, where the
        # model reports for the first time (run 900accb5 ended "failed" on "Chi tiết địa chỉ", L-221)
        from artemis.agents.flash.stop_point_guard import same_screen, screen_keys

        keys = screen_keys(getattr(state, "indexed_elements", None) or [])
        prev_keys = getattr(self, "_completion_check_keys", None)
        if prev_keys is None or not same_screen(prev_keys, keys):
            self._completion_check_refusals = 0
        self._completion_check_keys = keys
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
        rules = await self._extract_user_rules_once(llm, corrections)
        if rules is None:
            return None
        from artemis.workflow.targets import split_goal_and_chat_context

        raw_goal, _ = split_goal_and_chat_context(self.goal or "")
        # Reference text: the request plus the user's own corrections on the rules card
        # (a shop name in another script typed there is not a language slip).
        reference = " ".join([raw_goal, *corrections])
        foreign = foreign_scripts(rules_text(rules), reference)
        if not foreign:
            return rules
        # The model slipped into another language (Han characters in a Vietnamese
        # request): ask once more, then drop the stray letters if it slips again.
        logger.warning(f"User rules contain letters of {sorted(foreign)} absent from the request; re-extracting once.")
        retry = await self._extract_user_rules_once(
            llm, [*corrections, "Write every rule only in the language of the request, no other language."]
        )
        if retry is not None:
            rules = retry
        removed = strip_foreign_scripts(rules, reference)
        if removed:
            logger.warning(f"Dropped letters of {removed} from the user rules.")
        return rules

    async def _extract_user_rules_once(self, llm: Any, corrections: list[str]) -> UserRules | None:
        from artemis.workflow.targets import split_goal_and_chat_context

        raw_goal, _ = split_goal_and_chat_context(self.goal or "")
        prompt = build_extract_prompt(raw_goal, corrections)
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
        if (
            rules is not None
            and not rules.confirmed
            and not getattr(self, "confirm_user_rules", False)
        ):
            # The rules card is switched off: the extracted rules are accepted as they are.
            rules.confirmed = True
            logger.info("User rules auto-accepted (confirm_rules is off).")
        if rules is None and corrections:
            rules = UserRules()
            for corr in corrections:
                rules.add_note(corr, "before start")
        self.user_rules = rules
        self._configure_commitment_gate()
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
                                "notes": [
                                    list(unpack_note(n)) for n in rules.notes
                                ],
                                "confirmed": rules.confirmed,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                except OSError as e:
                    logger.debug(f"Could not save user_rules.json: {e}")

    async def _reobserve_after_resume(self, state: State):
        """Captures the live screen after a paused LLM call was resumed."""
        shot_path, img_bytes, xml_list = await capture_screenshot_and_parse_ui(
            self.ctx, state, self.controller, skip_settling=False
        )
        state.latest_screenshot = shot_path
        return img_bytes, xml_list

    def _screen_as_left(self, state: State, shot: bytes | None, xml_list: str | None):
        """The screen the next turn starts from. The system may have typed, scrolled or ticked after the reading the
        tools returned: its own last reading is the one ``state`` holds, so no new one is made (L-277)."""
        look = getattr(self.ctx, "last_look", None)
        path, last_shot, last_text = look if isinstance(look, tuple) else (None, None, None)
        if not path or path != getattr(state, "latest_screenshot", None) or last_shot == shot:
            return shot, xml_list
        self._rebase_screen_baseline(
            SimpleNamespace(elements=state.indexed_elements, hierarchy_ok=True), last_shot)
        return last_shot, last_text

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
        self._configure_commitment_gate()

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
            previous_turn_silent = bool(getattr(ledger, "last_turn_silent", False)) and not getattr(
                self, "_last_turn_noted", False
            )
            # The note reminder is shown for the first silent turns in a row only:
            # a model that calls tools without notes (flash-lite) got the same
            # line on every turn (run ec488adf: 25 of 26 turns). A turn with a
            # note resets the count.
            self._silent_streak = (getattr(self, "_silent_streak", 0) + 1) if previous_turn_silent else 0
            if self._silent_streak > self._SILENT_REMINDER_MAX:
                previous_turn_silent = False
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
                stashed = getattr(self, "_stashed_injection", None)
                if stashed and not new_injected:
                    # Read (and already noted) by the form applier while it was ticking: it still
                    # belongs on this turn's step record and observation tail.
                    self._stashed_injection = None
                    new_injected, injected_guidance = stashed
                    injected_texts.append(new_injected)
                    injected = "\n".join(injected_texts)
                elif new_injected:
                    injected_texts.append(new_injected)
                    injected = "\n".join(injected_texts)
                    await self._classify_and_note_user_instruction(
                        new_injected, ledger.elapsed_label()
                    )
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
                self._capture_request(turns, messages, current_tools, state, current_pre_screenshot_bytes)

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
            self._note_event("model_replied", turn=turns, calls=turn_log.call_heads(response))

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
            self._last_turn_noted = self._step_note_armed() and has_no_missing_note(tool_calls)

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
            self._pick_applied_this_turn = False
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
            current_pre_screenshot_bytes, current_xml_list = self._screen_as_left(
                state, current_pre_screenshot_bytes, current_xml_list
            )
            self._note_unrecorded_results(messages[turn_base:])
            publish_report_refusals(self.ctx.data_engine, messages[turn_base:])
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
                    fresh = await self._look_between_turns(state, pending_notices)
                    if fresh is not None:
                        current_pre_screenshot_bytes, current_xml_list = fresh
            elif final_report_from_calls is None and getattr(self, "_pick_applied_this_turn", False):
                # pick_applier just opened a brand-new page inside ask_user_choice (e.g. item detail form
                # or store menu, run dd5fe8de Turn 23->24): surface its form_options / pick_item hint now.
                fresh = await self._look_between_turns(state, pending_notices)
                if fresh is not None:
                    current_pre_screenshot_bytes, current_xml_list = fresh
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
