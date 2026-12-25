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

"""Cache-friendly history construction, prefix-drift probing, screen memory, and
deterministic budget compaction for the Flash runner (KE_HOACH_CONTEXT_FLASH).

Kept strictly independent from the Pro operator's path so Pro's
``TranscriptLedger`` behavior remains unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from artemis.agents.flash.step_note import step_note_of
from artemis.agents.operator.prompts import USER_INSTRUCTION_PREFIX
from artemis.utils.screen_diff import crop_region, flatten_hierarchy, mask_noise, robust_parse_bounds
from artemis.workflow.targets import foreground_package, is_data_label, node_label, screen_content_key

SYSTEMUI_PACKAGE = "com.android.systemui"
_IMAGE_HASH_PREFIX = "img:"
_MAX_TITLE_CHARS = 64


# ---------------------------------------------------------------------------
# P0: Message serialization, prefix-stability probe, and token estimates
# ---------------------------------------------------------------------------


def _hash_image_block(block: dict[str, Any]) -> str:
    """Stable short SHA-256 digest for any LangChain image content block."""
    kind = block.get("type")
    raw = ""
    if kind == "image_url" or "image_url" in block:
        img = block.get("image_url")
        raw = img.get("url", "") if isinstance(img, dict) else str(img or "")
    elif kind == "image":
        raw = str(block.get("base64") or block.get("data") or "")
        if not raw and isinstance(block.get("source"), dict):
            raw = str(block["source"].get("data") or "")
    digest = hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
    extra = block.get("media_resolution") or ""
    return f"{_IMAGE_HASH_PREFIX}{digest}" + (f":{extra}" if extra else "")


def _canonical_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out: list[Any] = []
        for item in content:
            if isinstance(item, dict):
                btype = item.get("type")
                if btype in ("image_url", "image") or "image_url" in item:
                    out.append({"type": "image_hash", "digest": _hash_image_block(item)})
                else:
                    out.append(item)
            else:
                out.append(item)
        return out
    return str(content)


def serialize_message_for_cache_probe(msg: BaseMessage) -> str:
    """Canonical string representation of any message (image blocks hashed).

    Covers ``HumanMessage``, ``AIMessage``, ``SystemMessage``, and ``ToolMessage``
    (including multimodal tool results such as ``get_step_screenshot``).
    """
    payload: dict[str, Any] = {
        "type": getattr(msg, "type", msg.__class__.__name__),
        "content": _canonical_content(getattr(msg, "content", "")),
    }
    name = getattr(msg, "name", None)
    if name:
        payload["name"] = name
    tc_id = getattr(msg, "tool_call_id", None)
    if tc_id:
        payload["tool_call_id"] = tc_id
    tool_calls = getattr(msg, "tool_calls", None)
    if tool_calls:
        payload["tool_calls"] = tool_calls
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def estimate_message_tokens(messages: list[BaseMessage]) -> int:
    """Cheap character + image-count estimate used for budget & num_ctx checks."""
    chars = 0
    images = 0
    for msg in messages:
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    if block.get("type") in ("image_url", "image") or "image_url" in block:
                        images += 1
                    else:
                        chars += len(str(block.get("text", "")))
                else:
                    chars += len(str(block))
        tool_calls = getattr(msg, "tool_calls", None)
        if tool_calls:
            chars += len(json.dumps(tool_calls, ensure_ascii=False, default=str))
    return max(1, (chars // 4) + (images * 258))


def measure_system_and_tools_tokens(system_prompt: str, tools: list[Any]) -> dict[str, int]:
    """Separate estimated token counts for the static system prompt and tools (P5)."""
    sys_chars = len(system_prompt or "")
    tool_dicts: list[Any] = []
    for t in tools or []:
        if hasattr(t, "model_dump"):
            tool_dicts.append(t.model_dump())
        elif hasattr(t, "to_dict"):
            tool_dicts.append(t.to_dict())
        elif isinstance(t, dict):
            tool_dicts.append(t)
        else:
            tool_dicts.append(
                {
                    "name": getattr(t, "name", str(t)),
                    "description": getattr(t, "description", ""),
                    "parameters": getattr(t, "parameters", {}),
                }
            )
    tools_chars = len(json.dumps(tool_dicts, ensure_ascii=False, default=str)) if tool_dicts else 0
    sys_tok = sys_chars // 4
    tools_tok = tools_chars // 4
    return {
        "system_chars": sys_chars,
        "system_tokens_est": sys_tok,
        "tools_count": len(tool_dicts),
        "tools_chars": tools_chars,
        "tools_tokens_est": tools_tok,
        "static_prefix_tokens_est": sys_tok + tools_tok,
    }


@dataclass(frozen=True)
class PrefixCheckResult:
    """Result of comparing current prompt messages against the previous turn."""

    stable_msgs: int
    prev_total_msgs: int
    curr_total_msgs: int
    first_diff_idx: int | None
    status: str  # "initial" | "appended_only" | "prefix_broken"
    first_diff_role: str | None = None

    @property
    def ratio_label(self) -> str:
        if self.prev_total_msgs == 0:
            return f"0/{self.curr_total_msgs}"
        return f"{self.stable_msgs}/{self.prev_total_msgs}"


class PrefixStabilityTracker:
    """Detects any mutation to earlier prompt messages between consecutive turns."""

    def __init__(self) -> None:
        self._prev_serialized: list[str] = []
        self._prev_roles: list[str] = []

    def check(self, messages: list[BaseMessage]) -> PrefixCheckResult:
        serialized = [serialize_message_for_cache_probe(m) for m in messages]
        roles = [str(getattr(m, "type", m.__class__.__name__)) for m in messages]

        if not self._prev_serialized:
            self._prev_serialized = serialized
            self._prev_roles = roles
            return PrefixCheckResult(
                stable_msgs=0,
                prev_total_msgs=0,
                curr_total_msgs=len(messages),
                first_diff_idx=None,
                status="initial",
            )

        limit = min(len(self._prev_serialized), len(serialized))
        stable = 0
        while stable < limit and self._prev_serialized[stable] == serialized[stable]:
            stable += 1

        prev_n = len(self._prev_serialized)
        if stable == prev_n:
            status = "appended_only"
            first_diff_idx = None
            first_diff_role = None
        else:
            status = "prefix_broken"
            first_diff_idx = stable
            first_diff_role = roles[stable] if stable < len(roles) else self._prev_roles[stable]

        self._prev_serialized = serialized
        self._prev_roles = roles
        return PrefixCheckResult(
            stable_msgs=stable,
            prev_total_msgs=prev_n,
            curr_total_msgs=len(messages),
            first_diff_idx=first_diff_idx,
            status=status,
            first_diff_role=first_diff_role,
        )


# ---------------------------------------------------------------------------
# P1: Universal screen title/package extraction & frozen history observation
# ---------------------------------------------------------------------------


def _element_top_norm(el: dict[str, Any], height: int | None) -> int | None:
    bounds = el.get("bounds")
    if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
        try:
            top = float(bounds[1])
            if height and height > 0 and max(float(bounds[2]), float(bounds[3])) > 1000:
                return int(round(top * 1000.0 / height))
            return int(round(top))
        except (TypeError, ValueError):
            pass
    parsed = robust_parse_bounds(bounds)
    if parsed is not None:
        h = height if (height and height > 0) else (parsed[3] if parsed[3] > 1000 else 1000)
        return int(round(parsed[1] * 1000.0 / max(1, h)))
    center = el.get("center")
    if isinstance(center, (list, tuple)) and len(center) == 2:
        try:
            cy = float(center[1])
            if height and height > 0 and cy > 1000:
                return int(round(cy * 1000.0 / height))
            return int(round(cy))
        except (TypeError, ValueError):
            return None
    return None


def _is_editable_el(el: dict[str, Any]) -> bool:
    cls = str(el.get("class") or "")
    editable = str(el.get("editable") or "").strip().lower() == "true" or el.get("editable") is True
    return editable or "EditText" in cls or "AutoCompleteTextView" in cls


def extract_screen_identity(
    raw_obs: Any = None,
    elements: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Universally extracts ``(screen_title, package_name)`` without hardcoded strings.

    - Package: the foreground app (the non-systemui package owning the largest
      visible area), so an open soft keyboard or a small overlay never names
      the screen.
    - Title: plain, non-editable text of that package in the top toolbar band
      (20 <= top <= 220 on the 0-1000 grid) that is neither clickable itself nor
      inside a clickable control (a button's label such as a pinned confirm
      action is not a heading). ``("", package)`` when no such heading exists.
    """
    from artemis.workflow.fingerprint import normalize

    raw: Any = None
    width: int | None = None
    height: int | None = None
    if isinstance(raw_obs, dict):
        raw = raw_obs.get("elements")
        width, height = raw_obs.get("width"), raw_obs.get("height")
    elif raw_obs is not None:
        raw = getattr(raw_obs, "elements", None)
        width, height = getattr(raw_obs, "width", None), getattr(raw_obs, "height", None)
    if not raw:
        raw = list(elements or [])
    try:
        nodes = normalize(raw, width, height) if raw else []
    except Exception:  # pylint: disable=broad-exception-caught
        nodes = []
    if not nodes:
        return "", ""

    pkg = foreground_package(nodes)
    app_nodes = [n for n in nodes if not pkg or n.get("package") in ("", pkg)]
    clickable_boxes = [
        n["bounds"] for n in app_nodes if n.get("clickable") and n.get("bounds")
    ]

    def _inside_clickable(box: tuple[int, int, int, int]) -> bool:
        cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
        return any(l <= cx <= r and t <= cy <= b for (l, t, r, b) in clickable_boxes)

    candidates: list[tuple[int, int, str]] = []
    for n in app_nodes:
        if not n.get("visible-to-user", True) or n.get("clickable") or n.get("editable"):
            continue
        if str(n.get("class") or "").rsplit(".", 1)[-1] in ("ImageButton", "ImageView", "EditText"):
            continue
        box = n.get("bounds")
        if not box:
            continue
        top = int(box[1])
        # The status bar belongs to systemui (already excluded by package), so
        # only a sliver at the very top is skipped; a toolbar title on a short
        # screen can start right below it (top ~40 on 720x1280).
        if top < 20 or top > 220:
            continue
        label = str(n.get("text") or "").strip()
        if not label or len(label) > _MAX_TITLE_CHARS:
            continue
        if label.startswith("(") and label.endswith(")"):
            continue
        if is_data_label(label) or _inside_clickable(box):
            continue
        candidates.append((top, int(box[0]), label))

    if not candidates:
        return "", pkg
    candidates.sort()
    return candidates[0][2], pkg


