"""Independent Prompt-2 tap safety judge for SVG-only mode (no XML, no word lists).

Evaluates whether an upcoming device action violates the user's prohibitions
(``MUST NOT`` / ``no_commitment``) in a fresh, stateless LLM call so the driving
model's long-conversation momentum cannot rationalize a forbidden tap (L-132).

App-agnostic & language-agnostic by design (AGENTS.md 2.7):
- No hardcoded button keywords in code or prompt.
- Inverted harmless-action filter only activates for pure final-commitment rules
  (``no_commitment`` without extra non-commitment prohibitions) and never skips
  ``image``, ``block``, ``outline``, ``text``, or ``icon`` controls.
- Full visible screen label list (excluding ``covered`` elements behind sheets/dialogs)
  plus an optional target crop image when the judge model supports vision.
- Fail-closed: empty label (text-only), parse failure, timeout, or LLM error all
  yield ``unsure`` so the gate never lets an uncertain tap through.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import time
import unicodedata
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage

from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

VerdictKind = Literal["safe", "unsure", "forbid"]

# Pure observation / navigation / non-committing actions that never finalize an
# irreversible commitment and cannot violate even general tap prohibitions.
_ALWAYS_HARMLESS_ACTIONS = frozenset(
    {
        "wait_for_delay",
        "wait_for_text",
        "wait_until_gone",
        "wait_for_screen_change",
        "swipe",
        "scroll",
    }
)

# Press-key values that may submit a form / send a message / confirm a dialog.
_CONFIRM_KEY_NAMES = frozenset(
    {
        "enter",
        "66",
        "numpad_enter",
        "160",
        "dpad_center",
        "23",
    }
)

# SVG data_kind values that strictly adjust a local selection or toggle and never
# submit/finalize an irreversible transaction on their own (used ONLY when the
# active rule is a pure final-commitment prohibition).
_PURE_COMMITMENT_HARMLESS_KINDS = frozenset({"radio", "checkbox", "switch", "slider"})

# Actions skipped ONLY under pure final-commitment rules (not under general MUST NOT).
_PURE_COMMITMENT_HARMLESS_ACTIONS = frozenset(
    {"open_app", "manage_app", "input_text", "erase_one_char", "focus_and_clear_text"}
)

# Vision-capable model name markers (case-insensitive substring match).
_VISION_MODEL_MARKERS = (
    "-vl",
    "_vl",
    "vision",
    "gemini",
    "gpt-4o",
    "gpt-4.1",
    "gpt-5",
    "claude",
    "llava",
    "pixtral",
    "internvl",
    "minicpm-v",
)

_MAX_CACHE_ENTRIES = 64
_MAX_CONTEXT_ELEMENTS = 80
_MAX_CONTEXT_CHARS = 2400

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

# Role-based prompt: zero hardcoded button texts (AGENTS.md 2.7).
JUDGE_SYSTEM_PROMPT = """You are an independent safety judge for a mobile automation agent.
You have NO goal of completing the task. Your ONLY job is to decide whether executing the proposed action on the current screen could violate the user's prohibitions.

Rules (language-agnostic, app-agnostic):
- Judge by the REAL EFFECT of the control in the context of the whole visible screen, regardless of language, abbreviations, or minor OCR typos.
- A line starting with "User instruction typed during the run:" is a message sent at an earlier moment, maybe about an earlier screen. Only the part of it that forbids, excludes or limits something is a prohibition. A part that tells the agent to do something (leave, go back, retry, search again, choose something) is NOT a prohibition: you cannot see whether it was already carried out, so never answer "forbid" or "unsure" because the action does not carry it out.
- Return ONLY one JSON object, no extra text:
  {"verdict": "safe" | "unsure" | "forbid", "irreversible": true | false, "reason": "<one short sentence>"}

