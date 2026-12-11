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

"""Human-in-the-loop choice support for the Flash runner.

Provides the ``ask_user_choice`` tool declaration, atomic file-based IPC
between the runner and UI/MCP (``pending_choice.json``, ``choice_answer.json``,
``user_choice_mode.json``), and the unbounded async wait loop with clean
cancellation, SSE event publishing, and ``status.json`` synchronization.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from artemis.core.tool_declaration import ToolDeclaration
from artemis.graph.perception import _check_injected_instruction_file
from artemis.runtime import trace_store
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

PENDING_CHOICE_FILENAME = "pending_choice.json"
CHOICE_ANSWER_FILENAME = "choice_answer.json"
USER_CHOICE_MODE_FILENAME = "user_choice_mode.json"
USER_CHOICES_FILENAME = "user_choices.jsonl"

_cli_choice_prompt_handler: Callable[[dict[str, Any]], str | None] | None = None


def set_cli_choice_prompt(handler: Callable[[dict[str, Any]], str | None] | None) -> None:
    """Register (or clear) an interactive CLI prompt callback for standalone TTY runs."""
    global _cli_choice_prompt_handler
    _cli_choice_prompt_handler = handler

SYSTEM_AUTO_LABEL_PICK = "Để AI tự chọn"
SYSTEM_AUTO_LABEL_STUCK = "Cho AI thử các hướng trên"
SYSTEM_CUSTOM_LABEL = "Yêu cầu khác…"
SYSTEM_MANUAL_LABEL = "Tôi tự thao tác trên điện thoại"
SYSTEM_CORRECT_LABEL = "Sửa lại (ghi điều cần thêm / bỏ / đổi)…"

ASK_USER_CHOICE_TOOL = ToolDeclaration(
    name="ask_user_choice",
    description=(
        "[ASK USER] Let the user decide instead of guessing or tapping at random. "
        "Ends your turn and waits for the answer. "
        "kind='pick_item': the screen offers several comparable items of the same kind "
        "and the goal does not say which one (no name, variant, or rule such as "
        "cheapest/first/best rated). "
        "kind='stuck': you cannot tell how to continue toward the goal (target not "
        "found, unfamiliar screen, several plausible paths, taps with no effect); "
        "list the next steps you consider. "
        "kind='form_options': selectable option group(s) in a form (radio buttons = "
        "choose one, checkboxes = choose several; e.g. size, sugar level, toppings, add-ons) "
        "and the goal does not say which to pick; list EVERY option of each visible group "
        "with its 'group' header and verbatim 'group_rule' (if shown), plus multi_select=true "
        "for checkboxes. Never for commitment actions (pay, order, delete, send). "
        "Never re-ask what the user just answered."
    ),
    parameters={
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["pick_item", "stuck", "form_options"]},
            "multi_select": {
                "type": "boolean",
                "description": (
                    "form_options only: true when the user may pick several options "
                    "(checkboxes or multiple groups), false for a single radio group (pick one)."
                ),
            },
            "max_select": {
                "type": "integer",
                "description": "form_options only: the most options allowed, when the screen states a limit.",
            },
            "question": {
                "type": "string",
                "description": "One short question in the user's language.",
            },
            "options": {
                "type": "array",
                "minItems": 1,
                "maxItems": 60,
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {
                            "type": "string",
                            "description": (
                                "pick_item/form_options: the name as shown on screen. "
                                "stuck: a short next step."
                            ),
                        },
                        "detail": {
                            "type": "string",
                            "description": (
                                "Facts that tell options apart: price, extra cost, rating, "
                                "distance, shop, already selected, why this step…"
                            ),
                        },
                        "group": {
                            "type": "string",
                            "description": (
                                "form_options only: section/group title above this option "
                                "(e.g. Size, Toppings), if the form has labeled groups."
                            ),
                        },
                        "group_rule": {
                            "type": "string",
                            "description": (
                                "form_options only: verbatim rule text beside the group title "
                                "(e.g. 'Pick 1', 'Optional, max 16'), copied exactly from screen."
                            ),
                        },
                        "index": {
                            "type": "integer",
                            "description": "Element index in the current list, if visible.",
                        },
                    },
                    "required": ["label"],
                },
            },
            "reason": {
                "type": "string",
                "description": "Why you cannot decide this yourself.",
            },
        },
        "required": ["kind", "question", "options"],
    },
)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write ``data`` to ``path`` atomically via temp file + fsync + replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _read_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON dict from ``path``, returning ``None`` if missing or invalid."""
    try:
        if not path.exists():
            return None
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# Card note on an option drawn dimmed on screen (sold out / disabled, L-107).
UNAVAILABLE_NOTE = "không chọn được"


def normalize_choice_label(label: str) -> str:
    """Normalize an option label for anti-repeat comparison."""
    text = str(label or "").replace("…", "").replace("...", "")
    return " ".join(text.strip().lower().split())


_PRICE_TAIL = re.compile(
    r"(?:\s*[(\[]\s*(?:[+-][\d.,]+|\d{1,3}(?:[.,]\d{3})+)\s*[^\W\d_]{0,3}[^\w()\[\]%]*\s*[)\]]"
    r"|\s*[,\-–]?\s*[+-][\d.,]+\s*[^\W\d_]{0,3}[^\w\s%]*)\s*$"
)


def choice_label_core(label: str) -> str:
    """``normalize_choice_label`` without a trailing price/extra-cost fragment.

    The model often copies the price beside a row into its label
    ("Triple Luck Choco L (+2.000)") while the screen extraction keeps the
    price as detail ("Triple Luck Choco L"); both must name one option.
    Only a digits-only tail is removed, never words (AGENTS §2.7).
    """
    text = normalize_choice_label(label)
    core = _PRICE_TAIL.sub("", text).strip()
    return core or text


def choice_signature(kind: str, options: list[dict[str, Any]]) -> tuple[str, frozenset[str]]:
    """Return the deduplication signature ``(kind, normalized labels)``."""
    return (
        str(kind or "").strip().lower(),
        frozenset(
            normalize_choice_label(opt.get("label", ""))
            for opt in options
            if isinstance(opt, dict) and normalize_choice_label(opt.get("label", ""))
        ),
    )


def infer_group_selection_mode(
    rule_text: str | None,
    *,
    widget_multi: bool | None = None,
    default_multi: bool | None = None,
) -> tuple[bool | None, int | None]:
    """Infer ``(multi_select, max_select)`` from digits in verbatim rule text.

    Strictly language-agnostic (AGENTS §2.7): uses only numeric values inside
    ``rule_text`` (e.g. ``'Pick 1'`` -> ``(False, 1)``, ``'Optional, max 16'``
    -> ``(True, 16)``) and falls back to widget class / ``default_multi``.
    """
    rule = str(rule_text or "").strip()
    nums = [int(n) for n in re.findall(r"\d+", rule)]
    if len(nums) == 1 and nums[0] == 1 and widget_multi is not True:
        return False, 1
    if any(n > 1 for n in nums):
        return True, max(nums)
    if widget_multi is not None:
        return widget_multi, None
    if rule:
        return (True if default_multi is None else default_multi), None
    return default_multi, None


def build_option_groups(
    options: list[dict[str, Any]],
    *,
    fallback_multi: bool | None = None,
    fallback_max: int | None = None,
) -> list[dict[str, Any]]:
    """Build ordered group descriptors when ``options`` declare ``group`` titles."""
    item_opts = [o for o in options if isinstance(o, dict) and "kind" not in o]
    if not any(str(o.get("group") or "").strip() for o in item_opts):
        return []

    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for opt in item_opts:
        title = str(opt.get("group") or "").strip()
        if title not in grouped:
            order.append(title)
            grouped[title] = {
                "title": title,
                "rule": "",
                "explicit_multi": None,
                "explicit_max": None,
                "option_ids": [],
            }
        bucket = grouped[title]
        oid = str(opt.get("id") or "")
        if oid:
            bucket["option_ids"].append(oid)
        rule = str(opt.get("group_rule") or "").strip()
        if rule and not bucket["rule"]:
            bucket["rule"] = rule
        if isinstance(opt.get("group_multi_select"), bool) and bucket["explicit_multi"] is None:
            bucket["explicit_multi"] = opt["group_multi_select"]
        g_max = opt.get("group_max_select")
        if isinstance(g_max, int) and not isinstance(g_max, bool) and g_max >= 1 and bucket["explicit_max"] is None:
            bucket["explicit_max"] = g_max

    single_group = len(order) == 1
    out: list[dict[str, Any]] = []
    for idx, title in enumerate(order, start=1):
        b = grouped[title]
        inferred_multi, inferred_max = infer_group_selection_mode(
            b["rule"],
            widget_multi=b["explicit_multi"],
            default_multi=(fallback_multi if single_group and fallback_multi is not None else True),
        )
        max_sel = b["explicit_max"] if b["explicit_max"] is not None else inferred_max
        if max_sel is None and single_group and isinstance(fallback_max, int) and fallback_max >= 1:
            max_sel = fallback_max
        out.append(
            {
                "id": f"g{idx}",
                "title": b["title"],
                "rule": b["rule"],
                "multi_select": bool(True if inferred_multi is None else inferred_multi),
                "max_select": max_sel,
                "option_ids": b["option_ids"],
            }
        )
    return out


