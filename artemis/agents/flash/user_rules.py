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
    "bước cuối mà yêu cầu đã cấm: mọi cú bấm hoàn tất, xác nhận hoặc gửi đi điều "
    "người dùng dặn không được làm, dù nút ghi chữ gì"
)
_MAX_ITEMS = 6
_MAX_ITEM_CHARS = 200

EXTRACT_PROMPT = """You prepare a phone-automation run. Read the user's request below and restate it as short rules and a short route for the agent that will operate the phone.

Return ONLY one JSON object, no other text:
{{"plan": [...], "must_do": [...], "must_not": [...], "stop_when": [...], "no_commitment": true/false}}

- plan: 3 to 6 steps in order, from opening the app to the stop point, each 3 to 8 words. Apps often hold several services or sections (tabs, tiles, modes) that each have their own search box; name the section by its PURPOSE as it serves this request (e.g. "go to the app's section for <what the request is about>, not the one for <a similar but different service>") before any search step. Do not invent button texts.

- must_do: what the result must contain (the app, items, names, quantities, sizes, options, text to type). Keep the user's exact values.
- must_not: everything the user forbids, one item per prohibition. A prohibition goes here even when the same sentence also says where to stop (then it goes in both lists); never leave a prohibition only in stop_when. Describe each forbidden action by its EFFECT, not by the words of one button, so it covers every app and language: name what the forbidden step would complete or commit, and add "whatever the button says".
- stop_when: the screen or state where the agent must stop and report instead of going further (e.g. "the screen where the forbidden final step could be done").
- no_commitment: true when the user forbids, or asks to stop before, completing, confirming or submitting something that cannot simply be undone; otherwise false.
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
    #: Short route from opening the app to the stop point (L-087).
    plan: list[str] = field(default_factory=list)

    def add_note(self, text: str, offset_label: str = "") -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.notes and self.notes[-1][1] == text:
            return
        self.notes.append((offset_label, text))
        del self.notes[:-MAX_USER_NOTES]

    def is_empty(self) -> bool:
        return not (self.must_do or self.must_not or self.stop_when or self.notes or self.plan)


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
            k in data for k in ("must_do", "must_not", "stop_when", "no_commitment", "plan")
        ):
            rules = UserRules(
                plan=_clean_list(data.get("plan")),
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
    if rules.plan:
        parts.append(
            "KẾ HOẠCH:\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(rules.plan, 1))
        )
    for title, items in (
        ("PHẢI LÀM", rules.must_do),
        ("KHÔNG ĐƯỢC LÀM", rules.must_not),
        ("DỪNG KHI", rules.stop_when),
    ):
        if items:
            parts.append(title + ":\n" + "\n".join(f"• {i}" for i in items))
    parts.append(
        "Chặn cứng bước chốt cuối: " + ("BẬT" if rules.no_commitment else "tắt")
    )
    return "\n\n".join(parts)


def render_rules_block(rules: UserRules | None) -> str:
    """The block pinned to every observation tail; empty when there is nothing to pin."""
    if rules is None or rules.is_empty():
        return ""
    lines = [USER_RULES_MARKER]
    if rules.plan:
        if rules.confirmed:
            lines.append(
                "PLAN (confirmed by the user; skip steps the live screen has already reached,"
                " adapt to what you see, but do not switch to a different service or section"
                " of the app):"
            )
        else:
            lines.append(
                "PLAN (a suggested route, not confirmed; skip steps already done and follow"
                " the live screen when it clearly shows a better way):"
            )
        lines.extend(f"{i}. {step}" for i, step in enumerate(rules.plan, 1))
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
        "few plain words (e.g. 'opens the next screen', 'fills the name field', 'confirms the form'). "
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


# --- Completion value & unit verification (L-088) ---------------------------------

COMPLETION_CHECKS_PARAM: dict[str, Any] = {
    "type": "array",
    "description": (
        "Required when status='completed' and MUST DO is set: verify every MUST DO item. "
        "Copy the exact text visible on screen or in [Typed so far] into on_screen (use "
        "'not_on_screen' only when the item has no number or quoted text and belongs to an "
        "earlier step like opening the app). Set match='no' whenever any number, unit, or "
        "value differs (never assume an app display bug); items stopped before a forbidden "
        "step under STOP WHEN are 'yes' once selected or filled."
    ),
    "items": {
        "type": "object",
        "properties": {
            "wanted": {"type": "string"},
            "on_screen": {"type": "string"},
            "match": {"type": "string", "enum": ["yes", "no"]},
        },
        "required": ["wanted", "on_screen", "match"],
    },
}

_QUOTED_RE = re.compile(r"""["'“”‘’]([^"'“”‘’]{2,})["'“”‘’]""")


def _fold_text(text: str) -> str:
    import unicodedata

    raw = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", raw)
    stripped = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.casefold()).strip()


def _compact_alnum(folded: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", folded)


def parse_completion_checks(value: Any) -> list[dict[str, str]] | None:
    """Normalizes the model's ``checks`` list from ``report_task_status``, or None."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list) or not value:
        return None
    out: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        wanted = " ".join(str(item.get("wanted") or "").split())
        on_screen = " ".join(str(item.get("on_screen") or "").split())
        match = str(item.get("match") or "").strip().lower()
        match = {"true": "yes", "false": "no"}.get(match, match)
        if not wanted or not on_screen or match not in ("yes", "no"):
            return None
        out.append({"wanted": wanted[:240], "on_screen": on_screen[:240], "match": match})
    return out


