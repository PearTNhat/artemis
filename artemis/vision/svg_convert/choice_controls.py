"""Radio / checkbox: their label line(s) and the disabled (greyed out) state, from the screenshot only.

A radio or checkbox always comes with a text label beside it. The label is the text right of the box (or left of
it, "label ....... o") whose lines overlap the box vertically; a long name wraps to two lines whose middle is not
the box's middle (Grab "Trà Sữa Trân Châu Hoàng Kim / L": the first line sits above the radio's centre, the price
"+1.000" on the box's row was taken as its label, run 62a3f568).

A disabled option (sold out, "Unavailable") is drawn greyed: its label ink is much fainter than the labels of the
other options in the same column, or of low contrast on its own (all options greyed). Nothing is read or matched
from the text (AGENTS 2.7): only the ink contrast measured by ``text_colors``.
"""

from __future__ import annotations

import statistics

_CONTROLS = ("radio", "checkbox")
DISABLED_ABS = 3.0    # WCAG contrast of the label ink: below this the label is greyed out on its own
DISABLED_REL = 0.55   # ... or below this share of the median of the other labels in the same column


def _rel_contrast(t) -> float:
    from .img_to_svg import _bgr, contrast_ratio  # late import: this module is loaded by img_to_svg itself
    ink = getattr(t, "ink_contrast", None)  # measured on the image by measure_label_ink (preferred)
    if ink is not None:
        return ink
    if not t.color or not t.bg:
        return 21.0
    return contrast_ratio(_bgr(t.color), _bgr(t.bg))


def measure_label_ink(img, outlines: list, texts: list) -> None:
    """Sets ``t.ink_contrast`` on every line beside a radio/checkbox: the contrast of its DARKEST strokes (5th
    percentile of the distance to the background) against the background. The OCR line colour is an average
    that anti-aliasing pulls toward the background on short words ("Tắc ép" read #4e4e4e on white while the
    greyed-out rows read #5a5a5a), so it cannot separate black from grey; the stroke cores can."""
    import numpy as np
    from .img_to_svg import _bgr, contrast_ratio
    ctrls = [o for o in outlines if o.kind in _CONTROLS]
    H, W = img.shape[:2]
    for t in texts:
        if not t.bg or not any(lo <= t.cy <= hi and t.box[0] >= o.box[0] for o in ctrls
                               for lo, hi in [(o.box[1] - 1.5 * o.h, o.box[3] + 1.5 * o.h)]):
            continue
        x1, y1, x2, y2 = (max(0, int(t.box[0])), max(0, int(t.box[1])), min(W, int(t.box[2])), min(H, int(t.box[3])))
        if x2 - x1 < 3 or y2 - y1 < 3:
            continue
        px = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
        bg = np.array(_bgr(t.bg), np.float32)
        dist = np.abs(px - bg).sum(1)
        ink = px[dist >= np.percentile(dist, 95)].mean(0)
        t.ink_contrast = contrast_ratio(tuple(int(v) for v in ink), tuple(int(v) for v in bg))


def _line_parts(texts: list) -> list:
    """OCR may merge the labels of two stacked options into one paragraph ("Size M" + "Size L", Spectre, 15/12):
    the upper option then took both lines and the lower one, left with no label, was turned back into an icon.
    Labels are matched line by line; the per-line pieces are cached on the paragraph so every caller (ink
    measure, labelling, disabled marks) sees the same objects. A two-line label of one control is rebuilt by the
    continuation rule of ``label_lines``."""
    from .img_to_svg import El  # late import: this module is loaded by img_to_svg itself
    out = []
    for t in texts:
        lines = getattr(t, "lines", None) or []
        if len(lines) < 2:
            out.append(t)
            continue
        parts = getattr(t, "_line_parts", None)
        if parts is None:
            parts = [El("text", tuple(int(v) for v in bx), color=col, label=lab, state=st, bg=t.bg, bold=t.bold)
                     for bx, lab, col, st in lines]
            t._line_parts = parts
        out.extend(parts)
    return out


