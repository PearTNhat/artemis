"""Did the rows of a form stay where they were read? Compared by the drawing of their names (L-276).

A tick can make the page jump by whole rows: the tick boxes line up again, only the names tell the rows apart.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.svg_choice import _box, _kind, _same_row, _text

_SMALL_W = 320  # compared at this width: a shift of a pixel or two and image noise do not count
_SAME_NAME = 0.8  # on 293 recorded taps: a name that stayed 0.99 or more, a row that moved 0.50 or less
_MIN_EDGE = 2.0  # spread of the edges below which there is no writing to compare

Box = tuple[int, int, int, int]


def name_area(control: dict[str, Any], controls: list[dict[str, Any]], elements: Any, width: int) -> Box:
    """Where the name of a control's row is drawn: beside the tick box up to the price or the next control."""
    b = control["box"]
    if control["type"] == "chip":
        return b
    label = control.get("label_el")
    if label is not None and (lb := _box(label)):
        return lb
    pad = (b[3] - b[1]) // 4
    others = [c["box"] for c in controls if c is not control and _same_row(b, c["box"])]
    others += [
        eb for e in elements or []
        if isinstance(e, dict) and _kind(e) == "text" and _text(e) != control["label"]
        and (eb := _box(e)) and _same_row(b, eb)
    ]
    if (b[0] + b[2]) / 2 < width / 2:
        right = min((o[0] for o in others if o[0] >= b[2]), default=width)
        return b[2] + pad, b[1] - pad, right - pad, b[3] + pad
    left = max((o[2] for o in others if o[2] <= b[0]), default=0)
    return left + pad, b[1] - pad, b[0] - pad, b[3] + pad


def _edges(image: Any, screen_w: int) -> Any:
    import numpy as np

    small = image.convert("L").resize((_SMALL_W, max(1, round(image.height * _SMALL_W / image.width))))
    a = np.asarray(small, dtype=np.float32)
    out = np.zeros_like(a)
    out[:, :-1] += np.abs(np.diff(a, axis=1))
    out[:-1, :] += np.abs(np.diff(a, axis=0))
    return out


def _likeness(before: Any, after: Any, old: Box, new: Box, scale: float) -> float | None:
    """Correlation of the edges in two areas; ``None`` when neither holds any writing."""

    def cut(img: Any, box: Box) -> Any:
        l, t = max(0, round(box[0] * scale)), max(0, round(box[1] * scale))
        w, h = round((old[2] - old[0]) * scale), round((old[3] - old[1]) * scale)
        return img[t : t + h, l : l + w]

    a, b = cut(before, old), cut(after, new)
    if a.shape != b.shape or min(a.shape, default=0) < 4:
        return None
    sa, sb = float(a.std()), float(b.std())
    if sa < _MIN_EDGE:
        return None
    if sb < _MIN_EDGE / 2:
        return 0.0
    return float(((a - a.mean()) * (b - b.mean())).mean() / (sa * sb))


class RowNames:
    """The names of ``rows`` (the boxes of their controls) on the picture a screen was read from, to compare with
    later pictures of it. Only options of the form: a rule such as "Pick 1" turns into "Done" by itself."""

    def __init__(self, picture: Any, rows: list[Box], controls: list[dict[str, Any]], elements: Any, width: int) -> None:
        self._width, self._size = width, picture.size
        self._edges = _edges(picture, width)
        self._areas = [(c["box"], name_area(c, controls, elements, width)) for c in controls if c["box"] in rows]

    def _same(self, later: Any, area: Box, dy: float = 0) -> bool | None:
        moved = (area[0], round(area[1] + dy), area[2], round(area[3] + dy))
        like = _likeness(self._edges, later, area, moved, _SMALL_W / self._width)
        return None if like is None else like >= _SAME_NAME

    def compare(self, picture: Any, box: Box, dy: float = 0) -> tuple[bool, bool]:
        """``(this row's name is at its place + dy, every other row is where it was)``. A row whose name could not
        be compared is not known to be there."""
        if picture.size != self._size:
            return False, False
        later = _edges(picture, self._width)
        own = next((a for b, a in self._areas if b == box), None)
        here = own is not None and self._same(later, own, dy) is True
        return here, all(self._same(later, a) is not False for b, a in self._areas if b != box)