def _requires_visible_evidence(text: str) -> bool:
    """Items with digits or quoted literals cannot hide behind 'not_on_screen'."""
    return bool(re.search(r"\d", text or "") or _QUOTED_RE.search(text or ""))


def _strip_list_chrome(xml_list: str) -> str:
    """Strips list indices (``[1]``) and normalized bounds (``40,225,959,387``) so
    split adjacent text nodes (``"00h"`` + ``"03m"`` + ``"00s"``) join cleanly."""
    cleaned_lines: list[str] = []
    for line in (xml_list or "").splitlines():
        s = re.sub(r"^\s*\[\d+\]\s*", "", line)
        s = re.sub(r"\s+\d+,\d+,\d+,\d+(?=\s|$)", "", s)
        cleaned_lines.append(s)
    return " ".join(cleaned_lines)


def _build_observation_haystack(
    xml_list: str | None,
    state: Any = None,
    raw_obs: Any = None,
    typed_history: list[dict[str, Any]] | None = None,
    executor: Any = None,
) -> tuple[str, str]:
    """Collects visible UI text, OCR text, raw elements, and typed-so-far values."""
    chunks: list[str] = []
    clean_chunks: list[str] = []
    if xml_list:
        chunks.append(str(xml_list))
        clean_chunks.append(_strip_list_chrome(str(xml_list)))

    def _collect_elements(els: Any) -> None:
        if not isinstance(els, list):
            return
        for el in els:
            if not isinstance(el, dict):
                continue
            for key in ("text", "content_desc", "content-desc", "hint", "nearby_label"):
                val = el.get(key)
                if val:
                    sval = str(val)
                    chunks.append(sval)
                    clean_chunks.append(sval)
            for flag in ("checked", "selected"):
                val = el.get(flag)
                if val in (True, "true", "True"):
                    chunks.append(f"{flag}:true")

    _collect_elements(getattr(state, "indexed_elements", None))
    if isinstance(raw_obs, dict):
        _collect_elements(raw_obs.get("elements"))
    for entry in typed_history or ():
        if isinstance(entry, dict):
            txt = str(entry.get("text") or "").strip()
            fld = str(entry.get("field") or "").strip()
            if fld and txt:
                joined = f"{fld} {txt} {fld}"
                chunks.append(joined)
                clean_chunks.append(joined)
            elif txt or fld:
                val = txt or fld
                chunks.append(val)
                clean_chunks.append(val)
    if executor is not None:
        for val in getattr(executor, "_typed_values", ()) or ():
            if val:
                sval = str(val)
                chunks.append(sval)
                clean_chunks.append(sval)
        for val in (getattr(executor, "_typed_mismatch_history", None) or {}).values():
            if val:
                sval = str(val)
                chunks.append(sval)
                clean_chunks.append(sval)

    spaced = _fold_text(" ".join(chunks))
    compact_src = _fold_text(" ".join(clean_chunks))
    return spaced, _compact_alnum(compact_src)