def label_lines(o, texts: list, ctrls: list | None = None) -> list:
    """The text lines making the label of control ``o``: the nearest line beside it whose box overlaps the box's
    rows, plus the lines continuing it right below (same left edge, small gap). A line nearer (in height) to
    another control of the same column belongs to that control: in tight rows a two-line label ("name" +
    a small "sold out" line) reaches into the neighbouring rows' band."""
    texts = _line_parts(texts)
    lo, hi = o.box[1] - 0.6 * o.h, o.box[3] + 0.6 * o.h
    peers = [c for c in (ctrls or []) if c is not o and abs(c.cx - o.cx) <= o.w]
    row = [t for t in texts if t.box[1] < hi and t.box[3] > lo
           and not any(abs(t.cy - c.cy) < abs(t.cy - o.cy) for c in peers)]
    # a label's OCR box may reach into the box (it swallowed the right half of a small checkbox, Bulma native)
    right = [t for t in row if t.box[0] >= o.box[2] - max(2, 0.5 * o.w) and t.box[2] > o.box[2] + 2]
    left = [t for t in row if t.box[2] <= o.box[0] + 2]
    if right:
        near = min(right, key=lambda t: (t.box[0] - o.box[2]) + 0.5 * abs(t.cy - o.cy))
        lines = [t for t in right if abs(t.box[0] - near.box[0]) <= 0.5 * o.w]
    elif left:
        near = max(left, key=lambda t: t.box[2] - 0.5 * abs(t.cy - o.cy))
        lines = [near]
    else:
        return []
    lines = sorted(lines, key=lambda t: t.box[1])
    first = lines.index(near) if near in lines else 0
    out = [near]
    for t in lines[first + 1:]:  # continuation lines right below, same left edge
        if t.box[1] - out[-1].box[3] <= 0.8 * out[-1].h and abs(t.box[0] - near.box[0]) <= 0.5 * o.w:
            out.append(t)
        else:
            break
    for t in reversed(lines[:first]):  # a first line above the box's row (box centred on the 2nd line)
        if out[0].box[1] - t.box[3] <= 0.8 * t.h and abs(t.box[0] - near.box[0]) <= 0.5 * o.w \
                and t.box[3] > o.box[1] - 0.6 * o.h:
            out.insert(0, t)
        else:
            break
    return out


def split_by_controls(texts: list, outlines: list) -> list:
    """Rows as tight as the lines of one text were merged into one paragraph: cut it where a line belongs to another
    control, or to none. Uncut it became an option of its own, named after four rows (run 36ef56da, L-288)."""
    from .img_to_svg import El
    ctrls = [o for o in outlines if o.kind in _CONTROLS]
    owner = {id(t): o for o in ctrls for t in label_lines(o, texts, ctrls)}
    out = []
    for t in texts:
        groups: list[list] = []
        last = None
        parts = _line_parts([t])
        owners = {id(o): o for p in parts if (o := owner.get(id(p)))}
        if len(owners) == 1 and abs(next(iter(owners.values())).cy - t.cy) <= 0.5 * parts[0].h:
            out.append(t)  # the control is centred on the whole text: all of it is its label
            continue
        for part in parts:
            own = owner.get(id(part))
            if not groups or own is not last:
                groups.append([])
            groups[-1].append(part)
            last = own
        if len(groups) < 2:
            out.append(t)
            continue
        for g in groups:
            if len(g) == 1:
                out.append(g[0])
                continue
            box = (min(p.box[0] for p in g), g[0].box[1], max(p.box[2] for p in g), g[-1].box[3])
            el = El("text", box, color=t.color, label=" ".join(p.label for p in g if p.label), state=t.state, bg=t.bg,
                    bold=t.bold, lines=[(p.box, p.label, p.color, p.state) for p in g])
            el._line_parts = g
            out.append(el)
    return out


def label_controls(outlines: list, texts: list) -> dict[int, list]:
    """Sets ``o.label`` of every radio/checkbox; returns {id(control): its label lines}."""
    used: dict[int, list] = {}
    ctrls = [o for o in outlines if o.kind in _CONTROLS]
    for o in ctrls:
        lines = label_lines(o, texts, ctrls)
        if lines:
            o.label = " ".join(t.label for t in lines if t.label)
            used[id(o)] = lines
    return used


def _columns(ctrls: list) -> list[list]:
    """Controls stacked in one column: same size (+-25%) and same x centre (+- half a box)."""
    groups: list[list] = []
    for o in sorted(ctrls, key=lambda o: o.box[1]):
        for g in groups:
            r = g[0]
            if abs(o.cx - r.cx) <= 0.5 * r.w and 0.75 <= o.w / max(1, r.w) <= 1.33:
                g.append(o)
                break
        else:
            groups.append([o])
    return groups


