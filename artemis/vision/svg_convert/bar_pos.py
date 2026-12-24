"""data-pos="k/n" on the items of a bottom navigation bar and of a top tab / chip row, so "the fourth tab" is
read from the SVG instead of being counted by comparing x coordinates (SVG elements are not in x order).

    svg = add_bar_positions(svg, W, H, nav_top)

Bottom bar: the lowest row of numbered elements above the nav bar (centres within 7% H of the lowest one, inside
the bottom 14%), grouped into slots by x centre (icon + label of one tab share a slot). It is a bar when it has
>= 3 slots spread over >= half the width with even spacing (largest gap <= 1.6 x smallest).
The items of one bar are written next to each other in left-to-right order (SVG order only sets which shape is drawn
on top). One element per slot carries data-pos: the tab's text label, else its largest element. Two elements with the same
"1/5" (the selected-tab pill and the label "Alarm") made the 35B count one tab twice (hard_03 picked tab 3 for "fourth").
A bottom row counts only when the slot heads (label, else icon) share one line (within 2% H) and every slot but at
most one holds an icon (a "label + price" row or a volume row does not).
Top row: the first row of >= 3 short numbered texts in the top 30% (<= 16 characters, letters and no digits, same
baseline within 1.5% H, font sizes within 20%), evenly spread over >= half the width (tabs "Home / Music / Live").
Banner lines ("DUY NHẤT 4.12"), stats ("4.9 | 1,5k | 95%") and calculator keys are rejected by these rules.
"""

from __future__ import annotations

import re

from .overlays import element_box


def _items(svg: str):
    out = []
    for n, ln in enumerate(svg.splitlines()):
        s = ln.strip()
        m = re.search(r' data-i="(\d+)"', s)
        if not m or "status-bar" in s or re.search(r'data-kind="(?:slider|switch|checkbox|radio)"', s):
            continue  # a control is never a tab (a volume row "icon + slider" at the bottom is not a nav bar)
        b = element_box(s)
        if not b:
            continue
        label = re.sub(r"<[^>]+>", "", s) if s.startswith("<text") else ""
        fs = re.search(r'font-size="([\d.]+)"', s)
        out.append(dict(n=n, i=m.group(1), box=b, cx=(b[0] + b[2]) / 2, cy=(b[1] + b[3]) / 2,
                        text=s.startswith("<text"), label=label.strip(), fs=float(fs.group(1)) if fs else 0,
                        icon=bool(re.search(r'data-kind="(?:icon|tile)"|data-icon="', s))))
    return out


def _slots(items, W, min_gap):
    items = sorted(items, key=lambda e: e["cx"])
    slots = []
    for e in items:
        if slots and e["cx"] - slots[-1][-1]["cx"] <= min_gap:
            slots[-1].append(e)
        else:
            slots.append([e])
    return slots


def _slot_head(slot):
    """The one element of a slot that carries data-pos: its text label, else its largest element."""
    texts = [e for e in slot if e["text"] and e["label"]]
    pool = texts or slot
    return max(pool, key=lambda e: (e["box"][2] - e["box"][0]) * (e["box"][3] - e["box"][1]))


def _is_bar(slots, W) -> bool:
    if len(slots) < 3:
        return False
    cs = [sum(e["cx"] for e in s) / len(s) for s in slots]
    if cs[-1] - cs[0] < 0.5 * W:
        return False
    gaps = [b - a for a, b in zip(cs, cs[1:])]
    return max(gaps) <= 1.6 * min(gaps)


def add_bar_positions(svg: str, W: int, H: int, nav_top: int | None = None) -> str:
    limit = nav_top or H
    items = [e for e in _items(svg) if e["box"][3] - e["box"][1] <= 0.1 * H and e["box"][2] - e["box"][0] <= 0.35 * W]
    pos: dict[int, str] = {}
    bottom_rows: set[int] = set()

    bottom = [e for e in items if limit - 0.14 * H <= e["cy"] <= limit]
    if bottom:
        low = max(e["cy"] for e in bottom)
        row = [e for e in bottom if e["cy"] >= low - 0.07 * H]
        slots = _slots(row, W, 0.06 * W)
        # tabs have icons: every slot but at most one (the selected tab, drawn as a pill) holds an icon
        heads = [_slot_head(sl)["cy"] for sl in slots]
        if (_is_bar(slots, W) and sum(not any(e["icon"] for e in sl) for sl in slots) <= 1
                and max(heads) - min(heads) <= 0.02 * H):  # tab labels (or icons) share one line
            for k, s in enumerate(slots, 1):
                pos[_slot_head(s)["n"]] = f"{k}/{len(slots)}"
                bottom_rows.add(_slot_head(s)["n"])

    texts = sorted((e for e in items if e["text"] and 0 < len(e["label"]) <= 16 and e["cy"] <= 0.3 * H
                    and re.search(r"[^\W\d_]", e["label"]) and not re.search(r"\d", e["label"])
                    and e["n"] not in pos), key=lambda e: e["cy"])
    used = set()
    for e in texts:
        if e["n"] in used:
            continue
        row = [t for t in texts if abs(t["cy"] - e["cy"]) <= 0.015 * H]
        used.update(t["n"] for t in row)
        slots = _slots(row, W, 0.02 * W)
        sizes = [t["fs"] for t in row if t["fs"]]
        if _is_bar(slots, W) and sizes and max(sizes) <= 1.2 * min(sizes):
            for k, s in enumerate(slots, 1):
                pos[_slot_head(s)["n"]] = f"{k}/{len(slots)}"
            break

    if not pos:
        return svg
    lines = svg.splitlines()
    for n, p in pos.items():
        lines[n] = re.sub(r'( data-i="\d+")', rf'\1 data-pos="{p}"', lines[n], count=1)
    # write each bar's items next to each other, left to right, where the last of them was: with data-pos alone the
    # 35B still answered "fourth tab" with tab 3 (items scattered in the file); in order it got 7/7 ordinal questions
    out, groups = [], {}
    for n, p in pos.items():
        groups.setdefault((p.split("/")[1], n in bottom_rows), []).append(n)
    place = {}
    for ns in groups.values():
        ns_sorted = sorted(ns, key=lambda n: int(pos[n].split("/")[0]))
        place[max(ns)] = ns_sorted
    moved = {n for ns in groups.values() for n in ns}
    for n, ln in enumerate(lines):
        if n in place:
            out += [lines[m] for m in place[n]]
        elif n not in moved:
            out.append(ln)
    return "\n".join(out)
