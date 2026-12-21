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

from difflib import SequenceMatcher
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from artemis.agents.flash.control_states import control_state_verdict
from artemis.agents.flash.control_goals import verify_control_goals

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
- must_not: everything the user forbids, one item per prohibition. A prohibition goes here even when the same sentence also says where to stop (then it goes in both lists); never leave a prohibition only in stop_when. Describe each forbidden action by its EFFECT, not by the words of one button, so it covers every app and language: name what the forbidden step would complete or commit, and end the item with a short clause, written in the request's language, making clear it applies to any control with that effect.
- stop_when: the screen or state where the agent must stop and report instead of going further (e.g. "the screen where the forbidden final step could actually be triggered"). When the request stops before an irreversible final action, specify that the stop screen must directly expose the control for that final action rather than an earlier preparation, preview, or step-advancing screen.
- no_commitment: true when the user forbids, or asks to stop before, completing, confirming or submitting something that cannot simply be undone; otherwise false.
- Write every rule only in the language of the request; never mix in words or letters of another language. At most {max_items} items per list; use [] when the request says nothing.
{corrections}
User request:
\"\"\"{goal}\"\"\"
"""


NOTE_KIND_INSTRUCTION = "instruction"
NOTE_KIND_PROHIBITION = "prohibition"

CLASSIFY_NOTE_PROMPT = """You classify one mid-run message typed by the user during a phone-automation task.

Return ONLY one JSON object, no other text:
{{"has_prohibition_or_stop": true/false}}

- Return false ONLY when the message is purely an operational command or guidance telling the agent what to do next (e.g. granting a permission, choosing an option, navigating, leaving or closing the current screen, going back, retrying, searching again), even when it also says what is wrong with the current screen, and contains NO prohibition, restriction, exclusion, or stop condition.
- Return true whenever the message forbids any action or choice, sets a restriction/exclusion, or adds a condition to stop/not proceed — or if you are unsure.