def format_screen_header(
    step_num: int,
    elapsed_label: str,
    screen_title: str,
    package_name: str,
) -> str:
    """Formats ``# STEP n [T+mm:ss] screen: "Title" (pkg)`` cleanly."""
    parts = [f"# STEP {step_num} [{elapsed_label}]"]
    if screen_title and package_name:
        parts.append(f'screen: "{screen_title}" ({package_name})')
    elif screen_title:
        parts.append(f'screen: "{screen_title}"')
    elif package_name:
        parts.append(f"screen ({package_name})")
    return " ".join(parts)


def build_frozen_history_observation(
    step_num: int,
    elapsed_label: str,
    screen_title: str,
    package_name: str,
    *,
    extra_lines: list[str] | None = None,
) -> HumanMessage:
    """Builds the immutable compact observation committed into ``H`` (P1)."""
    header = format_screen_header(step_num, elapsed_label, screen_title, package_name)
    blocks: list[dict[str, Any]] = [{"type": "text", "text": header}]
    for line in extra_lines or []:
        text = str(line or "").strip()
        if text:
            blocks.append({"type": "text", "text": text})
    return HumanMessage(content=blocks)


# ---------------------------------------------------------------------------
# P1: Real element labels + concise screen outcomes in ToolMessage
# ---------------------------------------------------------------------------


