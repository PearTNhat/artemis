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

"""No text the user never gave (L-186).

Run 0f43110f: the delivery form asked for building details and a hint for the driver. The model typed "Giao đến
sảnh chung cư, gọi điện khi đến nơi." on its own, and the shop would have read it as the user's words; the form
even had a switch to leave the box out. Text typed into a field must come from the user: the request, a message
typed during the run, an answer on a card, or text already on the screen (a code or address shown there), but
not the hint inside a box: "VD: Tòa A, tầng 3" is the app's example (device run 96cf7bf6).

Matching by words settles most cases without a model. The rest ("hai ly" typed as "2", a date in another format)
goes to one short question: was this given by the user, or made up? A made-up text is never typed; the model is
told to ask the user on a card that holds the text box.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from artemis.agents.flash.form_extras import is_text_box
from artemis.agents.flash.scroll_anchor import _bounds
from artemis.agents.flash.user_rules import unpack_note
from artemis.mcp.tap_safety_judge import _extract_reply_text
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TIMEOUT_S = 15.0
_MIN_WORD_SHARE = 0.8

SOURCE_PROMPT = """A phone agent wants to type a text into a field for its user. Decide whether the user gave this text.

- true: the text is in the user's words, or says the same thing in another form (a number written in digits, a date or phone number formatted differently, a search query made from the user's words, a shorter or translated form).
- false: the text adds facts, wishes or instructions the user never gave (a note, an address detail, a name, a message the agent made up).

Return ONLY one JSON object: {"from_user": true|false, "reason": "<one short sentence>"}"""


def _fold(text: str) -> str:
    from artemis.mcp.action_executor import _fold as fold

    return fold(str(text or "")).strip()


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^\w]+", _fold(text)) if w]


def text_in_sources(text: str, sources: list[str]) -> bool:
    """The text, or nearly all its words, is in what the user wrote or the screen shows."""
    compact = re.sub(r"\W+", "", _fold(text))
    if not compact:
        return True
    blob = " ".join(_fold(s) for s in sources)
    if compact in re.sub(r"\W+", "", blob):
        return True
    words = _words(text)
    have = set(re.split(r"[^\w]+", blob))
    return bool(words) and sum(w in have for w in words) >= _MIN_WORD_SHARE * len(words)


def _is_box(el: dict) -> bool:
    return is_text_box(el) or bool(el.get("is_hint") or el.get("hint"))


def screen_texts(elements: Any) -> list[str]:
    """Text shown on the screen, without the text boxes: a box's hint, also drawn as a text inside the box,
    is an example the app shows ("VD: Tòa A, tầng 3"), not the user's value (device test address_skip, 18/12)."""
    els = [e for e in elements or [] if isinstance(e, dict)]
    boxes = [b for b in (_bounds(e) for e in els if _is_box(e)) if b]

    def inside(el: dict) -> bool:
        b = _bounds(el)
        if not b:
            return False
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return any(x1 <= cx <= x2 and y1 <= cy <= y2 for x1, y1, x2, y2 in boxes)

    return [str(e.get("text") or "") for e in els if not _is_box(e) and not inside(e)]


def user_requests(goal: str) -> list[str]:
    """The user's own requests in the goal. The chat context added to it also holds the agent's outcome and
    steps of earlier tasks: text the agent typed there is not the user's."""
    from artemis.workflow.targets import split_goal_and_chat_context

    head, ctx = split_goal_and_chat_context(goal, strip=False)
    out = [head]
    if ctx:
        for line in ctx.splitlines():
            line = line.strip()
            if line.startswith("Previous request:"):
                out.append(line.split(":", 1)[1])
            elif line.startswith("- ") and "Earlier requests" in ctx.split(line, 1)[0].rsplit("Previous request", 1)[0]:
                out.append(line[2:])
    return [s for s in out if s.strip()]


def typing_field(args: dict, elements: Any) -> tuple[str | None, dict | None]:
    """``(key, box)`` of the text box ``input_text`` writes into: its ``target``, else the focused box. The key is
    the box's name, with its rank among boxes of that name, so it survives the keyboard renumbering the screen.
    ``(None, box)`` for a box with no name."""
    from artemis.utils.screen_diff import flatten_hierarchy

    els = [e for e in flatten_hierarchy(elements) if isinstance(e, dict)]
    raw = args.get("target")
    box = None
    if not isinstance(raw, bool) and isinstance(raw, (int, str)) and str(raw).strip().isdigit():
        box = next((e for e in els if e.get("index") == int(str(raw).strip())), None)
    if box is None and raw is None:
        box = next((e for e in els if is_text_box(e) and (
            e.get("focused") is True or "focused" in str(e.get("data_state") or "").split())), None)
    if box is None:
        return None, None
    name = _fold(str(box.get("text") or ""))
    if not name:
        return None, box
    twins = sorted((e for e in els if is_text_box(e) and _fold(str(e.get("text") or "")) == name),
                   key=lambda e: (_bounds(e) or (0, 0, 0, 0))[1])
    rank = next((i for i, e in enumerate(twins) if e is box), 0)
    return f"{name}#{rank}", box