User message:
\"\"\"{text}\"\"\"
"""


class UserNote(tuple):
    """2-tuple ``(offset_label, text)`` carrying a classification ``kind`` attribute."""

    kind: str

    def __new__(
        cls,
        offset_label: str,
        text: str,
        kind: str = NOTE_KIND_PROHIBITION,
    ) -> "UserNote":
        obj = super().__new__(cls, (offset_label, text))
        obj.kind = (
            NOTE_KIND_INSTRUCTION
            if str(kind or "").strip().lower() == NOTE_KIND_INSTRUCTION
            else NOTE_KIND_PROHIBITION
        )
        return obj

    # tuple's own __getnewargs__ gives ((label, text),): copy / pickle then called __new__ with one
    # argument and raised TypeError. Rebuild from the three fields instead.
    def __getnewargs__(self):  # type: ignore[override]
        return (self[0], self[1], self.kind)

    def __reduce__(self):
        return (UserNote, (self[0], self[1], self.kind))

    def __deepcopy__(self, memo):
        return UserNote(self[0], self[1], self.kind)


def unpack_note(note: Any) -> tuple[str, str, str]:
    """Unpacks a note entry into ``(offset_label, text, kind)`` (fail-closed to prohibition)."""
    if isinstance(note, (list, tuple)):
        label = str(note[0] or "") if len(note) >= 1 else ""
        text = str(note[1] or "") if len(note) >= 2 else ""
        raw_kind = (
            getattr(note, "kind", None)
            if hasattr(note, "kind")
            else (note[2] if len(note) >= 3 else "")
        )
        kind = (
            NOTE_KIND_INSTRUCTION
            if str(raw_kind or "").strip().lower() == NOTE_KIND_INSTRUCTION
            else NOTE_KIND_PROHIBITION
        )
        return label, text, kind
    return "", str(note or ""), NOTE_KIND_PROHIBITION


def build_classify_note_prompt(text: str) -> str:
    return CLASSIFY_NOTE_PROMPT.format(text=(text or "").strip())


def parse_note_classification(raw: str) -> str:
    """Returns ``instruction`` only on explicit ``{"has_prohibition_or_stop": false}``; else ``prohibition``."""
    if not raw:
        return NOTE_KIND_PROHIBITION
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return NOTE_KIND_PROHIBITION
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return NOTE_KIND_PROHIBITION
    if not isinstance(data, dict):
        return NOTE_KIND_PROHIBITION
    if data.get("has_prohibition_or_stop") is False:
        return NOTE_KIND_INSTRUCTION
    return NOTE_KIND_PROHIBITION


async def classify_user_note(llm: Any, text: str, *, timeout_s: float = 15.0) -> str:
    """Classifies one mid-run user message via LLM; fail-closed to ``prohibition`` on any error."""
    text = (text or "").strip()
    if not text or llm is None:
        return NOTE_KIND_PROHIBITION
    import asyncio
    from langchain_core.messages import HumanMessage
    from artemis.llm.structured import content_to_text
    from artemis.services.llm import acomplete

    try:
        resp = await asyncio.wait_for(
            acomplete(llm, [HumanMessage(content=build_classify_note_prompt(text))]),
            timeout=timeout_s,
        )
        raw = content_to_text(getattr(resp, "content", ""))
        return parse_note_classification(raw)
    except Exception:  # pylint: disable=broad-exception-caught
        return NOTE_KIND_PROHIBITION


@dataclass
class UserRules:
    must_do: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    stop_when: list[str] = field(default_factory=list)
    no_commitment: bool = False
    #: (session offset label, text) UserNote entries typed during the run.
    notes: list[UserNote] = field(default_factory=list)
    confirmed: bool = False
    #: Short route from opening the app to the stop point (L-087).
    plan: list[str] = field(default_factory=list)

    def add_note(
        self, text: str, offset_label: str = "", *, kind: str = NOTE_KIND_PROHIBITION
    ) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.notes and unpack_note(self.notes[-1])[1] == text:
            return
        self.notes.append(UserNote(offset_label, text, kind=kind))
        del self.notes[:-MAX_USER_NOTES]

    def is_empty(self) -> bool:
        return not (self.must_do or self.must_not or self.stop_when or self.notes or self.plan)


def _script(ch: str) -> str:
    """Unicode script family of a letter ("LATIN", "CJK", "CYRILLIC", ...), "" for non-letters."""
    if not ch.isalpha():
        return ""
    try:
        return unicodedata.name(ch).split()[0]
    except ValueError:
        return ""


def foreign_scripts(text: str, reference: str) -> set[str]:
    """Scripts of letters in ``text`` that never occur in ``reference``.

    The rules restate the user's request, so a script the request does not use
    (Han characters in a Vietnamese request) means the model slipped into another
    language. Script names come from Unicode, no word list.
    """
    known = {_script(c) for c in reference or ""}
    return {sc for sc in (_script(c) for c in text or "") if sc and sc not in known}


def strip_foreign_scripts(rules: "UserRules", reference: str) -> list[str]:
    """Removes letters of scripts absent from ``reference`` from every rule item; returns the scripts removed."""
    known = {_script(c) for c in reference or ""}
    removed: set[str] = set()

    def clean(item: str) -> str:
        out = []
        for c in item:
            sc = _script(c)
            if sc and sc not in known:
                removed.add(sc)
                continue
            out.append(c)
        return " ".join("".join(out).split()).strip(" ,;")

    for name in ("plan", "must_do", "must_not", "stop_when"):
        items = [clean(x) for x in getattr(rules, name)]
        setattr(rules, name, [x for x in items if x])
    return sorted(removed)


def rules_text(rules: "UserRules") -> str:
    return "\n".join(rules.plan + rules.must_do + rules.must_not + rules.stop_when)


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
            "continuing the goal. A one-time command you already carried out is done: do not repeat it):"
        )
        for note in rules.notes:
            label, text, _ = unpack_note(note)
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
        "earlier step like opening the app). Include index from --- Visible UI Elements --- "
        "when reading on_screen from a listed element. Set match='no' whenever any number, unit, "
        "or value differs (never assume an app display bug); items stopped before a forbidden "
        "step under STOP WHEN are 'yes' once selected or filled."
    ),
    "items": {
        "type": "object",
        "properties": {
            "wanted": {"type": "string"},
            "on_screen": {"type": "string"},
            "index": {
                "type": "integer",
                "description": "Optional element index from --- Visible UI Elements --- for on_screen.",
            },
            "match": {"type": "string", "enum": ["yes", "no"]},
        },
        "required": ["wanted", "on_screen", "match"],
    },
}

_QUOTED_RE = re.compile(r"""["'“”‘’]([^"'“”‘’]{2,})["'“”‘’]""")
_OCR_CONFUSABLE_TRANS = str.maketrans({"l": "1", "i": "1", "o": "0", "s": "5"})
_OCR_DIGIT_LOOKALIKES = frozenset("oilsbzgq")
_SIG_NUMBER_RE = re.compile(r"\d+(?:[.,:/-]\d+)+|\d{3,}")
_RAW_NUMBER_RE = re.compile(r"\d+(?:[.,:/-]\d+)+|\d+")
_XML_LIST_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s*(.*)$")
_PLACEHOLDER_RE = re.compile(r"<[^<>]+>|\.{3,}|…")
_XML_OCR_QUOTED_RE = re.compile(r'(?:^|\s)ocr\s+"([^"]*)"')
# "text [8]", and the forms the model writes despite the prompt: "text (in element 8)", "(element 8)",
# "(index 8)", "(data-i=8)" (run c7881d3f: completion refused 3 times, the task ended failed)
_TRAILING_INDEX_TAG_RE = re.compile(
    r"\s*(?:\[(?:data-i\s*=\s*)?(\d+)\]|\(\s*(?:in\s+)?(?:element|index|data-i)\s*(?:=|#|:)?\s*(\d+)\s*\))\s*$",
    re.IGNORECASE,
)


def _fold_text(text: str) -> str:
    import unicodedata

    raw = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", raw)
    stripped = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.casefold()).strip()


def _compact_alnum(folded: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", folded)


def _ocr_confusable_norm(folded: str) -> str:
    return _compact_alnum(folded).translate(_OCR_CONFUSABLE_TRANS)


def _parse_optional_index(raw: Any) -> int | None:
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if s.isdigit() and int(s) >= 1:
            return int(s)
    return None


def parse_completion_checks(value: Any) -> list[dict[str, Any]] | None:
    """Normalizes the model's ``checks`` list from ``report_task_status``, or None."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list) or not value:
        return None
    out: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        wanted = " ".join(str(item.get("wanted") or "").split())
        on_screen = " ".join(str(item.get("on_screen") or "").split())
        match = str(item.get("match") or "").strip().lower()
        match = {"true": "yes", "false": "no"}.get(match, match)
        if not wanted or not on_screen or match not in ("yes", "no"):
            return None
        idx = _parse_optional_index(item.get("index"))
        trail_m = _TRAILING_INDEX_TAG_RE.search(on_screen)
        if trail_m:
            stripped_on = on_screen[: trail_m.start()].strip()
            if stripped_on:
                on_screen = stripped_on
                if idx is None:
                    idx = _parse_optional_index(trail_m.group(1) or trail_m.group(2))
        norm: dict[str, Any] = {"wanted": wanted[:240], "on_screen": on_screen[:240], "match": match}
        if idx is not None:
            norm["index"] = idx
        out.append(norm)
    return out


