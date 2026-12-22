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

from artemis.agents.flash.svg_choice import svg_comparable_items, svg_form_groups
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
        "Never re-ask what the user just answered. "
        "A form also asking for text the goal does not give (a name, phone, address details, a note): put those "
        "boxes in text_fields so the user fills them on the same card; never make up such text yourself. "
        "Only boxes you can see on the screen, never one guessed from the goal's words; a '− number +' counter is "
        "not a text box (the card adds the quantity and the note box by itself)."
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
            "text_fields": {
                "type": "array",
                "maxItems": 8,
                "description": (
                    "form_options only: empty text boxes visible on the form whose value the goal does not give."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "description": "The box's title or hint, as on screen."},
                        "index": {"type": "integer", "description": "Element index of the box, if visible."},
                        "required": {"type": "boolean", "description": "The form marks it as required."},
                    },
                    "required": ["label"],
                },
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
    if len(nums) == 1 and nums[0] == 1:
        return (True, 1) if widget_multi is True else (False, 1)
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
                "required": False,
                "option_ids": [],
            }
        bucket = grouped[title]
        bucket["required"] = bucket["required"] or opt.get("group_required") is True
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
                **({"required": True} if b["required"] else {}),
            }
        )
    return out


def validate_ask_user_choice_args(
    args: dict[str, Any],
    *,
    max_options: int = 8,
    max_form_options: int = 100,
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

    text_fields = clean_text_fields(args.get("text_fields")) if kind == "form_options" else []
    raw_options = args.get("options")
    if raw_options in (None, []) and text_fields:
        raw_options = []
    elif not isinstance(raw_options, list) or not raw_options:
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
    if len(cleaned_options) < 1 and not text_fields:
        return False, "Invalid 'options': at least 1 option is required.", {}

    reason = str(args.get("reason") or "").strip()
    normalized: dict[str, Any] = {
        "kind": kind,
        "question": question,
        "options": cleaned_options,
        "reason": reason,
    }
    if text_fields:
        normalized["extras"] = {"fields": text_fields}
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


def clean_text_fields(raw: Any) -> list[dict[str, Any]]:
    """``text_fields`` of ``ask_user_choice``: ids ``f1``…, label, required and optional index."""
    out: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        label = str(item.get("label") or "").strip() if isinstance(item, dict) else ""
        if not label or len(out) >= 8:
            continue
        field: dict[str, Any] = {"id": f"f{len(out) + 1}", "label": label[:80], "required": item.get("required") is True}
        if isinstance(item.get("index"), int) and not isinstance(item.get("index"), bool):
            field["index"] = item["index"]
        out.append(field)
    return out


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
    extras: dict[str, Any] | None = None,
    allow_auto: bool = True,
) -> dict[str, Any]:
    """Assemble ``pending_choice.json`` with system-appended options."""
    auto_label = SYSTEM_AUTO_LABEL_STUCK if kind == "stuck" else SYSTEM_AUTO_LABEL_PICK
    full_options = [dict(opt) for opt in options]
    if kind in ("confirm_rules", "confirm_tap"):
        # Rules confirmation (L-082) / a tap the model was unsure about (L-083):
        # the listed options, or a typed instruction.
        full_options.append({"id": "custom", "label": SYSTEM_CORRECT_LABEL, "kind": "custom"})
    else:
        if allow_auto:
            full_options.append({"id": "auto", "label": auto_label, "kind": "auto"})
        full_options.extend(
            [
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
        if extras:
            payload["extras"] = extras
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
        **({"extras": pending.get("extras")} if pending.get("extras") else {}),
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
        **({"extras": pending.get("extras")} if pending.get("extras") else {}),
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
        if not pending.get("multi_select") and not groups and not (pending.get("extras") or {}).get("fields"):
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
    if out is not None and ans_type in ("option", "options") and pending.get("extras"):
        from artemis.agents.flash.form_extras import clean_extras_answer

        extra, err = clean_extras_answer(answer, pending)
        if err:
            return None, err
        out.update(extra)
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


def _open_required_groups(
    ids: list[str], answer: dict[str, Any], pending: dict[str, Any], by_id: dict[str, dict[str, Any]]
) -> list[str]:
    """Groups starred on their own heading with nothing chosen. A star on a parent heading ("Delivery *" over two
    ways of delivery) asks for one choice in all, so its sub-groups do not count (L-252)."""
    given = {str(v.get("id")) for v in answer.get("field_values") or [] if isinstance(v, dict) and v.get("text")}
    filled = {fold_choice_label(str(f.get("label") or "")) for f in (pending.get("extras") or {}).get("fields") or []
              if str(f.get("id")) in given}
    out = []
    for g in pending.get("groups") or []:
        rows = [by_id[str(i)] for i in g.get("option_ids") or [] if str(i) in by_id]
        title = str(g.get("title") or "")
        if (g.get("required") and any(not o.get("unavailable") for o in rows)
                and not any(str(o.get("id")) in ids or "already selected" in str(o.get("detail") or "") for o in rows)
                and fold_choice_label(title) not in filled):
            out.append(title)
    return out


def _missing_choice(
    answer: dict[str, Any], pending: dict[str, Any], groups: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]
) -> str | None:
    """Why an answer with no option cannot be sent. A form of optional boxes may be answered with nothing (L-251)."""
    fields = (pending.get("extras") or {}).get("fields") or []
    if any(answer.get(k) for k in ("field_values", "note", "quantity")):
        return None
    if not by_id and fields:
        return f"Vui lòng nhập '{fields[0].get('label', '')}'."
    if pending.get("kind") != "form_options" or not (groups or pending.get("multi_select")):
        return "Vui lòng chọn ít nhất một lựa chọn."
    open_groups = [
        str(g.get("title") or "Tùy chọn khác") for g in groups if not g.get("multi_select")
        and not any("already selected" in str(by_id.get(str(i), {}).get("detail") or "") for i in g.get("option_ids") or [])
    ]
    return f"Hãy chọn ở: {', '.join(open_groups)}." if open_groups else None


def _validate_multi_answer_with_reason(
    answer: dict[str, Any],
    pending: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Several options of a checkbox/grouped form (``type='options'``)."""
    groups = [g for g in (pending.get("groups") or []) if isinstance(g, dict)]
    if not pending.get("multi_select") and not groups and not (pending.get("extras") or {}).get("fields"):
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
    if not ids and (missing := _missing_choice(answer, pending, groups, by_id)):
        return None, missing
    if groups:
        if pending.get("kind") == "form_options" and (left := _open_required_groups(ids, answer, pending, by_id)):
            return None, f"Mục bắt buộc chưa chọn: {', '.join(left)}."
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


#: Answered choice cards per session: lets guards see "the user has been asked since".
_ANSWERS_BY_SESSION: dict[str, int] = {}


def user_answer_count(session_id: str | None) -> int:
    """How many choice cards the user has answered in this session."""
    return _ANSWERS_BY_SESSION.get(str(session_id or ""), 0)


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
    extras: dict[str, Any] | None = None,
    allow_auto: bool = True,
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
        extras=extras,
        allow_auto=allow_auto,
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
        _ANSWERS_BY_SESSION[str(session_id or '')] = _ANSWERS_BY_SESSION.get(str(session_id or ''), 0) + 1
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



def find_comparable_items(
    elements: list[dict[str, Any]] | None,
    screen_w: int | None = None,
    screen_h: int | None = None,
) -> list[str]:
    """Titles of comparable items on screen (``pick_item``): SVG structure only, no phone XML
    (``svg_choice.svg_comparable_items``; the XML-era heuristics were removed 2026-12-11)."""
    return svg_comparable_items(elements, screen_w, screen_h)


def extract_form_groups(
    elements: list[dict[str, Any]] | None,
    *,
    min_items: int = 2,
    width: int | None = None,
    height: int | None = None,
) -> list[dict[str, Any]]:
    """Option groups on screen (``form_options``), top to bottom: ``{"title", "rule",
    "multi_select", "max_select", "options": [{"label", "detail"?, "selected"?, "unavailable"?}]}``.
    SVG structure only (``svg_choice.svg_form_groups``)."""
    return svg_form_groups(elements, width=width, height=height, min_items=min_items)


def find_selectable_group(
    elements: list[dict[str, Any]] | None,
    *,
    width: int | None = None,
    height: int | None = None,
) -> tuple[bool | None, list[str]]:
    """``(multi, labels)`` of the selectable options on screen; a selected option ends in
    ``" (selected)"``. Empty when the screen has no option group."""
    groups = svg_form_groups(elements, width=width, height=height)
    if not groups:
        return None, []
    labels = [
        str(o["label"]) + (" (selected)" if o.get("selected") else "")
        for g in groups
        for o in g.get("options") or []
    ]
    multi = len(groups) > 1 or any(g.get("multi_select") for g in groups)
    return multi, labels


def fold_choice_label(label: str) -> str:
    """``choice_label_core`` without diacritics: OCR reads one name with marks shifting between screens
    ("Hạt Nổ Củ Năng" / "Hạt Nổ Cú Năng" / "Hạt Nỗ Củ Năng", run a7a60f37, L-167)."""
    import unicodedata

    raw = choice_label_core(label).replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(c))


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
    base_by_fold: dict[str, dict[str, Any]] = {}
    for o in base_options:
        if not isinstance(o, dict) or not o.get("label"):
            continue
        nl = choice_label_core(str(o.get("label") or ""))
        ng = normalize_choice_label(str(o.get("group") or ""))
        base_by_group_label.setdefault((ng, nl), o)
        base_by_label.setdefault(nl, o)
        base_by_fold.setdefault(fold_choice_label(str(o.get("label") or "")), o)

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
            matched = (base_by_group_label.get((ng, nl)) or base_by_label.get(nl)
                       or base_by_fold.get(fold_choice_label(label)))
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
            if g.get("required"):
                item["group_required"] = True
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
    extracted_title_folds = {
        fold_choice_label(str(g.get("title") or "")) for g in extracted_groups if str(g.get("title") or "").strip()
    }
    extracted_folds = {
        fold_choice_label(str(opt.get("label") or ""))
        for g in extracted_groups
        for opt in (g.get("options") or [])
        if str(opt.get("label") or "").strip()
    }
    for o in base_options:
        if not isinstance(o, dict) or id(o) in consumed_base_ids:
            continue
        if fold_choice_label(str(o.get("label") or "")) in extracted_folds:
            continue  # the model's reading of an extracted option, marks read differently
        if o.get("group") and fold_choice_label(str(o["group"])) in extracted_title_folds:
            continue  # the probe read this group's rows itself: an option it never saw there is made up
                      # (run 27b58d27: "Trà Sữa Truyền Thống L" is on no screen, L-171)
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


def comparable_items_notice(texts: list[str], *, max_examples: int = 8) -> str:
    """Per-turn hint shown when several comparable items are on screen.

    Developer ids (cards without an accessibility label) are never quoted as
    examples: the model would copy them as option labels.
    """
    readable = [t for t in texts if not looks_like_identifier(t)]
    examples = (
        ": " + "; ".join(f"'{t[:60]}'" for t in readable[:max_examples]) if readable else ""
    )
    return (
        f"Several comparable items of the same kind are visible ({len(texts)}{examples}). "
        "This matters ONLY if these items are the candidates the goal asks to choose among "
        "(e.g. the results of the search the goal asked for); ignore it for unrelated feeds, "
        "banners or recommendations you pass on the way, and keep working toward the goal. "
        "If they are the candidates and the goal does not name the one to pick or give a rule "
        "that decides it (cheapest, first, best rated, a specific name or variant), do not choose "
        "for the user: call ask_user_choice with kind='pick_item' and offer every candidate listed here (two rows "
        "with nearly the same name are still two options). For each option, read the item's real name "
        "and its distinguishing facts (price, rating, sold count…) from the screenshot: label = "
        "the name as shown, detail = those facts. Never use element ids or index numbers as labels."
    )


def user_answer_summary(answer: dict[str, Any]) -> str:
    """The user's answer in plain words, for the step history shown in the UI."""
    from artemis.agents.flash.form_extras import extras_summary

    extra = extras_summary(answer)
    main = _picks_summary(answer)
    return f"{main}; {extra}" if extra else main


def _picks_summary(answer: dict[str, Any]) -> str:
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
