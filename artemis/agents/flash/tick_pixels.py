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

"""Tick evidence from pixels for controls that expose no checked state (L-111).

Many apps draw a radio / checkbox as an image inside a row button: the
accessibility tree has no ``checked`` and no node appears after the tap. The
general signal is visual: the control area beside the unmoved label fills up
(an empty ring becomes a filled dot or a coloured box). No text is read.

Measured on trace 6f8514ba (Grab, 1280x2772), share of drawn pixels in the
control area: radio row button 0.076 -> 0.206, band left of the label 0.091 ->
0.244, an untapped row 0.063 -> 0.063; a square on the ring alone went 0.15 ->
0.40 (radio) and 0.17 -> 0.46 (checkboxes). Trace fc368f9b (two-line label,
taller row button): 0.046 -> 0.125, missed by the first threshold 0.08; on 28
frames of that run, rows whose text did not move changed by at most 0.051
without a tick and at least 0.079 with one.
"""

from typing import Any

from artemis.agents.flash.dimmed_options import load_screenshot

_INK_DELTA = 40  # grey levels from the area's background that count as drawn
_FILL_GAIN = 0.06  # the drawn share must grow by at least this much ...
_FILL_RATIO = 1.6  # ... and by this factor, to count as a new tick
_MAX_CONTROL_W = 0.15  # a control element is at most this share of the screen width
_FALLBACK_REACH = 3.5  # label heights left of the label searched when no control element


def fill_share(image: Any, box: tuple[int, int, int, int]) -> float | None:
    """Share of pixels in ``box`` (image pixels) that differ from the background around it.

    The background is the median grey of the frame of the box widened by a
    quarter on each side: inside a tight box a filled control covers most
    pixels, so the box's own median would be the fill colour.
    """
    import numpy as np

    left, top, right, bottom = box
    left, top = max(0, left), max(0, top)
    right, bottom = min(image.width, right), min(image.height, bottom)
    if right - left < 6 or bottom - top < 6:
        return None
    pad_x, pad_y = max(3, (right - left) // 4), max(3, (bottom - top) // 4)
    ol, ot = max(0, left - pad_x), max(0, top - pad_y)
    orr, ob = min(image.width, right + pad_x), min(image.height, bottom + pad_y)
    outer = np.asarray(image.crop((ol, ot, orr, ob)).convert("RGB"), dtype=np.int32)
    og = (outer[..., 0] * 299 + outer[..., 1] * 587 + outer[..., 2] * 114) // 1000
    frame = np.concatenate([og[:2].ravel(), og[-2:].ravel(), og[:, :2].ravel(), og[:, -2:].ravel()])
    bg = float(np.median(frame))
    grey = og[top - ot : bottom - ot, left - ol : right - ol]
    return float((np.abs(grey - bg) > _INK_DELTA).mean())


def control_boxes(
    label_box: tuple[int, int, int, int],
    row_boxes: list[tuple[int, int, int, int]],
    screen_w: int,
) -> list[tuple[int, int, int, int]]:
    """Where the control of a row may be drawn, in screen coordinates.

    A narrow untexted element of the row (a button holding the drawn control),
    else a band left of the label: twice the label height tall, reaching
    ``_FALLBACK_REACH`` label heights to the left (Grab leaves 1.7 label
    heights between ring and text). Right of the label is not used: that is
    where prices sit, and prices change too.
    """
    out = [
        b
        for b in row_boxes
        if (b[2] - b[0]) <= screen_w * _MAX_CONTROL_W and b[2] <= label_box[0] + screen_w * 0.02
    ]
    if out:
        return out
    h = max(4, label_box[3] - label_box[1])
    cy = (label_box[1] + label_box[3]) // 2
    right = label_box[0] - max(2, h // 4)
    left = max(0, label_box[0] - int(h * _FALLBACK_REACH))
    return [(left, cy - h, right, cy + h)] if right - left >= h else []


def tick_change(
    pre_shot: Any,
    post_shot: Any,
    boxes: list[tuple[int, int, int, int]],
    screen_w: int,
    *,
    pre_boxes: list[tuple[int, int, int, int]] | None = None,
) -> str | None:
    """``"filled"`` / ``"cleared"`` when a control area clearly filled / emptied; never raises.

    ``boxes`` are where the control sits after the action, ``pre_boxes`` (same
    order, default ``boxes``) where it sat before. Screen coordinates; the
    screenshots may be scaled.
    """
    try:
        pre = pre_shot if hasattr(pre_shot, "crop") else load_screenshot(pre_shot)
        post = post_shot if hasattr(post_shot, "crop") else load_screenshot(post_shot)
        if pre is None or post is None or pre.size != post.size or not boxes:
            return None
        scale = pre.width / max(1, screen_w)
        olds = pre_boxes if pre_boxes and len(pre_boxes) == len(boxes) else boxes
        for b, ob in zip(boxes, olds):
            sb = tuple(round(v * scale) for v in b)
            so = tuple(round(v * scale) for v in ob)
            a, z = fill_share(pre, so), fill_share(post, sb)  # type: ignore[arg-type]
            if a is None or z is None:
                continue
            if z - a >= _FILL_GAIN and z >= a * _FILL_RATIO:
                return "filled"
            if a - z >= _FILL_GAIN and a >= z * _FILL_RATIO:
                return "cleared"
    except Exception:
        return None
    return None