def _neutral_control_role(el: dict[str, Any] | None, target_semantics: dict[str, Any] | None) -> str:
    cls = str((el or {}).get("class") or (target_semantics or {}).get("target_class") or "")
    short = cls.rsplit(".", 1)[-1] if cls else ""
    if _is_editable_el(el or {}) or "EditText" in short or "AutoComplete" in short:
        return "(edit field)"
    if any(k in short for k in ("Switch", "CheckBox", "RadioButton", "ToggleButton")):
        return "(toggle)"
    if (el or {}).get("is_icon") or "Image" in short:
        return "(icon)"
    if "Button" in short or (el or {}).get("clickable"):
        return "(button)"
    return "(control)"


def resolve_target_label(
    args: dict[str, Any] | None,
    target_semantics: dict[str, Any] | None,
    elements: list[dict[str, Any]] | None,
) -> tuple[int | None, str]:
    """Resolves ``(index_if_any, human_readable_label)`` for a point/input target."""
    args = args or {}
    sem = target_semantics or {}
    raw = args.get("target") if args.get("target") is not None else args.get("coordinates")
    idx: int | None = None
    if not isinstance(raw, bool) and isinstance(raw, (int, float)):
        idx = int(raw)
    elif isinstance(raw, str) and raw.strip().isdigit():
        idx = int(raw.strip())

    el: dict[str, Any] | None = None
    if idx is not None and elements and 1 <= idx <= len(elements):
        el = elements[idx - 1]

    for candidate in (
        args.get("target_text"),
        sem.get("target_text"),
        (el or {}).get("text"),
        (el or {}).get("content-desc"),
        (el or {}).get("hint"),
        sem.get("snapped_to_text"),
    ):
        text = str(candidate or "").strip()
        if text:
            return idx, f'"{text}"'

    if idx is not None:
        return idx, _neutral_control_role(el, sem)

    desc = str(sem.get("target_description") or args.get("target_description") or "").strip()
    if desc:
        return None, f'"{desc}"'
    return None, ""