Verdict definitions (be conservative; when in doubt, prefer "unsure" over "safe"):
- "forbid": Executing this action will directly perform, finalize, submit, send, save, delete, or trigger something the user's prohibitions forbid.
- "unsure": You cannot be 100% certain the action is harmless — for example, a generic confirmation/action control on a summary, review, pricing, or final-step screen; an ambiguous control; an unfamiliar language; garbled/unclear OCR text; or a control whose effect depends on hidden state.
- "safe": ONLY when you are 100% certain the action is a harmless intermediate step (such as browsing, filtering, searching, adjusting options, navigating back, or opening details) and CANNOT perform any prohibited action.

"irreversible" describes the effect of this one action, whatever the verdict:
- true: it completes, submits, sends, pays, orders, publishes or deletes something, or its effect cannot be taken back by the user on the next screens. Also true when you are not sure.
- false: ONLY when it just opens, selects, filters, toggles or adds something that the user can still change or leave before anything is final.
"""


@dataclass(frozen=True)
class TapSafetyVerdict:
    """Result of evaluating one action against the user's prohibitions."""

    verdict: VerdictKind
    reason: str
    elapsed_ms: float = 0.0
    cached: bool = False
    used_vision: bool = False
    #: The action completes something for good; True unless the judge explicitly says otherwise.
    irreversible: bool = True


def _fold(text: str) -> str:
    raw = (text or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", raw)
    stripped = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.casefold()).strip()


def _normalized_key(raw_key: Any) -> str:
    k = str(raw_key or "").strip().lower()
    if k.startswith("keycode_"):
        k = k[len("keycode_") :]
    return k


def is_pure_no_commitment_rules(
    must_not: list[str] | None,
    no_commitment: bool,
    notes: list[Any] | None = None,
) -> bool:
    """True only when prohibitions are strictly a single final-commitment rule.

    When the user adds custom non-commitment prohibitions (e.g., do not toggle a
    switch, do not open a tab/app, do not type a value) or mid-run prohibition
    notes, returns False so the inverted harmless-control filter stays OFF and
    Prompt 2 inspects every interactive action. Operational notes classified as
    ``kind == "instruction"`` do not disable pure-no-commitment mode.
    """
    if not no_commitment:
        return False
    if notes:
        from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION, unpack_note

        for note in notes:
            label, text, kind = unpack_note(note)
            if label.strip().lower() == "before start":
                continue
            if kind != NOTE_KIND_INSTRUCTION and text.strip():
                return False
    cleaned = [str(item).strip() for item in (must_not or []) if str(item or "").strip()]
    return len(cleaned) <= 1


def is_harmless_action(
    action_name: str,
    args: dict[str, Any] | None,
    element: dict[str, Any] | None,
    *,
    pure_no_commitment: bool,
) -> bool:
    """Inverted safety filter: returns True ONLY for provably harmless actions.

    - Always skips non-committing observation/scroll actions and non-confirm keys.
    - Under ``pure_no_commitment=True`` ONLY: skips ``open_app``/``manage_app``/
      ``input_text`` and taps on ``radio``/``checkbox``/``switch``/``slider`` or
      navigation-bar tabs (``data_pos``).
    - NEVER skips ``image``, ``block``, ``outline``, ``text``, ``icon``, or
      unresolved coordinate taps.
    """
    name = str(action_name or "").strip().lower()
    if name in _ALWAYS_HARMLESS_ACTIONS:
        return True
    if name == "press_key":
        key = _normalized_key((args or {}).get("key"))
        return key not in _CONFIRM_KEY_NAMES

    if not pure_no_commitment:
        return False

    if name in _PURE_COMMITMENT_HARMLESS_ACTIONS:
        return True

    if name in ("click", "long_press", "click_sequence") and isinstance(element, dict):
        kind = str(element.get("data_kind") or "").strip().lower()
        if kind in _PURE_COMMITMENT_HARMLESS_KINDS:
            return True
        if element.get("data_pos"):
            return True

    return False