def box_names(box: dict | None, elements: Any) -> list[str]:
    """What a text box is called: its own name (often its grey example) and the label line right above it."""
    from artemis.utils.screen_diff import flatten_hierarchy

    if not isinstance(box, dict):
        return []
    names = [str(box.get("text") or "")]
    bb = _bounds(box)
    if bb:
        els = [e for e in flatten_hierarchy(elements) if isinstance(e, dict)]
        unit = max(1.0, max((b[2] for e in els if (b := _bounds(e))), default=1080) / 360.0)
        above = [
            (bb[1] - b[3], str(e.get("text") or "")) for e in els
            if e is not box and not is_text_box(e) and (b := _bounds(e)) and str(e.get("text") or "").strip()
            and -4 * unit <= bb[1] - b[3] <= 40 * unit and min(b[2], bb[2]) > max(b[0], bb[0])
        ]
        if above:
            names.append(min(above)[1])
    return [n for n in names if n.strip()]


def left_empty_match(box: dict | None, elements: Any, left_empty: list[str]) -> str | None:
    """The box the user left empty on the card that this box is, matched by name (L-237)."""
    def same(a: str, b: str) -> bool:
        a, b = _fold(a).rstrip(" *"), _fold(b).rstrip(" *")
        return bool(a and b) and (a == b or (min(len(a), len(b)) >= 8 and (a in b or b in a)))

    names = box_names(box, elements)
    return next((left for left in left_empty if any(same(left, n) for n in names)), None)


def parse_from_user(raw: str) -> bool | None:
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return None
    value = data.get("from_user") if isinstance(data, dict) else None
    return value if isinstance(value, bool) else None


