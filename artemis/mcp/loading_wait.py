"""Do not hand a page that is still loading to the model (L-215).

Run 28e8879e step 13-14: after tapping a search suggestion the result page was only a skeleton (seven blank
grey bars, no text under the search box). Two frames 0.3 s apart were equal, so the settle wait called it
"stable", the model got the skeleton and swiped it. A placeholder page sits still while it loads: pixel
stability is not "loaded".

A loading page is recognised by layout, not by words or app:

- the body (under the top bar, above the bottom edge) carries at most one readable text element, and
- the SVG draws at least ``MIN_BARS`` placeholder bars there: passive blocks (no ``data-i``, no label) shaped
  like a text line or a thumbnail row, with no text inside.

A placeholder may also be too thin and pale to be drawn in the SVG, under a header that takes a third of the screen
(L-305): ``pale_bars`` then looks for it on the screenshot, only when hardly any text stands in the middle of the page.

The legacy check (body text only, after app launch / keys / long settles) keeps its single extra second.
A page with placeholder bars is observed again until it loads or ``LOADING_CAP_S`` has passed; when it still
loads, the model is told so with the time waited (soft handover: it decides to wait more or to act).
"""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
import re
import time
from typing import Any, Awaitable, Callable

from artemis.mcp.stale_field_guard import page_moved_share
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

BODY_TOP = 0.15  # of the screen height: under the top bar
BODY_BOTTOM = 0.95  # above the gesture bar
MIN_BARS = 3
LOADING_CAP_S = 8.0
REOBSERVE_SETTLE_MS = 800
POLL_INTERVAL_S = 0.5
CHANGED_SETTLE_MS = 300
LOADING_CHANGE_SHARE = 0.20
#: the first placeholder bar starts this high or higher: the whole page is loading, and the chips / tabs drawn
#: above it are page chrome; a bar lower down is a lazy-loading tail of a page that already shows its content
TOP_BAR_ZONE = 0.35
#: after an observation that still shows the skeleton (shimmer, partial paint), poll slower and stop at a cap
BACKOFF_POLL_S = 1.5
MAX_LOADING_OBSERVES = 3

#: pale bars must reach over this part of the screen: a page that loads only its end shows content here
PALE_FROM, PALE_TO = 0.45, 0.65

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
    """How many blank placeholder bars the SVG draws in the page body (see ``placeholder_bar_tops``)."""
    return len(placeholder_bar_tops(svg, width, height))


def placeholder_bar_tops(svg: str | None, width: int, height: int) -> list[float]:
    """Top edge of every blank placeholder bar the SVG draws in the page body.

    A bar: ``data-kind="block"`` without ``data-i`` or ``data-label`` (passive, unnamed), at least a fifth of
    the screen wide, between 1% and 12% of the screen high (a text line or a thumbnail row), in the body, and
    with no text drawn inside it."""
    if not svg or width <= 0 or height <= 0:
        return []
    texts: list[tuple[float, float]] = []
    for m in _TEXT_RE.finditer(svg):
        if not m.group(2).strip():
            continue
        x, y = _num(m.group(1), "x"), _num(m.group(1), "y")
        if x is not None and y is not None:
            texts.append((x, y))
    tops: list[float] = []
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
        tops.append(y)
    return tops


def body_text_count(elements: list[dict[str, Any]] | None, height: int, top: float | None = None) -> int:
    """Readable text elements whose centre lies under ``top`` (default: under the top bar)."""
    top = (height or 2400) * BODY_TOP if top is None else top
    return sum(
        1
        for el in elements or []
        if isinstance(el, dict) and str(el.get("text") or "").strip()
        and isinstance(el.get("center"), (list, tuple)) and len(el["center"]) >= 2 and el["center"][1] > top
    )


