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

"""Dimmed (unavailable) form options, found from the screenshot alone (L-107).

Apps draw a sold-out / disabled option with greyed text and often keep
``enabled=true`` on every node, so the accessibility tree says nothing. The
only general signal is visual: the label's ink is much fainter than the ink of
the other labels in the same group. No text is read or matched (AGENTS §2.7).

Measure per label box: background = median grey level; ink = pixels that
differ from the background by more than ``_INK_DELTA``; contrast = 90th
percentile of that difference over the ink pixels (the darkest strokes, so
anti-aliased edges and line count do not matter). Measured on trace 6f8514ba:
normal labels 234-236 (one or two lines), the sold-out row 173.
"""

import io
from pathlib import Path
import statistics
from typing import Any

from artemis.agents.flash.user_choice import (
    UNAVAILABLE_NOTE,
    _clean_label,
    _element_box,
    normalize_choice_label,
)
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_INK_DELTA = 40  # grey levels from the background that count as drawn text
_MIN_INK_FRACTION = 0.01  # a box with less ink holds no readable label
_MAX_INK_CHROMA = 40  # coloured text (brand colour, links) is not "grey"
_BG_TOLERANCE = 6  # a row whose background differs sits under a bar or a banner
_MIN_MEASURED = 3  # labels needed in a group for a meaningful median
_DIM_RATIO = 0.85  # contrast at most this share of the group median ...
_DIM_GAP = 30  # ... and at least this many grey levels below it


def load_screenshot(source: Any) -> Any:
    """A PIL RGB image from a path or raw bytes; ``None`` when unreadable."""
    if source is None:
        return None
    try:
        from PIL import Image

        if isinstance(source, (bytes, bytearray)):
            return Image.open(io.BytesIO(bytes(source))).convert("RGB")
        if isinstance(source, (str, Path)) and str(source) and Path(source).is_file():
            with Image.open(source) as img:
                return img.convert("RGB")
    except Exception as exc:
        logger.debug(f"Dimmed-option check: screenshot unreadable: {exc}")
    return None


def label_ink(image: Any, box: tuple[int, int, int, int], scale: float = 1.0) -> dict[str, float] | None:
    """Background level, ink contrast and ink colourfulness inside ``box``.

    ``None`` when the box is off the image or holds too little ink to judge.
    """
    import numpy as np

    left, top, right, bottom = (round(v * scale) for v in box)
    left, top = max(0, left), max(0, top)
    right, bottom = min(image.width, right), min(image.height, bottom)
    if right - left < 4 or bottom - top < 4:
        return None
    rgb = np.asarray(image.crop((left, top, right, bottom)), dtype=np.int32)
    grey = (rgb[..., 0] * 299 + rgb[..., 1] * 587 + rgb[..., 2] * 114) // 1000
    bg = float(np.median(grey))
    diff = np.abs(grey - bg)
    ink_mask = diff > _INK_DELTA
    ink_n = int(ink_mask.sum())
    if ink_n < max(8, grey.size * _MIN_INK_FRACTION):
        return None
    ink_rgb = rgb[ink_mask]
    chroma = float(np.median(ink_rgb.max(axis=1) - ink_rgb.min(axis=1)))
    return {"bg": bg, "contrast": float(np.percentile(diff[ink_mask], 90)), "chroma": chroma}


def _label_elements_in_span(
    elements: list[dict[str, Any]], label: str, top: int, bottom: int
) -> list[dict[str, Any]]:
    out = []
    for el in elements:
        if not isinstance(el, dict) or el.get("is_hint") or el.get("is_keyboard"):
            continue
        box = _element_box(el)
        if box is None or not (top <= box[1] < bottom):
            continue
        if _clean_label(el.get("text")) == label:
            out.append(el)
    return out


def _group_spans(elements: list[dict[str, Any]], groups: list[dict[str, Any]], screen_h: int) -> list[tuple[int, int]]:
    """Vertical span of each group: from its header down to the next header."""
    tops: list[int] = []
    prev = 0
    for g in groups:
        title = normalize_choice_label(str(g.get("title") or ""))
        top = prev
        if title:
            # Same folding as the header finder: a required header "Topping *"
            # becomes the title "Topping" (user_choice._find_header_and_rule).
            hdr = [
                b[1]
                for e in elements
                if isinstance(e, dict)
                and normalize_choice_label(_clean_label(e.get("text")).rstrip(" *")) == title
                for b in [_element_box(e)]
                if b is not None and b[1] >= prev
            ]
            if hdr:
                top = min(hdr)
        tops.append(top)
        prev = top
    return [(t, tops[i + 1] if i + 1 < len(tops) else screen_h + 1) for i, t in enumerate(tops)]