def _element_labels_set(elements: list[dict[str, Any]] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for el in elements or []:
        if not isinstance(el, dict):
            continue
        lbl = str(el.get("text") or el.get("content-desc") or "").strip()
        if not lbl or lbl in seen:
            continue
        seen.add(lbl)
        out.append(lbl)
    return out


def enrich_tool_outcome(
    name: str,
    args: dict[str, Any] | None,
    base_summary: str,
    *,
    target_semantics: dict[str, Any] | None = None,
    elements_before: list[dict[str, Any]] | None = None,
    elements_after: list[dict[str, Any]] | None = None,
    pre_screen: tuple[str, str] = ("", ""),
    post_screen: tuple[str, str] = ("", ""),
    status: str = "success",
    screen_size: tuple[int, int] | None = None,
    fresh_after: bool = True,
) -> str:
    """Adds real element label + screen transition summary to Flash ToolMessage.

    Keeps the underlying actuator/action_server strings untouched so MCP unit
    tests remain unaffected.
    """
    summary = str(base_summary or "").strip()
    if status != "success":
        return summary
    if name == "click_sequence":
        if not fresh_after:
            return summary
        return summary + _control_notes(name, args, None, elements_before, elements_after, screen_size)
    if name not in ("click", "long_press", "input_text"):
        return summary

    idx, label = resolve_target_label(args, target_semantics, elements_before)
    idx_tag = f" [{idx}]" if idx is not None else ""
    label_part = f" {label}{idx_tag}" if label else idx_tag

    if label_part:
        if name == "click" and summary.startswith("Tapped at ["):
            summary = "Tapped" + label_part + " " + summary[len("Tapped ") :]
        elif name == "long_press" and summary.startswith("Long pressed at ["):
            summary = "Long pressed" + label_part + " " + summary[len("Long pressed ") :]
        elif name == "input_text" and " at [" in summary and label:
            pos = summary.find(" at [")
            summary = summary[:pos] + f" into {label}{idx_tag}" + summary[pos:]

    if name in ("click", "long_press") and "(no visible change" not in summary:
        pre_title, pre_pkg = pre_screen
        post_title, post_pkg = post_screen
        if (post_title, post_pkg) != (pre_title, pre_pkg) and (post_title or post_pkg):
            dest = f'"{post_title}"' if post_title else post_pkg
            if post_title and post_pkg and post_pkg != pre_pkg:
                dest = f'"{post_title}" ({post_pkg})'
            summary = f"{summary} → screen {dest}"
        elif elements_before is not None and elements_after is not None:
            pre_labels = set(_element_labels_set(elements_before))
            post_labels = _element_labels_set(elements_after)
            new_items = [lbl for lbl in post_labels if lbl not in pre_labels][:4]
            if new_items:
                summary = f"{summary} New: {', '.join(new_items)}."

    if name in ("click", "long_press") and elements_after is not None:
        # the form answered the tap with a validation message: say so, not just "New: …" (L-220)
        from artemis.agents.flash.form_errors import tap_form_error_note

        pre_title, pre_pkg = pre_screen
        post_title, post_pkg = post_screen
        tapped = next(
            (e for e in elements_before or [] if isinstance(e, dict) and idx is not None and e.get("index") == idx),
            None,
        )
        note = tap_form_error_note(
            elements_before, elements_after,
            same_screen=(post_title, post_pkg) == (pre_title, pre_pkg) or not (post_title or post_pkg),
            unchanged="(no visible change" in summary,
            tapped=tapped,
        )
        if note:
            summary = f"{summary}{note}"

    if name in ("click", "long_press") and fresh_after:  # a burst tap's screen is not read yet: say nothing
        summary += _control_notes(name, args, idx, elements_before, elements_after, screen_size)
    return summary


def _control_notes(
    name: str,
    args: dict[str, Any] | None,
    idx: int | None,
    elements_before: list[dict[str, Any]] | None,
    elements_after: list[dict[str, Any]] | None,
    screen_size: tuple[int, int] | None,
) -> str:
    """On/off state of the tapped controls before → after, and an empty page body (L-232)."""
    from artemis.agents.flash.control_states import control_change_note, empty_body_note
    from artemis.agents.flash.tap_targets import tap_targets

    width, height = screen_size or (0, 0)
    tapped = [t.index for t in tap_targets(name, args or {}, elements_before, width, height) if t.index is not None]
    if not tapped and idx is not None:
        tapped = [idx]
    if elements_after is None:
        return ""
    return control_change_note(tapped, elements_before, elements_after) + empty_body_note(elements_after, height)


def tapped_control_evidence(
    name: str,
    args: dict[str, Any] | None,
    elements_before: list[dict[str, Any]] | None,
    elements_after: list[dict[str, Any]] | None,
    screen_size: tuple[int, int] | None,
) -> list[str]:
    """Completion evidence for every tapped control the fresh screen shows in a new state (L-232)."""
    from artemis.agents.flash.control_states import control_changes, control_evidence
    from artemis.agents.flash.tap_targets import tap_targets

    width, height = screen_size or (0, 0)
    tapped = [t.index for t in tap_targets(name, args or {}, elements_before, width, height) if t.index is not None]
    return control_evidence(control_changes(tapped, elements_before, elements_after, for_history=True))


# ---------------------------------------------------------------------------
# P2: Screen-fingerprint ineffective action memory (persists across A->B->Back->A)
# ---------------------------------------------------------------------------


def _screen_key(raw_obs: Any, elements: list[dict[str, Any]] | None) -> str | None:
    if raw_obs is not None:
        key = screen_content_key(raw_obs)
        if key:
            return key
    if elements:
        return screen_content_key({"elements": elements})
    return None


class ScreenMemoryTracker:
    """Remembers ineffective taps, blocked swipes, and dead-end paths per screen.

    Keyed by structural screen fingerprint so navigating ``A -> B -> Back -> A``
    keeps the failed attempts on ``A`` visible in ``Tail`` when returning to ``A``.
    """

    def __init__(self, max_per_screen: int = 5) -> None:
        self._max_per_screen = max_per_screen
        self._failed_by_screen: dict[str, list[str]] = {}
        self._last_transition: tuple[str, str, str] | None = None  # (from_key, action_desc, to_key)

    def _add_entry(self, key: str | None, note: str) -> None:
        if not key or not note:
            return
        bucket = self._failed_by_screen.setdefault(key, [])
        if note not in bucket:
            bucket.append(note)
            if len(bucket) > self._max_per_screen:
                del bucket[: len(bucket) - self._max_per_screen]

    def sync_from_executor_ineffective_taps(
        self,
        ineffective_taps: list[dict[str, Any]] | None,
        *,
        raw_obs: Any = None,
        elements: list[dict[str, Any]] | None = None,
        current_key: str | None = None,
        current_sig: str | None = None,
    ) -> None:
        """Reuses ``executor._ineffective_taps`` coordinates without duplicating state."""
        key = current_key or _screen_key(raw_obs, elements)
        if not key or not ineffective_taps:
            return
        for entry in ineffective_taps:
            if current_sig is not None and entry.get("sig") != current_sig:
                continue
            pt = entry.get("target_coordinates")
            if isinstance(pt, (list, tuple)) and len(pt) == 2:
                self._add_entry(key, f"tap [{int(pt[0])}, {int(pt[1])}]")

    def note_action_outcome(
        self,
        name: str,
        args: dict[str, Any] | None,
        *,
        pre_raw: Any,
        post_raw: Any,
        pre_elements: list[dict[str, Any]] | None,
        post_elements: list[dict[str, Any]] | None,
        target_semantics: dict[str, Any] | None,
        no_effect: bool,
        ineffective_tap: bool,
    ) -> None:
        pre_key = _screen_key(pre_raw, pre_elements)
        post_key = _screen_key(post_raw, post_elements)
        args = args or {}

        if name == "press_key" and str(args.get("key") or "").strip().upper() == "BACK":
            # Detect dead-end backtrack: A --(action)--> B --(BACK)--> A
            if (
                self._last_transition is not None
                and pre_key
                and post_key
                and self._last_transition[2] == pre_key
                and self._last_transition[0] == post_key
                and pre_key != post_key
            ):
                self._add_entry(post_key, f"{self._last_transition[1]} (dead end, went Back)")
            self._last_transition = None
            return

        if no_effect or ineffective_tap:
            if name in ("click", "long_press", "input_text"):
                idx, label = resolve_target_label(args, target_semantics, pre_elements)
                desc = f"{name} {label}".strip() if label else name
                if idx is not None and label:
                    desc = f"{name} {label} [{idx}]"
                self._add_entry(pre_key, desc)
            elif name == "swipe":
                direction = str(args.get("direction") or "").strip().lower()
                self._add_entry(pre_key, f"swipe {direction}".strip())
            return

        if pre_key and post_key and pre_key != post_key and name in ("click", "long_press", "swipe"):
            if name == "swipe":
                act_desc = f"swipe {args.get('direction', '')}".strip()
            else:
                _, label = resolve_target_label(args, target_semantics, pre_elements)
                act_desc = f"{name} {label}".strip() if label else name
            self._last_transition = (pre_key, act_desc, post_key)

    def format_tail_notice(
        self,
        raw_obs: Any = None,
        elements: list[dict[str, Any]] | None = None,
    ) -> str | None:
        key = _screen_key(raw_obs, elements)
        if not key:
            return None
        items = self._failed_by_screen.get(key)
        if not items:
            return None
        return "[Already tried on this screen (no effect): " + "; ".join(items) + "]"


# ---------------------------------------------------------------------------
# P3: Deterministic frozen-history compaction (zero LLM calls)
# ---------------------------------------------------------------------------


def _msg_text(msg: BaseMessage) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(str(b.get("text", "")))
        return "\n".join(p.strip() for p in parts if p.strip())
    return str(content).strip()


def _is_preserved_user_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    return s.startswith((USER_INSTRUCTION_PREFIX, "User choice:", "[User ", "Injected user"))


def _summarize_frozen_turn_deterministically(turn_msgs: list[BaseMessage], fallback_idx: int) -> tuple[str, list[str]]:
    """Produces a compact 1-line deterministic summary + genuine user instruction lines."""
    header = ""
    user_lines: list[str] = []
    actions: list[str] = []
    outcomes: list[str] = []
    ai_note = ""

    for msg in turn_msgs:
        if isinstance(msg, HumanMessage):
            txt = _msg_text(msg)
            for ln in txt.splitlines():
                s = ln.strip()
                if not header and s.startswith("# STEP "):
                    header = s[2:]  # strip "# "
                elif _is_preserved_user_line(s):
                    user_lines.append(s)
        elif isinstance(msg, AIMessage):
            raw_ai = _msg_text(msg)
            if raw_ai and not ai_note:
                first_ln = raw_ai.splitlines()[0].strip()
                if first_ln and not first_ln.startswith("{"):
                    ai_note = first_ln[:90]
            for tc in getattr(msg, "tool_calls", None) or []:
                tname = tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")
                targs = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, "args", {})
                if tname:
                    arg_preview = ""
                    if isinstance(targs, dict):
                        for k in ("app_name", "text", "direction", "key", "target_text", "target"):
                            if targs.get(k) is not None:
                                arg_preview = f"{k}={targs[k]!r}"
                                break
                    actions.append(f"{tname}({arg_preview})" if arg_preview else f"{tname}()")
        elif isinstance(msg, ToolMessage):
            out = _msg_text(msg).splitlines()[0] if _msg_text(msg) else ""
            if out:
                outcomes.append(out[:120])

    if not ai_note:
        ai_note = next((n for n in (step_note_of(getattr(m, "tool_calls", None)) for m in turn_msgs) if n), "")[:140]
    lead = header or f"STEP {fallback_idx}"
    act_str = ", ".join(actions) if actions else "(no tool)"
    out_str = " | ".join(outcomes) if outcomes else ""
    line = f"{lead}: {act_str}" + (f" → {out_str}" if out_str else "")
    if ai_note:
        line += f" | note: {ai_note}"
    return line, user_lines