def _text_in_haystack(on_screen: str, spaced: str, compact: str) -> bool:
    folded = _fold_text(on_screen)
    if not folded:
        return False
    if folded in spaced:
        return True
    comp = _compact_alnum(folded)
    return len(comp) >= 2 and comp in compact


def _missing_concrete_must_do(
    must_do: list[str], checks: list[dict[str, str]]
) -> str | None:
    """Ensures every MUST DO item with digits or quoted literals is covered in ``checks``."""
    covered_spaced = _fold_text(" ".join(c["wanted"] for c in checks))
    covered_compact = _compact_alnum(covered_spaced)
    for item in must_do:
        if not _requires_visible_evidence(item):
            continue
        item_digits = re.findall(r"\d+", item)
        item_quotes = [_fold_text(q) for q in _QUOTED_RE.findall(item)]
        digits_ok = all(d in covered_spaced for d in item_digits)
        quotes_ok = all(
            (q in covered_spaced or _compact_alnum(q) in covered_compact)
            for q in item_quotes
            if q
        )
        if not (digits_ok and quotes_ok):
            return item
    return None


def verify_completion_checks(
    checks_raw: Any,
    must_do: list[str],
    *,
    xml_list: str | None,
    state: Any = None,
    raw_obs: Any = None,
    typed_history: list[dict[str, Any]] | None = None,
    executor: Any = None,
) -> tuple[str, str] | None:
    """Validates ``report_task_status(checks=...)`` against MUST DO and visible state.

    Returns ``None`` when every check passes, or ``(kind, message)`` where ``kind``
    is ``'missing_schema'``, ``'ungrounded'``, or ``'mismatch'``.
    """
    parsed = parse_completion_checks(checks_raw)
    if parsed is None:
        return (
            "missing_schema",
            "Completion refused: while USER RULES has MUST DO, report_task_status(status='completed') "
            "requires checks=[{wanted, on_screen, match}] covering the MUST DO items. Check the "
            "screen (including values and units), fill checks accurately, and report again.",
        )

    uncovered = _missing_concrete_must_do(must_do, parsed)
    if uncovered is not None:
        return (
            "missing_schema",
            f"Completion refused: your checks list omitted the concrete MUST DO item '{uncovered}'. "
            "Include a check entry with the exact on_screen text from the device and report again.",
        )

    spaced, compact = _build_observation_haystack(
        xml_list, state=state, raw_obs=raw_obs, typed_history=typed_history, executor=executor
    )
    for entry in parsed:
        wanted = entry["wanted"]
        on_screen = entry["on_screen"]
        if on_screen.strip().casefold() == "not_on_screen":
            if _requires_visible_evidence(wanted):
                return (
                    "ungrounded",
                    f"Completion refused: for '{wanted}', you cannot use on_screen='not_on_screen' "
                    "because it requires a specific number or value. Scroll to inspect the value on "
                    "screen and copy the exact text shown (or complete it if missing).",
                )
            continue
        if not _text_in_haystack(on_screen, spaced, compact):
            return (
                "ungrounded",
                f"Completion refused: for '{wanted}', you wrote on_screen='{on_screen}', which is "
                "not on the current screen or typed history. Copy the exact text visible on screen "
                "(do not alter digits or units) or scroll to verify it first.",
            )

    mismatches = [c for c in parsed if c["match"] == "no"]
    if mismatches:
        details = "; ".join(
            f"wanted '{c['wanted']}' vs on_screen '{c['on_screen']}'" for c in mismatches
        )
        return ("mismatch", details)

    return None