def _requires_visible_evidence(text: str) -> bool:
    """Items with digits or quoted literals cannot hide behind 'not_on_screen'."""
    return bool(re.search(r"\d", text or "") or _QUOTED_RE.search(text or ""))


def _strip_list_chrome(xml_list: str, *, include_ocr: bool = True) -> str:
    """Strips list indices (``[1]``) and normalized bounds (``40,225,959,387``) so
    split adjacent text nodes (``"00h"`` + ``"03m"`` + ``"00s"``) join cleanly."""
    cleaned_lines: list[str] = []
    for line in (xml_list or "").splitlines():
        if not include_ocr and _XML_OCR_QUOTED_RE.search(line):
            continue
        s = re.sub(r"^\s*\[\d+\]\s*", "", line)
        s = re.sub(r"\s+\d+,\d+,\d+,\d+(?=\s|$)", "", s)
        cleaned_lines.append(s)
    return " ".join(cleaned_lines)


def _element_text_chunks(el: dict[str, Any]) -> list[str]:
    parts: list[str] = []
    for key in ("text", "content_desc", "content-desc", "hint", "nearby_label"):
        val = el.get(key)
        if val:
            parts.append(str(val))
    for flag in ("checked", "selected"):
        val = el.get(flag)
        if val in (True, "true", "True"):
            parts.append(f"{flag}:true")
    return parts