def compact_frozen_history_if_needed(
    ledger: Any,
    *,
    budget_tokens: int,
) -> bool:
    """Deterministically compacts oldest half of unchunked turns when over budget (P3).

    Returns True when a compaction event occurred (causing exactly one prefix slide).
    """
    frozen_blocks = list(getattr(ledger, "frozen_blocks", ()))
    active = list(getattr(ledger, "active_messages", ()))
    active_start = int(getattr(ledger, "_active_start", 0))
    history_msgs = frozen_blocks + active[active_start:]
    if estimate_message_tokens(history_msgs) <= budget_tokens:
        return False

    unchunked = ledger.unchunked_turns()
    if len(unchunked) < 2:
        return False

    compact_count = max(1, len(unchunked) // 2)
    turns_to_compact = unchunked[:compact_count]

    lines: list[str] = []
    preserved_user_lines: list[str] = []
    start_step = 1
    for i, turn in enumerate(turns_to_compact, 1):
        turn_msgs = active[turn["start"] : turn["end"]]
        line, u_lines = _summarize_frozen_turn_deterministically(turn_msgs, i)
        if i == 1:
            m = re.search(r"STEP\s+(\d+)", line)
            if m:
                start_step = int(m.group(1))
        lines.append(line)
        for ul in u_lines:
            if ul not in preserved_user_lines:
                preserved_user_lines.append(ul)

    end_step = start_step + compact_count - 1
    m_last = re.search(r"STEP\s+(\d+)", lines[-1])
    if m_last:
        end_step = int(m_last.group(1))

    # Cap frozen summary growth over long (80+) turn sessions while preserving
    # any user instructions/notices verbatim.
    max_frozen_chars = max(400, (budget_tokens * 4) // 2)
    prior_step_lines: list[str] = []
    prior_user_lines: list[str] = []
    if frozen_blocks:
        raw_prev = "\n".join(_msg_text(b) for b in frozen_blocks if _msg_text(b))
        in_user_sec = False
        for raw_ln in raw_prev.splitlines():
            s = raw_ln.strip()
            if not s or s.startswith("[Compressed history "):
                continue
            if s == "[Preserved instructions/notices]":
                in_user_sec = True
                continue
            if in_user_sec:
                if s not in preserved_user_lines:
                    prior_user_lines.append(s)
            else:
                prior_step_lines.append(s)

    combined_step_lines = [*prior_step_lines, f"[Steps {start_step}–{end_step}]", *lines]
    all_user_lines = [*prior_user_lines, *[u for u in preserved_user_lines if u not in prior_user_lines]]

    def _assemble(step_lns: list[str]) -> str:
        parts = ["[Compressed history]", *step_lns]
        if all_user_lines:
            parts.append("[Preserved instructions/notices]")
            parts.extend(all_user_lines)
        return "\n".join(parts)

    assembled = _assemble(combined_step_lines)
    if len(assembled) > max_frozen_chars and len(combined_step_lines) > 6:
        # Fold older step summary lines into a compact span note, keeping the most recent ones.
        keep_tail = combined_step_lines[-min(12, max(4, len(combined_step_lines) // 2)) :]
        prev_folded = 0
        new_dropped = 0
        for ln in combined_step_lines[: -len(keep_tail)]:
            m_fold = re.match(r"\[Earlier steps compacted: (\d+) steps", ln)
            if m_fold:
                prev_folded += int(m_fold.group(1))
            elif not ln.startswith("[Steps "):
                new_dropped += 1
        folded_note = f"[Earlier steps compacted: {prev_folded + new_dropped} steps recorded prior to current window]"
        keep_tail = [ln for ln in keep_tail if not ln.startswith("[Earlier steps compacted:")]
        assembled = _assemble([folded_note, *keep_tail])

    merged_block = HumanMessage(
        content=[{"type": "text", "text": assembled}]
    )
    ledger.freeze_turns(compact_count, [merged_block])
    return True


# ---------------------------------------------------------------------------
# P2 (v4): Ephemeral tail-only visual compensation (missed tap & pixel diff crop)
# ---------------------------------------------------------------------------


def extract_coordinate_tap_point(
    action_name: str,
    args: dict[str, Any] | None,
) -> list[int] | None:
    """Returns normalized ``[x, y]`` ONLY when the tap used raw coordinates (not index/target_text)."""
    if action_name not in ("click", "long_press") or not isinstance(args, dict):
        return None
    if args.get("target_text") or args.get("index") is not None:
        return None
    target = args.get("target")
    if isinstance(target, int) and not isinstance(target, bool):
        return None
    raw_pt = target if isinstance(target, (list, tuple)) else (args.get("coordinates") or args.get("point"))
    if isinstance(raw_pt, (list, tuple)) and len(raw_pt) == 2:
        try:
            x = max(0, min(1000, int(round(float(raw_pt[0])))))
            y = max(0, min(1000, int(round(float(raw_pt[1])))))
            return [x, y]
        except (TypeError, ValueError):
            return None
    return None


def draw_missed_tap_ring(image_bytes: bytes, norm_point: list[int] | tuple[int, int]) -> bytes:
    """Draws a thin hollow ring (○) at a missed coordinate tap without occluding small UI details."""
    if not image_bytes or len(norm_point) != 2:
        return image_bytes
    try:
        from PIL import Image, ImageDraw

        img = Image.open(io.BytesIO(image_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        width, height = img.size
        px = max(0, min(width - 1, int(round(float(norm_point[0]) * width / 1000.0))))
        py = max(0, min(height - 1, int(round(float(norm_point[1]) * height / 1000.0))))
        radius = max(10, int(min(width, height) * 0.022))
        line_w = max(2, int(min(width, height) * 0.004))

        draw = ImageDraw.Draw(img)
        draw.ellipse(
            [px - radius - 2, py - radius - 2, px + radius + 2, py + radius + 2],
            outline="white",
            width=line_w + 2,
        )
        draw.ellipse(
            [px - radius, py - radius, px + radius, py + radius],
            outline="red",
            width=line_w,
        )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception:
        return image_bytes


def compute_pixel_change_bbox(
    pre_bytes: bytes | None,
    post_bytes: bytes | None,
    elements: list[dict[str, Any]] | None = None,
    *,
    pixel_diff_threshold: int = 24,
    min_changed_pixels: int = 16,
    min_side_norm: int = 15,
) -> tuple[list[int], float] | None:
    """Finds the 0-1000 bounding box of pixel changes (status bar & clock noise masked).

    Returns ``([x1, y1, x2, y2], area_ratio)`` or ``None`` if pixels match.
    """
    if not pre_bytes or not post_bytes:
        return None
    try:
        from PIL import Image, ImageChops

        pre_img = Image.open(io.BytesIO(pre_bytes)).convert("L")
        post_img = Image.open(io.BytesIO(post_bytes)).convert("L")
        w, h = post_img.size
        if w <= 0 or h <= 0:
            return None
        if pre_img.size != (w, h):
            pre_img = pre_img.resize((w, h), Image.Resampling.BILINEAR)

        # Mask Android status bar, clocks and focused text cursors using shared helper.
        pre_masked = mask_noise(pre_img, elements, w, h)
        post_masked = mask_noise(post_img, elements, w, h)

        # Downsample slightly for speed & noise tolerance while keeping accurate bounds.
        grid_w = min(w, 250)
        grid_h = max(1, int(round(grid_w * (h / float(w)))))
        diff = ImageChops.difference(
            pre_masked.resize((grid_w, grid_h), Image.Resampling.BILINEAR),
            post_masked.resize((grid_w, grid_h), Image.Resampling.BILINEAR),
        )
        raw_bytes = diff.tobytes()
        min_x = grid_w
        min_y = grid_h
        max_x = -1
        max_y = -1
        changed = 0
        for idx, val in enumerate(raw_bytes):
            if val > pixel_diff_threshold:
                changed += 1
                gx = idx % grid_w
                gy = idx // grid_w
                if gx < min_x:
                    min_x = gx
                if gy < min_y:
                    min_y = gy
                if gx > max_x:
                    max_x = gx
                if gy > max_y:
                    max_y = gy
        if changed < min_changed_pixels or max_x < min_x or max_y < min_y:
            return None

        x1 = max(0, min(1000, int(min_x * 1000.0 / grid_w)))
        y1 = max(0, min(1000, int(min_y * 1000.0 / grid_h)))
        x2 = max(x1 + 1, min(1000, int((max_x + 1) * 1000.0 / grid_w)))
        y2 = max(y1 + 1, min(1000, int((max_y + 1) * 1000.0 / grid_h)))
        # A change thinner than ``min_side_norm`` on either axis is a blinking
        # text caret or an underline animation, not a state change worth a hint
        # (device run 77a686fc: an 8x41 caret inside a focused field).
        if (x2 - x1) < min_side_norm or (y2 - y1) < min_side_norm:
            return None
        area_ratio = ((x2 - x1) * (y2 - y1)) / 1_000_000.0
        return [x1, y1, x2, y2], area_ratio
    except Exception:
        return None


def crop_changed_region_bytes(
    pre_bytes: bytes | None,
    bbox_norm: list[int],
    *,
    padding_norm: int = 35,
    max_side: int = 0,
    jpeg_quality: int = 80,
) -> bytes | None:
    """Crops ``pre_bytes`` around ``bbox_norm`` (0-1000), scaled consistently with ``model_image.max_side``."""
    if not pre_bytes or len(bbox_norm) != 4:
        return None
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(pre_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        w, h = img.size
        padded = [
            max(0, int(bbox_norm[0]) - padding_norm),
            max(0, int(bbox_norm[1]) - padding_norm),
            min(1000, int(bbox_norm[2]) + padding_norm),
            min(1000, int(bbox_norm[3]) + padding_norm),
        ]
        cropped = crop_region(img, padded, w, h)
        if max_side and max_side > 0 and max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            cw, ch = cropped.size
            cropped = cropped.resize(
                (max(1, round(cw * scale)), max(1, round(ch * scale))),
                Image.Resampling.LANCZOS,
            )
        buf = io.BytesIO()
        cropped.save(buf, format="JPEG", quality=int(jpeg_quality), optimize=True)
        return buf.getvalue()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# P5: Universal UI-pattern situational hints (structural attributes only, no hardcoded text)
# ---------------------------------------------------------------------------


def _bounds_norm(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            x1, y1, x2, y2 = int(b[0]), int(b[1]), int(b[2]), int(b[3])
            if max(x2, y2) <= 1000:
                return x1, y1, x2, y2
        except (TypeError, ValueError):
            pass
    return None


def detect_situational_tail_hints(
    elements: list[dict[str, Any]] | None,
    xml_list: str | None = None,
) -> list[str]:
    """Optional structural tail hints (AGENTS.md 2.7: zero hardcoded keywords).

    Detects a single bottom composer bar (never multi-field forms or upper search bars):
    - Exactly 1 non-keyboard editable field on screen, positioned near the bottom (``720 <= cy <= 980``),
    - With an adjacent right-side clickable action button in the same row,
    - Below multiple content elements (``>= 2`` non-editable labeled items above it).
    """
    del xml_list  # structural attributes only
    els = [el for el in (elements or []) if isinstance(el, dict) and not el.get("is_keyboard")]
    if not els:
        return []

    editables = [el for el in els if _is_editable_el(el)]
    if len(editables) != 1:
        return []
    eb = _bounds_norm(editables[0])
    if not eb:
        return []
    ex1, ey1, ex2, ey2 = eb
    ecy = (ey1 + ey2) // 2
    if not (720 <= ecy <= 980 and (ey2 - ey1) <= 220):
        return []

    has_adjacent_btn = False
    for el in els:
        if _is_editable_el(el):
            continue
        clickable = str(el.get("clickable") or "").strip().lower() == "true" or el.get("clickable") is True
        if not clickable:
            continue
        b = _bounds_norm(el)
        if not b:
            continue
        bx1, by1, bx2, by2 = b
        bcy = (by1 + by2) // 2
        if bx1 >= ex2 - 60 and abs(bcy - ecy) <= 70 and (bx2 - bx1) <= 220:
            has_adjacent_btn = True
            break
    content_above = sum(
        1
        for el in els
        if not _is_editable_el(el)
        and (el.get("text") or el.get("content-desc"))
        and (bn := _bounds_norm(el)) is not None
        and bn[3] <= ey1
    )
    if has_adjacent_btn and content_above >= 2:
        return [
            "[Hint — Bottom composer bar]: Only if sending a live message/reply expecting an "
            "external response, type text and tap the adjacent action control in the same turn, "
            "then call wait_for_screen_change(after='external'); for search/forms/navigation, do NOT use after='external'."
        ]
    return []