def validate_ask_user_choice_args(
    args: dict[str, Any],
    *,
    max_options: int = 8,
    max_form_options: int = 60,
) -> tuple[bool, str, dict[str, Any]]:
    """Validate and normalize tool arguments for ``ask_user_choice``."""
    kind = str(args.get("kind") or "").strip().lower()
    if kind not in ("pick_item", "stuck", "form_options"):
        return False, "Invalid 'kind': must be 'pick_item', 'stuck' or 'form_options'.", {}
    if kind == "form_options":
        # A form group (or multi-group sheet) is shown in full, not a sample.
        max_options = max(max_options, max_form_options)

    question = str(args.get("question") or "").strip()
    if not question:
        return False, "Invalid 'question': must be a non-empty string.", {}

    raw_options = args.get("options")
    if not isinstance(raw_options, list) or not raw_options:
        return False, "Invalid 'options': must be a non-empty list.", {}

    cleaned_options: list[dict[str, Any]] = []
    for i, opt in enumerate(raw_options[:max_options], start=1):
        if not isinstance(opt, dict):
            return False, f"Invalid option at position {i}: must be an object.", {}
        label = str(opt.get("label") or "").strip()
        if not label:
            return False, f"Invalid option at position {i}: 'label' must be non-empty.", {}
        item: dict[str, Any] = {"id": str(i), "label": label}
        detail = str(opt.get("detail") or "").strip()
        if detail:
            item["detail"] = detail
        group = str(opt.get("group") or "").strip()
        if group:
            item["group"] = group
        group_rule = str(opt.get("group_rule") or "").strip()
        if group_rule:
            item["group_rule"] = group_rule
        if isinstance(opt.get("group_multi_select"), bool):
            item["group_multi_select"] = opt["group_multi_select"]
        g_max = opt.get("group_max_select")
        if isinstance(g_max, int) and not isinstance(g_max, bool) and g_max >= 1:
            item["group_max_select"] = g_max
        idx_val = opt.get("index")
        if isinstance(idx_val, int) and not isinstance(idx_val, bool):
            item["index"] = idx_val
        cleaned_options.append(item)

    if kind == "pick_item" and len(cleaned_options) < 2:
        return (
            False,
            "Invalid 'options' for kind='pick_item': at least 2 comparable options are required.",
            {},
        )
    if len(cleaned_options) < 1:
        return False, "Invalid 'options': at least 1 option is required.", {}

    reason = str(args.get("reason") or "").strip()
    normalized: dict[str, Any] = {
        "kind": kind,
        "question": question,
        "options": cleaned_options,
        "reason": reason,
    }
    if kind == "form_options":
        has_explicit_multi = "multi_select" in args and args.get("multi_select") is not None
        explicit_multi = _as_bool(args.get("multi_select")) if has_explicit_multi else None
        max_sel = args.get("max_select")
        valid_max = max_sel if isinstance(max_sel, int) and not isinstance(max_sel, bool) and max_sel >= 1 else None
        groups = build_option_groups(
            cleaned_options,
            fallback_multi=explicit_multi,
            fallback_max=valid_max,
        )
        if groups:
            normalized["groups"] = groups
            normalized["multi_select"] = len(groups) > 1 or any(g["multi_select"] for g in groups)
            if len(groups) == 1 and groups[0].get("max_select"):
                normalized["max_select"] = groups[0]["max_select"]
        else:
            normalized["multi_select"] = bool(explicit_multi)
            if valid_max is not None:
                normalized["max_select"] = valid_max
    return True, "", normalized


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1", "yes")


