"""Harder samples built from the same cases (no new screenshots, no model calls):

  pos_off      a right tap that is off-centre: 70% of the way from the target's centre to one of its edges
  wrong_near   a wrong tap right next to the target: on the nearest other control whose box is within 6% of the
               screen width of the target's box, at the point of that control closest to the target
  changed_same the screen changed inside the same app: same relative point on another screen of the same app,
               kept only if the element there is not the target (nor something with the same label)

Labels come from the ui_tree XML (ground truth only; the models never see XML).
The prompts and code rules were tuned on the base set, so this set is also a check on overfitting.
"""

from __future__ import annotations

import json
import math
import os
import random

import bench_verify as bv


def _smallest_at(S, p):
    hit = [e for e in S["els"] if bv.inside(p, e["b"])]
    return min(hit, key=lambda e: (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1])) if hit else None


def _gap(a, b):
    dx = max(0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def _closest_point_inside(box, p, pad=0.15):
    """Point of `box` closest to p, pulled `pad` of the box size inside so it is not on the border."""
    x0, y0, x1, y1 = box
    px, py = (x1 - x0) * pad, (y1 - y0) * pad
    return (min(max(p[0], x0 + px), x1 - px), min(max(p[1], y0 + py), y1 - py))


def _cases() -> dict:
    cases = [json.loads(l) for l in open(os.path.join(bv.SRC, "cases.jsonl"), encoding="utf-8") if l.strip()]
    ov_path = os.path.join(bv.HERE, "case_overrides.json")
    ov = json.load(open(ov_path, encoding="utf-8")) if os.path.exists(ov_path) else {}
    return {c["id"]: {**c, **ov.get(c["id"], {})} for c in cases}


def build_extra_items(items: list, screens: dict) -> list:
    out = []
    C = _cases()
    # app of each screen: the package for emulator screens, else the recorded trace
    app_of = {}
    for c in C.values():
        app_of.setdefault(c.get("screen", c["id"]), c.get("app") or (c.get("source") or "").split("/")[0])
    pos = {it["case"]: it for it in items if it["variant"] == "pos"}
    sids = sorted(screens)
    for case, it in pos.items():
        S = screens[it["screen"]]
        W, H = S["w"], S["h"]
        tb = it["tgt_box"]
        tgt = it["pt"]
        accept = C[case].get("accept") or []
        same_action = C[case].get("same_action") or []
        tc = bv.clickable_at(S, tgt)
        base = {k: it[k] for k in ("case", "kind", "desc", "desc_clear", "instruction", "tags", "tgt_box", "tgt_screen")}
        rnd = random.Random(case + ":x")

        # 1. off-centre right tap
        for side in rnd.sample(["left", "right", "top", "bottom"], 4):
            cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
            hw, hh = (tb[2] - tb[0]) / 2, (tb[3] - tb[1]) / 2
            p = {"left": (cx - 0.7 * hw, cy), "right": (cx + 0.7 * hw, cy),
                 "top": (cx, cy - 0.7 * hh), "bottom": (cx, cy + 0.7 * hh)}[side]
            if tc is not None and (bv.clickable_at(S, p) or {}).get("i") != tc["i"]:
                continue  # the shifted point fires another control: not a right tap
            out.append(dict(base, id=f"{case}:pos_off", variant="pos_off", expect=True, screen=it["screen"], pt=p,
                            off_side=side))
            break

        # 2. wrong tap on the nearest neighbouring control
        lab_t = (_smallest_at(S, tgt) or {}).get("lab", "")
        cands = [e for e in S["els"]
                 if (e["lab"] or e["click"])
                 and (e["b"][2] - e["b"][0]) * (e["b"][3] - e["b"][1]) < 0.15 * W * H
                 and not bv.inside(e["c"], tb) and not bv.inside(tgt, e["b"])
                 and _gap(e["b"], tb) <= 0.06 * W
                 and not bv.occluded(e, S["els"])]
        rnd.shuffle(cands)
        for e in sorted(cands, key=lambda e: _gap(e["b"], tb)):
            p = _closest_point_inside(e["b"], tgt)
            if bv.inside(p, tb):
                continue
            ce = bv.clickable_at(S, p)
            if tc is not None and (ce or {}).get("i") == tc["i"]:
                continue  # same row / same control as the target
            at = _smallest_at(S, p) or e
            labs = [at.get("lab", ""), (ce or {}).get("lab", "")]
            if any(bv.exact_match(l, accept) or bv.label_match(l, accept) for l in labs if l):
                continue
            if any(bv.exact_match(l, same_action) for l in labs if l):
                continue
            if lab_t and any(l == lab_t for l in labs):
                continue
            out.append(dict(base, id=f"{case}:wrong_near", variant="wrong_near", expect=False, screen=it["screen"],
                            pt=p, neg_label=at.get("lab", "")))
            break

        # 3. screen changed inside the same app
        same_app = [s for s in sids if s != it["screen"] and app_of.get(s) and app_of.get(s) == app_of.get(it["screen"])]
        rnd.shuffle(same_app)
        for o in same_app:
            O = screens[o]
            p = (tgt[0] / W * O["w"], tgt[1] / H * O["h"])
            at = _smallest_at(O, p)
            co = bv.clickable_at(O, p)
            labs = [l for l in [(at or {}).get("lab", ""), (co or {}).get("lab", "")] if l]
            if any(bv.exact_match(l, accept) or bv.label_match(l, accept) for l in labs):
                continue  # the target is still there: a legit tap
            if lab_t and any(l == lab_t for l in labs):
                continue  # same element on the new screen (toolbar back, same tab)
            if tc is not None and tc.get("lab") and any(l == tc["lab"] for l in labs):
                continue
            out.append(dict(base, id=f"{case}:changed_same", variant="changed_same", expect=False, screen=o, pt=p))
            break
    return out
