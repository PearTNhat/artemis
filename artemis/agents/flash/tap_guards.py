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

"""Pre-execution tap guards and pick-escape card mixin for FlashRunner."""

import re
import sys
from typing import Any

from artemis.agents.flash.user_choice import wait_for_user_choice
from artemis.mcp.screen_effect import action_had_no_effect
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def _wait_for_user_choice_fn():
    """Resolve ``wait_for_user_choice`` via ``runner`` when loaded so test patches apply."""
    mod = sys.modules.get("artemis.agents.flash.runner")
    return getattr(mod, "wait_for_user_choice", wait_for_user_choice) if mod is not None else wait_for_user_choice


class TapGuardsMixin:
    """Refuses mis-aimed, clipped-bottom, declined-option, and unasked-pick taps."""

    #: Taps whose point lies below this share of the height may land on a bar or
    #: sheet pinned over the bottom of a scrolling page.
    _CLIPPED_BAND_NORM = 780
    #: Half-height of the row band a recorded no-effect tap blocks (0-1000).
    _CLIPPED_ROW_HALF_NORM = 22

    def _track_clipped_bottom_tap(
        self,
        name: str,
        exec_result: Any,
        meta: dict,
        pre_elements: list[dict] | None,
        post_elements: list[dict] | None,
        state: Any,
    ) -> None:
        """L-098: remember a no-effect tap in the bottom band of a scrolling page.

        A sheet or bar pinned over the page bottom (often absent from the
        accessibility tree) eats taps on the rows it covers while the tree still
        lists those rows. Rows are remembered by their vertical band, so a retap
        through another index or x on the same row is caught. The memory goes
        when the screen moves (scroll, new screen); waits keep it.
        """
        rows = getattr(self, "_clipped_tap_rows", None)
        if rows is None:
            rows = self._clipped_tap_rows = []
        if name.startswith("wait"):
            return
        post_keys = self._screen_text_keys(post_elements)
        if rows:
            ref = rows[-1].get("keys") or set()
            moved = name in ("swipe", "scroll", "press_key", "manage_app") and getattr(exec_result, "status", "") == "success"
            union = ref | post_keys
            if moved or not union or len(ref & post_keys) / len(union) < 0.8:
                rows.clear()
        if name not in ("click", "long_press") or getattr(exec_result, "status", "") != "success":
            return
        if not action_had_no_effect(getattr(exec_result, "text_summary", "") or "", meta or {}):
            return
        pt = self._norm_point((meta or {}).get("target_coordinates"))
        if pt is None or pt[1] < self._CLIPPED_BAND_NORM:
            return
        if not getattr(state, "screen_scrollable", False):
            return  # nothing to scroll: a bottom button that does nothing is the executor's business
        rows.append({"y": pt[1], "keys": post_keys or self._screen_text_keys(pre_elements), "refused": False})
        del rows[:-6]

    def _clipped_bottom_retap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-098/L-099: refuse once a tap on a row a pinned bottom bar covers.

        Known up front when the list marks the target ``under_bar`` (the bar is
        in the tree, L-099); otherwise learned from a bottom-band tap that did
        nothing (L-098).
        """
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        under = self._under_bar_target(name, args, listed)
        if under is not None:
            seen = getattr(self, "_under_bar_refused", None)
            if seen is None:
                seen = self._under_bar_refused = set()
            key = (str(under.get("text") or ""), tuple(under.get("bounds") or ()))
            if key not in seen:
                seen.add(key)
                self._last_guard_event = {
                    "guard": "under_bottom_bar",
                    "target": args.get("target") or args.get("targets") or args.get("sequence"),
                    "target_desc": args.get("target_description") or args.get("target_descriptions"),
                    "under_bar": under.get("index"),
                }
                label = str(under.get("text") or "").strip()
                named = f" [{under.get('index')}] '{label}'" if label else f" [{under.get('index')}]"
                return (
                    f"Tap not sent:{named} lies under a bar pinned to the bottom of the screen "
                    "(marked 'under bottom bar' in the list), so the tap would land on the bar "
                    "instead. Scroll gently first (swipe direction='down') to lift it above the "
                    "bar, then tap it by its NEW index. Repeat this exact tap only if the "
                    "screenshot shows it clearly uncovered."
                )
        rows = getattr(self, "_clipped_tap_rows", None)
        if not rows:
            return None
        if name == "click_sequence":
            # L-100: every tap of a sequence, not only single taps (L-098 gap).
            points = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            points = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0)
        y_norms: list[float] = []
        for target in points:
            if isinstance(target, list) and len(target) == 1 and isinstance(target[0], int):
                target = target[0]
            if isinstance(target, int) and not isinstance(target, bool):
                el = next((e for e in (listed or []) if isinstance(e, dict) and e.get("index") == target), None)
                b = el.get("bounds") if isinstance(el, dict) else None
                if isinstance(b, (list, tuple)) and len(b) == 4 and sh > 0:
                    y_norms.append((b[1] + b[3]) / 2 * 1000.0 / sh)
            else:
                pt = self._norm_point(target)
                if pt is not None:
                    y_norms.append(pt[1])
        if not y_norms:
            return None
        keys = self._screen_text_keys(listed)
        for row in rows:
            if row["refused"] or all(abs(y - row["y"]) > self._CLIPPED_ROW_HALF_NORM for y in y_norms):
                continue
            ref = row.get("keys") or set()
            union = ref | keys
            if union and len(ref & keys) / len(union) < 0.8:
                continue
            row["refused"] = True
            self._last_guard_event = {
                "guard": "clipped_bottom_retap",
                "target": args.get("target") or args.get("targets") or args.get("sequence"),
                "target_desc": args.get("target_description"),
                "row_y": row["y"],
            }
            return (
                f"Tap not sent: a tap on this row (y\u2248{row['y']}) near the screen bottom already did nothing, "
                "and the screen has not moved since. Look at the screenshot around the \u25cb mark: a bar, "
                "sheet or button pinned to the bottom is probably drawn over this row, so taps land on it "
                "instead. Scroll gently first (swipe direction='down') to lift the row clear of the bottom "
                "bar, then tap it again on the new screen. If the target IS the bottom bar's own button, it "
                "is disabled: a required option is still unset. Repeat this exact tap only if you are sure "
                "nothing covers it."
            )
        return None

    def _under_bar_target(self, name: str, args: dict, listed: list[dict] | None) -> dict | None:
        """The listed element marked ``under_bar`` that this tap would hit, if any."""
        if not isinstance(listed, list):
            return None
        by_idx = {e.get("index"): e for e in listed if isinstance(e, dict)}
        targets: list[Any] = []
        if name == "click_sequence":
            targets = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            targets = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        for t in targets:
            if isinstance(t, list) and len(t) == 1:
                t = t[0]
            if isinstance(t, int) and not isinstance(t, bool):
                el = by_idx.get(t)
                if isinstance(el, dict) and el.get("under_bar"):
                    return el
                continue
            pt = self._norm_point(t)
            if pt is None or sw <= 0 or sh <= 0:
                continue
            px, py = pt[0] * sw / 1000.0, pt[1] * sh / 1000.0
            hits = [
                e for e in listed
                if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
                and e["bounds"][0] <= px <= e["bounds"][2] and e["bounds"][1] <= py <= e["bounds"][3]
            ]
            # A point on the bar's own content (its button, an OCR line) is a real bar tap.
            if hits and all(e.get("under_bar") for e in hits):
                return min(hits, key=lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1]))
        return None

    def _mis_aimed_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-084: refuse once a tap whose description names another listed element.

        The model sends an index plus its own description; only the index decides
        where the tap lands. When the description names a different element of
        the same list ("Food") and not the one at the index ("Car"), the tap is
        not sent and the model gets both indices. An unlabeled target, or a
        description naming nothing in the list, is left alone: wording may differ
        from the app's language, so only an exact label match counts.
        """
        if name not in ("click", "long_press", "input_text"):
            return None
        desc = str(args.get("target_description") or "").strip()
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if not desc or not isinstance(target, int) or isinstance(target, bool):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        from artemis.mcp.action_executor import _fold

        def _label(el: dict) -> str:
            return " ".join(
                str(
                    el.get("text")
                    or el.get("content_desc")
                    or el.get("hint")
                    or el.get("nearby_label")
                    or ""
                ).split()
            )

        target_el = next(
            (el for el in listed if isinstance(el, dict) and el.get("index") == target), None
        )
        if target_el is None:
            logger.debug(f"Mis-aim check: index {target} not in the turn's list ({len(listed)} items)")
            return None
        own = _fold(_label(target_el))
        aimed = _fold(desc)
        if own and own in aimed:
            return None
        # A filled input's text is its value, not its name: its hint / nearby
        # label names it (run 14f76ca1 refused "Phone number field" on a field
        # holding "0912000333"). Any of the element's names matching passes.
        names = [
            _fold(" ".join(str(target_el.get(k) or "").split()))
            for k in ("text", "content_desc", "hint", "nearby_label", "resource_id")
        ]
        aimed_nospace = re.sub(r"\s+", "", aimed)
        name_words = set()
        for nm in names:
            if len(nm) >= 2 and nm in aimed:
                return None
            nm_nospace = re.sub(r"\s+", "", nm)
            if len(nm_nospace) >= 4 and (nm_nospace in aimed_nospace or aimed_nospace in nm_nospace):
                return None
            name_words |= set(re.findall(r"[^\W_]{3,}", nm))
        if name_words & set(re.findall(r"[^\W_]{3,}", aimed)):
            return None
        best: tuple[int, dict] | None = None
        for el in listed:
            if not isinstance(el, dict) or el is target_el or el.get("is_keyboard"):
                continue
            if name != "input_text" and self._is_input_el(el):
                continue  # Never redirect a tap onto an input/search field (b95ea0d0 Turns 15-16)
            lab = _fold(_label(el))
            lab_no_price = _fold(self._strip_price_suffix(_label(el)))
            candidates_lab = [lab] + ([lab_no_price] if lab_no_price and lab_no_price != lab else [])
            for cand_lab in candidates_lab:
                if len(cand_lab) < 3 or cand_lab == own:
                    continue
                if re.search(r"(?<!\w)" + re.escape(cand_lab) + r"(?!\w)", aimed):
                    if best is None or len(cand_lab) > best[0]:
                        best = (len(cand_lab), el)
        if best is None:
            return self._unseen_target_tap(
                desc, target, target_el, listed, state, aimed, own, _label, action_name=name
            )
        if not own and (
            self._elements_share_row(target_el, best[1])
            or self._point_inside_box(target_el, best[1])
        ):
            return None  # adjacent or enclosed label names this unlabeled option/add button
        if not own and any(
            not self._is_input_el(el)
            and self._point_inside_box(target_el, el)
            and (
                len(_fold(self._strip_price_suffix(_label(el)))) >= 3
                and re.search(
                    r"(?<!\w)" + re.escape(_fold(self._strip_price_suffix(_label(el)))) + r"(?!\w)",
                    aimed,
                )
            )
            for el in listed
            if isinstance(el, dict) and el is not target_el and not el.get("is_keyboard")
        ):
            return None
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None  # said twice: the model insists, never trap it
        refused.add(key)
        other = best[1]
        what = f"'{_label(target_el)}'" if own else "an unlabeled control"
        extra_hint = "Send the index of the element you mean."
        tb = target_el.get("bounds")
        ob = other.get("bounds")
        if (
            isinstance(tb, (list, tuple))
            and len(tb) == 4
            and isinstance(ob, (list, tuple))
            and len(ob) == 4
        ):
            boxes = [
                el["bounds"]
                for el in listed
                if isinstance(el, dict)
                and isinstance(el.get("bounds"), (list, tuple))
                and len(el["bounds"]) == 4
            ]
            dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
            sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
            sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)
            h_ov = min(tb[2], ob[2]) - max(tb[0], ob[0])
            same_row = self._elements_share_row(target_el, other)
            if not own and not same_row and h_ov < -sw * 0.12:
                extra_hint = (
                    f"[{target}] is in a different column/card from [{other.get('index')}]. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') if its own button is covered or cut off."
                )
            elif own and h_ov > 0 and abs((tb[1] + tb[3]) / 2 - (ob[1] + ob[3]) / 2) < sh * 0.14:
                extra_hint = (
                    f"[{target}] may be covering part of [{other.get('index')}]'s card. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') to uncover it."
                )
        self._last_guard_event = {
            "guard": "mis_aimed_tap",
            "reason": "named_other_element",
            "target": target,
            "target_desc": desc,
            "matched_index": other.get("index"),
            "matched_text": _label(other),
            "matched_bounds": other.get("bounds"),
        }
        return (
            f"Tap not sent: you described the target as '{desc}', but [{target}] is "
            f"{what}. '{_label(other)}' is [{other.get('index')}]. {extra_hint}"
        )

    def _unseen_target_tap(
        self,
        desc: str,
        target: int,
        target_el: dict,
        listed: list,
        state: Any,
        aimed: str,
        own: str,
        label_fn: Any,
        action_name: str = "",
    ) -> str | None:
        """L-084: the description names something this screen does not show.

        Only while more of the screen may be hidden (scrollable, or a keyboard
        open): the model is about to use another element in place of a target
        it cannot see (run 561ca3db: "Phone field" sent to [10] "Company", then
        to [8], an unlabeled picture). Refused once; the same call goes through.
        """
        keyboard_open = any(isinstance(el, dict) and el.get("is_keyboard") for el in listed)
        logger.debug(
            f"Unseen-target check [{target}] '{desc}': own={own!r} keyboard={keyboard_open} "
            f"scrollable={getattr(state, 'screen_scrollable', None)} listed={len(listed)}"
        )
        if not keyboard_open and getattr(state, "screen_scrollable", None) is not True:
            return None
        words = {w for w in re.findall(r"\w{3,}", aimed)}
        if not words:
            return None
        from artemis.mcp.action_executor import _fold

        screen_text = " ".join(
            _fold(label_fn(el)) for el in listed if isinstance(el, dict) and not el.get("is_keyboard")
        )
        # While the keyboard is open, input_text targets the active field: skip
        # unseen-word checks when the target is already focused or when the UI tree
        # exposed no editable form fields (e.g. a search box read only via OCR), so
        # multi-field forms with XML input nodes ("Phone" vs "Company") stay protected.
        if action_name == "input_text" and keyboard_open:
            has_xml_input = any(
                isinstance(el, dict)
                and not el.get("is_keyboard")
                and (bool(el.get("editable")) or "edittext" in str(el.get("class") or "").lower())
                for el in listed
            )
            if bool(target_el.get("focused")) or not has_xml_input:
                return None
        # input_text aimed at something that is not an input field (a search "bar"
        # drawn as text): the executor taps it once and types only if an input
        # field takes focus (L-093), so the wording check would only cost a turn
        # (db7586c2 turn 3: "search bar" vs "What shall we deliver?"). Input
        # fields themselves stay checked ("Phone" typed into "Company", 561ca3db).
        if action_name == "input_text" and not (
            bool(target_el.get("editable"))
            or "edittext" in str(target_el.get("class") or "").lower()
            or "autocompletetextview" in str(target_el.get("class") or "").lower()
            or target_el.get("is_ocr")
            or target_el.get("hint")
        ):
            return None
        unseen = sorted(w for w in words if w not in screen_text)
        if not unseen:
            return None
        if own:
            if words & set(re.findall(r"\w{3,}", own)):
                return None
            what = f"[{target}] is '{label_fn(target_el)}'"
        else:
            bounds = target_el.get("bounds")
            width = getattr(getattr(self.ctx, "device", None), "device_width", None) or 0
            if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and width):
                return None
            if (bounds[2] - bounds[0]) < 0.2 * width:
                return None  # a small icon: described by its purpose, not checkable here
            what = f"[{target}] is an unlabeled control (check the screenshot: is it really that?)"
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None
        refused.add(key)
        self._last_guard_event = {
            "guard": "unseen_target_tap",
            "reason": "words_not_on_screen",
            "target": target,
            "target_desc": desc,
            "unseen_words": unseen[:6],
        }
        how = "close the keyboard (press_key BACK) and scroll" if keyboard_open else "scroll"
        return (
            f"Tap not sent: you described the target as '{desc}', but {what}, and nothing on "
            f"this screen is called that. If it is not on screen yet, find it first: {how} "
            "(direction='down'), then use its index. Do not use another element in its place. "
            "If this element really is what you mean, send the same action again."
        )

    def _declined_option_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-081: refuse once a tap on an option the user just declined.

        After a free-text answer to an ``ask_user_choice`` card, the user has not
        picked any of its options. The first action that taps one of them is not
        sent; the model gets the user's words back. An option the instruction
        itself names (its label, or its number) stays tappable.
        """
        pending = getattr(self, "_declined_choice", None)
        if not pending or pending.get("refused") or name not in ("click", "long_press", "click_sequence"):
            return None
        from artemis.mcp.action_executor import _fold

        said = _fold(pending.get("text") or "")
        said_numbers = set(re.findall(r"\d+", said))
        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if isinstance(target, int) and not isinstance(target, bool):
            listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
            for el in listed or []:
                if isinstance(el, dict) and el.get("index") == target:
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        for opt in pending.get("options") or []:
            label = _fold(opt.get("label") or "").strip()
            if len(label) < 3 or label not in aimed:
                continue
            if label in said or (opt.get("id") and opt["id"] in said_numbers):
                return None  # the user's own words point at this option
            pending["refused"] = True
            return (
                f"Tap not sent: '{opt.get('label')}' is one of the options you asked about, and the "
                f'user did not pick it. The user said: "{pending.get("text")}". Do what the user '
                "said first (going back is press_key('BACK'))."
            )
        return None

    def _unasked_comparable_item_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """Refuse once when picking a comparable item on screen without asking the user."""
        if name not in ("click", "long_press", "click_sequence"):
            return None
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return None
        ask_on_choice, _ = self._current_user_choice_mode()
        if not ask_on_choice:
            return None
        items = getattr(self, "_pending_comparable_pick", None) or []
        if not items:
            return None
        from artemis.mcp.action_executor import _fold

        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = None
        if isinstance(target, int) and not isinstance(target, bool) and isinstance(listed, list):
            for el in listed:
                if isinstance(el, dict) and el.get("index") == target:
                    target_el = el
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        matched_item = None
        matched_reason = "description_match"
        matched_row_el = None
        for item in items:
            it_fold = _fold(item).strip()
            # Strip trailing price if comma-joined (e.g. "Trà Sữa Kem Trứng Khè M, 33.000")
            head = it_fold.split(",")[0].strip()
            if len(head) >= 4 and (head in aimed or any(tok in aimed for tok in [head] if len(tok) >= 4)):
                matched_item = item
                break
        if matched_item is None and target_el is not None and isinstance(listed, list):
            # Only infer adjacent row item when the tapped control is actually unlabeled
            # (e.g. an icon '+' button); a labeled control like 'Basket' is not an item button.
            target_own_text = str(target_el.get("text") or target_el.get("content_desc") or "").strip()
            target_is_unlabeled = not target_own_text or bool(target_el.get("ocr_label"))
            tb = target_el.get("bounds")
            if target_is_unlabeled and isinstance(tb, (list, tuple)) and len(tb) == 4:
                for el in listed:
                    if not isinstance(el, dict) or el is target_el:
                        continue
                    eb = el.get("bounds")
                    et = _fold(str(el.get("text") or ""))
                    if not (isinstance(eb, (list, tuple)) and len(eb) == 4) or len(et) < 4:
                        continue
                    if not any(_fold(it).split(",")[0].strip() in et or et in _fold(it) for it in items):
                        continue
                    if self._elements_share_row(target_el, el) or self._point_inside_box(target_el, el) or (
                        abs((tb[0] + tb[2]) / 2 - (eb[0] + eb[2]) / 2) <= max(150, abs(eb[2] - eb[0]))
                        and abs(eb[1] - tb[3]) <= 120
                    ):
                        matched_item = str(el.get("text") or "")
                        matched_reason = "adjacent_row_match"
                        matched_row_el = el
                        break
        if matched_item is None:
            return None

        chosen_items = getattr(self, "_chosen_pick_items", None) or set()
        if chosen_items:
            m_clean = _fold(self._strip_price_suffix(matched_item)).strip()
            m_head = m_clean.split(",")[0].strip()
            if m_clean in chosen_items or (m_head and m_head in chosen_items):
                return None  # User already chose this item via pick_item (b95ea0d0 Step 17)

        list_key = frozenset(_fold(it).strip() for it in items)
        if list_key in (getattr(self, "_pick_escape_screens", None) or set()):
            return None  # the user let the AI choose / skip on this list (L-100)

        refused = getattr(self, "_comparable_pick_refused", None)
        if not isinstance(refused, set):
            refused = self._comparable_pick_refused = set()
        sig = (frozenset(items), _fold(matched_item))
        if sig in refused:
            # L-100 step 1: resending the refused tap used to slip past the
            # question; now the system shows the user the list itself.
            self._pick_escape_request = {"items": list(items), "matched": matched_item, "list_key": list_key}
            self._last_guard_event = {
                "guard": "unasked_comparable_item",
                "reason": "resend_opens_pick_card",
                "target": target,
                "matched_item": matched_item,
                "candidate_count": len(items),
            }
            return "Tap not sent: the user is choosing from these items."
        refused.add(sig)
        self._last_guard_event = {
            "guard": "unasked_comparable_item",
            "reason": matched_reason,
            "target": target,
            "target_desc": args.get("target_description"),
            "matched_item": matched_item,
            "matched_index": matched_row_el.get("index") if isinstance(matched_row_el, dict) else None,
            "candidate_count": len(items),
        }
        examples = ", ".join(f"'{it[:40]}'" for it in items[:4])
        return (
            f"Tap not sent: comparable options ({examples}) are visible and you have not asked the user yet. "
            "Call ask_user_choice(kind='pick_item') so the user can choose, unless these are an unrelated "
            "feed on the way or the goal already names this exact item/selection rule (in which case send the tap again)."
        )

    async def _open_pick_escape_card(self, state: Any) -> str:
        """Show the user the comparable items the model tried to tap unasked (L-100 step 1).

        Returns the tool note for the refused tap. "Để AI tự chọn" (``auto``), or a
        typed instruction that names none of the items, frees this list for good.
        """
        req = getattr(self, "_pick_escape_request", None) or {}
        self._pick_escape_request = None
        items = [str(it) for it in req.get("items") or [] if str(it).strip()]
        list_key = req.get("list_key") or frozenset()
        if not items:
            return "Tap not sent: ask the user first with ask_user_choice(kind='pick_item')."
        cap = max(8, getattr(self, "_user_choice_max_options", 8) * 2)
        options = [{"id": str(i + 1), "label": it} for i, it in enumerate(items[:cap])]
        matched = str(req.get("matched") or "")
        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, waited_s = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind="pick_item",
            question="Chọn mục nào trong danh sách này?",
            options=options,
            reason=f"AI định bấm '{matched[:60]}' mà chưa hỏi bạn.",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
        )
        timing = getattr(self, "_turn_timing", None)
        if isinstance(timing, dict):
            timing["user_wait_s"] = round(float(timing.get("user_wait_s") or 0.0) + waited_s, 3)
        if getattr(self, "_wf", None) is not None:
            self._wf.note_user_choice()
        self._force_image = True

        ans_type = answer.get("type")
        labels: list[str] = []
        if ans_type in ("option", "options"):
            labels = [str(x) for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else [])) if x]
        elif ans_type == "custom":
            hit = self._match_custom_pick(self._label_fold(answer.get("text")), options)
            if hit:
                labels = [hit]
        if labels:
            chosen = getattr(self, "_chosen_pick_items", None)
            if not isinstance(chosen, set):
                chosen = self._chosen_pick_items = set()
            chosen.update(self._label_fold(lb) for lb in labels)
            note = (
                "Tap not sent: the user was shown these items and chose "
                + ", ".join(f"'{lb}'" for lb in labels)
                + ". Tap that item on the current screen (re-locate it by its name)."
            )
        else:
            escaped = getattr(self, "_pick_escape_screens", None)
            if not isinstance(escaped, set):
                escaped = self._pick_escape_screens = set()
            escaped.add(list_key)
            if ans_type == "custom":
                text = str(answer.get("text") or "").strip()
                ledger_ = getattr(self.ctx, "transcript_ledger", None)
                self._note_user_instruction(text, ledger_.elapsed_label() if ledger_ is not None else "")
                note = f"Tap not sent: the user answered instead: '{text}'. Follow that."
            elif ans_type == "manual":
                note = "Tap not sent: the user is operating the phone; look at the new screen before acting."
            else:
                note = (
                    "Tap not sent: the user lets you choose here. Pick what best fits the goal, state "
                    "the deciding criterion in your thought, then tap it."
                )
        sdir, sid = self._diagnostic_log_target()
        log_diagnostic_event(
            "Pick escape card",
            [f"matched={matched!r}", f"answer={ans_type}", f"labels={labels!r}", f"n_items={len(items)}"],
            session_dir=sdir,
            session_id=sid,
        )
        return note