def mark_disabled(outlines: list, label_map: dict[int, list]) -> None:
    """Adds " disabled" to the state of radios/checkboxes whose label is greyed out.

    Uses largest relative-contrast gap within each column so a screen where more than half of
    the rows are sold out still separates the dimmed cluster from the normal rows (L-203).
    """
    ctrls = [o for o in outlines if o.kind in _CONTROLS and id(o) in label_map]
    for group in _columns(ctrls):
        con = {id(o): max(_rel_contrast(t) for t in label_map[id(o)]) for o in group}
        for o in group:
            if con[id(o)] < DISABLED_ABS and "disabled" not in o.state.split():
                o.state = (o.state + " disabled").strip()
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda o: con[id(o)])
        ratios = [
            con[id(ordered[i + 1])] / max(1.0, con[id(ordered[i])])
            for i in range(len(ordered) - 1)
        ]
        split = max(range(len(ratios)), key=ratios.__getitem__)
        hi_med = statistics.median(con[id(o)] for o in ordered[split + 1:])
        if hi_med >= 7 and con[id(ordered[split])] < DISABLED_REL * hi_med:
            for o in ordered[:split + 1]:
                if con[id(o)] < DISABLED_REL * hi_med and "disabled" not in o.state.split():
                    o.state = (o.state + " disabled").strip()


def _same_column(o, ref) -> bool:
    return abs(o.cx - ref.cx) <= 0.5 * ref.w and 0.75 <= o.w / max(1, ref.w) <= 1.33 \
        and 0.75 <= o.h / max(1, ref.h) <= 1.33


def _has_label(o, texts: list) -> bool:
    lo, hi = o.box[1] - 0.6 * o.h, o.box[3] + 0.6 * o.h
    return any(t.box[1] < hi and t.box[3] > lo and (0 <= t.box[0] - o.box[2] < 4 * o.w or 0 <= o.box[0] - t.box[2])
               for t in texts)


def rescue_in_columns(img, outlines: list, icons: list, texts: list) -> list:
    """A box drawn like the options above/below it (same size, same column, a label beside it) is an option too:
    a filled checked box whose tick blurs on a small screen was taken for a coloured icon tile (Grab filter at
    540 px). Needs at least two sure options of one kind in the column. Returns the icons that became options
    (the caller drops them from its icon list)."""
    from .img_to_svg import _empty_inside, _local_bg, _plain_inside, _radio_state, _with_state  # late import
    moved = []
    groups = [g for k in _CONTROLS for g in _columns([o for o in outlines if o.kind == k])]
    for group in groups:
        if len(group) < 2:
            continue
        kind, ref = group[0].kind, group[0]
        pitch = statistics.median([b.cy - a.cy for a, b in zip(group, group[1:])]) if len(group) > 2 else 3 * ref.h
        top, bottom = group[0].box[1] - 1.5 * pitch, group[-1].box[3] + 1.5 * pitch
        for e in [x for x in outlines + icons if x.kind in ("tile", "icon", "image") and x not in moved]:
            if not (_same_column(e, ref) and top <= e.cy <= bottom and _has_label(e, texts)) or _enclosed(img, e):
                continue
            if any(abs(e.cy - o.cy) < 0.5 * ref.h for o in group):
                continue  # a second box on a row that already has its option: a badge / icon of that row
            lbg = _local_bg(img, e.box)
            if not (_empty_inside(img, e.box, lbg) or _plain_inside(img, e.box, lbg)):
                continue  # a drawing inside (close cross, clock hands): an icon that happens to share the column
            e.kind, e.label, e.path, e.paths, e.icon = kind, "", "", [], ""
            (_radio_state if kind == "radio" else _with_state)(img, e, lbg)
            moved.append(e)
    return moved


def _alone(o, ctrls: list) -> bool:
    return not any(x is not o and (_same_column(x, o) or (abs(x.cy - o.cy) < 0.5 * o.h and 0.75 <= x.w / o.w <= 1.33))
                   for x in ctrls)


def check_lone(img, outlines: list) -> None:
    """A radio/checkbox with no option of its size in its column or row is held to a stricter shape: a checked
    radio needs a round dot with a clear gap to the ring (a clock face, a close button or a letter "o" has strokes
    there), an unchecked box an empty inside, a checked box one fill (+ tick). Otherwise it is an icon."""
    from .img_to_svg import RADII, _empty_inside, _local_bg, _plain_inside, _ring_profile  # late import
    ctrls = [o for o in outlines if o.kind in _CONTROLS]
    for o in ctrls:
        if not _alone(o, ctrls):
            continue
        lbg = _local_bg(img, o.box)
        checked = "checked" in o.state.split()
        if o.kind == "radio" and checked:
            prof = [_ring_profile(img, o.box, lbg, f) for f in RADII]
            dot = prof[0] >= 0.9 and prof[1] >= 0.9
            gap = any(p <= 0.1 for p in prof[2:-1])
            ok = dot and gap
        elif checked:
            ok = _plain_inside(img, o.box, lbg)
        else:
            ok = _empty_inside(img, o.box, lbg)
        if not ok:
            o.kind, o.state = "icon", ""