def pale_bars(shot: bytes | None) -> list[tuple[int, int]]:
    """``(top, bottom)`` in pixels of the blank bars on the picture that are a little darker than the page: grey, flat,
    with straight edges, at least a fifth of the screen wide and not a line across all of it."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(shot, np.uint8), cv2.IMREAD_COLOR) if shot else None
    if img is None:
        return []
    h, w = img.shape[:2]
    top = int(BODY_TOP * h)
    body = img[top:int(BODY_BOTTOM * h)].astype(np.int16)
    page = np.median(body.reshape(-1, 3)[::97], axis=0)
    darker = (page - body).min(axis=2)
    mask = ((darker >= 6) & ((page - body).max(axis=2) <= 40) & (np.ptp(body, axis=2) <= 6)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    return sorted((top + int(y), top + int(y + bh)) for x, y, bw, bh, area in stats[1:]
                  if 0.2 * w <= bw <= 0.95 * w and 0.005 * h <= bh <= 0.12 * h and area >= 0.95 * bw * bh)


def _pale_skeleton(obs: Any, height: int) -> bool:
    middle = [el for el in getattr(obs, "elements", None) or [] if isinstance(el, dict) and str(el.get("text") or "").strip()
              and isinstance(el.get("center"), (list, tuple)) and PALE_FROM * height <= el["center"][1] <= PALE_TO * height]
    if len(middle) > 1:
        return False
    bars = pale_bars(_obs_screenshot_bytes(obs))
    return len(bars) >= MIN_BARS and bars[0][0] <= PALE_FROM * height and bars[-1][1] >= PALE_TO * height


def looks_loading(obs: Any) -> bool:
    """A skeleton page: several blank placeholder bars and almost no text among them.

    When the first bar starts in the upper part of the screen (``TOP_BAR_ZONE``), only the text under it
    counts, so a filter chip row or tab strip drawn above the skeleton does not hide it. When the bars sit
    lower, every text under the top bar counts: a loaded page with a lazy-loading tail is not loading."""
    if getattr(obs, "ok", False) is not True:
        return False
    height = _int(getattr(obs, "height", 0))
    width = _int(getattr(obs, "width", 0))
    if height > 0 and _pale_skeleton(obs, height):
        return True
    svg = getattr(obs, "elements_text", None)
    if height <= 0 or width <= 0 or not isinstance(svg, str):
        return False
    tops = placeholder_bar_tops(svg, width, height)
    if len(tops) < MIN_BARS:
        return False
    first = min(tops)
    top = first if first <= TOP_BAR_ZONE * height else None
    return body_text_count(getattr(obs, "elements", None), height, top) <= 1


def _obs_screenshot_bytes(obs: Any) -> bytes | None:
    shot_path = getattr(obs, "screenshot_path", None)
    if not shot_path:
        return None
    try:
        return Path(shot_path).read_bytes()
    except (OSError, TypeError):
        return None


async def _poll_screenshot_bytes(session: Any) -> bytes | None:
    try:
        b64 = await session.screenshot_b64(timeout=2.0)
        if isinstance(b64, str) and b64:
            return base64.b64decode(b64)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.debug(f"Loading poll screenshot unavailable: {exc}")
    return None


async def wait_out_loading(
    session: Any,
    obs: Any,
    *,
    legacy_check: bool,
    observe_detail: list[dict[str, Any]],
    timings: Callable[[Any], dict[str, Any]],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[Any, str]:
    """Waits while a skeleton page loads. Uses cheap screenshot polling when available so heavy OCR/SVG
    observation only runs once the page pixels actually change (falls back to direct ``observe`` otherwise).
    Returns the newest observation and a note for the model ('' when loaded or never looked like loading)."""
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
    can_poll = hasattr(session, "screenshot_b64")
    baseline = _obs_screenshot_bytes(obs) if can_poll else None
    if can_poll and baseline is None:
        baseline = await _poll_screenshot_bytes(session)
    if can_poll and baseline is not None:
        polls = 0
        reobserves = 0
        interval = POLL_INTERVAL_S
        while reobserves < MAX_LOADING_OBSERVES:
            remaining = LOADING_CAP_S - (clock() - started)
            if remaining <= 0:
                break
            await sleep(min(interval, remaining))
            live = await _poll_screenshot_bytes(session)
            polls += 1
            share = page_moved_share(baseline, live) if live is not None else None
            if live is not None and share is not None and share < LOADING_CHANGE_SHARE:
                continue
            nxt = await session.observe(settle_ms=CHANGED_SETTLE_MS)
            reobserves += 1
            observe_detail.append({"why": "loading", "polls": polls, **timings(nxt)})
            if not getattr(nxt, "ok", False):
                break
            obs = nxt
            if not looks_loading(obs):
                logger.info(
                    f"Page finished loading after {polls} poll(s) and {reobserves} observe(s), "
                    f"{clock() - started:.1f} s."
                )
                return obs, ""
            baseline = _obs_screenshot_bytes(obs) or live or baseline
            interval = BACKOFF_POLL_S  # the pixels moved but the skeleton stayed: shimmer or a partial paint
        if reobserves == 0 and polls > 0:
            observe_detail.append({"why": "loading_poll", "polls": polls, "waited_s": round(clock() - started, 3)})
    else:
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
