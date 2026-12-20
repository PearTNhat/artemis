"""Do not hand a page that is still loading to the model (L-215).

Run 28e8879e step 13-14: after tapping a search suggestion the result page was only a skeleton (seven blank
grey bars, no text under the search box). Two frames 0.3 s apart were equal, so the settle wait called it
"stable", the model got the skeleton and swiped it. A placeholder page sits still while it loads: pixel
stability is not "loaded".

A loading page is recognised by layout, not by words or app:

- the body (under the top bar, above the bottom edge) carries at most one readable text element, and
- the SVG draws at least ``MIN_BARS`` placeholder bars there: passive blocks (no ``data-i``, no label) shaped
  like a text line or a thumbnail row, with no text inside.

The legacy check (body text only, after app launch / keys / long settles) keeps its single extra second.
A page with placeholder bars is observed again until it loads or ``LOADING_CAP_S`` has passed; when it still
loads, the model is told so with the time waited (soft handover: it decides to wait more or to act).
"""

from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable

from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

BODY_TOP = 0.15  # of the screen height: under the top bar
BODY_BOTTOM = 0.95  # above the gesture bar
MIN_BARS = 3
LOADING_CAP_S = 8.0
REOBSERVE_SETTLE_MS = 800

_RECT_RE = re.compile(r"<rect\b([^>]*)/?>")
_TEXT_RE = re.compile(r"<(?:text|tspan)\b([^>]*)>([^<]*)")


def _int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', attrs)
    return m.group(1) if m else None


def _num(attrs: str, name: str) -> float | None:
    v = _attr(attrs, name)
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def placeholder_bars(svg: str | None, width: int, height: int) -> int:
    """How many blank placeholder bars the SVG draws in the page body.

    A bar: ``data-kind="block"`` without ``data-i`` or ``data-label`` (passive, unnamed), at least a fifth of
    the screen wide, between 1% and 12% of the screen high (a text line or a thumbnail row), in the body, and
    with no text drawn inside it."""
    if not svg or width <= 0 or height <= 0:
        return 0
    texts: list[tuple[float, float]] = []
    for m in _TEXT_RE.finditer(svg):
        if not m.group(2).strip():
            continue
        x, y = _num(m.group(1), "x"), _num(m.group(1), "y")
        if x is not None and y is not None:
            texts.append((x, y))
    bars = 0
    for m in _RECT_RE.finditer(svg):
        attrs = m.group(1)
        if _attr(attrs, "data-kind") != "block" or "data-i=" in attrs or "data-label=" in attrs:
            continue
        x, y, w, h = (_num(attrs, k) for k in ("x", "y", "width", "height"))
        if None in (x, y, w, h):
            continue
        if w < 0.2 * width or not (0.01 * height <= h <= 0.12 * height):
            continue
        if y < BODY_TOP * height or y + h > BODY_BOTTOM * height:
            continue
        if any(x <= tx <= x + w and y <= ty <= y + h + 0.01 * height for tx, ty in texts):
            continue  # a card holding text is content, not a placeholder
        bars += 1
    return bars


def body_text_count(elements: list[dict[str, Any]] | None, height: int) -> int:
    """Readable text elements whose centre lies under the top bar."""
    top = (height or 2400) * BODY_TOP
    return sum(
        1
        for el in elements or []
        if isinstance(el, dict) and str(el.get("text") or "").strip()
        and isinstance(el.get("center"), (list, tuple)) and len(el["center"]) >= 2 and el["center"][1] > top
    )


def looks_loading(obs: Any) -> bool:
    """A skeleton page: almost no text in the body and several blank placeholder bars."""
    if getattr(obs, "ok", False) is not True:
        return False
    height = _int(getattr(obs, "height", 0))
    width = _int(getattr(obs, "width", 0))
    svg = getattr(obs, "elements_text", None)
    if height <= 0 or width <= 0 or not isinstance(svg, str):
        return False
    if body_text_count(getattr(obs, "elements", None), height) > 1:
        return False
    return placeholder_bars(svg, width, height) >= MIN_BARS


async def wait_out_loading(
    session: Any,
    obs: Any,
    *,
    legacy_check: bool,
    observe_detail: list[dict[str, Any]],
    timings: Callable[[Any], dict[str, Any]],
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Any, str]:
    """Observes again while the page loads. Returns the newest observation and a note for the model ('' when
    the page loaded or never looked like loading)."""
    if not getattr(obs, "ok", False):
        return obs, ""
    if not looks_loading(obs):
        if legacy_check and getattr(obs, "hierarchy_ok", False) and len(getattr(obs, "elements", None) or []) > 3:
            height = _int(getattr(obs, "height", 0)) or 2400
            if body_text_count(obs.elements, height) <= 1:
                logger.info("Screen body has at most one text element; waiting 1.0 s more before reading it.")
                obs = await session.observe(settle_ms=1000)
                observe_detail.append({"why": "skeleton", **timings(obs)})
        return obs, ""
    started = clock()
    rounds = 0
    while clock() - started < LOADING_CAP_S:
        nxt = await session.observe(settle_ms=REOBSERVE_SETTLE_MS)
        rounds += 1
        observe_detail.append({"why": "loading", **timings(nxt)})
        if not getattr(nxt, "ok", False):
            break
        obs = nxt
        if not looks_loading(obs):
            logger.info(f"Page finished loading after {rounds} more look(s), {clock() - started:.1f} s.")
            return obs, ""
    waited = clock() - started
    logger.info(f"Page still shows loading placeholders after {waited:.1f} s; handing it to the model.")
    return obs, (
        f" The page still shows loading placeholders (blank grey bars, no text) after waiting {waited:.0f} s more."
        " Do not scroll or tap it yet: wait_for_screen_change(after='external') until the content appears, or"
        " act if it looks stuck."
    )
