"""User rules: the request's do / do-not / stop-when, pinned to every turn (L-082).

The goal used to reach the model once, at the end of a long system prompt, and
a free-text answer on a choice card once, in a tool result. A small model then
works from the latest screen and loses both after a few turns: a run told not
to order tapped the final booking button, and a run told to go back went on.

At the start of a run the model reads the request alone and restates it as
short rules, phrasing each forbidden action by its effect (not by the words on
a button), so one rule covers every app and language. The user confirms or
corrects them on a choice card before the device is touched. The confirmed
rules, plus every later instruction the user types, ride on each observation
tail as one block that is never compressed away.

App-agnostic by construction: nothing here lists button texts or negation
words; the model does the reading once and the user checks it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

USER_RULES_MARKER = "--- USER RULES (confirmed by the user; they outrank everything else) ---"
CONFIRM_KIND = "confirm_rules"
CONFIRM_OPTION_LABEL = "Đúng, bắt đầu chạy"
MAX_USER_NOTES = 6
NO_COMMITMENT_RULE = (
    "bước chốt cuối mà yêu cầu cấm: mọi cú bấm lưu, gửi, đặt hàng, đặt xe, thanh toán "
    "hoặc hoàn tất điều người dùng đã dặn không được làm"
)
_MAX_ITEMS = 6
_MAX_ITEM_CHARS = 200

EXTRACT_PROMPT = """You prepare a phone-automation run. Read the user's request below and restate it as short rules for the agent that will operate the phone. Do not plan the steps in detail.

Return ONLY one JSON object, no other text:
{{"must_do": [...], "must_not": [...], "stop_when": [...], "no_commitment": true/false}}

- must_do: what the result must contain (the app, items, names, quantities, sizes, options, text to type). Keep the user's exact values.
- must_not: everything the user forbids, one item per prohibition. A prohibition goes here even when the same sentence also says where to stop (then it goes in both lists); never leave a prohibition only in stop_when. Describe each forbidden action by its EFFECT, not by the words of one button, so it covers every app and language. For example a ban on ordering becomes "tap any final button that places an order, books a ride or service, pays, or transfers money, whatever its label".
- stop_when: the screen or state where the agent must stop and report instead of going further (e.g. "the screen where the order could be placed").
- no_commitment: true when the user forbids, or asks to stop before, finalizing an order, booking, payment, money transfer, deletion or any other irreversible submission; otherwise false.
- Write the rules in the same language as the request. At most {max_items} items per list; use [] when the request says nothing.
{corrections}
User request:
\"\"\"{goal}\"\"\"
"""


@dataclass
class UserRules:
    must_do: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    stop_when: list[str] = field(default_factory=list)
    no_commitment: bool = False
    #: (session offset label, text) of instructions the user typed during the run.
    notes: list[tuple[str, str]] = field(default_factory=list)
    confirmed: bool = False

    def add_note(self, text: str, offset_label: str = "") -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.notes and self.notes[-1][1] == text:
            return
        self.notes.append((offset_label, text))
        del self.notes[:-MAX_USER_NOTES]

    def is_empty(self) -> bool:
        return not (self.must_do or self.must_not or self.stop_when or self.notes)


def build_extract_prompt(goal: str, corrections: list[str] | None = None) -> str:
    corr = ""
    if corrections:
        lines = "\n".join(f"- {c}" for c in corrections if c.strip())
        corr = (
            "\nThe user reviewed an earlier version of these rules and corrected it; "
            f"apply the corrections (they win over the request):\n{lines}\n"
        )
    return EXTRACT_PROMPT.format(goal=goal.strip(), corrections=corr, max_items=_MAX_ITEMS)


def _clean_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = " ".join(str(item or "").split())
        if text and text not in out:
            out.append(text[:_MAX_ITEM_CHARS])
    return out[:_MAX_ITEMS]


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1", "yes")


def parse_rules(text: str) -> UserRules | None:
    """The first JSON object in ``text`` as rules, or None when there is none."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text)
    start = cleaned.find("{")
    while start != -1:
        try:
            data, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except ValueError:
            start = cleaned.find("{", start + 1)
            continue
        if isinstance(data, dict) and any(
            k in data for k in ("must_do", "must_not", "stop_when", "no_commitment")
        ):
            rules = UserRules(
                must_do=_clean_list(data.get("must_do")),
                must_not=_clean_list(data.get("must_not")),
                stop_when=_clean_list(data.get("stop_when")),
                no_commitment=_as_bool(data.get("no_commitment")),
            )
            if rules.no_commitment and not rules.must_not:
                # The model flagged a prohibition but listed none (seen with Qwen 8B):
                # keep it visible on the card and in every turn.
                rules.must_not.append(NO_COMMITMENT_RULE)
            return rules
        start = cleaned.find("{", start + 1)
    return None