def _parse_xml_list_entries(xml_list: str | None) -> list[dict[str, Any]]:
    """Extracts ``{index, text, is_ocr}`` entries from formatted UI list lines."""
    entries: list[dict[str, Any]] = []
    for line in (xml_list or "").splitlines():
        m = _XML_LIST_LINE_RE.match(line)
        if not m:
            continue
        idx = int(m.group(1))
        rest = re.sub(r"\s+\d+,\d+,\d+,\d+(?:\s+.*)?$", "", m.group(2)).strip()
        ocr_m = _XML_OCR_QUOTED_RE.search(rest)
        if ocr_m:
            entries.append({"index": idx, "text": ocr_m.group(1), "is_ocr": True})
            continue
        # Strip trailing state tags or leading quotes from compact/full lines.
        txt = rest
        q_m = re.match(r'^(?:Text|Hint):\s*\'(.*)\'(?:\s*\|.*)?$', rest)
        if q_m:
            txt = q_m.group(1)
        else:
            c_m = re.match(r'^(?:hint\s+)?"(.*)"(?:\s+.*)?$', rest)
            if c_m:
                txt = c_m.group(1)
        entries.append({"index": idx, "text": txt, "is_ocr": False})
    return entries


def _build_observation_sources(
    xml_list: str | None,
    state: Any = None,
    raw_obs: Any = None,
    typed_history: list[dict[str, Any]] | None = None,
    executor: Any = None,
) -> dict[str, Any]:
    """Separates strict XML/typed sources from per-line OCR entries and index mapping."""
    strict_chunks: list[str] = []
    strict_clean: list[str] = []
    combined_chunks: list[str] = []
    combined_clean: list[str] = []
    by_index: dict[int, dict[str, Any]] = {}
    ocr_lines: list[str] = []

    if xml_list:
        combined_chunks.append(str(xml_list))
        combined_clean.append(_strip_list_chrome(str(xml_list), include_ocr=True))
        strict_from_list = _strip_list_chrome(str(xml_list), include_ocr=False)
        if strict_from_list.strip():
            strict_chunks.append(strict_from_list)
            strict_clean.append(strict_from_list)

    indexed = getattr(state, "indexed_elements", None)
    if isinstance(indexed, list) and indexed:
        for pos, el in enumerate(indexed, start=1):
            if not isinstance(el, dict):
                continue
            idx = _parse_optional_index(el.get("index")) or pos
            is_ocr = bool(el.get("is_ocr") or el.get("ocr_virtual") or el.get("ocr_label"))
            parts = _element_text_chunks(el)
            joined = " ".join(parts).strip()
            by_index[idx] = {"index": idx, "text": joined, "is_ocr": is_ocr}
            combined_chunks.extend(parts)
            combined_clean.extend(parts)
            if is_ocr:
                txt = str(el.get("text") or "").strip()
                if txt:
                    ocr_lines.append(txt)
            else:
                strict_chunks.extend(parts)
                strict_clean.extend(parts)
    else:
        for entry in _parse_xml_list_entries(xml_list):
            idx = entry["index"]
            by_index[idx] = entry
            if entry["is_ocr"] and entry["text"]:
                ocr_lines.append(entry["text"])

    if isinstance(raw_obs, dict) and isinstance(raw_obs.get("elements"), list):
        for el in raw_obs["elements"]:
            if not isinstance(el, dict):
                continue
            is_ocr = bool(el.get("is_ocr") or el.get("ocr_virtual") or el.get("ocr_label"))
            parts = _element_text_chunks(el)
            combined_chunks.extend(parts)
            combined_clean.extend(parts)
            if is_ocr:
                txt = str(el.get("text") or "").strip()
                if txt and txt not in ocr_lines:
                    ocr_lines.append(txt)
            else:
                strict_chunks.extend(parts)
                strict_clean.extend(parts)

    typed_vals: list[str] = []
    for entry in typed_history or ():
        if isinstance(entry, dict):
            txt = str(entry.get("text") or "").strip()
            fld = str(entry.get("field") or "").strip()
            if fld and txt:
                typed_vals.append(f"{fld} {txt} {fld}")
            elif txt or fld:
                typed_vals.append(txt or fld)
    if executor is not None:
        for val in getattr(executor, "_typed_values", ()) or ():
            if val:
                typed_vals.append(str(val))
        for val in (getattr(executor, "_typed_mismatch_history", None) or {}).values():
            if val:
                typed_vals.append(str(val))
    strict_chunks.extend(typed_vals)
    strict_clean.extend(typed_vals)
    combined_chunks.extend(typed_vals)
    combined_clean.extend(typed_vals)

    return {
        "strict_spaced": _fold_text(" ".join(strict_chunks)),
        "strict_compact": _compact_alnum(_fold_text(" ".join(strict_clean))),
        "combined_spaced": _fold_text(" ".join(combined_chunks)),
        "combined_compact": _compact_alnum(_fold_text(" ".join(combined_clean))),
        "by_index": by_index,
        "ocr_lines": ocr_lines,
    }