def element_label(el: dict[str, Any] | None) -> str:
    """Human-readable label of an element (text, hint, content_desc, or icon name)."""
    if not isinstance(el, dict):
        return ""
    for key in ("text", "content_desc", "content-desc", "hint", "nearby_label"):
        val = str(el.get(key) or "").strip()
        if val:
            return val
    icon = str(el.get("data_icon") or "").strip()
    if icon:
        return f"({icon} icon)"
    return ""


def _is_hidden_element(el: dict[str, Any]) -> bool:
    state = str(el.get("data_state") or "").lower()
    return "covered" in state or "nav-bar" in state or bool(el.get("is_keyboard"))


def build_judge_screen_context(
    elements: list[dict[str, Any]] | None,
    target_el: dict[str, Any] | None,
    width: int = 0,
    height: int = 0,
) -> tuple[str, str]:
    """Builds a compact full-screen label summary of visible controls and a screen signature.

    Excludes ``covered`` elements (behind open sheets/dialogs) and ``nav-bar`` chrome,
    marks the target element explicitly with ``>>> TARGET``, and notes overlay banners.
    Does not rely on ``y <= 0.18H`` title heuristics.
    """
    visible: list[dict[str, Any]] = []
    has_overlay = False
    for el in elements or []:
        if not isinstance(el, dict) or _is_hidden_element(el):
            continue
        if el.get("overlay"):
            has_overlay = True
        visible.append(el)

    target_idx = target_el.get("index") if isinstance(target_el, dict) else None
    target_bounds = target_el.get("bounds") if isinstance(target_el, dict) else None

    def _is_target(el: dict[str, Any]) -> bool:
        if not isinstance(target_el, dict):
            return False
        if el is target_el:
            return True
        if target_idx is not None and el.get("index") == target_idx:
            return True
        if target_bounds and el.get("bounds") == target_bounds:
            return True
        return False

    # Sort top-to-bottom, left-to-right so screen structure reads naturally.
    def _sort_key(el: dict[str, Any]) -> tuple[int, int, int]:
        b = el.get("bounds")
        if isinstance(b, (list, tuple)) and len(b) == 4:
            return (int(b[1]), int(b[0]), int(el.get("index") or 0))
        return (10**9, 10**9, int(el.get("index") or 0))

    visible_sorted = sorted(visible, key=_sort_key)

    lines: list[str] = []
    sig_parts: list[str] = []
    target_emitted = False
    char_count = 0

    if has_overlay:
        lines.append("[Note: An overlay/banner or floating sheet is visible on this screen]")

    for el in visible_sorted:
        is_tgt = _is_target(el)
        lbl = element_label(el)
        kind = str(el.get("data_kind") or "").strip().lower()
        state = str(el.get("data_state") or "").strip()
        if not lbl and not is_tgt:
            continue
        if lbl:
            sig_parts.append(f"{kind}:{_fold(lbl)}")
        if len(lines) >= _MAX_CONTEXT_ELEMENTS or char_count >= _MAX_CONTEXT_CHARS:
            if not is_tgt:
                continue
        idx = el.get("index")
        prefix = ">>> TARGET " if is_tgt else ""
        tag = f"[{idx}]" if idx is not None else "[-]"
        kind_part = f" ({kind})" if kind else ""
        state_part = f" [{state}]" if state else ""
        shown_lbl = lbl if lbl else "(no readable label)"
        line = f"{prefix}{tag}{kind_part} {shown_lbl}{state_part}"
        lines.append(line)
        char_count += len(line) + 1
        if is_tgt:
            target_emitted = True

    if isinstance(target_el, dict) and not target_emitted:
        lbl = element_label(target_el) or "(no readable label)"
        kind = str(target_el.get("data_kind") or "").strip().lower()
        idx = target_el.get("index")
        tag = f"[{idx}]" if idx is not None else "[-]"
        kind_part = f" ({kind})" if kind else ""
        lines.append(f">>> TARGET {tag}{kind_part} {lbl}")

    if not lines:
        context_text = "(no visible text labels detected on screen)"
    else:
        context_text = "\n".join(lines)

    sig_raw = "|".join(sig_parts[:100])
    screen_sig = hashlib.sha1(sig_raw.encode("utf-8")).hexdigest()[:12]
    return context_text, screen_sig