def _enclosed(img, o) -> bool:
    """True when box ``o`` sits inside a small filled shape (an app icon's disc or tile) instead of on the page or
    on a row: the ring right around it is one colour, and that colour is gone again a short way out on BOTH
    sides. A highlighted row keeps its colour far to the left and right; a checkbox on the page has the page
    colour around it, the same as far away."""
    import numpy as np
    H, W = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in o.box)
    w, h = x2 - x1, y2 - y1
    m = max(2, int(0.2 * max(w, h)))
    if x1 - m < 0 or y1 - m < 0 or x2 + m > W or y2 + m > H:
        return False
    band = np.concatenate([img[y1 - m:y1, x1 - m:x2 + m].reshape(-1, 3), img[y2:y2 + m, x1 - m:x2 + m].reshape(-1, 3),
                           img[y1:y2, x1 - m:x1].reshape(-1, 3), img[y1:y2, x2:x2 + m].reshape(-1, 3)]).astype(np.float32)
    c = np.median(band, 0)
    if np.median(np.abs(band - c).sum(1)) > 18:  # not one colour around it
        return False
    cy = (y1 + y2) // 2
    far = []
    for x in (x1 - int(1.6 * w), x2 + int(1.6 * w)):
        if 0 <= x < W:
            far.append(img[max(0, cy - 2):cy + 3, x].reshape(-1, 3).astype(np.float32).mean(0))
    if len(far) < 2:
        return False
    return all(np.abs(f - c).sum() > 40 for f in far)


def drop_enclosed(img, outlines: list) -> list:
    """Radios/checkboxes that are really the glyph of an app icon (a folder inside its disc): returned as icons."""
    out = []
    for o in outlines:
        if o.kind in _CONTROLS and _enclosed(img, o):
            o.kind, o.state = "icon", ""
            out.append(o)
    return out


def switch_label_lines(o, texts: list, switches: list) -> list:
    """The title of a switch's row: the left-side line nearest the switch, grown into the block of lines sharing its
    left edge (title above, description below, either may wrap), then its first line. Settings rows centre the switch on the whole block, so the nearest line is often the description
    ("Change text color to black or white..." instead of "High contrast text"). A line nearer to another switch of
    the same column belongs to that switch's row."""
    peers = [s for s in switches if s is not o and abs(s.cx - o.cx) <= o.w]
    left = [t for t in texts if t.box[2] <= o.box[0] + 2
            and not any(abs(t.cy - s.cy) < abs(t.cy - o.cy) for s in peers)]
    band = [t for t in left if t.box[1] < o.box[3] + o.h and t.box[3] > o.box[1] - o.h]
    if not band:
        # a switch placed BEFORE its label (web forms: Bootstrap / Pico "form-switch"): the line right after it,
        # on the switch's own row
        texts = _line_parts(texts)
        right = [t for t in texts if 0 <= t.box[0] - o.box[2] <= 3 * o.w and t.box[1] < o.box[3] and t.box[3] > o.box[1]
                 and not any(abs(t.cy - s.cy) < abs(t.cy - o.cy) for s in peers)]
        return [min(right, key=lambda t: t.box[0])] if right else []
    near = min(band, key=lambda t: abs(t.cy - o.cy))
    col = sorted([t for t in left if abs(t.box[0] - near.box[0]) <= 0.5 * near.h], key=lambda t: t.box[1])
    i = col.index(near)
    block = [near]
    for t in col[i + 1:]:  # lines below, touching
        if t.box[1] - block[-1].box[3] <= 0.8 * min(t.h, block[-1].h):
            block.append(t)
        else:
            break
    for t in reversed(col[:i]):  # lines above, touching
        if block[0].box[1] - t.box[3] <= 0.8 * min(t.h, block[0].h):
            block.insert(0, t)
        else:
            break
    return block[:1]  # the title leads the block (OCR often merges a wrapped description into one tall box)