def find_dimmed_options(
    elements: list[dict[str, Any]] | None,
    groups: list[dict[str, Any]] | None,
    image: Any,
    *,
    width: int | None = None,
    height: int | None = None,
) -> list[tuple[str, str]]:
    """``(group title, option label)`` pairs whose label is drawn much fainter than its group.

    ``groups`` is the output of ``extract_form_groups`` for the same screen and
    ``image`` its screenshot (PIL image, path or bytes). Rows marked
    ``under_bar``, rows on a different background (covered by a pinned bar or
    a banner), coloured labels and options already ticked are never judged.
    """
    if not elements or not groups:
        return []
    img = image if hasattr(image, "crop") else load_screenshot(image)
    if img is None:
        return []
    boxes = [b for b in (_element_box(e) for e in elements) if b is not None]
    screen_w = (width or 0) or (max(b[2] for b in boxes) if boxes else img.width)
    screen_h = (height or 0) or (max(b[3] for b in boxes) if boxes else img.height)
    scale = img.width / max(1, screen_w)

    all_measured: list[tuple[str, str, dict[str, float]]] = []
    for g, (span_top, span_bottom) in zip(groups, _group_spans(elements, groups, screen_h)):
        title = str(g.get("title") or "").strip()
        for opt in g.get("options") or []:
            label = str(opt.get("label") or "").strip()
            if not label or "already selected" in str(opt.get("detail") or ""):
                continue
            els = _label_elements_in_span(elements, label, span_top, span_bottom)
            if len(els) != 1 or els[0].get("under_bar"):
                continue  # ambiguous or covered: never guess
            ink = label_ink(img, _element_box(els[0]), scale)  # type: ignore[arg-type]
            if ink is not None and ink["chroma"] <= _MAX_INK_CHROMA:
                all_measured.append((title, label, ink))
    if len(all_measured) < _MIN_MEASURED:
        return []
    med_bg = statistics.median(m["bg"] for _, _, m in all_measured)
    same_bg = [item for item in all_measured if abs(item[2]["bg"] - med_bg) <= _BG_TOLERANCE]
    if len(same_bg) < _MIN_MEASURED:
        return []
    ordered = sorted(same_bg, key=lambda item: item[2]["contrast"])
    gaps = [ordered[i + 1][2]["contrast"] - ordered[i][2]["contrast"] for i in range(len(ordered) - 1)]
    split = max(range(len(gaps)), key=gaps.__getitem__)
    if gaps[split] < _DIM_GAP:
        return []
    hi_med = statistics.median(item[2]["contrast"] for item in ordered[split + 1:])
    dimmed: list[tuple[str, str]] = []
    for title, lab, m in ordered[:split + 1]:
        if m["contrast"] <= hi_med * _DIM_RATIO and hi_med - m["contrast"] >= _DIM_GAP:
            dimmed.append((title, lab))
    return dimmed


def mark_unavailable(groups: list[dict[str, Any]], dimmed: list[tuple[str, str]]) -> int:
    """Flag the ``dimmed`` options of ``groups`` in place; returns how many were flagged."""
    keys = {(normalize_choice_label(t), normalize_choice_label(lab)) for t, lab in dimmed}
    n = 0
    for g in groups:
        nt = normalize_choice_label(str(g.get("title") or ""))
        for opt in g.get("options") or []:
            if (nt, normalize_choice_label(str(opt.get("label") or ""))) in keys and not opt.get("unavailable"):
                opt["unavailable"] = True
                n += 1
    return n


def apply_unavailable_to_options(options: list[dict[str, Any]], dimmed: list[tuple[str, str]]) -> int:
    """Flag card options (flat ``ask_user_choice`` list) matching ``dimmed`` pairs.

    A pair with a group title matches only an option of that group; options the
    model gave without a group match on the label alone.
    """
    keys = {(normalize_choice_label(t), normalize_choice_label(lab)) for t, lab in dimmed}
    labels = {k[1] for k in keys}
    n = 0
    for opt in options:
        if not isinstance(opt, dict) or "kind" in opt or opt.get("unavailable"):
            continue
        nl = normalize_choice_label(str(opt.get("label") or ""))
        ng = normalize_choice_label(str(opt.get("group") or ""))
        if (ng, nl) in keys or (not ng and nl in labels):
            set_unavailable(opt)
            n += 1
    return n


def set_unavailable(opt: dict[str, Any]) -> None:
    """Flag one card option as not selectable and add the note the user reads."""
    opt["unavailable"] = True
    detail = str(opt.get("detail") or "").strip()
    if UNAVAILABLE_NOTE not in detail:
        opt["detail"] = f"{detail}, {UNAVAILABLE_NOTE}" if detail else UNAVAILABLE_NOTE


def unavailable_option_ids(pending: dict[str, Any]) -> set[str]:
    return {
        str(o.get("id"))
        for o in (pending.get("options") or [])
        if isinstance(o, dict) and "kind" not in o and o.get("unavailable")
    }


def flag_dimmed_options(
    elements: list[dict[str, Any]] | None,
    groups: list[dict[str, Any]] | None,
    screenshot: Any,
    *,
    width: int | None = None,
    height: int | None = None,
) -> list[tuple[str, str]]:
    """Find dimmed options on one screen and flag them in ``groups``; never raises.

    The check is an extra: an unreadable screenshot or any error leaves the
    groups unflagged, exactly as before the check existed.
    """
    try:
        dimmed = find_dimmed_options(elements, groups, screenshot, width=width, height=height)
    except Exception as exc:
        logger.debug(f"Dimmed-option check skipped: {exc}")
        return []
    if dimmed and groups:
        mark_unavailable(groups, dimmed)
    return dimmed


def screenshot_of(res: Any, state: Any = None) -> Any:
    """The freshest screenshot of an executor result (bytes, then path), else the state's."""
    raw = getattr(res, "screenshot_bytes", None) if res is not None else None
    if isinstance(raw, (bytes, bytearray)) and raw:
        return bytes(raw)
    path = getattr(res, "screenshot_path", None) if res is not None else None
    if path:
        return path
    return getattr(state, "latest_screenshot", None) if state is not None else None