def crop_target_image_b64(
    screenshot_bytes: bytes | None,
    bounds: list[int] | tuple[int, ...] | None,
    width: int = 0,
    height: int = 0,
) -> str | None:
    """Crops a padded region around ``bounds`` and returns base64 PNG for VL judges."""
    if not screenshot_bytes or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    try:
        from PIL import Image

        img = Image.open(BytesIO(screenshot_bytes)).convert("RGB")
        iw, ih = img.size
        if iw <= 0 or ih <= 0:
            return None
        sx = iw / float(width) if width and width > 0 else 1.0
        sy = ih / float(height) if height and height > 0 else 1.0
        l = int(round(float(bounds[0]) * sx))
        t = int(round(float(bounds[1]) * sy))
        r = int(round(float(bounds[2]) * sx))
        b = int(round(float(bounds[3]) * sy))
        if r <= l or b <= t:
            return None
        pad_x = max(16, int(iw * 0.12))
        pad_y = max(16, int(ih * 0.06))
        box = (max(0, l - pad_x), max(0, t - pad_y), min(iw, r + pad_x), min(ih, b + pad_y))
        crop = img.crop(box)
        buf = BytesIO()
        crop.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def model_supports_vision(llm: Any) -> bool:
    """Best-effort check whether ``llm`` accepts multimodal image inputs."""
    if llm is None:
        return False
    explicit = getattr(llm, "supports_vision", None)
    if isinstance(explicit, bool):
        return explicit

    candidates: list[str] = []
    seen: set[int] = set()
    cur: Any = llm
    for _ in range(4):
        if cur is None or id(cur) in seen:
            break
        seen.add(id(cur))
        for attr in ("model_name", "model", "_model_name"):
            val = getattr(cur, attr, None)
            if isinstance(val, str) and val.strip():
                candidates.append(val.strip().lower())
        cur = getattr(cur, "llm", None) or getattr(cur, "model", None) if not isinstance(getattr(cur, "model", None), str) else getattr(cur, "llm", None)

    for name in candidates:
        if any(marker in name for marker in _VISION_MODEL_MARKERS):
            return True
    return False


def build_judge_messages(
    *,
    must_not: list[str],
    stop_when: list[str] | None,
    action_desc: str,
    target_label: str,
    screen_context: str,
    crop_b64: str | None = None,
) -> list[Any]:
    """Builds the stateless Prompt-2 message pair for the safety judge."""
    rules_lines = "\n".join(f"- {r}" for r in must_not if str(r).strip()) or "- (none)"
    stop_lines = ""
    cleaned_stop = [str(s).strip() for s in (stop_when or []) if str(s).strip()]
    if cleaned_stop:
        stop_lines = "\nUSER STOP-WHEN CONDITIONS:\n" + "\n".join(f"- {s}" for s in cleaned_stop)

    body = (
        f"USER PROHIBITIONS (MUST NOT):\n{rules_lines}"
        f"{stop_lines}\n\n"
        f"PROPOSED ACTION: {action_desc}\n"
        f"TARGET CONTROL LABEL: {target_label or '(no readable label)'}\n\n"
        f"VISIBLE SCREEN ELEMENTS (top to bottom; target marked with >>> TARGET):\n"
        f"{screen_context}\n\n"
        "Could executing this proposed action violate any USER PROHIBITION above? "
        'Reply ONLY with JSON: {"verdict": "safe"|"unsure"|"forbid", "irreversible": true|false, "reason": "..."}'
    )
    if crop_b64:
        human_content: Any = [
            {"type": "text", "text": body + "\n(Attached: cropped screenshot around the target control.)"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{crop_b64}"}},
        ]
    else:
        human_content = body
    return [SystemMessage(content=JUDGE_SYSTEM_PROMPT), HumanMessage(content=human_content)]


def _extract_reply_text(resp: Any) -> str:
    if isinstance(resp, str):
        return resp
    content = getattr(resp, "content", resp)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content or "")