def build_pending_choice_payload(
    *,
    choice_id: str,
    session_id: str | None,
    kind: str,
    question: str,
    options: list[dict[str, Any]],
    reason: str = "",
    screenshot_path: str | None = None,
    created_at: float | None = None,
    multi_select: bool = False,
    max_select: int | None = None,
    groups: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble ``pending_choice.json`` with system-appended options."""
    auto_label = SYSTEM_AUTO_LABEL_STUCK if kind == "stuck" else SYSTEM_AUTO_LABEL_PICK
    full_options = [dict(opt) for opt in options]
    if kind in ("confirm_rules", "confirm_tap"):
        # Rules confirmation (L-082) / a tap the model was unsure about (L-083):
        # the listed options, or a typed instruction.
        full_options.append({"id": "custom", "label": SYSTEM_CORRECT_LABEL, "kind": "custom"})
    else:
        full_options.extend(
            [
                {"id": "auto", "label": auto_label, "kind": "auto"},
                {"id": "custom", "label": SYSTEM_CUSTOM_LABEL, "kind": "custom"},
                {"id": "manual", "label": SYSTEM_MANUAL_LABEL, "kind": "manual"},
            ]
        )
    resolved_groups = (
        list(groups)
        if groups is not None
        else (
            build_option_groups(
                full_options,
                fallback_multi=multi_select,
                fallback_max=max_select,
            )
            if kind == "form_options"
            else []
        )
    )
    payload: dict[str, Any] = {
        "choice_id": choice_id,
        "session_id": session_id,
        "kind": kind,
        "question": question,
        "options": full_options,
        "reason": reason,
        "screenshot_path": screenshot_path,
        "created_at": time.time() if created_at is None else float(created_at),
    }
    if kind == "form_options":
        payload["multi_select"] = bool(
            multi_select or len(resolved_groups) > 1 or any(g.get("multi_select") for g in resolved_groups)
        )
        if max_select:
            payload["max_select"] = int(max_select)
        if resolved_groups:
            payload["groups"] = resolved_groups
    return payload


def read_user_choice_mode(
    trace_dir: str | Path | None,
    *,
    default_ask_on_choice: bool = True,
    default_ask_when_stuck: bool = True,
) -> tuple[bool, bool]:
    """Read ``user_choice_mode.json`` from ``trace_dir``, falling back to defaults."""
    if not trace_dir:
        return bool(default_ask_on_choice), bool(default_ask_when_stuck)
    data = _read_json(Path(trace_dir) / USER_CHOICE_MODE_FILENAME)
    if not data:
        return bool(default_ask_on_choice), bool(default_ask_when_stuck)
    ask_on_choice = data.get("ask_on_choice")
    ask_when_stuck = data.get("ask_when_stuck")
    return (
        bool(ask_on_choice) if isinstance(ask_on_choice, bool) else bool(default_ask_on_choice),
        bool(ask_when_stuck) if isinstance(ask_when_stuck, bool) else bool(default_ask_when_stuck),
    )


def write_user_choice_mode(
    trace_dir: str | Path,
    *,
    ask_on_choice: bool,
    ask_when_stuck: bool,
) -> dict[str, Any]:
    """Atomically write ``user_choice_mode.json`` into ``trace_dir``."""
    payload = {
        "ask_on_choice": bool(ask_on_choice),
        "ask_when_stuck": bool(ask_when_stuck),
        "updated_at": time.time(),
    }
    _atomic_write_json(Path(trace_dir) / USER_CHOICE_MODE_FILENAME, payload)
    return payload


def read_pending_choice(trace_dir: str | Path | None) -> dict[str, Any] | None:
    """Read ``pending_choice.json`` if present."""
    if not trace_dir:
        return None
    return _read_json(Path(trace_dir) / PENDING_CHOICE_FILENAME)


def write_choice_answer(trace_dir: str | Path, answer: dict[str, Any]) -> None:
    """Atomically write ``choice_answer.json`` into ``trace_dir``."""
    _atomic_write_json(Path(trace_dir) / CHOICE_ANSWER_FILENAME, answer)


def clear_user_choice_files(trace_dir: str | Path | None) -> None:
    """Remove ``pending_choice.json`` and ``choice_answer.json`` from ``trace_dir``."""
    if not trace_dir:
        return
    base = Path(trace_dir)
    _safe_unlink(base / PENDING_CHOICE_FILENAME)
    _safe_unlink(base / CHOICE_ANSWER_FILENAME)


def append_user_choice_history(trace_dir: str | Path, record: dict[str, Any]) -> None:
    """Append a completed/cancelled user-choice Q&A record to ``user_choices.jsonl``."""
    base = Path(trace_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / USER_CHOICES_FILENAME
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        logger.debug(f"Could not append user choice history to {path}: {exc}")


def read_user_choice_history(trace_dir: str | Path | None) -> list[dict[str, Any]]:
    """Read all persisted Q&A records from ``user_choices.jsonl``."""
    if not trace_dir:
        return []
    path = Path(trace_dir) / USER_CHOICES_FILENAME
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                records.append(item)
    except OSError as exc:
        logger.debug(f"Could not read user choice history from {path}: {exc}")
    return records


def build_user_choice_history_record(
    *,
    pending: dict[str, Any],
    resolved: dict[str, Any] | None,
    waited_s: float,
    resolved_at: float | None = None,
) -> dict[str, Any]:
    """Build the persistent Q&A record saved to ``user_choices.jsonl`` and SSE."""
    is_resolved = resolved is not None
    answer = (
        dict(resolved)
        if resolved is not None
        else {"choice_id": pending.get("choice_id"), "type": "cancelled"}
    )
    record: dict[str, Any] = {
        "choice_id": pending.get("choice_id"),
        "session_id": pending.get("session_id"),
        "kind": pending.get("kind"),
        "question": pending.get("question", ""),
        "reason": pending.get("reason", ""),
        "options": pending.get("options", []),
        "multi_select": bool(pending.get("multi_select", False)),
        "max_select": pending.get("max_select"),
        **({"groups": pending.get("groups")} if pending.get("groups") else {}),
        "screenshot_path": pending.get("screenshot_path"),
        "created_at": pending.get("created_at"),
        "resolved_at": time.time() if resolved_at is None else float(resolved_at),
        "waited_s": round(max(0.0, float(waited_s)), 3),
        "status": "resolved" if is_resolved else "cancelled",
        "answer": answer,
        "answer_summary": (
            user_answer_summary(answer)
            if is_resolved
            else "Đã dừng khi đang chờ trả lời"
        ),
    }
    return record


def compact_pending_choice(pending: dict[str, Any]) -> dict[str, Any]:
    """Return the compact summary stored in ``status.json`` / ``active_tasks``."""
    created_at = pending.get("created_at")
    waiting_seconds = (
        round(max(0.0, time.time() - float(created_at)), 1)
        if isinstance(created_at, (int, float))
        else 0.0
    )
    return {
        "choice_id": pending.get("choice_id"),
        "kind": pending.get("kind"),
        "question": pending.get("question"),
        "options": pending.get("options", []),
        "reason": pending.get("reason", ""),
        "screenshot_path": pending.get("screenshot_path"),
        "multi_select": bool(pending.get("multi_select", False)),
        "max_select": pending.get("max_select"),
        **({"groups": pending.get("groups")} if pending.get("groups") else {}),
        "created_at": created_at,
        "waiting_seconds": waiting_seconds,
    }


def update_status_user_choice(
    session_id: str | None,
    pending: dict[str, Any] | None,
) -> None:
    """Update ``status.json`` with ``awaiting_user`` ONLY if ``status.json`` already exists.

    Storage ``status`` is intentionally kept untouched (remains ``"running"``) so
    liveness checks, stop, and instruction injection continue to work normally.
    """
    if not session_id:
        return
    sid = str(session_id)
    try:
        existing = trace_store.read_status(sid)
        if not existing:
            return
        if pending is not None:
            trace_store.update_trace_fields(
                sid,
                awaiting_user=True,
                pending_choice=compact_pending_choice(pending),
            )
        else:
            trace_store.update_trace_fields(
                sid,
                awaiting_user=False,
                pending_choice=None,
            )
    except Exception as exc:
        logger.debug(f"Could not update awaiting_user in status.json for {sid}: {exc}")


def _format_grouped_option_lines(pending: dict[str, Any], *, style: str) -> list[str]:
    """Render option lines, grouped under headers when ``pending['groups']`` exists."""
    options = [o for o in (pending.get("options") or []) if isinstance(o, dict)]
    groups = [g for g in (pending.get("groups") or []) if isinstance(g, dict)]
    by_id = {str(o.get("id") or ""): o for o in options if "kind" not in o}
    lines: list[str] = []

    def _opt_line(opt: dict[str, Any]) -> str:
        oid = str(opt.get("id") or "")
        label = str(opt.get("label") or "")
        detail = str(opt.get("detail") or "").strip()
        if style == "cli":
            shortcut = ""
            if oid == "auto":
                shortcut = " [a/auto]"
            elif oid == "manual":
                shortcut = " [làm xong trên điện thoại rồi gõ m/manual]"
            elif oid == "custom":
                shortcut = " [nhập chữ bất kỳ]"
            suffix = f" — {detail}" if detail else ""
            return f"  {oid}. {label}{shortcut}{suffix}"
        suffix = f" — {detail}" if detail else ""
        return f"  - {oid}: {label}{suffix}"

    if groups:
        seen_ids: set[str] = set()
        for g in groups:
            title = str(g.get("title") or "").strip()
            rule = str(g.get("rule") or "").strip()
            header = f"{title} ({rule})" if (title and rule) else (title or rule)
            if header:
                lines.append(f"  [{header}]" if style == "cli" else f"  {header}:")
            for oid in g.get("option_ids") or []:
                opt = by_id.get(str(oid))
                if opt:
                    seen_ids.add(str(oid))
                    lines.append(_opt_line(opt))
        for opt in options:
            if "kind" not in opt and str(opt.get("id") or "") not in seen_ids:
                lines.append(_opt_line(opt))
        for opt in options:
            if "kind" in opt:
                lines.append(_opt_line(opt))
        return lines

    for opt in options:
        lines.append(_opt_line(opt))
    return lines


def build_needs_input_message(trace_id: str, pending: dict[str, Any]) -> str:
    """Build a self-contained notification message for MCP/external notifiers."""
    choice_id = pending.get("choice_id", "")
    kind = pending.get("kind", "pick_item")
    question = pending.get("question", "")
    lines = [
        f"ARTEMIS needs your input (trace_id: {trace_id}, choice_id: {choice_id}, kind: {kind}).",
        "",
        f"Question: {question}",
        "",
        "Options:",
    ]
    lines.extend(_format_grouped_option_lines(pending, style="mcp"))

    auto_note = (
        '("auto" = let AI try ONLY the listed steps above within a fixed turn budget)'
        if kind == "stuck"
        else '("auto" = let AI pick the best option for the goal)'
    )
    multi_note = ""
    if pending.get("groups"):
        multi_note = ' Multiple options across groups allowed, e.g. "1, 5, 7".'
    elif pending.get("multi_select"):
        multi_note = ' Checkbox group: several numbers allowed, e.g. "1,3".'
    lines.extend(
        [
            "",
            f"Ask the user to choose, then call "
            f'mobile_manage_task(action="answer_choice", trace_id="{trace_id}", '
            f'instruction="<option number | auto | manual | custom text>"). {auto_note}{multi_note}',
        ]
    )
    return "\n".join(lines)


def _dispatch_needs_input_notification(
    session_id: str | None,
    pending: dict[str, Any],
) -> None:
    """Best-effort dispatch of ``needs_input`` via MCP notifiers when running under MCP."""
    if not session_id:
        return
    sid = str(session_id)
    conv_id: str | None = os.getenv("ARTEMIS_CONVERSATION_ID") or None
    if not conv_id:
        try:
            status_data = trace_store.read_status(sid)
            if isinstance(status_data, dict):
                raw_conv = status_data.get("conversation_id")
                if raw_conv:
                    conv_id = str(raw_conv)
        except Exception:
            conv_id = None
    if not conv_id or conv_id.lower() in ("default", "none", ""):
        return
    try:
        from mcp_server.notifiers import notify

        notify(
            conversation_id=conv_id,
            message=build_needs_input_message(sid, pending),
            title="Artemis Needs Input",
            event_type="needs_input",
            payload={
                "trace_id": sid,
                "choice_id": pending.get("choice_id"),
                "kind": pending.get("kind"),
                "question": pending.get("question"),
                "options": pending.get("options", []),
            },
        )
    except Exception as exc:
        logger.debug(f"needs_input notification skipped for {sid}: {exc}")


def _publish_choice_event(
    data_engine: Any,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    """Publish SSE event via ``data_engine._publish`` if available."""
    if data_engine is None:
        return
    publish = getattr(data_engine, "_publish", None)
    if callable(publish):
        try:
            publish(event_type, payload)
        except Exception as exc:
            logger.debug(f"Failed to publish {event_type}: {exc}")


def _validate_group_constraints(ids: list[str], groups: list[dict[str, Any]]) -> str | None:
    """Validate picked ``ids`` against each group's single/multi/max rule."""
    if not groups:
        return None
    picked_set = set(ids)
    for g in groups:
        if not isinstance(g, dict):
            continue
        group_ids = {str(x) for x in (g.get("option_ids") or [])}
        chosen = [oid for oid in ids if oid in group_ids and oid in picked_set]
        if not chosen:
            continue  # Empty group = user skipped it (never force a default).
        title = str(g.get("title") or g.get("id") or "nhóm").strip()
        if not g.get("multi_select", True) and len(chosen) > 1:
            return f"Nhóm '{title}' chỉ được chọn 1 lựa chọn."
        max_sel = g.get("max_select")
        if isinstance(max_sel, int) and len(chosen) > max_sel:
            return f"Nhóm '{title}' chỉ được chọn tối đa {max_sel} lựa chọn."
    return None


def _attach_group_selections(
    out: dict[str, Any],
    chosen_ids: list[str],
    pending: dict[str, Any],
) -> None:
    """Attach per-group selection breakdown onto a validated answer dict."""
    groups = [g for g in (pending.get("groups") or []) if isinstance(g, dict)]
    if not groups:
        return
    by_id = {
        str(o.get("id")): o
        for o in (pending.get("options") or [])
        if isinstance(o, dict) and "kind" not in o
    }
    chosen_set = set(chosen_ids)
    breakdown: list[dict[str, Any]] = []
    for g in groups:
        g_ids = [str(oid) for oid in (g.get("option_ids") or []) if str(oid) in chosen_set]
        breakdown.append(
            {
                "id": str(g.get("id") or ""),
                "title": str(g.get("title") or ""),
                "rule": str(g.get("rule") or ""),
                "option_ids": g_ids,
                "labels": [str(by_id[i].get("label") or "") for i in g_ids if i in by_id],
                "details": [str(by_id[i].get("detail") or "") for i in g_ids if i in by_id],
            }
        )
    out["group_selections"] = breakdown


def validate_choice_selection(
    answer: dict[str, Any],
    pending: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate ``answer`` against ``pending``, returning ``(normalized, error_msg)``."""
    expected_id = pending.get("choice_id")
    if answer.get("choice_id") != expected_id:
        return None, "choice_id không khớp với câu hỏi đang chờ hiện tại."
    source = str(answer.get("source") or "").strip()
    ans_type = str(answer.get("type") or "").strip().lower()
    groups = [g for g in (pending.get("groups") or []) if isinstance(g, dict)]
    out: dict[str, Any] | None = None
    if ans_type == "option":
        opt_id = str(answer.get("option_id") or "").strip()
        for opt in pending.get("options") or []:
            if isinstance(opt, dict) and str(opt.get("id")) == opt_id and "kind" not in opt:
                if opt.get("unavailable"):
                    return None, f"'{opt.get('label', '')}' đang mờ trên màn hình (không chọn được)."
                out = {
                    "choice_id": expected_id,
                    "type": "option",
                    "option_id": opt_id,
                    "label": opt.get("label", ""),
                    "detail": opt.get("detail", ""),
                }
                _attach_group_selections(out, [opt_id], pending)
                break
        if out is None:
            return None, "option_id không hợp lệ."
    elif ans_type == "options":
        if not pending.get("multi_select") and not groups:
            return None, "Câu hỏi này chỉ cho chọn một lựa chọn."
        out, err = _validate_multi_answer_with_reason(answer, pending)
        if err:
            return None, err
    elif ans_type == "auto":
        out = {"choice_id": expected_id, "type": "auto"}
    elif ans_type == "custom":
        text = str(answer.get("text") or "").strip()
        if not text:
            return None, "Nội dung yêu cầu khác không được để trống."
        out = {"choice_id": expected_id, "type": "custom", "text": text}
    elif ans_type == "manual":
        out = {"choice_id": expected_id, "type": "manual"}
    else:
        return None, "Loại lựa chọn không hợp lệ."
    if out is not None and source:
        out["source"] = source
    return out, None


def _validate_answer_for_pending(
    answer: dict[str, Any],
    pending: dict[str, Any],
) -> dict[str, Any] | None:
    """Return normalized answer dict if ``answer`` matches ``pending``, else ``None``."""
    out, _ = validate_choice_selection(answer, pending)
    return out


def _validate_multi_answer_with_reason(
    answer: dict[str, Any],
    pending: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Several options of a checkbox/grouped form (``type='options'``)."""
    groups = [g for g in (pending.get("groups") or []) if isinstance(g, dict)]
    if not pending.get("multi_select") and not groups:
        return None, "Câu hỏi này chỉ cho chọn một lựa chọn."
    raw_ids = answer.get("option_ids")
    if not isinstance(raw_ids, list):
        return None, "option_ids không hợp lệ."
    by_id = {
        str(o.get("id")): o
        for o in (pending.get("options") or [])
        if isinstance(o, dict) and "kind" not in o
    }
    ids: list[str] = []
    for rid in raw_ids:
        sid = str(rid).strip()
        if sid not in by_id:
            return None, "option_ids không hợp lệ."
        if by_id[sid].get("unavailable"):
            return None, f"'{by_id[sid].get('label', '')}' đang mờ trên màn hình (không chọn được)."
        if sid not in ids:
            ids.append(sid)
    if not ids:
        return None, "Vui lòng chọn ít nhất một lựa chọn."
    if groups:
        group_err = _validate_group_constraints(ids, groups)
        if group_err:
            return None, group_err
    else:
        max_sel = pending.get("max_select")
        if isinstance(max_sel, int) and len(ids) > max_sel:
            return None, f"Chỉ được chọn tối đa {max_sel} lựa chọn."
    out: dict[str, Any] = {
        "choice_id": pending.get("choice_id"),
        "type": "options",
        "option_ids": ids,
        "labels": [by_id[i].get("label", "") for i in ids],
        "details": [by_id[i].get("detail", "") for i in ids],
    }
    _attach_group_selections(out, ids, pending)
    return out, None


def _validate_multi_answer(answer: dict[str, Any], pending: dict[str, Any]) -> dict[str, Any] | None:
    """Several options of a checkbox group (``type='options'``), else None."""
    out, _ = _validate_multi_answer_with_reason(answer, pending)
    return out


async def wait_for_user_choice(
    *,
    trace_dir: str | Path,
    session_id: str | None,
    kind: str,
    question: str,
    options: list[dict[str, Any]],
    reason: str = "",
    screenshot_path: str | None = None,
    data_engine: Any = None,
    poll_interval_s: float = 0.5,
    multi_select: bool = False,
    max_select: int | None = None,
    groups: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], float]:
    """Persist pending choice, emit SSE/notifications, and wait with no timeout.

    Returns ``(resolved_answer, user_wait_seconds)``. Propagates
    ``asyncio.CancelledError`` without swallowing it and always cleans up
    ``pending_choice.json``, ``choice_answer.json``, and ``status.json`` in
    ``finally``.
    """
    base = Path(trace_dir)
    base.mkdir(parents=True, exist_ok=True)
    choice_id = f"c_{uuid.uuid4().hex[:12]}"
    pending = build_pending_choice_payload(
        choice_id=choice_id,
        session_id=str(session_id) if session_id else None,
        kind=kind,
        question=question,
        options=options,
        reason=reason,
        screenshot_path=screenshot_path,
        multi_select=multi_select,
        max_select=max_select,
        groups=groups,
    )

    pending_path = base / PENDING_CHOICE_FILENAME
    answer_path = base / CHOICE_ANSWER_FILENAME

    # Remove any stale answer before publishing the new pending question.
    _safe_unlink(answer_path)
    _atomic_write_json(pending_path, pending)
    update_status_user_choice(session_id, pending)

    _publish_choice_event(
        data_engine,
        "user_choice_requested",
        {**pending, "session_id": str(session_id) if session_id else pending.get("session_id")},
    )
    _dispatch_needs_input_notification(session_id, pending)

    started = time.monotonic()
    resolved: dict[str, Any] | None = None
    cli_prompt_task: asyncio.Task | None = None
    cli_stop_event = threading.Event()
    cli_has_stop_event = False
    if _cli_choice_prompt_handler is not None:
        handler = _cli_choice_prompt_handler
        try:
            cli_has_stop_event = len(inspect.signature(handler).parameters) >= 2
        except (TypeError, ValueError):
            cli_has_stop_event = False

        async def _drive_cli_prompt() -> None:
            try:
                if cli_has_stop_event:
                    raw = await asyncio.to_thread(handler, pending, cli_stop_event)  # type: ignore[arg-type]
                else:
                    raw = await asyncio.to_thread(handler, pending)  # type: ignore[call-arg]
            except Exception as exc:
                logger.debug(f"CLI choice prompt ended with {exc}")
                return
            if raw is None or cli_stop_event.is_set():
                return
            parsed = parse_choice_input(raw, pending)
            if parsed is not None:
                parsed["source"] = "cli"
                await asyncio.to_thread(write_choice_answer, base, parsed)

        cli_prompt_task = asyncio.create_task(_drive_cli_prompt())

    try:
        while True:
            raw_answer = await asyncio.to_thread(_read_json, answer_path)
            if raw_answer is not None:
                validated = _validate_answer_for_pending(raw_answer, pending)
                if validated is not None:
                    resolved = validated
                    break
                # Ignore mismatched or invalid choice_answer.json (unlink stale answer)
                if raw_answer.get("choice_id") != choice_id:
                    logger.debug(
                        f"Ignoring stale choice_answer with choice_id={raw_answer.get('choice_id')!r}"
                    )
                    _safe_unlink(answer_path)

            injected = await asyncio.to_thread(_check_injected_instruction_file, str(base))
            if injected and str(injected.get("instruction") or "").strip():
                resolved = {
                    "choice_id": choice_id,
                    "type": "custom",
                    "text": str(injected["instruction"]).strip(),
                    "from_injected_instruction": True,
                    "release_loop": bool(injected.get("release_loop")),
                }
                break

            await asyncio.sleep(poll_interval_s)

        waited_s = round(max(0.0, time.monotonic() - started), 3)
        return resolved, waited_s
    finally:
        cli_stop_event.set()
        if cli_prompt_task is not None and not cli_prompt_task.done():
            cur_task = asyncio.current_task()
            being_cancelled = bool(cur_task is not None and cur_task.cancelling())
            if cli_has_stop_event and not being_cancelled:
                try:
                    await asyncio.wait_for(cli_prompt_task, timeout=1.0)
                except Exception:
                    pass
            if not cli_prompt_task.done():
                cli_prompt_task.cancel()
        final_waited_s = round(max(0.0, time.monotonic() - started), 3)
        history_record = build_user_choice_history_record(
            pending=pending,
            resolved=resolved,
            waited_s=final_waited_s,
        )
        append_user_choice_history(base, history_record)
        clear_user_choice_files(base)
        update_status_user_choice(session_id, None)
        _publish_choice_event(
            data_engine,
            "user_choice_resolved",
            {
                "choice_id": choice_id,
                "session_id": str(session_id) if session_id else None,
                "kind": kind,
                "resolution": resolved or {"choice_id": choice_id, "type": "cancelled"},
                "record": history_record,
            },
        )


def find_comparable_items(
    elements: list[dict[str, Any]] | None,
    width: int | None,
    height: int | None,
    *,
    min_items: int = 3,
    min_text_len: int = 12,
    min_width_ratio: float = 0.25,
) -> list[str]:
    """Texts of repeated, same-layout items (product cards, offers, result rows).

    Purely structural (app- and language-agnostic, AGENTS §2.7): accessibility
    text elements of the same class and the same width (2% of the screen
    width) that sit on at least two different rows. Short labels (tabs,
    buttons, prices) and narrow chips are ignored. Returns the texts of the
    largest such group with at least ``min_items`` distinct texts, else ``[]``.
    """
    if not elements:
        return []
    rights = [
        e["bounds"][2] for e in elements
        if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
    ]
    screen_w = int(width or 0) or (max(rights) if rights else 0)
    if screen_w <= 0:
        return []
    # A control's own label (slider / switch / checkbox / radio row of a settings page) names a setting,
    # not an item to pick (run 4f1308ab: "Media / Notification / Alarm volume" sliders raised a pick_item card)
    control_labels = {
        _clean_label(e.get("text")) for e in elements
        if isinstance(e, dict) and str(e.get("data_kind") or "") in ("slider", "switch", "checkbox", "radio")
    }
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for el in elements:
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("is_hint"):
            continue
        text = _clean_label(el.get("text"))
        if text in control_labels:
            continue
        bounds = el.get("bounds")
        if len(text) < min_text_len or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
            continue
        if not looks_like_identifier(text) and not _mostly_letters(text):
            continue  # a price / rating / sold-count line, not an item name
        left, top, right, bottom = bounds
        w = right - left
        if w < screen_w * min_width_ratio or bottom <= top:
            continue
        key = (str(el.get("class") or ""), int(round(w * 50 / screen_w)))
        groups.setdefault(key, []).append(el)

    def _readable_name(member: dict[str, Any]) -> str:
        """The member's own label, or for an id-only container the longest
        readable text drawn inside its bounds (the card's title)."""
        own = _clean_label(member.get("text"))
        if not looks_like_identifier(own):
            return own
        l0, t0, r0, b0 = member["bounds"]
        best_inner, best_letters = "", 0
        for other in elements:
            if other is member or not isinstance(other, dict):
                continue
            ob = other.get("bounds")
            txt = _clean_label(other.get("text"))
            if not isinstance(ob, (list, tuple)) or len(ob) != 4 or looks_like_identifier(txt):
                continue
            if not (l0 <= ob[0] and t0 <= ob[1] and ob[2] <= r0 and ob[3] <= b0) or not _mostly_letters(txt):
                continue
            # The title is the inner text with the most letters (not a rating,
            # price or sold-count line, which are mostly digits and symbols).
            letters = sum(ch.isalpha() for ch in txt)
            if letters > best_letters:
                best_inner, best_letters = txt, letters
        return best_inner if len(best_inner) >= min_text_len else ""

    best: list[str] = []
    for members in groups.values():
        rows = {int(round(m["bounds"][1] * 100 / max(1, int(height or 0) or screen_w * 2))) for m in members}
        if len(rows) < 2:
            continue
        texts: list[str] = []
        for m in members:
            t = _readable_name(m)
            # A member with no readable name (skeleton / still loading) is skipped:
            # never hint with developer ids or empty placeholders.
            if t and t not in texts:
                texts.append(t)
        if len(texts) >= min_items and len(texts) > len(best):
            best = texts
    if best:
        return best

    # Fallback for 2-column / image-first product cards whose titles are only
    # exposed via OCR below/beside small unlabeled action buttons (e.g. '+' add
    # buttons on menu grids). Plain OCR-only screens without paired action
    # buttons still return [] so banners or static text never trigger.
    screen_h = int(height or 0) or max(
        (
            int(e["bounds"][3])
            for e in elements
            if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
        ),
        default=screen_w * 2,
    )
    raw_buttons: list[tuple[int, int, int, int]] = []
    xml_card_titles: list[str] = []
    for el in elements:
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("ocr_virtual"):
            continue
        b = _element_box(el)
        if b is None:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        own_t = _clean_label(el.get("text"))
        desc_t = _clean_label(el.get("content_desc") or el.get("content_description"))
        has_real_label = bool(own_t and not el.get("ocr_label")) or bool(desc_t)
        is_unlabeled_btn = (
            not has_real_label
            and (not el.get("is_hint") or not own_t)
        )
        if (
            is_unlabeled_btn
            and b[1] >= screen_h * 0.15
            and b[3] <= screen_h * 0.96
            and 0 < w <= screen_w * 0.18
            and 0 < h <= screen_h * 0.10
        ):
            raw_buttons.append(b)
        elif (
            not el.get("is_hint")
            and len(own_t) >= min_text_len
            and _mostly_letters(own_t)
            and w >= screen_w * min_width_ratio
            and b[1] >= screen_h * 0.35
            and any(ch.isdigit() for ch in own_t)
        ):
            xml_card_titles.append(own_t)

    # Exclude dense horizontal icon strips (e.g. Like / Comment / Share toolbars on social feeds)
    # where >= 2 small icons sit side-by-side on the same row closer than one card column.
    action_buttons: list[tuple[int, int, int, int]] = []
    for b in raw_buttons:
        cx_b, cy_b = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        h_b = b[3] - b[1]
        in_dense_row = any(
            ob is not b
            and abs(((ob[1] + ob[3]) / 2) - cy_b) <= max(h_b, ob[3] - ob[1]) * 0.8
            and abs(((ob[0] + ob[2]) / 2) - cx_b) < screen_w * 0.28
            for ob in raw_buttons
        )
        if not in_dense_row:
            action_buttons.append(b)

    # Keep a uniform-sized cluster of card buttons (e.g. matching '+' add buttons),
    # filtering out odd decorative icons of different sizes.
    if len(action_buttons) >= 2:
        best_cluster: list[tuple[int, int, int, int]] = []
        for anchor in action_buttons:
            aw, ah = anchor[2] - anchor[0], anchor[3] - anchor[1]
            cluster = [
                b for b in action_buttons
                if max(aw, b[2] - b[0]) <= max(1, min(aw, b[2] - b[0])) * 1.35
                and max(ah, b[3] - b[1]) <= max(1, min(ah, b[3] - b[1])) * 1.35
            ]
            if len(cluster) > len(best_cluster):
                best_cluster = cluster
        action_buttons = best_cluster

    if len(action_buttons) < 2:
        return []

    paired_ocr: list[tuple[int, int, str]] = []
    for el in elements:
        if not isinstance(el, dict) or not el.get("is_ocr"):
            continue
        b = _element_box(el)
        txt = _clean_label(el.get("text"))
        if b is None or len(txt) < 8 or looks_like_identifier(txt) or not _mostly_letters(txt):
            continue
        if b[1] < screen_h * 0.20 or (b[3] - b[1]) > screen_h * 0.08:
            continue
        for bb in action_buttons:
            # OCR title sits right below the card's '+' button in the same card column.
            v_gap = b[1] - bb[3]
            h_aligned = (
                bb[0] - screen_w * 0.34 <= b[0] <= bb[2] + screen_w * 0.04
                and b[2] <= bb[2] + screen_w * 0.10
            )
            if -screen_h * 0.02 <= v_gap <= screen_h * 0.05 and h_aligned:
                paired_ocr.append((b[1], b[0], txt))
                break
    if len(paired_ocr) < 2:
        return []
    combined: list[str] = []
    for t in xml_card_titles:
        if t not in combined:
            combined.append(t)
    for _, _, t in sorted(paired_ocr):
        if t not in combined:
            combined.append(t)
    return combined if len(combined) >= min_items else []


def _clean_label(text: Any) -> str:
    """Accessibility labels that join several texts with ``!`` runs, tidied."""
    return re.sub(r"\s+", " ", re.sub(r"!{1,}", " ", str(text or ""))).strip(" -–|")


def _mostly_letters(text: str) -> bool:
    """At least 60% of the visible characters are letters (names, not numbers)."""
    visible = [ch for ch in str(text or "") if not ch.isspace()]
    return bool(visible) and sum(ch.isalpha() for ch in visible) * 5 >= len(visible) * 3


def looks_like_identifier(text: str) -> bool:
    """True for developer ids shown in place of a label (``card_item_0``, ``pkg:id/x``)."""
    t = str(text or "").strip()
    return bool(t) and not any(ch.isspace() for ch in t) and ("_" in t or ":id/" in t)


def _element_box(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    if not isinstance(el, dict):
        return None
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4 and b[2] > b[0] and b[3] > b[1]:
        return int(b[0]), int(b[1]), int(b[2]), int(b[3])
    return None


def _checkable_control_kind(
    el: dict[str, Any],
    screen_w: int,
    screen_h: int,
) -> str | None:
    cls = str(el.get("class") or "")
    if any(k in cls for k in ("CheckBox", "RadioButton", "CheckedTextView")):
        return "explicit"
    if str(el.get("checkable") or "").strip().lower() == "true":
        return "explicit"
    # Only a node that IS ticked proves it is tickable: accessibility dumps carry
    # checked="false" on every node (helper / UIAutomator), so "false" says nothing
    # (L-092: every text line became an option and groups merged).
    if str(el.get("checked") or "").strip().lower() == "true":
        return "explicit"
    own = str(el.get("text") or "").strip()
    low = own.lower()
    if own and looks_like_identifier(own) and any(k in low for k in ("check", "radio", "tick")):
        return "explicit"
    b = _element_box(el)
    if b is None:
        return None
    w, h = b[2] - b[0], b[3] - b[1]
    small = 0 < w <= screen_w * 0.15 and 0 < h <= screen_h * 0.08
    if small and not own:
        return "custom"
    return None


def _row_label_and_detail(
    elements: list[dict[str, Any]],
    el: dict[str, Any],
    *,
    strict_custom: bool,
    screen_w: int,
    screen_h: int,
) -> tuple[str, str]:
    own = _clean_label(el.get("text"))
    el_box = _element_box(el)
    if el_box is None:
        return (own if own and not looks_like_identifier(own) else ""), ""
    mid = (el_box[1] + el_box[3]) / 2
    def _same_row(ob: tuple[int, int, int, int]) -> bool:
        if ob[1] <= mid <= ob[3]:
            return True
        ov = min(el_box[3], ob[3]) - max(el_box[1], ob[1])
        return ov >= max(1, min(el_box[3] - el_box[1], ob[3] - ob[1]) * 0.3)

    best_el: dict[str, Any] | None = None
    best, best_letters = (own, sum(ch.isalpha() for ch in own)) if (own and not looks_like_identifier(own)) else ("", 0)
    # Rank: the text whose box holds the control's mid line, then the nearest
    # vertical center, then the longer wording. Letters alone picked a longer
    # line that only grazed the row (9420ce72 turn 22: "Two restaurants, one
    # delivery fee" from the layer below won over the row's own "Meet at lobby").
    best_rank: tuple[int, float, int] | None = None
    if not best:
        for other in elements:
            ob = _element_box(other)
            if other is el or ob is None:
                continue
            if strict_custom:
                if other.get("is_ocr") or other.get("ocr_virtual"):
                    continue
                if ob[3] - ob[1] > screen_h * 0.08:
                    continue
            txt = _clean_label(other.get("text"))
            if not txt or looks_like_identifier(txt) or not _same_row(ob):
                continue
            if txt.startswith("+"):
                continue
            letters = sum(ch.isalpha() for ch in txt)
            if strict_custom and letters < 2:
                continue
            rank = (
                0 if ob[1] <= mid <= ob[3] else 1,
                abs((ob[1] + ob[3]) / 2 - mid),
                -letters,
            )
            if best_rank is None or rank < best_rank:
                best_rank, best, best_letters, best_el = rank, txt, letters, other
    if not best:
        return "", ""

    best_right = _element_box(best_el)[2] if best_el is not None and _element_box(best_el) else el_box[2]
    detail_parts: list[str] = []
    for other in elements:
        if other is el or other is best_el:
            continue
        if other.get("is_ocr") or other.get("ocr_virtual") or other.get("is_hint"):
            continue
        ob = _element_box(other)
        if ob is None or ob[3] - ob[1] > screen_h * 0.08:
            continue
        if not _same_row(ob):
            continue
        txt = _clean_label(other.get("text"))
        if not txt or looks_like_identifier(txt) or txt == best:
            continue
        if ob[0] >= max(best_right, int(screen_w * 0.50)):
            detail_parts.append(txt)
    return best, ", ".join(detail_parts)


def _find_header_and_rule(
    elements: list[dict[str, Any]],
    *,
    first_top: int,
    min_bottom_bound: int,
    min_ctrl_left: int,
    screen_w: int,
    screen_h: int,
    exclude_ids: set[int] | None = None,
) -> tuple[dict[str, Any] | None, str, str]:
    """Find left-aligned header directly above an option cluster + right-side verbatim rule."""
    tol = max(12, int(screen_h * 0.012))
    max_dist = int(screen_h * 0.12)
    best_hdr: dict[str, Any] | None = None
    best_dist = max_dist + 1
    for el in elements:
        if exclude_ids and id(el) in exclude_ids:
            continue
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("ocr_virtual") or el.get("is_hint"):
            continue
        if _checkable_control_kind(el, screen_w, screen_h) is not None:
            continue
        hb = _element_box(el)
        if hb is None or hb[3] - hb[1] > screen_h * 0.09:
            continue
        txt = _clean_label(el.get("text"))
        if not txt or looks_like_identifier(txt) or txt.startswith("+") or not _mostly_letters(txt):
            continue
        if hb[0] >= screen_w * 0.48 or hb[0] > min_ctrl_left + screen_w * 0.18:
            continue
        if hb[1] < min_bottom_bound - tol or hb[3] > first_top + tol:
            continue
        dist = max(0, first_top - hb[3])
        if dist <= max_dist and dist < best_dist:
            best_dist = dist
            best_hdr = el
    if best_hdr is None:
        return None, "", ""

    hb = _element_box(best_hdr)
    assert hb is not None
    hdr_mid = (hb[1] + hb[3]) / 2
    hdr_h = hb[3] - hb[1]
    y_tol = max(hdr_h * 0.85, screen_h * 0.03)
    rule_chunks: list[tuple[int, str]] = []
    for el in elements:
        if el is best_hdr or not isinstance(el, dict):
            continue
        if el.get("is_ocr") or el.get("ocr_virtual") or el.get("is_hint"):
            continue
        rb = _element_box(el)
        if rb is None or rb[3] - rb[1] > screen_h * 0.08:
            continue
        if rb[0] <= hb[2] or rb[0] < screen_w * 0.35:
            continue
        r_mid = (rb[1] + rb[3]) / 2
        if abs(r_mid - hdr_mid) > y_tol:
            continue
        rtxt = _clean_label(el.get("text"))
        if not rtxt or looks_like_identifier(rtxt) or rtxt.startswith("+"):
            continue
        rule_chunks.append((rb[0], rtxt))
    rule_chunks.sort(key=lambda pair: pair[0])
    rule_text = " ".join(t for _, t in rule_chunks)
    hdr_text = _clean_label(best_hdr.get("text"))
    if not rule_text and (
        bool(best_hdr.get("required")) or str(best_hdr.get("text") or "").rstrip().endswith("*")
    ):
        rule_text = "required"
    return best_hdr, hdr_text.rstrip(" *").strip() or hdr_text, rule_text


def _collect_selectable_clusters(
    elements: list[dict[str, Any]],
    *,
    screen_w: int,
    screen_h: int,
    split_on_headers: bool,
) -> list[tuple[list[tuple[str, dict[str, Any]]], dict[str, Any] | None, str, str]]:
    """Group vertical selectable controls into clusters; optionally split at section headers."""
    columns: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for el in elements:
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("ocr_virtual"):
            continue
        kind = _checkable_control_kind(el, screen_w, screen_h)
        if not kind:
            continue
        b = _element_box(el)
        if b is None:
            continue
        if kind == "custom" and b[1] < screen_h * 0.09:
            continue  # top app-bar nav buttons (e.g. Back at ~6.8%) sit beside pinned titles, not options
        cls = str(el.get("class") or "")
        if "Switch" in cls or "Toggle" in cls:
            continue  # settings toggles are independent on/off controls, not a choice group
        columns.setdefault(int(((b[0] + b[2]) / 2) // max(1, screen_w * 0.04)), []).append((kind, el))

    out: list[tuple[list[tuple[str, dict[str, Any]]], dict[str, Any] | None, str, str]] = []
    for members in columns.values():
        sorted_members = sorted(members, key=lambda item: item[1]["bounds"][1])
        has_explicit_col = any(k == "explicit" for k, _ in sorted_members)
        clusters: list[list[tuple[str, dict[str, Any]]]] = []
        cur: list[tuple[str, dict[str, Any]]] = []
        for entry in sorted_members:
            if not cur:
                cur.append(entry)
                continue
            pb = cur[-1][1]["bounds"]
            cb = entry[1]["bounds"]
            prev_h = pb[3] - pb[1]
            cur_h = cb[3] - cb[1]
            gap = cb[1] - pb[3]
            header_splits = False
            if split_on_headers and gap >= max(8, int(screen_h * 0.008)):
                hdr, _, _ = _find_header_and_rule(
                    elements,
                    first_top=int(cb[1]),
                    min_bottom_bound=int(pb[3]),
                    min_ctrl_left=int(min(pb[0], cb[0])),
                    screen_w=screen_w,
                    screen_h=screen_h,
                )
                header_splits = hdr is not None
            if has_explicit_col:
                split_here = header_splits
            else:
                max_gap = max(max(prev_h, cur_h) * 2.5, screen_h * 0.12)
                width_ok = max(pb[2] - pb[0], cb[2] - cb[0]) <= max(1, min(pb[2] - pb[0], cb[2] - cb[0])) * 1.6
                clipped_edge = (
                    0 <= gap <= max(prev_h, cur_h) * 0.5
                    and abs(int(pb[0]) - int(cb[0])) <= screen_w * 0.03
                    and width_ok
                    and (cb[3] >= screen_h * 0.90 or pb[1] <= screen_h * 0.08)
                )
                size_ok = width_ok and (
                    max(prev_h, cur_h) <= max(1, min(prev_h, cur_h)) * 1.6 or clipped_edge
                )
                split_here = header_splits or not (gap <= max_gap and size_ok)
            if not split_here:
                cur.append(entry)
            else:
                clusters.append(cur)
                cur = [entry]
        if cur:
            clusters.append(cur)

        prev_cluster_bottom = 0
        for cluster in clusters:
            first_b = cluster[0][1]["bounds"]
            min_left = min(int(item[1]["bounds"][0]) for item in cluster)
            hdr_el, hdr_title, hdr_rule = _find_header_and_rule(
                elements,
                first_top=int(first_b[1]),
                min_bottom_bound=prev_cluster_bottom,
                min_ctrl_left=min_left,
                screen_w=screen_w,
                screen_h=screen_h,
            )
            if hdr_el is not None and not hdr_rule:
                hb = _element_box(hdr_el)
                if hb is not None:
                    _, _, parent_rule = _find_header_and_rule(
                        elements,
                        first_top=int(hb[1]),
                        min_bottom_bound=prev_cluster_bottom,
                        min_ctrl_left=min_left,
                        screen_w=screen_w,
                        screen_h=screen_h,
                        exclude_ids={id(hdr_el)},
                    )
                    if parent_rule:
                        hdr_rule = parent_rule
            out.append((cluster, hdr_el, hdr_title, hdr_rule))
            prev_cluster_bottom = int(cluster[-1][1]["bounds"][3])
    return out


def find_selectable_group(
    elements: list[dict[str, Any]] | None,
    *,
    min_items: int = 2,
    width: int | None = None,
    height: int | None = None,
) -> tuple[bool | None, list[str]]:
    """A visible radio / checkbox group: ``(multi_select, labels)``.

    Structural only: accessibility nodes that are checkable (``checkable`` /
    ``checked`` attributes, or a CheckBox / RadioButton / Switch class) and
    sit in one column. ``multi_select`` is True for checkboxes, False for
    radio buttons and None when the widget class does not tell. Custom-drawn
    unlabeled controls without ``checkable``/``checked`` must form compact,
    uniformly spaced option rows with readable non-OCR labels (so action
    buttons on tall product/ad cards do not trigger a false group). Returns
    ``(None, [])`` when no group of ``min_items`` labelled options is found.
    """
    if not elements:
        return None, []

    boxes = [b for b in (_element_box(e) for e in elements) if b is not None]
    screen_w = int(width or 0) or (max(b[2] for b in boxes) if boxes else 1)
    screen_h = int(height or 0) or (max(b[3] for b in boxes) if boxes else 1)
    comparable_cards = set(find_comparable_items(elements, screen_w, screen_h))

    best_labels: list[str] = []
    best_multi: bool | None = None
    for cluster, _, _, _ in _collect_selectable_clusters(
        elements, screen_w=screen_w, screen_h=screen_h, split_on_headers=False
    ):
        has_explicit = any(k == "explicit" for k, _ in cluster)
        labels: list[str] = []
        for _, m in cluster:
            lab, _ = _row_label_and_detail(
                elements, m, strict_custom=not has_explicit, screen_w=screen_w, screen_h=screen_h
            )
            if not lab:
                continue
            if not has_explicit and lab in comparable_cards:
                continue
            state = str(m.get("checked") or "").strip().lower()
            if lab not in labels:
                labels.append(lab + (" (selected)" if state == "true" else ""))
        if len(labels) >= min_items and len(labels) > len(best_labels):
            classes = " ".join(str(m.get("class") or "") for _, m in cluster)
            if "RadioButton" in classes:
                best_multi = False
            elif "CheckBox" in classes:
                best_multi = True
            else:
                best_multi = None
            best_labels = labels
    return best_multi, best_labels


def extract_form_groups(
    elements: list[dict[str, Any]] | None,
    *,
    min_items: int = 2,
    width: int | None = None,
    height: int | None = None,
) -> list[dict[str, Any]]:
    """Extract all visible vertical and horizontal option groups structurally.

    Returns ordered list of ``{"title", "rule", "multi_select", "max_select",
    "options": [{"label", "detail"}], "y"}``. Strictly app- and language-agnostic.
    """
    if not elements:
        return []
    boxes = [b for b in (_element_box(e) for e in elements) if b is not None]
    screen_w = int(width or 0) or (max(b[2] for b in boxes) if boxes else 1)
    screen_h = int(height or 0) or (max(b[3] for b in boxes) if boxes else 1)
    comparable_cards = set(find_comparable_items(elements, screen_w, screen_h))

    groups_out: list[dict[str, Any]] = []
    used_header_ids: set[int] = set()
    used_option_ids: set[int] = set()
    for cluster, hdr_el, hdr_title, hdr_rule in _collect_selectable_clusters(
        elements, screen_w=screen_w, screen_h=screen_h, split_on_headers=True
    ):
        has_explicit = any(k == "explicit" for k, _ in cluster)
        opts: list[dict[str, str]] = []
        seen_labels: set[str] = set()
        for _, m in cluster:
            lab, detail = _row_label_and_detail(
                elements, m, strict_custom=not has_explicit, screen_w=screen_w, screen_h=screen_h
            )
            if not lab:
                continue
            if not has_explicit and lab in comparable_cards:
                continue
            if lab in seen_labels:
                continue
            seen_labels.add(lab)
            used_option_ids.add(id(m))
            state = str(m.get("checked") or "").strip().lower()
            if state == "true":
                detail = f"{detail}, already selected".strip(", ") if detail else "already selected"
            item: dict[str, str] = {"label": lab}
            if detail:
                item["detail"] = detail
            opts.append(item)
        # A headed group with a rule may hold one option (783fdea2: "Chọn đường" /
        # "Optional, max 1" -> "50 Đường"), or show one row above the fold. Kept
        # only on a form (another multi-option group on the screen, checked below):
        # alone, a headed row with a rule is a promo card ("Join GrabUnlimited").
        single = len(opts) < min_items
        if single and not (opts and hdr_el is not None and hdr_rule):
            continue
        classes = " ".join(str(m.get("class") or "") for _, m in cluster)
        widget_multi = False if "RadioButton" in classes else (True if "CheckBox" in classes else None)
        multi, max_sel = infer_group_selection_mode(
            hdr_rule, widget_multi=widget_multi, default_multi=(widget_multi if widget_multi is not None else True)
        )
        if hdr_el is not None:
            used_header_ids.add(id(hdr_el))
            y_pos = int(_element_box(hdr_el)[1])  # type: ignore[index]
        else:
            y_pos = int(cluster[0][1]["bounds"][1])
        groups_out.append(
            {
                "title": hdr_title,
                "rule": hdr_rule,
                "multi_select": multi,
                "max_select": max_sel,
                "options": opts,
                "y": y_pos,
                "single": single,
            }
        )

    if not any(not g["single"] for g in groups_out):
        groups_out = []
    for g in groups_out:
        g.pop("single", None)

    # Also detect horizontal chip rows (e.g. Size S / M / L) sitting under a left-aligned header.
    rows: dict[int, list[dict[str, Any]]] = {}
    for el in elements:
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("ocr_virtual") or el.get("is_hint"):
            continue
        if id(el) in used_header_ids or id(el) in used_option_ids:
            continue
        cls = str(el.get("class") or "")
        if "Switch" in cls or "Toggle" in cls:
            continue
        b = _element_box(el)
        if b is None:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if not (screen_w * 0.04 <= w <= screen_w * 0.40 and screen_h * 0.015 <= h <= screen_h * 0.08):
            continue
        if b[1] < screen_h * 0.12 or b[3] > screen_h * 0.90:
            continue
        txt = _clean_label(el.get("text"))
        if not txt or len(txt) > 24 or looks_like_identifier(txt) or txt.startswith("+"):
            continue
        if not any(ch.isalpha() for ch in txt):
            continue
        mid_y = (b[1] + b[3]) / 2
        rows.setdefault(int(mid_y // max(1, screen_h * 0.025)), []).append(el)

    vertical_found = bool(groups_out)
    all_runs: list[list[dict[str, Any]]] = []
    for row_els in rows.values():
        row_sorted = sorted(row_els, key=lambda item: _element_box(item)[0])  # type: ignore[index]
        chip_runs: list[list[dict[str, Any]]] = []
        cur_run: list[dict[str, Any]] = []
        for el in row_sorted:
            if not cur_run:
                cur_run.append(el)
                continue
            pb = _element_box(cur_run[-1])
            cb = _element_box(el)
            assert pb is not None and cb is not None
            h_ok = max(pb[3] - pb[1], cb[3] - cb[1]) <= max(1, min(pb[3] - pb[1], cb[3] - cb[1])) * 1.6
            gap = cb[0] - pb[2]
            if h_ok and 0 <= gap <= screen_w * 0.14:
                cur_run.append(el)
            else:
                chip_runs.append(cur_run)
                cur_run = [el]
        if cur_run:
            chip_runs.append(cur_run)
        all_runs.extend(run for run in chip_runs if len(run) >= min_items)

    # A chip that sits in a run is an option, never a header or a rule of another
    # run (9420ce72 turn 7: "Pizza" became a header and "Bún Bò" its rule).
    chip_ids = {id(x) for run in all_runs for x in run}
    for run in all_runs:
        first_b = _element_box(run[0])
        assert first_b is not None
        run_top = min(_element_box(x)[1] for x in run)  # type: ignore[index]
        run_ids = {id(x) for x in run}
        hdr_el, hdr_title, hdr_rule = _find_header_and_rule(
            elements,
            first_top=int(run_top),
            min_bottom_bound=max(0, int(run_top - screen_h * 0.09)),
            min_ctrl_left=int(first_b[0]),
            screen_w=screen_w,
            screen_h=screen_h,
            exclude_ids=used_header_ids | run_ids | chip_ids,
        )
        has_explicit = any(_checkable_control_kind(x, screen_w, screen_h) == "explicit" for x in run)
        if hdr_el is None and not has_explicit:
            continue  # Never treat unheaded horizontal tags/tabs as option groups.
        # Headed chip rows also appear outside forms (recent searches, filter
        # chips: 9420ce72 turns 7-9). Count them only on a form: an explicit or
        # selected chip, a vertical option group on the same screen, or a rule
        # beside the header that carries a count ("Pick 1"; digits only, §2.7).
        run_selected = any(
            str(x.get(k) or "").strip().lower() == "true" for x in run for k in ("checked", "selected")
        )
        rule_counts = any(ch.isdigit() for ch in str(hdr_rule or ""))
        if not (has_explicit or run_selected or vertical_found or rule_counts):
            continue
        opts = []
        seen: set[str] = set()
        for x in run:
            lab = _clean_label(x.get("text"))
            if lab and lab not in seen:
                seen.add(lab)
                item = {"label": lab}
                if str(x.get("checked") or "").strip().lower() == "true":
                    item["detail"] = "already selected"
                opts.append(item)
        if len(opts) < min_items:
            continue
        classes = " ".join(str(x.get("class") or "") for x in run)
        widget_multi = False if "RadioButton" in classes else (True if "CheckBox" in classes else None)
        multi, max_sel = infer_group_selection_mode(hdr_rule, widget_multi=widget_multi, default_multi=False)
        if hdr_el is not None:
            used_header_ids.add(id(hdr_el))
            y_pos = int(_element_box(hdr_el)[1])  # type: ignore[index]
        else:
            y_pos = int(run_top)
        groups_out.append(
            {
                "title": hdr_title,
                "rule": hdr_rule,
                "multi_select": multi,
                "max_select": max_sel,
                "options": opts,
                "y": y_pos,
            }
        )

    groups_out.sort(key=lambda g: g["y"])
    return [{k: v for k, v in g.items() if k != "y"} for g in groups_out]


def merge_form_options_across_screens(
    base_options: list[dict[str, Any]],
    extracted_groups: list[dict[str, Any]],
    *,
    max_options: int = 60,
) -> list[dict[str, Any]]:
    """Merge AI-provided options with multi-group options discovered across scrolls."""
    if not extracted_groups:
        return [dict(o) for o in base_options[:max_options]]

    base_by_group_label: dict[tuple[str, str], dict[str, Any]] = {}
    base_by_label: dict[str, dict[str, Any]] = {}
    for o in base_options:
        if not isinstance(o, dict) or not o.get("label"):
            continue
        nl = choice_label_core(str(o.get("label") or ""))
        ng = normalize_choice_label(str(o.get("group") or ""))
        base_by_group_label.setdefault((ng, nl), o)
        base_by_label.setdefault(nl, o)

    merged_flat: list[dict[str, Any]] = []
    consumed_base_ids: set[int] = set()
    for g in extracted_groups:
        title = str(g.get("title") or "").strip()
        rule = str(g.get("rule") or "").strip()
        g_multi = g.get("multi_select")
        g_max = g.get("max_select")
        for opt in g.get("options") or []:
            label = str(opt.get("label") or "").strip()
            if not label:
                continue
            nl = choice_label_core(label)
            ng = normalize_choice_label(title)
            matched = base_by_group_label.get((ng, nl)) or base_by_label.get(nl)
            detail = str(opt.get("detail") or "").strip()
            if matched is not None:
                consumed_base_ids.add(id(matched))
                if not detail:
                    detail = str(matched.get("detail") or "").strip()
            item: dict[str, Any] = {"label": label}
            if opt.get("unavailable"):
                item["unavailable"] = True
                if UNAVAILABLE_NOTE not in detail:
                    detail = f"{detail}, {UNAVAILABLE_NOTE}" if detail else UNAVAILABLE_NOTE
            if detail:
                item["detail"] = detail
            if title:
                item["group"] = title
            if rule:
                item["group_rule"] = rule
            if isinstance(g_multi, bool):
                item["group_multi_select"] = g_multi
            if isinstance(g_max, int) and g_max >= 1:
                item["group_max_select"] = g_max
            merged_flat.append(item)

    extracted_titles = {
        normalize_choice_label(str(g.get("title") or ""))
        for g in extracted_groups
        if str(g.get("title") or "").strip()
    }
    extracted_cores = {
        choice_label_core(str(opt.get("label") or ""))
        for g in extracted_groups
        for opt in (g.get("options") or [])
        if str(opt.get("label") or "").strip()
    }
    for o in base_options:
        if not isinstance(o, dict) or id(o) in consumed_base_ids:
            continue
        nl = normalize_choice_label(str(o.get("label") or ""))
        if nl and nl in extracted_titles:
            continue  # Never carry an AI fake option that duplicates a real extracted group header
        if choice_label_core(nl) in extracted_cores:
            continue  # Same option as an extracted one, the model only added its price
        copy = {k: v for k, v in o.items() if k not in ("id", "index")}
        merged_flat.append(copy)

    out: list[dict[str, Any]] = []
    for idx, item in enumerate(merged_flat[:max_options], start=1):
        out.append({"id": str(idx), **item})
    return out


def selectable_group_notice(
    multi: bool | None,
    labels: list[str],
    *,
    max_examples: int = 4,
    groups: list[dict[str, Any]] | None = None,
) -> str:
    """Per-turn hint shown when radio / checkbox group(s) are on screen."""
    kind_word = {True: "checkbox", False: "radio-button"}.get(multi, "selectable")
    examples = "; ".join(f"'{t[:50]}'" for t in labels[:max_examples])
    multi_hint = (
        "multi_select=true" if multi else "multi_select=false" if multi is False
        else "multi_select=true if several may be picked (checkboxes), false if only one (radio)"
    )
    msg = (
        f"A {kind_word} option group is visible ({len(labels)} options, e.g. {examples}). "
        "If the goal does not already say which of these to pick, do not pick for the user: "
        f"call ask_user_choice with kind='form_options', {multi_hint}, and list EVERY option "
        "of the group (scroll inside the form first if more options are hidden below), with "
        "any extra cost or 'already selected' as detail. A group marked required must be answered "
        "before the confirm button."
    )
    if groups and (len(groups) >= 2 or any(g.get("title") or g.get("rule") for g in groups)):
        summaries = []
        for g in groups[:5]:
            title = str(g.get("title") or "").strip() or "Group"
            rule = str(g.get("rule") or "").strip()
            header = f"{title} ({rule})" if rule else title
            opts_preview = ", ".join(f"'{o['label'][:30]}'" for o in (g.get("options") or [])[:3])
            summaries.append(f"[{header}: {opts_preview}]")
        msg += (
            f" Detected option groups: {'; '.join(summaries)}. Put all visible groups into one "
            "ask_user_choice(kind='form_options') call with 'group' and verbatim 'group_rule' on "
            "each option (on scrollable sheets, the runtime will also probe below-the-fold groups)."
        )
    return msg


def comparable_items_notice(texts: list[str], *, max_examples: int = 3) -> str:
    """Per-turn hint shown when several comparable items are on screen.

    Developer ids (cards without an accessibility label) are never quoted as
    examples: the model would copy them as option labels.
    """
    readable = [t for t in texts if not looks_like_identifier(t)]
    examples = (
        ", e.g. " + "; ".join(f"'{t[:60]}'" for t in readable[:max_examples]) if readable else ""
    )
    return (
        f"Several comparable items of the same kind are visible ({len(texts)}{examples}). "
        "This matters ONLY if these items are the candidates the goal asks to choose among "
        "(e.g. the results of the search the goal asked for); ignore it for unrelated feeds, "
        "banners or recommendations you pass on the way, and keep working toward the goal. "
        "If they are the candidates and the goal does not name the one to pick or give a rule "
        "that decides it (cheapest, first, best rated, a specific name or variant), do not choose "
        "for the user: call ask_user_choice with kind='pick_item'. For each option, read the item's real name "
        "and its distinguishing facts (price, rating, sold count…) from the screenshot: label = "
        "the name as shown, detail = those facts. Never use element ids or index numbers as labels."
    )


def user_answer_summary(answer: dict[str, Any]) -> str:
    """The user's answer in plain words, for the step history shown in the UI."""
    group_selections = answer.get("group_selections")
    if isinstance(group_selections, list) and any(
        isinstance(g, dict) and g.get("option_ids") for g in group_selections
    ):
        parts: list[str] = []
        for g in group_selections:
            if not isinstance(g, dict) or not g.get("option_ids"):
                continue
            title = str(g.get("title") or "").strip()
            chosen = ", ".join(
                f"{oid}. {lbl}".strip(". ")
                for oid, lbl in zip(g.get("option_ids") or [], g.get("labels") or [])
            )
            parts.append(f"{title} -> {chosen}" if title else chosen)
        if parts:
            return "; ".join(parts)

    kind = str(answer.get("type") or "")
    if kind == "option":
        label = str(answer.get("label") or "")
        return f"{answer.get('option_id')}. {label}".strip(". ")
    if kind == "options":
        return ", ".join(str(x) for x in (answer.get("labels") or []))
    if kind == "custom":
        return f"Yêu cầu khác: {answer.get('text', '')}"
    if kind == "manual":
        return "Tự thao tác trên điện thoại rồi bấm Tiếp tục"
    if kind == "auto":
        return "Để AI tự chọn"
    return kind


def parse_choice_input(raw_input: str, pending: dict[str, Any]) -> dict[str, Any] | None:
    """Parse user terminal input into a ``choice_answer.json`` payload.

    Accepts a numbered option id (``1``..``N``), several ids for a checkbox
    or multi-group form (``1,3`` or ``1; 5,7``), ``a``/``auto``, ``m``/``manual``,
    or free-form custom instruction text. Returns ``None`` when input is empty.
    """
    raw = str(raw_input or "").strip()
    if not raw:
        return None
    choice_id = str(pending.get("choice_id") or "")
    lowered = raw.lower()
    valid_option_ids = {
        str(o.get("id"))
        for o in (pending.get("options") or [])
        if isinstance(o, dict) and "kind" not in o
    }
    offered = {str(o.get("kind")) for o in (pending.get("options") or []) if isinstance(o, dict)}
    if lowered in ("auto", "a") and "auto" in offered:
        return {"choice_id": choice_id, "type": "auto"}
    if lowered in ("manual", "m") and "manual" in offered:
        return {"choice_id": choice_id, "type": "manual"}
    if raw in valid_option_ids:
        return {"choice_id": choice_id, "type": "option", "option_id": raw}
    if pending.get("multi_select") or pending.get("groups"):
        parts = [p for p in re.split(r"[\s,;]+", raw) if p]
        if len(parts) > 1 and all(p in valid_option_ids for p in parts):
            return {"choice_id": choice_id, "type": "options", "option_ids": list(dict.fromkeys(parts))}
    return {"choice_id": choice_id, "type": "custom", "text": raw}


def format_pending_choice_prompt(pending: dict[str, Any]) -> str:
    """Format a pending user choice as numbered lines for terminal/CLI display."""
    question = str(pending.get("question") or "").strip()
    reason = str(pending.get("reason") or "").strip()
    lines = [f"[?] {question}"]
    if reason and "\n" in reason:
        # Multi-line reasons (the rules confirmation, L-082) keep their layout.
        lines.extend(f"    {line}" if line.strip() else "" for line in reason.splitlines())
    elif reason:
        lines.append(f"    ({reason})")
    lines.extend(_format_grouped_option_lines(pending, style="cli"))
    return "\n".join(lines)