def _build_observation_haystack(
    xml_list: str | None,
    state: Any = None,
    raw_obs: Any = None,
    typed_history: list[dict[str, Any]] | None = None,
    executor: Any = None,
) -> tuple[str, str]:
    """Collects visible UI text, OCR text, raw elements, and typed-so-far values."""
    src = _build_observation_sources(
        xml_list, state=state, raw_obs=raw_obs, typed_history=typed_history, executor=executor
    )
    return src["combined_spaced"], src["combined_compact"]


def _contains_without_splitting_digits(needle: str, haystack: str) -> bool:
    """Substring match that refuses to match inside a larger digit run (e.g. '1' in '21')."""
    if not needle or not haystack:
        return False
    need_lead_digit = needle[0].isdigit()
    need_tail_digit = needle[-1].isdigit()
    start = 0
    while True:
        pos = haystack.find(needle, start)
        if pos == -1:
            return False
        end = pos + len(needle)
        lead_ok = not (need_lead_digit and pos > 0 and haystack[pos - 1].isdigit())
        tail_ok = not (need_tail_digit and end < len(haystack) and haystack[end].isdigit())
        if lead_ok and tail_ok:
            return True
        start = pos + 1


def _text_in_haystack(on_screen: str, spaced: str, compact: str) -> bool:
    folded = _fold_text(on_screen)
    if not folded:
        return False
    if _contains_without_splitting_digits(folded, spaced):
        return True
    comp = _compact_alnum(folded)
    return len(comp) >= 2 and _contains_without_splitting_digits(comp, compact)


def _significant_numbers_match(folded_on_screen: str, folded_ocr: str) -> bool:
    """Requires numbers with >=3 digits or separators (prices, codes, phones) to match exactly."""
    sig_tokens = _SIG_NUMBER_RE.findall(folded_on_screen)
    if not sig_tokens:
        return True
    raw_ocr_tokens = [re.sub(r"\D", "", t) for t in _RAW_NUMBER_RE.findall(folded_ocr)]
    raw_ocr_set = {t for t in raw_ocr_tokens if t}
    for tok in sig_tokens:
        digits = re.sub(r"\D", "", tok)
        if digits and digits not in raw_ocr_set:
            return False
    return True


def _no_mismatched_ocr_digits(comp_on: str, comp_ocr: str) -> bool:
    """Rejects fuzzy OCR matches where a real digit differs or OCR dropped a digit
    without enough lookalike letters (``o/i/l/s/b/z/g/q``) in its place.
    """
    sm = SequenceMatcher(None, comp_on, comp_ocr)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        on_digits = re.sub(r"\D", "", comp_on[i1:i2])
        ocr_digits = re.sub(r"\D", "", comp_ocr[j1:j2])
        if ocr_digits and ocr_digits != on_digits:
            return False
        if on_digits and not ocr_digits:
            if sum(ch in _OCR_DIGIT_LOOKALIKES for ch in comp_ocr[j1:j2]) < len(on_digits):
                return False
    return True