class TypedSourceGuardMixin:
    """Refuses ``input_text`` whose text the user never gave."""

    def _remember_user_text(self, *texts: Any) -> None:
        given = getattr(self, "_user_given_texts", None)
        if not isinstance(given, list):
            given = self._user_given_texts = []
        given.extend(str(t) for t in texts if str(t or "").strip())

    def _user_words(self) -> list[str]:
        rules = getattr(self, "user_rules", None)
        notes = [unpack_note(n)[1] for n in getattr(rules, "notes", None) or []]
        return [*user_requests(str(getattr(self, "goal", "") or "")), *notes,
                *(getattr(self, "_user_given_texts", None) or [])]

    def _waiting_texts_for(self, box: dict | None, elements: Any) -> list[str]:
        """Card texts not typed before their form was left: good for a box of the name they were given for, or for a
        box whose name cannot be read (L-244)."""
        unnamed = not box_names(box, elements)
        return [text for names, text in getattr(self, "_waiting_card_texts", None) or []
                if unnamed or left_empty_match(box, elements, names)]

    def _users_text_on_screen(self, box: dict | None, described: str, elements: Any) -> tuple[str, str] | None:
        """``(box name, text)`` when the aimed box shows what the user wrote for it. A filled box is read as named by
        its text ("abc 3/255"), so the model's own words for the box count too (L-259)."""
        from artemis.agents.flash.form_box_text import boxes_holding

        note = getattr(self, "_card_note_offer", None) or {}
        given = [(str(note.get("title") or ""), str(note.get("given") or "")),
                 *(getattr(self, "_card_field_values", None) or {}).items()]
        for label, text in given:
            shown = boxes_holding(text, elements) if text else []
            if any(e is box for e in shown) or (shown and left_empty_match({"text": described}, [], [label])):
                return label, text
        return None

    def _typing_policy(self):
        from artemis.agents.flash.guard_policy import GuardPolicy

        policy = getattr(self, "_guard_policy", None)
        if policy is None:
            policy = self._guard_policy = GuardPolicy()
        return policy

    async def _unsourced_text(self, name: str, args: dict, state: Any, index_elements: Any = None) -> str | None:
        if name != "input_text" or not isinstance(args, dict):
            return None
        text = str(args.get("text") or "").strip()
        if not text:
            return None
        els = index_elements if index_elements is not None else getattr(state, "indexed_elements", None)
        field, box = typing_field(args, els)
        policy = self._typing_policy()
        said = self._user_words() + self._waiting_texts_for(box, els)
        # once the user answered a form card with its text boxes, screen text is no source: an option label the
        # user picked ("Gặp mặt ở sảnh") is a tap, not text for another box (device run ffacd29d, L-198)
        screen = [] if getattr(self, "_form_fields_answered", False) else screen_texts(
            getattr(state, "indexed_elements", None))
        if text_in_sources(text, said + screen):
            return None
        held = self._users_text_on_screen(box, str(args.get("target_description") or ""), els)
        if held:
            self._last_guard_event = {"guard": "unsourced_text", "text": text[:120], "field": field, "held": held[1][:120]}
            return (f"Typing not sent: the user never gave '{text}', and '{held[0]}' already holds the user's text "
                    f"'{held[1]}'. That box is done: type nothing into it and go on with the form's next step.")
        # a field already refused needs no judge for the model's next made-up text (L-236)
        if not policy.typing_refused(field):
            checked = getattr(self, "_typed_source_verdicts", None)
            if not isinstance(checked, dict):
                checked = self._typed_source_verdicts = {}
            key = _fold(text)
            if key not in checked:
                checked[key] = await self._ask_from_user(text, said)
            if checked[key]:
                return None
        left_empty = list(getattr(self, "_fields_left_empty", None) or [])
        left = left_empty_match(box, els, left_empty)
        decision = policy.decide_typing(field)
        self._last_guard_event = {"guard": "unsourced_text", "text": text[:120], "field": field, "policy": decision}
        if decision == "ask_user":
            # a box left empty on purpose that the model still types into: the user decides once, so the model
            # is not refused over and over when the app gives no readable error (L-237)
            asked, given = await self._ask_unsourced_box(text, box, state, left_empty=left is not None)
            if given:
                policy.clear_typing(field)
            if asked:
                return asked
        where = str(args.get("target_description") or "this box")
        if left is not None:
            # device run 5e9c05a2: after the user left the box empty (and turned on its "not applicable" switch),
            # the model typed the box's example text twice more, was told to ask again, and gave up (L-198)
            head = (f"Typing not sent: the user never gave '{text}'. On the card they just answered, the user left "
                    f"'{left}' empty: do not type into it (its grey text is only an example).")
            if "error" in str((box or {}).get("data_state") or "").split():
                return (f"{head} The app now marks it as needed: only the user can give its text. Ask them with "
                        "ask_user_choice kind='form_options', this box in text_fields; type nothing of your own.")
            return f"{head} Go on with the next step of the form."
        if not getattr(self, "user_choice_enabled", False):
            return (
                f"Typing not sent: the user never gave '{text}' for {where}. Do not invent it; if the form cannot "
                "go on without it, stop and report which value the user must give."
            )
        return (
            f"Typing not sent: the user never gave '{text}' for {where}. Never make up text for the user. Ask the "
            "user with ask_user_choice kind='form_options': put this box in text_fields, and any switch or tick box of the form "
            "(such as one that leaves the box out) as an option, together with the form's option groups the user "
            "has not chosen yet."
        )

    async def _ask_unsourced_box(
        self, text: str, box: dict | None, state: Any, *, left_empty: bool = False
    ) -> tuple[str | None, str]:
        """The model made up text for this box twice: the user is asked for it on a one-box card (L-236).
        ``(None, "")`` when no card can be shown: the plain refusal stands."""
        label = str((box or {}).get("text") or "").strip()
        if not label or not getattr(self, "user_choice_enabled", False) or not hasattr(self, "_ask_for_box"):
            return None, ""
        if _fold(label) in (getattr(self, "_asked_box_labels", None) or set()):
            return (f"Typing not sent: the user never gave '{text}'. The user was already asked for '{label}' and "
                    "gave no text for it: type nothing into it."), ""
        from artemis.agents.flash.form_error_ask import matches_note

        note = getattr(self, "_card_note_offer", None)
        self._form_error_handover = True
        out, given = await self._ask_for_box(
            label, note if matches_note(label, note) else None, state, "unsourced",
            reason=("Bạn đã để trống ô này nhưng AI vẫn định điền. Ghi nội dung nếu cần, hoặc chọn giữ nguyên."
                    if left_empty else "AI định tự điền ô này nhưng bạn chưa cho nội dung."),
            lead=f"Typing not sent: the user never gave '{text}' for '{label}'.",
            may_skip=True,
        )
        return out.strip(), given

    async def _ask_from_user(self, text: str, sources: list[str]) -> bool:
        """The short question; ``False`` when it cannot be asked: the user is asked instead of a guess."""
        llm = self._resolve_safety_judge_llm() if hasattr(self, "_resolve_safety_judge_llm") else None
        if llm is None:
            return False
        said = "\n".join(f"- {s[:600]}" for s in sources if s.strip())[:2500]
        body = f"WHAT THE USER WROTE:\n{said}\n\nTEXT THE AGENT WANTS TO TYPE:\n{text}"
        try:
            reply = await asyncio.wait_for(
                llm.ainvoke([SystemMessage(content=SOURCE_PROMPT), HumanMessage(content=body)]), _TIMEOUT_S
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Typed text source question failed: {exc}")
            return False
        return parse_from_user(_extract_reply_text(reply)) is True