def render_rules_for_user(rules: UserRules) -> str:
    """The rules as the confirmation card shows them (Vietnamese UI)."""
    parts: list[str] = []
    for title, items in (
        ("PHẢI LÀM", rules.must_do),
        ("KHÔNG ĐƯỢC LÀM", rules.must_not),
        ("DỪNG KHI", rules.stop_when),
    ):
        if items:
            parts.append(title + ":\n" + "\n".join(f"• {i}" for i in items))
    parts.append(
        "Chặn cứng nút chốt đơn / thanh toán: " + ("BẬT" if rules.no_commitment else "tắt")
    )
    return "\n\n".join(parts)


def render_rules_block(rules: UserRules | None) -> str:
    """The block pinned to every observation tail; empty when there is nothing to pin."""
    if rules is None or rules.is_empty():
        return ""
    lines = [USER_RULES_MARKER]
    if rules.must_do:
        lines.append("MUST DO:")
        lines.extend(f"- {i}" for i in rules.must_do)
    if rules.must_not:
        lines.append("MUST NOT (never, even if a screen or your plan suggests it):")
        lines.extend(f"- {i}" for i in rules.must_not)
    if rules.stop_when:
        lines.append("STOP WHEN (then report_task_status instead of going further):")
        lines.extend(f"- {i}" for i in rules.stop_when)
    if rules.notes:
        lines.append(
            "USER INSTRUCTIONS DURING THE RUN (the latest one wins; carry it out before "
            "continuing the goal):"
        )
        for label, text in rules.notes:
            lines.append(f'- {"[" + label + "] " if label else ""}"{text}"')
    return "\n".join(lines)


# --- Per-tap rule declaration (L-083) ---------------------------------------------

RULE_CHECK_ACTIONS = frozenset({"click", "long_press", "click_sequence"})
CONFIRM_TAP_KIND = "confirm_tap"

RULE_CHECK_PARAM: dict[str, Any] = {
    "type": "object",
    "description": (
        "Required while the user's rules forbid something. effect: what this tap will do, in a "
        "few plain words (e.g. 'opens the cart', 'saves the contact', 'books the ride'). "
        "violates: 'yes' when that effect is something the USER RULES forbid; 'unsure' when you "
        "cannot tell whether it is, or you are not sure the target is the control you mean; "
        "otherwise 'no'. 'unsure' asks the user before the tap; 'yes' cancels the tap."
    ),
    "properties": {
        "effect": {"type": "string"},
        "violates": {"type": "string", "enum": ["no", "unsure", "yes"]},
    },
    "required": ["effect", "violates"],
}


def parse_rule_check(value: Any) -> tuple[str, str] | None:
    """``(effect, violates)`` from the model's declaration, or None when unusable."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict):
        return None
    effect = " ".join(str(value.get("effect") or "").split())[:_MAX_ITEM_CHARS]
    verdict = str(value.get("violates") or "").strip().lower()
    verdict = {"true": "yes", "false": "no", "maybe": "unsure"}.get(verdict, verdict)
    if verdict not in ("no", "unsure", "yes") or not effect:
        return None
    return effect, verdict