def _ocr_line_matches(on_screen: str, ocr_text: str, *, min_ratio: float = 0.88) -> bool:
    """Matches ``on_screen`` against one OCR line using confusables and strict real digits."""
    folded_on = _fold_text(on_screen)
    folded_ocr = _fold_text(ocr_text)
    if not folded_on or not folded_ocr:
        return False
    if not _significant_numbers_match(folded_on, folded_ocr):
        return False
    if _contains_without_splitting_digits(folded_on, folded_ocr):
        return True
    comp_on = _compact_alnum(folded_on)
    comp_ocr = _compact_alnum(folded_ocr)
    if len(comp_on) >= 2 and _contains_without_splitting_digits(comp_on, comp_ocr):
        return True
    norm_on = _ocr_confusable_norm(folded_on)
    norm_ocr = _ocr_confusable_norm(folded_ocr)
    if len(norm_on) < 2 or not norm_ocr:
        return False
    if norm_on == norm_ocr and _no_mismatched_ocr_digits(comp_on, comp_ocr):
        return True
    if (
        SequenceMatcher(None, norm_on, norm_ocr).ratio() >= min_ratio
        and _no_mismatched_ocr_digits(comp_on, comp_ocr)
    ):
        return True
    if min_ratio <= 0.88 and len(norm_ocr) > len(norm_on) and len(norm_on) >= 4:
        # When an index points directly to a longer OCR line, allow a close window match.
        w_min = max(2, len(norm_on) - 1)
        w_max = min(len(norm_ocr), len(norm_on) + 2)
        for w in range(w_min, w_max + 1):
            for start in range(len(norm_ocr) - w + 1):
                if (
                    SequenceMatcher(None, norm_on, norm_ocr[start : start + w]).ratio() >= min_ratio
                    and _no_mismatched_ocr_digits(comp_on, comp_ocr[start : start + w])
                ):
                    return True
    return False


# A comma that lists items ("A, B, C"), never the separator inside "100,000".
_LIST_SPLIT_RE = re.compile(r",\s+|;\s*")
# Evidence must make up this share of the segment it covers: "Chọn Topping ly 1"
# covers itself, "MUA 1 MÓN MỚI…" covers "Trang MUA 1 MÓN MỚI…", but a short
# "2 vé" seen somewhere never covers the request "mua 2 vé".
_EVIDENCE_MIN_SHARE = 0.6
_EVIDENCE_MIN_CHARS = 4


def must_do_segments(item: str) -> list[str]:
    """Splits one MUST DO item into its listed parts."""
    parts = [p.strip() for p in _LIST_SPLIT_RE.split(item or "")]
    return [p for p in parts if p]


def segment_covered_by_evidence(segment: str, evidence: list[str] | None) -> bool:
    """True when a step the system recorded in this run names ``segment`` (L-109).

    ``evidence`` holds texts the system itself recorded: labels the agent
    tapped, texts of screens it acted on, the groups and options of form picks
    it applied. An item naming a past step ("Chọn Topping ly 1") cannot be
    quoted from the final screen; it is covered when one recorded text is
    contained in the segment, carries every number of the segment, and is at
    least ``_EVIDENCE_MIN_SHARE`` of its length. App-agnostic: no words matched.
    """
    seg = _compact_alnum(_fold_text(segment))
    if not seg:
        return False
    seg_digits = re.findall(r"\d+", _fold_text(segment))
    for raw in evidence or ():
        ev = _compact_alnum(_fold_text(str(raw or "")))
        if len(ev) < _EVIDENCE_MIN_CHARS:
            continue
        if ev in seg:
            if len(ev) < len(seg) * _EVIDENCE_MIN_SHARE:
                continue
        elif not (seg in ev and len(seg) >= _EVIDENCE_MIN_CHARS and len(seg) >= len(ev) * _EVIDENCE_MIN_SHARE):
            # the item may name a step shorter than the recorded text: "Topping ly 1" for the group the
            # system recorded as "Chọn Topping ly 1" (run f932fa37); same share and number rules both ways
            continue
        ev_digits = re.findall(r"\d+", _fold_text(str(raw or "")))
        if all(d in ev_digits for d in seg_digits):
            return True
    return False


def _missing_concrete_must_do(
    must_do: list[str],
    checks: list[dict[str, Any]],
    past_evidence: list[str] | None = None,
) -> str | None:
    """Ensures every MUST DO item with digits or quoted literals is covered.

    Covered by ``checks`` (values read on the final screen) or, part by part,
    by ``past_evidence`` for parts that name an earlier step (L-109).
    """
    covered_spaced = _fold_text(" ".join(c["wanted"] for c in checks))
    covered_compact = _compact_alnum(covered_spaced)

    def _in_checks(text: str) -> bool:
        digits_ok = all(d in covered_spaced for d in re.findall(r"\d+", text))
        quotes_ok = all(
            (q in covered_spaced or _compact_alnum(q) in covered_compact)
            for x in _QUOTED_RE.findall(text)
            # "Đã chọn: ..." quotes a line whose tail is the run's own data: only its fixed part is required
            for q in (_fold_text(p).strip() for p in _PLACEHOLDER_RE.split(x))
            if _compact_alnum(q)
        )
        return digits_ok and quotes_ok

    for item in must_do:
        if not _requires_visible_evidence(item):
            continue
        if _in_checks(item):
            continue
        if not past_evidence:
            return item
        for seg in must_do_segments(item):
            if not _requires_visible_evidence(seg) or _in_checks(seg):
                continue
            if not segment_covered_by_evidence(seg, past_evidence):
                return item
    return None