# --------------------------------------------------------------------------- classifier (L-166)
_CNN_KIND = {"radio": "radio", "check": "checkbox", "switch": "switch"}
CNN_OVERRULE = 0.9   # the model changes a control the rules found only when this sure
CNN_RESCUE = 0.6     # an icon becomes a control when the model says so this sure (and its label is beside it)


def _label_beside(o, texts, unit) -> bool:
    """A choice control has its label on its own row, right beside it (an app icon has its name under it).
    The label is a word (>= 2 letters): a lone glyph beside is a keyboard key / a digit, not an option name."""
    cy, h = (o.box[1] + o.box[3]) / 2, o.box[3] - o.box[1]
    for t in texts:
        if sum(ch.isalpha() for ch in str(getattr(t, "label", "") or "")) < 2:
            continue
        tb = t.box
        if not (tb[1] - 0.3 * h <= cy <= tb[3] + 0.3 * h):
            continue
        gap = tb[0] - o.box[2] if tb[0] >= o.box[2] - 2 else o.box[0] - tb[2]
        if -2 <= gap <= 40 * unit:
            return True
    return False


def classify_controls(img, outlines, icons, texts):
    """Second opinion of the small classifier (choice_cnn.py, trained on drawn controls only) after the rules:
    a control the rules found keeps the rules' reading unless the model is sure of another one (CNN_OVERRULE);
    an icon of control size with a label beside it becomes a control when the model says so (CNN_RESCUE).
    Returns (icons that became controls, controls that became icons). The model ships with the package."""
    import os
    if os.environ.get("ARTEMIS_CHOICE_CNN") == "0":
        return [], []
    from .choice_cnn import predict
    unit = img.shape[1] / 360
    ctrls = [o for o in outlines if o.kind in _CONTROLS + ("switch",)]  # switches too: their knob reading can fail
    cands = [e for e in list(icons) + [o for o in outlines if o.kind in ("icon", "tile")] if e.kind in ("icon", "tile")
             and 5 * unit <= max(e.box[2] - e.box[0], e.box[3] - e.box[1]) <= 34 * unit
             and (e.state == "label-anchored" or _label_beside(e, texts, unit))]  # anchored = found beside a label
    for e in cands:  # a box clipped by a text line's box (OCR swallowed half a checkbox): refit it to its ink
        w, h = e.box[2] - e.box[0], e.box[3] - e.box[1]
        if not 0.75 <= w / max(1, h) <= 1.33:
            fit = _refit(img, e.box)
            if fit:
                e.box = fit
    preds = predict(img, [o.box for o in ctrls + cands])
    # mode B (A/B test, L-166 step 5): the model reads every control the rules found once it is fairly sure;
    # mode A (default): the rules' reading stands unless the model is very sure
    overrule = 0.7 if os.environ.get("ARTEMIS_CHOICE_MODE") == "B" else CNN_OVERRULE
    moved, demoted, rescues = [], [], []
    for o, (c, p) in zip(ctrls + cands, preds):
        if c == "other":
            if o in ctrls and p >= CNN_OVERRULE:
                o.kind, o.state = "icon", ""
                demoted.append(o)
            continue
        kind, on = _CNN_KIND[c.split("_")[0]], c.endswith("_on")
        state = ("on" if on else "off") if kind == "switch" else ("checked" if on else "unchecked")
        if o in ctrls:
            if (o.kind == "switch") != (kind == "switch"):
                continue  # the model reads the state of a switch; it does not turn a switch into a box or back
            if p >= overrule and (kind, state) != (o.kind, o.state.split()[0] if o.state else ""):
                rest = [w for w in o.state.split()[1:]]
                o.kind, o.state = kind, " ".join([state] + rest)
        elif p >= CNN_RESCUE and _control_shape(o, kind):
            rescues.append((o, kind, state))
    # options come in a column: keep a rescue only with another control of its family under/over it, same size
    # (15/12: a tick before "1 applied", a keyboard key, an unread dot after "new" were single, model-made controls)
    sure = [(o, o.kind) for o in ctrls if o.kind in _CONTROLS + ("switch",)] + [(o, k) for o, k, _ in rescues]
    for o, kind, state in rescues:
        if not any(x is not o and (_same_column_peer(o, x, kind, k2) or _same_list_switch(o, x, kind, k2, texts))
                   for x, k2 in sure):
            continue
        o.kind, o.label, o.path, o.paths, o.icon = kind, "", "", [], ""
        o.state = state
        moved.append(o)
    return moved, demoted