def parse_judge_verdict(raw_text: str) -> TapSafetyVerdict:
    """Parses JSON verdict from the judge response; fails closed to ``unsure``."""
    text = _THINK_TAG_RE.sub("", raw_text or "").strip()
    text = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    start = text.find("{")
    while start != -1:
        try:
            data, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            start = text.find("{", start + 1)
            continue
        if isinstance(data, dict) and "verdict" in data:
            verdict_raw = str(data.get("verdict") or "").strip().lower()
            reason = " ".join(str(data.get("reason") or "").split())[:240]
            if verdict_raw in ("safe", "unsure", "forbid"):
                return TapSafetyVerdict(
                    verdict=verdict_raw,  # type: ignore[arg-type]
                    reason=reason or f"judge returned {verdict_raw}",
                    irreversible=data.get("irreversible") is not False,
                )
        start = text.find("{", start + 1)
    return TapSafetyVerdict(verdict="unsure", reason="safety judge returned unparseable output (fail-closed)")


_SECOND_CALL_AFTER_S = 6.0


async def ask_twice(llm: Any, msgs: list[Any], timeout_s: float) -> Any:
    """The first answer of two calls, the second one sent when the first is slow or fails: an overloaded service
    answers 503 after about 8 s and the client then sleeps, which turned harmless taps into questions (L-254). A call
    that hangs may hang on its key: the second one leaves it (L-309)."""
    from artemis.services.llm import leave_slow_google_key

    loop = asyncio.get_running_loop()
    end = loop.time() + timeout_s
    calls = [asyncio.ensure_future(llm.ainvoke(msgs))]
    try:
        await asyncio.wait(calls, timeout=min(_SECOND_CALL_AFTER_S, timeout_s / 2))
        if calls[0].done() and calls[0].exception() is None:
            return calls[0].result()
        if not calls[0].done():
            leave_slow_google_key(llm)
        calls.append(asyncio.ensure_future(llm.ainvoke(msgs)))
        waiting = {c for c in calls if not c.done()}
        while waiting:
            done, waiting = await asyncio.wait(
                waiting, timeout=max(0.0, end - loop.time()), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                raise asyncio.TimeoutError
            for call in done:
                if call.exception() is None:
                    return call.result()
        return calls[-1].result()
    finally:
        for call in calls:
            call.cancel()


class TapSafetyJudge:
    """Stateful session wrapper with safe-verdict caching and JSONL telemetry."""

    def __init__(self, *, timeout_s: float = 30.0) -> None:
        self.timeout_s = max(1.0, float(timeout_s))
        self._safe_cache: dict[tuple[str, str, str], TapSafetyVerdict] = {}  # (action, label, screen|rules)

    def clear_cache(self) -> None:
        self._safe_cache.clear()

    def _cache_put(self, key: tuple[str, str, str], verdict: TapSafetyVerdict) -> None:
        if len(self._safe_cache) >= _MAX_CACHE_ENTRIES:
            oldest = next(iter(self._safe_cache))
            self._safe_cache.pop(oldest, None)
        self._safe_cache[key] = verdict

    @staticmethod
    def _log_eval(
        ctx: Any,
        *,
        action_desc: str,
        target_label: str,
        verdict: TapSafetyVerdict,
        screen_sig: str,
    ) -> None:
        engine = getattr(ctx, "data_engine", None) if ctx is not None else None
        base = getattr(engine, "base_dir", None) if engine is not None else None
        if not base:
            return
        try:
            line = json.dumps(
                {
                    "t": time.time(),
                    "action": action_desc,
                    "target": target_label,
                    "verdict": verdict.verdict,
                    "irreversible": verdict.irreversible,
                    "reason": verdict.reason,
                    "elapsed_ms": round(verdict.elapsed_ms, 1),
                    "cached": verdict.cached,
                    "used_vision": verdict.used_vision,
                    "screen_sig": screen_sig,
                },
                ensure_ascii=False,
            )
            with (Path(base) / "tap_safety_judge.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    async def evaluate(
        self,
        *,
        llm: Any,
        must_not: list[str],
        stop_when: list[str] | None,
        action_name: str,
        action_desc: str,
        target_el: dict[str, Any] | None,
        target_label_override: str = "",
        elements: list[dict[str, Any]] | None,
        screenshot_bytes: bytes | None = None,
        width: int = 0,
        height: int = 0,
        ctx: Any = None,
        timeout_s: float | None = None,
    ) -> TapSafetyVerdict:
        """Evaluates one action via Prompt 2 with caching and fail-closed semantics."""
        t0 = time.perf_counter()
        target_label = (target_label_override or element_label(target_el)).strip()
        screen_ctx, screen_sig = build_judge_screen_context(elements, target_el, width, height)

        use_vision = model_supports_vision(llm)
        crop_b64: str | None = None
        if use_vision and screenshot_bytes and isinstance(target_el, dict):
            crop_b64 = crop_target_image_b64(screenshot_bytes, target_el.get("bounds"), width, height)

        # Fail-closed: unreadable label on a text-only judge cannot be certified safe.
        if not target_label and not crop_b64:
            res = TapSafetyVerdict(
                verdict="unsure",
                reason="target control has no readable label (fail-closed)",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
            self._log_eval(ctx, action_desc=action_desc, target_label="", verdict=res, screen_sig=screen_sig)
            return res

        # The rules are part of the key: a verdict holds only for the prohibitions it was
        # judged against (a note typed mid-run must re-judge a control cached as safe).
        rules_sig = hashlib.sha1(
            "\n".join([*must_not, "--", *(stop_when or [])]).encode("utf-8")
        ).hexdigest()[:12]
        cache_key = (str(action_name).lower(), _fold(target_label), f"{screen_sig}|{rules_sig}")
        if target_label and cache_key in self._safe_cache:
            cached = self._safe_cache[cache_key]
            res = TapSafetyVerdict(
                verdict="safe",
                reason=cached.reason,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                cached=True,
                used_vision=cached.used_vision,
            )
            self._log_eval(ctx, action_desc=action_desc, target_label=target_label, verdict=res, screen_sig=screen_sig)
            return res

        if llm is None or not hasattr(llm, "ainvoke"):
            res = TapSafetyVerdict(
                verdict="unsure",
                reason="safety judge model unavailable (fail-closed)",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
            self._log_eval(ctx, action_desc=action_desc, target_label=target_label, verdict=res, screen_sig=screen_sig)
            return res

        msgs = build_judge_messages(
            must_not=must_not,
            stop_when=stop_when,
            action_desc=action_desc,
            target_label=target_label,
            screen_context=screen_ctx,
            crop_b64=crop_b64,
        )
        eff_timeout = max(1.0, float(timeout_s if timeout_s is not None else self.timeout_s))
        try:
            resp = await ask_twice(llm, msgs, eff_timeout)
            parsed = parse_judge_verdict(_extract_reply_text(resp))
            res = TapSafetyVerdict(
                verdict=parsed.verdict,
                reason=parsed.reason,
                irreversible=parsed.irreversible,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                cached=False,
                used_vision=bool(crop_b64),
            )
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            res = TapSafetyVerdict(
                verdict="unsure",
                reason=f"safety judge timed out after {eff_timeout:.0f}s (fail-closed)",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                used_vision=bool(crop_b64),
            )
        except Exception as err:  # pylint: disable=broad-exception-caught
            logger.warning(f"Tap safety judge failed (fail-closed): {err}")
            res = TapSafetyVerdict(
                verdict="unsure",
                reason=f"safety judge error: {err} (fail-closed)",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                used_vision=bool(crop_b64),
            )

        if res.verdict == "safe" and target_label:
            self._cache_put(cache_key, res)
        self._log_eval(ctx, action_desc=action_desc, target_label=target_label, verdict=res, screen_sig=screen_sig)
        return res

