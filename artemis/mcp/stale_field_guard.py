"""Right before a tap or typing: is the target still where the model saw it? (L-179, L-181)

Run bb54c25d: the page was only a skeleton when the model looked; the content loaded while it was thinking and
a promo banner took the place of the search box. The tap opened the promo and the result still said "Typed".

One check for ``click``, ``long_press`` and ``input_text``, pixels only, inside the target's box, as the last thing
before the device call. Two strengths:

- ordinary step: a failed screenshot lets it through, and it is refused at most once in a row for a spot, so a
  control drawn over a video can still be used;
- step the safety judge had to rule on (``judged``): judging takes seconds, so the target is compared again with the
  frame that was judged. A failed screenshot or a target that keeps changing is always refused.

A refused step returns the new screen. It is not a forbidden step: ``commitment_blocked`` stays off.

Page swipes (L-215, run 28e8879e): a swipe has no target box, so ``ensure_page_unmoved`` compares the page body
with the frame the model saw, band by band. When most bands that hold content changed (the page finished
loading, the user scrolled it, another screen opened) the swipe is not sent and the new screen goes back. A
carousel or a toast changes a few bands only (measured on 14 fixture screens: carousel <= 0.32 of the content
bands, scroll / skeleton-to-page / page jump >= 0.62).
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from artemis.mcp.commitment_gate import CommitmentBlockError, JudgedTarget, TargetMovedError, robust_parse_bounds
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

SAME_SPOT = 15  # of 1000
JUST_CHECKED_S = 0.5  # a cached verdict: the frame that was judged is still the live one


async def ensure_target_in_place(
    executor: Any,
    session: Any,
    raw_name: str,
    point: Any,
    target: Any,
    state: Any,
    index_elements: list[dict[str, Any]] | None,
    judged: list[JudgedTarget] | None = None,
    *,
    ordinary: bool = True,
) -> None:
    """Raises ``TargetMovedError`` when the target is gone from its place. ``ordinary=False``: judged steps only."""
    width, height = executor._screen_size()
    whole_box = raw_name == "input_text"
    if judged:
        for item in judged:
            if time.monotonic() - item.at >= JUST_CHECKED_S:
                await executor._verify_live_target_unchanged(
                    session, item.bounds, item.point, width, height, baseline=item.frame, whole_box=whole_box
                )
        return
    last, executor._moved_target_refused = getattr(executor, "_moved_target_refused", None), None
    if not ordinary or not point or not isinstance(getattr(executor, "pre_screenshot_bytes", None), (bytes, bytearray)):
        return
    if last and all(abs(a - b) <= SAME_SPOT for a, b in zip(last, point)):
        return
    index = target if isinstance(target, int) and not isinstance(target, bool) else None
    seen = executor._index_elements(state, index_elements)
    el = executor._resolve_element_for_point(seen, point, width, height, target_index=index)
    bounds = robust_parse_bounds(el.get("bounds")) if isinstance(el, dict) else None
    try:
        await executor._verify_live_target_unchanged(session, bounds, point, width, height, whole_box=whole_box)
    except TargetMovedError:
        executor._moved_target_refused = list(point)
        raise
    except CommitmentBlockError as e:
        logger.debug(f"Target check before {raw_name} skipped: {e}")  # cannot compare: act as before


PAGE_BANDS = 24
PAGE_MOVED_SHARE = 0.5
_BAND_BLANK_STD = 6.0
_BAND_PIXEL_DIFF = 22
_BAND_CHANGED_SHARE = 0.04


class PageMovedError(TargetMovedError):
    """The page changed under a swipe the model had planned on the old frame (L-215)."""

    def __init__(self, share: float) -> None:
        CommitmentBlockError.__init__(
            self,
            "Not sent: the page changed after you looked at it (it finished loading, was scrolled, or another "
            f"screen opened; {share:.0%} of it is different). Nothing was swiped. The current screen follows: read "
            "it first, the content you wanted may already be there.",
            hard=False,
        )


def page_moved_share(pre: bytes | None, live: bytes | None, *, bands: int = PAGE_BANDS) -> float | None:
    """Share of the page body's content bands (under the top bar, above the gesture bar) that changed.

    Bands blank in both frames are left out. ``None`` when a frame cannot be read."""
    if not pre or not live:
        return None
    try:
        import io

        import numpy as np
        from PIL import Image

        a_im = Image.open(io.BytesIO(pre)).convert("L")
        b_im = Image.open(io.BytesIO(live)).convert("L")
        size = (max(1, a_im.width // 4), max(1, a_im.height // 4))
        a = np.asarray(a_im.resize(size), dtype=np.int16)
        b = np.asarray(b_im.resize(size), dtype=np.int16)
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.debug(f"Page compare unavailable: {err}")
        return None
    h = a.shape[0]
    edges = np.linspace(int(h * 0.12), int(h * 0.93), bands + 1).astype(int)
    content = changed = 0
    for y0, y1 in zip(edges[:-1], edges[1:]):
        if y1 <= y0:
            continue
        ba, bb = a[y0:y1], b[y0:y1]
        if ba.std() < _BAND_BLANK_STD and bb.std() < _BAND_BLANK_STD and abs(ba.mean() - bb.mean()) < _BAND_BLANK_STD:
            continue
        content += 1
        if (np.abs(ba - bb) > _BAND_PIXEL_DIFF).mean() > _BAND_CHANGED_SHARE:
            changed += 1
    return changed / content if content else 0.0


async def ensure_page_unmoved(executor: Any, session: Any, raw_name: str, args: dict[str, Any]) -> None:
    """Raises ``PageMovedError`` when a page swipe was planned on a frame the page no longer shows.

    Only plain page swipes of the model: not a swipe on a slider / list target, not the system's own probe or
    applier swipes. Refused at most once in a row, so a page that never stops moving (video) can be swiped."""
    if getattr(executor, "applier_tap", False) or getattr(getattr(executor, "ctx", None), "_form_probe_swipe_override", None):
        return
    refused_before, executor._page_moved_refused = getattr(executor, "_page_moved_refused", False), False
    if raw_name != "swipe" or args.get("target") is not None or args.get("target_text") or args.get("to_percent"):
        return
    if getattr(executor, "_acted_unobserved", False):
        return  # an earlier step of this burst changed the page on purpose and nobody looked since
    pre = getattr(executor, "pre_screenshot_bytes", None)
    if refused_before or not isinstance(pre, (bytes, bytearray)):
        return
    try:
        live = await executor._capture_live_bytes(session)
    except CommitmentBlockError as e:
        logger.debug(f"Page check before swipe skipped: {e}")
        return
    share = page_moved_share(bytes(pre), live)
    if share is None or share < PAGE_MOVED_SHARE:
        return
    logger.info(f"Page changed before the swipe ({share:.0%} of content bands): swipe not sent.")
    executor._page_moved_refused = True
    raise PageMovedError(share)


async def observe_after_move(executor: Any, session: Any, state: Any) -> tuple[Any, bytes | None]:
    """The screen as it is now, handed to ``state`` and the executor like any observation."""
    logger.info("The target moved before the action: nothing sent, the screen is observed again.")
    obs = await session.observe(settle_ms=600)
    if getattr(obs, "ok", False):
        from artemis.mcp.loading_wait import wait_out_loading

        obs, _ = await wait_out_loading(
            session,
            obs,
            legacy_check=False,
            observe_detail=[],
            timings=lambda _o: {},
        )
    shot = None
    if getattr(obs, "ok", False) and getattr(obs, "screenshot_path", None):
        try:
            shot = Path(obs.screenshot_path).read_bytes()
        except (OSError, TypeError):
            shot = None
    if getattr(obs, "ok", False) and getattr(obs, "hierarchy_ok", False):
        if state is not None:
            state.indexed_points = [e["center"] for e in obs.elements]
            state.indexed_elements = obs.elements
            state.screen_scrollable = obs.scrollable
            if getattr(obs, "screenshot_path", None):
                state.latest_screenshot = obs.screenshot_path
        executor.record_observation(obs.elements, shot)
    return obs, shot