def _refit(img, box):
    """Bounding box of the single ink blob a narrow box is part of, when that blob is square and at most twice the
    box's long side (the rest of a checkbox cut off by the box of the label next to it); else None."""
    import cv2
    import numpy as np
    x1, y1, x2, y2 = (int(v) for v in box)
    s = max(x2 - x1, y2 - y1)
    H, W = img.shape[:2]
    X1, Y1, X2, Y2 = max(0, x1 - s), max(0, y1 - s // 2), min(W, x2 + s), min(H, y2 + s // 2)
    g = cv2.cvtColor(img[Y1:Y2, X1:X2], cv2.COLOR_BGR2GRAY).astype(np.int16)
    if g.size == 0:
        return None
    bg = int(np.median(np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])))
    ink = (np.abs(g - bg) > 40).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    inside = lab[y1 - Y1:y2 - Y1, x1 - X1:x2 - X1]  # the blob covering most of the box (its centre may be a tick)
    ids, counts = np.unique(inside[inside > 0], return_counts=True)
    if not len(ids):
        return None
    k = int(ids[np.argmax(counts)])
    bx, by, bw, bh, _ = st[k]
    if not (0.8 <= bw / max(1, bh) <= 1.25 and max(bw, bh) <= 2 * s and bx > 0 and bx + bw < ink.shape[1]):
        return None
    return (X1 + int(bx), Y1 + int(by), X1 + int(bx + bw), Y1 + int(by + bh))


def _control_shape(o, kind) -> bool:
    w, h = o.box[2] - o.box[0], o.box[3] - o.box[1]
    a = w / max(1, h)
    return 1.4 <= a <= 3.5 if kind == "switch" else 0.75 <= a <= 1.33


def _same_column_peer(o, x, kind, kind2) -> bool:
    if (kind == "switch") != (kind2 == "switch"):
        return False
    ow, xw = o.box[2] - o.box[0], x.box[2] - x.box[0]
    if not 0.75 <= ow / max(1, xw) <= 1.33:
        return False
    return abs((o.box[0] + o.box[2]) / 2 - (x.box[0] + x.box[2]) / 2) <= 0.5 * ow


def _same_list_switch(o, x, kind, kind2, texts) -> bool:
    """Two switches of one list placed right after their labels (web forms): their x follows the label's length,
    but the labels start at one left edge; same size, a few rows apart."""
    if kind != "switch" or kind2 != "switch":
        return False
    oh, xh = o.box[3] - o.box[1], x.box[3] - x.box[1]
    if not 0.75 <= oh / max(1, xh) <= 1.33 or abs((o.box[1] + o.box[3]) / 2 - (x.box[1] + x.box[3]) / 2) > 5 * oh:
        return False

    def label_left(c):
        cy = (c.box[1] + c.box[3]) / 2
        row = [t for t in texts if t.box[2] <= c.box[0] + 2 and t.box[1] < cy < t.box[3]]
        return max(row, key=lambda t: t.box[2]).box[0] if row else None
    a, b = label_left(o), label_left(x)
    return a is not None and b is not None and abs(a - b) <= 0.5 * oh


def unify_column_kinds(outlines: list) -> int:
    """One column of options is one kind. An empty circle and an empty square say little (an iOS round checkbox
    looks like a radio; some kits draw radios as rounded squares), but a selected one does: a tick = checkbox, a dot
    = radio. When every selected option of a column has one kind, the unselected ones of that column take it.
    Returns how many controls changed kind (L-166 step 3)."""
    ctrls = [o for o in outlines if o.kind in _CONTROLS]
    changed = 0
    for group in (g for col in _columns(ctrls) for g in _runs(col)):
        if len(group) < 2:
            continue
        sel = {o.kind for o in group if "checked" in o.state.split()}
        if len(sel) != 1:
            continue
        kind = sel.pop()
        for o in group:
            if o.kind != kind:
                o.kind = kind
                changed += 1
    return changed


def _runs(col: list) -> list[list]:
    """Split a column of options where the spacing opens up (a group title sits between two groups: the radios of
    one question and the checkboxes of the next are aligned in one column but are different groups)."""
    col = sorted(col, key=lambda o: o.box[1])
    if len(col) < 3:
        return [col]
    gaps = [b.box[1] - a.box[1] for a, b in zip(col, col[1:])]
    step = min(gaps)
    runs, cur = [], [col[0]]
    for g, o in zip(gaps, col[1:]):
        if g > 1.5 * step:
            runs.append(cur)
            cur = []
        cur.append(o)
    runs.append(cur)
    return runs