ASKED_EVIDENCE = "ask_user_choice"


def asked_user_covered(on_screen: str, past_evidence: list[str] | None) -> bool:
    """A check that cites the question the agent asked the user (``on_screen`` names the ask_user_choice tool):
    true when the system recorded an answered question in this run. Asking is an action, never text on the
    final screen, so such a check was refused until the model gave up (run 538f1b51, 3 refusals)."""
    if ASKED_EVIDENCE not in str(on_screen or "").casefold():
        return False
    return any(str(e).startswith(ASKED_EVIDENCE) for e in past_evidence or ())


def recorded_pick_covered(on_screen: str, past_evidence: list[str] | None) -> bool:
    """``on_screen`` is, whole, a label the system recorded as tapped or ticked in this run (form picks the
    applier ticked included). A long form scrolls those rows off the final screen; refusing them made the
    model re-ask the user twice after 10/10 picks were applied (run 427a712e, L-172). Whole-label match
    only, so a fragment or a different value is still checked against the screen."""
    recorded = {
        _compact_alnum(_fold_text(str(e or ""))) for e in past_evidence or () if not str(e).startswith(ASKED_EVIDENCE)
    }
    # several picks in one entry ("Thạch Dừa, Bánh Flan, Kem Trứng Khè", run 9f01fb19): each must be recorded
    parts = [_compact_alnum(_fold_text(p)) for p in re.split(r"[,;]", on_screen or "")]
    parts = [p for p in parts if p]
    return bool(parts) and all(len(p) >= _EVIDENCE_MIN_CHARS and p in recorded for p in parts)


def covered_by_past_steps(text: str, past_evidence: list[str] | None) -> bool:
    """Every part of ``text`` that needs a visible value names a recorded past step (L-109)."""
    if not past_evidence:
        return False
    parts = [seg for seg in must_do_segments(text) if _requires_visible_evidence(seg)]
    return bool(parts) and all(segment_covered_by_evidence(seg, past_evidence) for seg in parts)


def _quoted_seen(item: str, seen_text_folds: Any) -> bool:
    """A quoted text of ``item`` (fixed parts only) was on a screen the system observed this run."""
    blob = "|".join(seen_text_folds)
    for x in _QUOTED_RE.findall(item or ""):
        parts = [_compact_alnum(_fold_text(p)) for p in _PLACEHOLDER_RE.split(x)]
        parts = [p for p in parts if len(p) >= 4]
        if parts and all(p in blob for p in parts):
            return True
    return False


