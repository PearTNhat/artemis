"""FlashRunner mixin wiring the independent Prompt-2 commitment gate (L-132).

Keeps FlashRunner orchestration clean (AGENTS.md Section 5):
- Resolves ``commitment_mode`` (``allow`` / ``ask`` / ``forbid``) from config,
  env, and confirmed ``user_rules``.
- Reuses ``self._llm`` as the safety judge by default (0 extra RAM), or uses
  a dedicated ``safety_judge`` agent config when explicitly defined.
- Presents a 2-button ``confirm_tap`` card (``Cho bấm lần này`` / ``Không bấm``;
  never an "always allow" button) only when the judge returns ``unsure`` or the
  model insists on a 2nd attempt after ``forbid``.
- Coordinates with ``rule_check`` (L-083): when Prompt 1 declares ``unsure``
  and the Prompt-2 judge is armed, defers to Prompt 2 first to avoid unnecessary
  confirmation cards.
"""

from __future__ import annotations

import sys
from typing import Any

from artemis.agents.flash.user_choice import wait_for_user_choice
from artemis.agents.flash.user_rules import CONFIRM_TAP_KIND
from artemis.mcp.commitment_gate import TargetMovedError, commitment_block_enabled, run_notes
from artemis.mcp.tap_safety_judge import (
    is_harmless_action,
    is_pure_no_commitment_rules,
)
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def _wait_for_user_choice_fn():
    """Resolve ``wait_for_user_choice`` via ``runner`` when loaded so test patches apply."""
    mod = sys.modules.get("artemis.agents.flash.runner")
    return getattr(mod, "wait_for_user_choice", wait_for_user_choice) if mod is not None else wait_for_user_choice