def verify_completion_checks(
    checks_raw: Any,
    must_do: list[str],
    *,
    xml_list: str | None,
    state: Any = None,
    raw_obs: Any = None,
    typed_history: list[dict[str, Any]] | None = None,
    executor: Any = None,
    past_evidence: list[str] | None = None,
    seen_text_folds: Any = None,
) -> tuple[str, str] | None:
    """Validates ``report_task_status(checks=...)`` against MUST DO and visible state.

    Returns ``None`` when every check passes, or ``(kind, message)`` where ``kind``
    is ``'missing_schema'``, ``'control_unverified'``, ``'ungrounded'``, or ``'mismatch'``.
    """
    parsed = parse_completion_checks(checks_raw)
    if parsed is None:
        return (
            "missing_schema",
            "Completion refused: while USER RULES has MUST DO, report_task_status(status='completed') "
            "requires checks=[{wanted, on_screen, match}] covering the MUST DO items. Check the "
            "screen (including values and units), fill checks accurately, and report again.",
        )

    uncovered = _missing_concrete_must_do(must_do, parsed, past_evidence)
    if uncovered is not None:
        return (
            "missing_schema",
            f"Completion refused: your checks list omitted the concrete MUST DO item '{uncovered}'. "
            "Include a check entry with the exact on_screen text from the device and report again."
            + (
                " Its quoted text is on this page but off the screen: scroll to it, then copy what it shows."
                if seen_text_folds and _quoted_seen(uncovered, seen_text_folds)
                else ""
            ),
        )

    control_error = verify_control_goals(must_do, past_evidence, getattr(state, "indexed_elements", None))
    if control_error:
        return control_error

    src = _build_observation_sources(
        xml_list, state=state, raw_obs=raw_obs, typed_history=typed_history, executor=executor
    )
    by_index: dict[int, dict[str, Any]] = src["by_index"]
    for entry in parsed:
        wanted = entry["wanted"]
        on_screen = entry["on_screen"]
        if on_screen.strip().casefold() == "not_on_screen":
            # A past step ("Chọn Topping ly 1") is honestly not on the final screen.
            if _requires_visible_evidence(wanted) and not covered_by_past_steps(wanted, past_evidence):
                return (
                    "ungrounded",
                    f"Completion refused: for '{wanted}', you cannot use on_screen='not_on_screen' "
                    "because it requires a specific number or value. Scroll to inspect the value on "
                    "screen and copy the exact text shown (or complete it if missing).",
                )
            continue

        if asked_user_covered(on_screen, past_evidence):
            continue  # "asked the user with a card": a step the system recorded, not text on the screen
        verdict = control_state_verdict(on_screen, past_evidence, getattr(state, "indexed_elements", None))
        if verdict is not None:
            # a switch / checkbox state: the final screen decides, else the last state seen (L-232, L-233)
            if verdict[0]:
                continue
            return ("ungrounded", f"Completion refused: for '{wanted}', {verdict[1]}.")
        if entry.get("index") is None and recorded_pick_covered(on_screen, past_evidence):
            continue  # an option the system itself tapped / ticked earlier, scrolled off the final screen
        idx = entry.get("index")
        if idx is not None:
            target_el = by_index.get(idx)
            if target_el is None:
                return (
                    "ungrounded",
                    f"Completion refused: for '{wanted}', index={idx} does not exist on the current "
                    "screen. Copy the exact text visible on screen and put the element number in "
                    "the index field (not inside on_screen)."
                )
            el_text = str(target_el.get("text") or "")
            if target_el.get("is_ocr"):
                grounded = _ocr_line_matches(on_screen, el_text, min_ratio=0.88)
            else:
                el_folded = _fold_text(el_text)
                grounded = _text_in_haystack(on_screen, el_folded, _compact_alnum(el_folded))
                if not grounded and el_folded:
                    # Allow multi-node split XML text anchored at the cited index.
                    on_folded = _fold_text(on_screen)
                    grounded = (
                        _text_in_haystack(on_screen, src["strict_spaced"], src["strict_compact"])
                        and (el_folded in on_folded or _compact_alnum(el_folded) in _compact_alnum(on_folded))
                    )
            if not grounded:
                return (
                    "ungrounded",
                    f"Completion refused: for '{wanted}', you wrote on_screen='{on_screen}' at "
                    f"index={idx} ('{el_text}'), which does not match that element. Copy the exact "
                    "text visible on screen (do not alter digits or units) or pick the right index."
                )
            continue

        # No index cited: strict match against XML/typed first, then combined (with number guard) and tighter OCR lines.
        if _text_in_haystack(on_screen, src["strict_spaced"], src["strict_compact"]):
            continue
        if _significant_numbers_match(_fold_text(on_screen), src["combined_spaced"]) and _text_in_haystack(
            on_screen, src["combined_spaced"], src["combined_compact"]
        ):
            continue
        if any(_ocr_line_matches(on_screen, line, min_ratio=0.92) for line in src["ocr_lines"]):
            continue
        return (
            "ungrounded",
            f"Completion refused: for '{wanted}', you wrote on_screen='{on_screen}', which is "
            "not on the current screen or typed history. Copy the exact text visible on screen "
            "(put the element number in the index field, not inside on_screen; do not alter "
            "digits or units) or scroll to verify it first. A step that was asking the user is "
            "not screen text: write on_screen='ask_user_choice' for it.",
        )

    mismatches = [c for c in parsed if c["match"] == "no"]
    if mismatches:
        details = "; ".join(
            f"wanted '{c['wanted']}' vs on_screen '{c['on_screen']}'" for c in mismatches
        )
        return ("mismatch", details)

    return None