class CommitmentGateRunnerMixin:
    """Connects FlashRunner's user rules, LLM, and choice cards to McpActionExecutor."""

    def _resolve_safety_judge_llm(self) -> Any:
        """Uses configured ``safety_judge`` LLM if present; otherwise reuses ``self._llm``."""
        ctx = getattr(self, "ctx", None)
        cfg = getattr(ctx, "config", None) if ctx is not None else None
        agents_cfg = getattr(cfg, "agents", None) if cfg is not None else None
        has_dedicated = False
        if isinstance(agents_cfg, dict):
            has_dedicated = bool(agents_cfg.get("safety_judge"))
        elif agents_cfg is not None:
            has_dedicated = bool(getattr(agents_cfg, "safety_judge", None))

        if has_dedicated:
            try:
                from artemis.agents.flash.runner import get_llm

                return get_llm(ctx, name="safety_judge")
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.warning(f"Failed to load dedicated safety_judge LLM, reusing operator LLM: {err}")
        return getattr(self, "_llm", None)

    def _resolve_commitment_mode(self) -> str:
        """Determines ``allow`` / ``ask`` / ``forbid`` for this run."""
        if commitment_block_enabled():
            return "forbid"
        configured = str(getattr(self, "commitment_mode_cfg", "auto") or "auto").strip().lower()
        if configured in ("allow", "ask", "forbid"):
            return configured

        rules = getattr(self, "user_rules", None)
        if rules is None:
            # Extraction ran but produced nothing (LLM error / unparseable): the request may
            # still forbid something, and there is no word-list fallback any more, so the
            # gate stays armed. Only a run with rule extraction switched off stays open.
            attempted = bool(getattr(self, "user_rules_enabled", True)) and bool(
                str(getattr(self, "goal", "") or "").strip()
            )
            return "ask" if attempted else "allow"

        # A note typed during the run is an instruction the confirmed rules did not cover:
        # it may forbid something, so the gate is armed and the judge reads it.
        has_prohibition = bool(
            getattr(rules, "no_commitment", False)
            or getattr(rules, "must_not", None)
            or run_notes(getattr(rules, "notes", None))
        )
        if has_prohibition:
            return "ask"
        if getattr(rules, "confirmed", False):
            return "allow"
        # Unconfirmed "no prohibition" is not blindly trusted (Review Q2 / L-082).
        return "ask"

    def _configure_commitment_gate(self) -> None:
        """Pushes resolved mode, rules, judge LLM, and ask callback onto ``self.executor``."""
        executor = getattr(self, "executor", None)
        if executor is None:
            return
        mode = self._resolve_commitment_mode()
        executor.commitment_mode = mode
        rules = getattr(self, "user_rules", None)
        executor.safety_judge_rules = rules
        executor.safety_judge_llm = self._resolve_safety_judge_llm()
        executor.safety_judge_timeout_s = float(getattr(self, "safety_judge_timeout_s", 30.0) or 30.0)
        executor.confirm_tap_handler = self._confirm_flagged_tap

    async def _confirm_flagged_tap(
        self,
        *,
        action_name: str,
        target_label: str,
        verdict: str,
        reason: str,
        state: Any,
        screen_sig: str = "",
        irreversible: bool = True,
    ) -> tuple[bool, str | None]:
        """Shows a 2-button ``confirm_tap`` card (one-shot allow or refuse)."""
        if not isinstance(getattr(self, "_rule_tap_answers", None), dict):
            self._rule_tap_answers = {}
        # forbidden but undoable (a choice, a page): the run goes on after a "no" (L-180)
        soft = verdict == "forbid" and not irreversible
        # A refusal holds for this control on this screen: the same label on a
        # different screen ("Continue" on the next step) is judged afresh.
        refuse_key = f"judge|{action_name}|{target_label.casefold()}|{screen_sig}"
        if self._rule_tap_answers.get(refuse_key) is False:
            if soft:
                return False, None
            self._forbidden_tap_blocked = True
            return (
                False,
                f"Tap not sent: the user already refused '{target_label}'. "
                "Do not repeat it; continue another way or stop and report.",
            )

        if verdict == "unsure" and self._go_on_approved(target_label, state):
            # the user just said "go on" through this very control on this screen (stop-point card, which offers
            # only a control the safety judge called safe): asking again was a second card for one answer (L-221)
            return True, None

        if not getattr(self, "user_choice_enabled", False):
            if soft:
                return False, (
                    f"Tap not sent: '{target_label}' goes against the user's rules ({reason}) and the user cannot "
                    "be asked in this run. Choose something else that fits the request and go on."
                )
            self._forbidden_tap_blocked = True
            return (
                False,
                f"Tap not sent: the safety check could not confirm that '{target_label}' is allowed "
                f"({reason}) and the user cannot be asked in this run. Do not tap it; stop and "
                "report which step is left for the user.",
            )

        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        rules = getattr(self, "user_rules", None)
        rules_text = "; ".join((getattr(rules, "must_not", None) or [])[:4])
        reason_parts = [f"Thẩm định độc lập ({verdict}): {reason}"]
        if rules_text:
            reason_parts.append(f"Luật của bạn: {rules_text}")

        question = (
            f"'{target_label}' có thể trái điều bạn đã dặn. Cho bấm lần này?"
            if soft
            else f"AI vẫn muốn thực hiện '{action_name}' vào '{target_label}' dù bị đánh giá vi phạm luật. Cho bấm lần này?"
            if verdict == "forbid"
            else f"Chốt an toàn chưa chắc có được thực hiện '{action_name}' vào '{target_label}' không. Cho bấm lần này?"
        )
        answer, _ = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind=CONFIRM_TAP_KIND,
            question=question,
            options=[
                {"id": "1", "label": "Cho bấm lần này"},
                {"id": "2", "label": "Không bấm"},
            ],
            reason="\n".join(reason_parts),
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        if answer.get("type") == "option" and str(answer.get("option_id")) == "1":
            if await self._moved_since_asked(state):
                raise TargetMovedError(target_label)
            # One-shot approval only — NEVER cached as always-allow.
            return True, None
        if answer.get("type") == "custom":
            text = str(answer.get("text") or "").strip()
            ledger_ = getattr(self.ctx, "transcript_ledger", None)
            label = ledger_.elapsed_label() if ledger_ is not None else ""
            if hasattr(self, "_classify_and_note_user_instruction"):
                await self._classify_and_note_user_instruction(text, label)
            else:
                self._note_user_instruction(text, label)
            return False, f'Tap not sent. The user answered: "{text}". Do what the user said.'

        self._rule_tap_answers[refuse_key] = False
        if not soft:
            self._forbidden_tap_blocked = True
        return False, None

    def _go_on_approved(self, target_label: str, state: Any) -> bool:
        """The user answered "go on" on the stop-point card for ``target_label`` on the current screen."""
        from artemis.agents.flash.stop_point_guard import same_screen, screen_keys

        prev = getattr(self, "_stop_point_go_on", None)
        if not isinstance(prev, dict) or not target_label:
            return False
        if " ".join(str(prev.get("label") or "").split()).casefold() != " ".join(target_label.split()).casefold():
            return False
        a, b = prev.get("keys") or frozenset(), screen_keys(getattr(state, "indexed_elements", None) or [])
        # the same page, maybe scrolled a little since the card (the label itself is on it, checked by the caller's
        # target): half the texts in common, looser than same_screen
        return same_screen(a, b) or (bool(a and b) and len(a & b) >= 0.5 * min(len(a), len(b)))

    def _should_break_burst_for_commitment(
        self,
        name: str,
        args: dict[str, Any],
        index_elements: list[dict[str, Any]] | None,
    ) -> bool:
        """True when a mid-burst action requires individual observation & safety judging."""
        executor = getattr(self, "executor", None)
        if executor is None or not hasattr(executor, "_commitment_gate_armed"):
            return False
        if executor._commitment_gate_armed() is not True:
            return False
        active = executor._active_safety_rules() if hasattr(executor, "_active_safety_rules") else None
        if isinstance(active, tuple) and len(active) == 4:
            must_not, _, no_commit, notes = active
            pure = is_pure_no_commitment_rules(must_not, no_commit, notes)
        else:
            pure = True

        target_el: dict[str, Any] | None = None
        if isinstance(index_elements, list) and isinstance(args.get("target"), int):
            t_idx = int(args["target"])
            if 1 <= t_idx <= len(index_elements) and index_elements[t_idx - 1].get("index") == t_idx:
                target_el = index_elements[t_idx - 1]
            else:
                target_el = next((el for el in index_elements if el.get("index") == t_idx), None)
        return not is_harmless_action(name, args, target_el, pure_no_commitment=pure)
