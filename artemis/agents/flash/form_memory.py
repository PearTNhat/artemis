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

"""Form-selection memory, reminder, re-ask, and tick-evidence mixin for FlashRunner."""

from typing import Any

from artemis.agents.flash.form_errors import open_required_items
from artemis.agents.flash.required_field_guard import is_bottom_cta
from artemis.agents.flash.svg_choice import whole_headings
from artemis.agents.flash.tap_targets import tap_targets
from artemis.agents.flash.tick_pixels import control_boxes, tick_change

from artemis.mcp.screen_effect import action_had_no_effect


_MIN_SHIFT_MATCHES = 2  # texts that must agree on one content shift


def radio_shows_empty(label_el: dict, row_els: list[dict]) -> bool:
    """The row's radio is drawn empty: the reader marked it ``unchecked`` and nothing on the row is on."""
    radios = [e for e in [label_el, *row_els] if isinstance(e, dict) and e.get("data_kind") == "radio"]
    if not radios:
        return False
    for e in radios:
        tokens = set(str(e.get("data_state") or "").split())
        if "unchecked" not in tokens or e.get("checked") is True or e.get("selected") is True:
            return False
    return True


def _content_shift(
    pre_list: list[dict], post_list: list[dict], fold: Any, direction: Any = None
) -> int | None:
    """Vertical shift of the scrolled content between two screens, or ``None``.

    Proven by at least ``_MIN_SHIFT_MATCHES`` texts that appear once on each
    screen, contain a letter (prices like "+7.000" repeat on every row) and
    all moved by the same non-zero amount, in the swipe's direction. A list
    repeated across groups (the same toppings per cup) can only line up by
    chance after a jump of a whole group, and then the next group's title
    would have been on one of the two screens: with no title on either, a
    consistent shift means the same rows moved (review of L-110).
    """

    def _unique(els: list[dict]) -> dict[str, tuple]:
        seen: dict[str, list[tuple]] = {}
        for e in els:
            b = e.get("bounds") if isinstance(e, dict) else None
            t = fold(e.get("text") or e.get("content_desc")) if isinstance(e, dict) else ""
            if t and any(c.isalpha() for c in t) and isinstance(b, (list, tuple)) and len(b) == 4:
                seen.setdefault(t, []).append(tuple(int(v) for v in b))
        return {t: bs[0] for t, bs in seen.items() if len(bs) == 1}

    pre, post = _unique(pre_list), _unique(post_list)
    shifts = [post[t][1] - pre[t][1] for t in pre.keys() & post.keys() if post[t][1] != pre[t][1]]
    if len(shifts) < _MIN_SHIFT_MATCHES:
        return None
    shifts.sort()
    mid = shifts[len(shifts) // 2]
    agree = [d for d in shifts if abs(d - mid) <= 4]
    if len(agree) < _MIN_SHIFT_MATCHES or len(agree) * 2 < len(shifts):
        return None
    d = str(direction or "").lower()
    if (d == "down" and mid > 0) or (d == "up" and mid < 0):
        return None  # rows moved against the swipe: not the same rows
    return mid


class FormMemoryMixin:
    """Tracks answered ``form_options`` groups, tick evidence, and CTA guards."""

    #: CTA refusals for never-seen form picks on an unchanged screen before the
    #: guard gives up (L-100): keeps a form with unreadable rows from trapping.
    _FORM_UNSEEN_MAX_REFUSALS = 4

    @staticmethod
    def _tap_in_bottom_band(args: dict, elements: list[dict], screen_h: int) -> bool:
        """True when a tap lands in the bottom 15% of the screen (primary CTA band)."""
        targ = (args or {}).get("target")
        if isinstance(targ, list) and len(targ) == 1:
            targ = targ[0]
        if isinstance(targ, int) and not isinstance(targ, bool):
            el = next((e for e in elements if isinstance(e, dict) and e.get("index") == targ), None)
            b = el.get("bounds") if isinstance(el, dict) else None
            return bool(isinstance(b, (list, tuple)) and len(b) == 4 and b[1] >= screen_h * 0.85)
        if isinstance(targ, (list, tuple)) and len(targ) >= 2:
            try:
                return float(targ[1]) >= 850  # normalized 0-1000
            except (TypeError, ValueError):
                return False
        seq = (args or {}).get("sequence") or []
        if seq and isinstance(seq[-1], (list, tuple)) and len(seq[-1]) >= 2:
            try:
                return float(seq[-1][1]) >= 850
            except (TypeError, ValueError):
                return False
        return False

    def _update_form_selection_evidence(
        self,
        pre_elements: list[dict],
        post_elements: list[dict] | None,
        name: str,
        args: dict,
        exec_result: Any,
        state: Any,
        *,
        pre_shot: Any = None,
        post_shot: Any = None,
    ) -> str | None:
        """Track whether user-selected form options appear checked after actions.

        ``pre_shot`` / ``post_shot`` (screenshots around the action) let a tap
        on a row whose control exposes no checked state count as ticked when
        the control visibly fills (L-111).
        """
        pending = getattr(self, "_pending_form_selections", None)
        if not pending or not isinstance(post_elements, list):
            return None
        from artemis.mcp.action_executor import _fold

        meta = getattr(exec_result, "metadata", None) or {}
        no_effect = action_had_no_effect(getattr(exec_result, "text_summary", ""), meta)
        boxes = [e["bounds"] for e in post_elements if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)

        tap_action = name in ("click", "click_sequence", "long_press")
        action_ok = getattr(exec_result, "status", "") == "success"

        def _txt(e: dict) -> str:
            return _fold(self._strip_price_suffix(str(e.get("text") or e.get("content_desc") or ""))).strip()

        def _box(e: dict) -> tuple[int, int, int, int] | None:
            b = e.get("bounds") if isinstance(e, dict) else None
            if isinstance(b, (list, tuple)) and len(b) == 4:
                return int(b[0]), int(b[1]), int(b[2]), int(b[3])
            return None

        pre_list = [e for e in (pre_elements or []) if isinstance(e, dict) and not e.get("is_keyboard")]
        post_list = [e for e in post_elements if isinstance(e, dict) and not e.get("is_keyboard")]
        pending_folds = {
            _fold(self._strip_price_suffix(sel.get("label", ""))).strip() for sel in pending
        } - {""}

        # The form was left (CTA succeeded, BACK, sheet closed): the selections
        # belong to a screen that no longer exists, so stop guarding them. Only a
        # successful tap/BACK that REPLACED the screen counts; a scroll that hides
        # the labels is not leaving the form.
        if action_ok and (tap_action or name == "press_key"):
            pre_texts = {_txt(e) for e in pre_list} - {""}
            post_texts = {_txt(e) for e in post_list} - {""}
            pre_had = bool(pending_folds & pre_texts)
            post_has = bool(pending_folds & post_texts)
            # The CTA is often tapped while the chosen rows are scrolled out of
            # view, so a tap in the bottom bar band (or BACK) counts as leaving the
            # form even when no chosen label was visible right before it.
            left_via_bottom = name == "press_key" or self._tap_in_bottom_band(args, pre_list, sh)
            if (pre_had or left_via_bottom) and pre_texts:
                shared = len(pre_texts & post_texts) / max(1, len(pre_texts))
                # L-100: a CTA tap that makes the app jump to a group still
                # missing a pick changes most of the screen too; that is the
                # same form. With the form remembered, its titles / unpicked
                # options decide (a cart may repeat the picked labels);
                # otherwise a picked label still on screen means the form.
                shows = self._screen_shows_form(post_list) if shared < 0.3 else True
                if shows is False or (shows is None and not post_has):
                    self._clear_form_memory()
                    return None

        # Small non-OCR nodes before the action, keyed by position. A node counts
        # as a NEW tick indicator only when the option label itself did not move
        # (a scroll shifts every node and must never verify anything).
        pre_small_sigs = {
            b
            for e in pre_list
            if not e.get("is_ocr")
            and (b := _box(e)) is not None
            and (b[2] - b[0]) <= sw * 0.12
            and (b[3] - b[1]) <= sh * 0.08
        }
        pre_label_boxes: dict[str, list[tuple[int, int, int, int]]] = {}
        for e in pre_list:
            t = _txt(e)
            b = _box(e)
            if t and b is not None and t in pending_folds:
                pre_label_boxes.setdefault(t, []).append(b)
        tol = max(6, int(sh * 0.004))

        tap_desc = _fold(str(args.get("target_description") or ""))
        target_el = None
        targ = args.get("target")
        if isinstance(targ, list) and len(targ) == 1:
            targ = targ[0]
        if isinstance(targ, int) and not isinstance(targ, bool):
            target_el = next((e for e in pre_list if e.get("index") == targ), None)
        target_ids = [targ] if isinstance(targ, int) and not isinstance(targ, bool) else []
        target_ids += [t for t in (args.get("targets") or []) if isinstance(t, int) and not isinstance(t, bool)]
        target_els = [e for e in pre_list if e.get("index") in target_ids]
        for d in args.get("target_descriptions") or []:
            tap_desc += " " + _fold(str(d or ""))

        # L-110: the group filling a screen that shows no group title.
        carried = self._carry_form_scroll_group(pre_list, post_list, name, args)
        bottom_note: str | None = None
        other_group_taps: list[tuple[dict, str]] = []  # (pick, group the tapped row is in)
        for sel in pending:
            lbl_fold = _fold(self._strip_price_suffix(sel.get("label", ""))).strip()
            if not lbl_fold:
                continue
            want_group = self._label_fold(sel.get("group"))
            # L-103: the same option name may sit in several groups (a topping
            # list per cup); a row under another group's visible title is not
            # this pick.
            # With no group title on screen, a name listed in several groups
            # cannot be placed: it is not evidence for any one of them.
            ambiguous = sum(
                1
                for g in ((getattr(self, "_form_memory", None) or {}).get("groups") or [])
                if lbl_fold in {self._label_fold(o) for o in g.get("options") or []}
            ) > 1
            label_els = []
            for e in post_list:
                if _txt(e) != lbl_fold:
                    continue
                owner = self._owning_form_group(e, post_list) if want_group else None
                if want_group and owner is None and carried:
                    owner = carried
                if want_group and owner not in (None, want_group):
                    if (
                        tap_action
                        and action_ok
                        and not sel.get("tapped")
                        and (
                            any(self._elements_share_row(t, e) or t is e for t in target_els)
                            if target_els
                            else lbl_fold in tap_desc
                        )
                    ):
                        other_group_taps.append((sel, owner))
                    continue
                if want_group and owner is None and ambiguous:
                    continue
                label_els.append(e)
            if not label_els:
                continue
            sel["seen"] = True
            for le in label_els:
                lb = _box(le)
                if lb is None:
                    continue
                # Accessibility state is evidence on any screen.
                if str(le.get("checked") or "").strip().lower() == "true" or str(le.get("selected") or "").strip().lower() == "true":
                    sel["verified"] = True
                row_els = [e for e in post_list if e is not le and self._elements_share_row(le, e)]
                for rc in row_els:
                    if str(rc.get("checked") or "").strip().lower() == "true" or str(rc.get("selected") or "").strip().lower() == "true":
                        sel["verified"] = True
                if sel.get("verified") and want_group and not (tap_action and action_ok):
                    # L-217: a radio pick shown empty under its own group's title was never ticked there:
                    # the applier ticked a twin group's row (run 21687d99: Cup 1's pick sat in Cup 2) and
                    # the card then told the model every pick was done
                    if radio_shows_empty(le, row_els) and self._owning_form_group(le, post_list) == want_group:
                        sel["verified"] = False
                        sel["tapped"] = False
                label_still = any(
                    all(abs(a - b) <= tol for a, b in zip(pb, lb)) for pb in pre_label_boxes.get(lbl_fold, [])
                )
                if tap_action and action_ok and label_still and (
                    any(self._elements_share_row(t, le) or t is le for t in target_els)
                    if target_els
                    else lbl_fold in tap_desc
                ):
                    sel["tapped"] = True
                    if pre_shot is not None and post_shot is not None:
                        # L-111: no checked state in the tree; the control's pixels decide.
                        row_boxes = [
                            rb for rc in row_els
                            if not _txt(rc) and not rc.get("is_ocr") and (rb := _box(rc)) is not None
                        ]
                        # The label may sit a few pixels off on the screen before (within tol):
                        # crop the screenshot before at the row's old place.
                        old_lb = min(
                            pre_label_boxes.get(lbl_fold, []) or [lb], key=lambda pb: abs(pb[1] - lb[1])
                        )
                        dy = old_lb[1] - lb[1]
                        post_boxes = control_boxes(lb, row_boxes, sw)
                        pre_boxes = [(b[0], b[1] + dy, b[2], b[3] + dy) for b in post_boxes]
                        change = tick_change(pre_shot, post_shot, post_boxes, sw, pre_boxes=pre_boxes)
                        if change == "filled":
                            sel["verified"] = True
                        elif change == "cleared":
                            sel["verified"] = False
                if tap_action and action_ok and label_still:
                    row_top, row_bot = lb[1] - int(sh * 0.015), lb[3] + int(sh * 0.015)
                    for rc in row_els:
                        rb = _box(rc)
                        if (
                            rb is not None
                            and not rc.get("is_ocr")
                            and (rb[2] - rb[0]) <= sw * 0.12
                            and (rb[3] - rb[1]) <= sh * 0.08
                            and rb[2] <= lb[0] + sw * 0.05
                            and rb[1] >= row_top
                            and rb[3] <= row_bot
                            and rb not in pre_small_sigs
                        ):
                            # A small indicator appeared beside this unmoved label after a tap.
                            sel["verified"] = True
                if no_effect and name in ("click", "long_press"):
                    tapped_this = (lbl_fold in tap_desc) or (target_el is not None and self._elements_share_row(target_el, le))
                    if tapped_this and lb[3] >= sh * 0.82:
                        sel["no_effect_near_bottom"] = True
                        bottom_note = (
                            f"Note: '{sel['label']}' sits close to the bottom bar where taps can be clipped; "
                            "scroll gently (direction='down') to lift it clear of the bottom bar before tapping again."
                        )
        mis_note = self._other_group_tap_note(other_group_taps, post_list)
        if mis_note:
            return f"{bottom_note} {mis_note}" if bottom_note else mis_note
        return bottom_note

    def _other_group_tap_note(self, taps: list[tuple[dict, str]], elements: list[dict]) -> str | None:
        """The tapped row has a picked name but sits in another group (L-112)."""
        mem = getattr(self, "_form_memory", None) or {}
        names = {self._label_fold(g.get("title")): str(g.get("title") or "") for g in mem.get("groups") or []}
        notes = []
        for sel, owner in taps:
            if sel.get("tapped") or sel.get("verified"):
                continue
            where = self._form_group_direction(str(sel.get("group") or ""), elements)
            hint = {"above": " Its rows are above: swipe direction='up'.", "below": " Its rows are below: swipe direction='down'."}.get(where or "", "")
            notes.append(
                f"Note: that tap was on '{sel['label']}' of group '{names.get(owner, owner)}' (the rows under that title), "
                f"not of '{sel.get('group')}'. '{sel.get('group')}' → '{sel['label']}' is still to tap.{hint}"
            )
        return " ".join(notes[:2]) or None

    def _commit_form_refusal(self) -> None:
        """Count the refusal the last ``_check_pending_form_selections_guard`` found (L-229)."""
        pending = getattr(self, "_form_refusal_to_commit", None)
        self._form_refusal_to_commit = None
        if not pending:
            return
        kind, key = pending
        if kind == "count":
            counts = getattr(self, "_form_unseen_refusals", None)
            if not isinstance(counts, dict):
                counts = self._form_unseen_refusals = {}
            counts[key] = counts.get(key, 0) + 1
        else:
            refused = getattr(self, "_form_selection_refused", None)
            if not isinstance(refused, set):
                refused = self._form_selection_refused = set()
            refused.add(key)

    def _check_pending_form_selections_guard(
        self,
        name: str,
        args: dict,
        state: Any,
        *,
        index_elements: list[dict] | None = None,
        context: str = "cta",
        commit: bool = True,
    ) -> str | None:
        """Refuse once if user-selected form options were never seen or failed near bottom bar.

        ``commit=False`` only looks: the refusal is not counted until ``_commit_form_refusal`` (L-229), so a
        refusal the system then resolves by re-ticking the picks itself never spends the model's budget."""
        self._form_refusal_to_commit = None
        pending = getattr(self, "_pending_form_selections", None)
        if not pending:
            return None
        if context == "complete":
            if str((args or {}).get("status", "")).lower() != "completed":
                return None
        elif name not in ("click", "click_sequence", "press_key"):
            return None

        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list) or not listed:
            return None
        from artemis.mcp.action_executor import _fold

        # A tapped switch / tick whose state the current screen reports as on counts as applied: the pixel check
        # can miss it when the tap also moved the rows (device run 260b9219, L-198)
        for sel in pending:
            if sel.get("verified") or not sel.get("tapped"):
                continue
            want = _fold(self._strip_price_suffix(sel.get("label", ""))).strip()
            if want and any(
                isinstance(e, dict) and e.get("checked") is True
                and _fold(str(e.get("text") or e.get("label") or "")).strip() == want
                for e in listed
            ):
                sel["verified"] = True
        boxes = [e["bounds"] for e in listed if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
        sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)

        if context == "cta":
            # Guard either a primary bottom bar CTA or an accidental form-exit action
            # (top-band icon at y <= 0.15H, or press_key BACK) while picks remain unapplied.
            is_bottom_cta = False
            is_exit_form = False
            if name == "press_key":
                key_val = str((args or {}).get("key") or "").strip().lower()
                if key_val in ("back", "keycode_back"):
                    is_exit_form = True
            elif name in ("click", "click_sequence"):
                # every point of the action counts, index or coordinate, whatever its place in a
                # click_sequence (L-228/L-229: one resolver, shared with the other tap guards)
                for targ in tap_targets(name, args, listed, sw, sh):
                    tb = (targ.element or {}).get("bounds")
                    if targ.element is None:
                        # nothing known under the point: its place on screen is all there is (L-229: a point on a
                        # known row is judged by that row, so a checkbox near the bottom is not a CTA)
                        if targ.point is not None and targ.point[1] >= 850:
                            is_bottom_cta = True
                    elif isinstance(tb, (list, tuple)) and len(tb) == 4:
                        kind = str(targ.element.get("data_kind") or targ.element.get("kind") or "").lower()
                        if kind in ("checkbox", "radio", "switch", "input"):
                            continue  # a choice or a field is never the CTA, wherever it sits (L-229)
                        if tb[1] >= sh * 0.85 and (tb[2] - tb[0]) >= sw * 0.25:
                            is_bottom_cta = True
                        elif (
                            str(targ.element.get("data_kind") or targ.element.get("kind") or "").lower() == "icon"
                            and tb[1] <= sh * 0.15
                            and (tb[2] - tb[0]) <= sw * 0.15
                        ):
                            is_exit_form = True
            if not is_bottom_cta and not is_exit_form:
                return None
            if is_exit_form and not is_bottom_cta:  # a sequence with both is held as a CTA, the stricter one (L-229)
                missing_exit = [sel for sel in pending if not sel.get("verified")]
                if not missing_exit:
                    return None
                # paused once, passed on a resend: decided by guard_policy for every tap guard (L-227)
                self._last_guard_event = {
                    "guard": "pending_form_selections",
                    "context": "exit_form",
                    "unverified": [sel["label"] for sel in missing_exit],
                }
                names = ", ".join(f"'{sel['label']}'" for sel in missing_exit[:6])
                return (
                    f"Action paused: you are still on the form with unapplied user choices ({names}). "
                    "Pressing Back or a top-bar icon may close the form and discard them. "
                    "Apply the remaining choices first, or send the same action again if you intentionally want to leave."
                )

        # Any user pick without evidence of being applied: never seen (below the
        # fold), seen but not tapped, or tapped without effect. Refused once per
        # set, so an app that exposes no tick signal at all costs one turn only.
        missing = [sel for sel in pending if not sel.get("verified")]
        if not missing:
            return None

        # A tap advisory must never spend a completion check, or vice versa (L-226).
        sig = (context, frozenset((sel.get("group"), sel["label"]) for sel in missing))
        refused = getattr(self, "_form_selection_refused", None)
        if not isinstance(refused, set):
            refused = self._form_selection_refused = set()
        # L-103: a pick passed on screen but never tapped is as unapplied as one
        # never seen: one resend of the CTA must not skip it (run 62a3f568).
        unseen_now = [sel for sel in missing if not sel.get("seen")]
        untapped = [sel for sel in missing if sel.get("seen") and not sel.get("tapped")]
        unseen_now = unseen_now + untapped
        if unseen_now:
            # L-100/L-104: a pick never seen or never tapped is refused until the
            # hard cap. Moving the screen no longer releases it: in run ec488adf
            # the model scrolled UP (away from cup 2's toppings, which lay below)
            # and the CTA then passed with three picks never applied. The cap
            # keeps a form whose rows are never readable from trapping the run.
            counts = getattr(self, "_form_unseen_refusals", None)
            if not isinstance(counts, dict):
                counts = self._form_unseen_refusals = {}
            # one budget per set of unapplied picks: refusals spent on pick A must not use up pick B's (L-228)
            budget = (context, frozenset((sel.get("group"), sel["label"]) for sel in unseen_now))
            if counts.get(budget, 0) >= self._FORM_UNSEEN_MAX_REFUSALS:
                return None
            self._form_refusal_to_commit = ("count", budget)
        elif context == "cta":
            pass  # only "tapped, no tick seen" left, a guess: guard_policy pauses once, then the user says (L-268)
        elif sig in refused:
            return None
        else:
            # Only the seen-but-unticked refusal is once per set: a refusal for a
            # never-seen pick must not use up the later "no tick seen" one.
            self._form_refusal_to_commit = ("once", sig)
        if commit:
            self._commit_form_refusal()
        self._last_guard_event = {
            "guard": "pending_form_selections",
            "context": context,
            # a pick of the user never tapped is a fact, not a guess: guard_policy does not release it on a resend
            # (L-103/L-104: runs 62a3f568, ec488adf added the item without the user's choices); the hard cap does
            "unapplied_user_choice": bool(unseen_now),
            "unverified": [sel["label"] for sel in missing],
            "reasons": [
                "no_effect_near_bottom"
                if sel.get("no_effect_near_bottom")
                else (
                    ("seen_not_confirmed" if sel.get("tapped") else "seen_not_tapped")
                    if sel.get("seen")
                    else "not_seen_yet"
                )
                for sel in missing
            ],
        }
        never_seen = [sel for sel in missing if not sel.get("seen")]
        unconfirmed = [sel["label"] for sel in missing if sel.get("seen") and sel.get("tapped")]
        parts = []
        if never_seen:
            parts.append(
                "not on screen yet (scroll to them): "
                + ", ".join(self._form_pick_phrase(sel, listed, with_direction=True) for sel in never_seen[:8])
            )
        if untapped:
            parts.append(
                "passed on screen but never tapped (go back to them and tap each one): "
                + ", ".join(self._form_pick_phrase(sel, listed, with_direction=True) for sel in untapped[:8])
            )
        if unconfirmed:
            parts.append(
                "tapped but no tick seen (if it sits under a bottom bar, scroll gently first and tap again): "
                + ", ".join(f"'{t}'" for t in unconfirmed[:8])
            )
        return (
            "Action paused: the user's form choices are not all applied yet - "
            + "; ".join(parts)
            + ". Check the screenshot: if they already show as selected, repeat this action."
        )

    # --- L-100: memory of an answered form (groups, order, picks) ---

    def _clear_form_memory(self) -> None:
        """The form was left: forget its picks, groups and refusal history."""
        self._pending_form_selections = []
        self._pending_form_extras = {}
        self._form_selection_refused = set()
        self._form_memory = None
        self._form_probe_map = None
        self._form_unseen_refusals = {}
        self._form_scroll_group = None

    def _label_fold(self, text: Any) -> str:
        from artemis.mcp.action_executor import _fold

        return _fold(self._strip_price_suffix(str(text or ""))).strip()

    def _remember_form_answer(self, norm_args: dict[str, Any], answer: dict[str, Any]) -> None:
        """Keep the answered form's groups in screen order with the user's picks."""
        chosen_by_title: dict[str, list[str]] = {}
        for gs in answer.get("group_selections") or []:
            if isinstance(gs, dict):
                chosen_by_title[str(gs.get("title") or "")] = [
                    str(x) for x in (gs.get("labels") or []) if str(x or "").strip()
                ]
        groups: list[dict[str, Any]] = []
        by_title: dict[str, dict[str, Any]] = {}
        for opt in norm_args.get("options") or []:
            if not isinstance(opt, dict) or "kind" in opt or not opt.get("label"):
                continue
            title = str(opt.get("group") or "").strip()
            g = by_title.get(title)
            if g is None:
                new_g: dict[str, Any] = {"title": title, "options": [], "chosen": []}
                g = by_title[title] = new_g
                groups.append(g)
            g["options"].append(str(opt["label"]))
            if opt.get("unavailable"):
                g.setdefault("unavailable", []).append(str(opt["label"]))
        before = [dict(g) for g in norm_args.get("answered_groups") or []]
        if not groups and not before:
            self._form_memory = None
            return
        if chosen_by_title:
            for g in groups:
                g["chosen"] = list(chosen_by_title.get(g["title"], []))
        else:
            picked = [str(x) for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else []))]
            for g in groups:
                g["chosen"] = [lb for lb in picked if lb in g["options"]]
        rules = {str(g.get("title") or "").strip(): g for g in norm_args.get("groups") or [] if isinstance(g, dict)}
        for g in groups:
            rule = rules.get(g["title"]) or {}
            g["multi_select"], g["max_select"] = rule.get("multi_select"), rule.get("max_select")
        notes = getattr(getattr(self, "user_rules", None), "notes", None) or []
        self._form_memory = {"groups": [*before, *groups], "auto_answered": set(), "notes_at_answer": len(notes)}
        self._form_unseen_refusals = {}

    def _visible_text_folds(self, elements: list[dict] | None) -> set[str]:
        return {
            t
            for e in (elements or [])
            if isinstance(e, dict) and not e.get("is_keyboard")
            and (t := self._label_fold(e.get("text") or e.get("content_desc")))
        }

    def _screen_shows_form(self, elements: list[dict] | None) -> bool | None:
        """Whether the answered form is on screen; ``None`` when no form is remembered.

        On the form: an element whose FULL text is one of its group titles, or at
        least two of its options the user did NOT pick (a cart or checkout repeats
        only the picked ones). Exact matches only: substrings would count summary
        lines that quote an option.
        """
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not mem.get("groups"):
            return None
        texts = self._visible_text_folds(elements)
        titles = {self._label_fold(g.get("title")).rstrip(" *") for g in mem["groups"]} - {""}
        if titles & {t.rstrip(" *") for t in texts}:  # the required mark is read only sometimes (L-334)
            return True
        unpicked: set[str] = set()
        for g in mem["groups"]:
            chosen = {self._label_fold(c) for c in g.get("chosen") or []}
            unpicked |= {self._label_fold(o) for o in g.get("options") or []} - chosen
        unpicked.discard("")
        return len(unpicked & texts) >= 2

    #: Bounds (0-1000 of the height) of one anchored form swipe.
    _FORM_SWIPE_MIN_NORM = 150
    _FORM_SWIPE_MAX_NORM = 400
    #: Room kept above the anchor after the swipe (0-1000 of the height).
    _FORM_SWIPE_ANCHOR_MARGIN_NORM = 40

    def _form_swipe_anchor(self, elements: list[dict] | None) -> dict | None:
        """The lowest labeled row still clearly visible (not under a bottom bar)."""
        mem = getattr(self, "_form_memory", None)
        names: set[str] = set()
        if isinstance(mem, dict):
            for g in mem.get("groups") or []:
                names.add(self._label_fold(g.get("title")))
                names |= {self._label_fold(o) for o in g.get("options") or []}
        names.discard("")
        best = None
        for e in elements or []:
            if not isinstance(e, dict) or e.get("is_keyboard") or e.get("is_ocr") or e.get("under_bar"):
                continue
            b = e.get("bounds")
            if not (isinstance(b, (list, tuple)) and len(b) == 4):
                continue
            if self._label_fold(e.get("text")) not in names:
                continue
            if best is None or b[1] > best["bounds"][1]:
                best = e
        return best

    def _form_swipe_override(self, name: str, args: dict, elements: list[dict] | None = None) -> dict | None:
        """L-105: an anchored swipe while the user's picks are not all applied.

        A model swipe of 538\u2030 (run 6f8514ba turn 14) left no row in common
        between the two screens and skipped the pick 'Trà Lựu Đỏ Thạch Dừa M'.
        The anchor is the lowest form row still clearly visible; the swipe may
        carry it up to the topmost form row on screen, never past it, so the
        anchor stays on the next screen and nothing between is skipped. The
        anchor is returned with the override for the after-swipe check.
        """
        if name != "swipe" or not isinstance(args, dict) or args.get("direction") not in ("down", "up"):
            return None
        if any(args.get(k) is not None for k in ("start", "end", "coordinates", "from", "to")):
            return None
        pending = getattr(self, "_pending_form_selections", None) or []
        if not any(isinstance(sel, dict) and not sel.get("verified") for sel in pending):
            return None
        span = self._FORM_SWIPE_MAX_NORM
        anchor = None
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0)
        if args.get("direction") == "down" and sh > 0:
            anchor = self._form_swipe_anchor(elements)
            mem_names = set()
            mem = getattr(self, "_form_memory", None) or {}
            for g in mem.get("groups") or []:
                mem_names.add(self._label_fold(g.get("title")))
                mem_names |= {self._label_fold(o) for o in g.get("options") or []}
            tops = [
                e["bounds"][1]
                for e in elements or []
                if isinstance(e, dict)
                and isinstance(e.get("bounds"), (list, tuple))
                and len(e["bounds"]) == 4
                and self._label_fold(e.get("text")) in mem_names - {""}
            ]
            if anchor is not None and tops:
                room = (anchor["bounds"][1] - min(tops)) * 1000.0 / sh - self._FORM_SWIPE_ANCHOR_MARGIN_NORM
                span = int(max(self._FORM_SWIPE_MIN_NORM, min(self._FORM_SWIPE_MAX_NORM, room)))
        ov: dict = {"max_span_norm": span, "duration": 550}
        if anchor is not None:
            ov["anchor_text"] = str(anchor.get("text") or "")
        return ov

    def _form_swipe_overshoot_note(self, override: dict | None, post_elements: list[dict] | None) -> str | None:
        """After an anchored swipe: the anchor row gone means rows were skipped."""
        text = (override or {}).get("anchor_text")
        if not text or not isinstance(post_elements, list) or not post_elements:
            return None
        want = self._label_fold(text)
        if any(isinstance(e, dict) and self._label_fold(e.get("text")) == want for e in post_elements):
            return None
        return (
            f"Note: this scroll went further than planned: '{text}', the last row seen before it, is no longer "
            "on screen, so rows between may have been skipped. Swipe direction='up' once to check them before "
            "going on."
        )

    def _owning_form_group(self, el: dict, elements: list[dict]) -> str | None:
        """Folded title of the remembered form group that ``el`` belongs to.

        The nearest group title visible above ``el``. With none above (that
        title scrolled off the top), the group listed just before the nearest
        title visible below it. ``None`` when neither decides.
        """
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict):
            return None
        order = [self._label_fold(g.get("title")) for g in mem.get("groups") or []]
        titles = set(order) - {""}
        eb = el.get("bounds") if isinstance(el, dict) else None
        if not titles or not (isinstance(eb, (list, tuple)) and len(eb) == 4):
            return None
        name = self._label_fold(el.get("text") or el.get("content_desc"))
        listed_in = [t for t, g in zip(order, mem.get("groups") or [])
                     if name and name in {self._label_fold(o) for o in g.get("options") or []}]
        if len(listed_in) == 1 and listed_in[0]:
            return listed_in[0]  # the form was read once; the title on screen may be cut or read in pieces (L-341)
        above: tuple[int, str] | None = None
        below: tuple[int, str] | None = None
        for e in whole_headings(elements):
            if not isinstance(e, dict) or e is el:
                continue
            t = self._label_fold(e.get("text") or e.get("content_desc"))
            b = e.get("bounds")
            if t not in titles or not (isinstance(b, (list, tuple)) and len(b) == 4):
                continue
            if b[1] <= eb[1]:
                if above is None or b[1] > above[0]:
                    above = (b[1], t)
            elif below is None or b[1] < below[0]:
                below = (b[1], t)
        if above:
            return above[1]
        if below:
            pos = order.index(below[1])
            return order[pos - 1] or None if pos > 0 else None
        return None

    def _carry_form_scroll_group(
        self, pre_list: list[dict], post_list: list[dict], name: str, args: dict
    ) -> str | None:
        """Folded title of the group filling a screen that shows no group title (L-110).

        A long group fills the whole screen once its title scrolls off the top;
        an option listed in several groups (a topping per cup) then has no
        owner. The group is carried from the screen before: the lowest title
        it showed after a swipe ``down``, the group before its topmost title
        after a swipe ``up``, unchanged when neither screen shows a title.
        Carried only when the content provably scrolled less than a screen
        (``_content_shift``); a swipe that may have jumped past a title drops
        it. Taps keep it.
        """
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict):
            self._form_scroll_group = None
            return None
        order = [self._label_fold(g.get("title")) for g in mem.get("groups") or []]
        titles = set(order) - {""}
        old = getattr(self, "_form_scroll_group", None)

        def _titles_on(els: list[dict]) -> list[tuple[int, str]]:
            out = []
            for e in whole_headings(els):
                b = e.get("bounds") if isinstance(e, dict) else None
                t = self._label_fold(e.get("text") or e.get("content_desc")) if isinstance(e, dict) else ""
                if t in titles and isinstance(b, (list, tuple)) and len(b) == 4:
                    out.append((int(b[1]), t))
            return sorted(out)

        post_titles = _titles_on(post_list)
        if post_titles:
            # The rows below the lowest title belong to it; a later swipe down carries it.
            self._form_scroll_group = post_titles[-1][1]
            return self._form_scroll_group
        if name != "swipe":
            return old
        if _content_shift(pre_list, post_list, self._label_fold, (args or {}).get("direction")) is None:
            self._form_scroll_group = None
            return None
        pre_titles = _titles_on(pre_list)
        direction = str((args or {}).get("direction") or "").lower()
        if not pre_titles:
            new = old
        elif direction == "down":
            new = pre_titles[-1][1]
        elif direction == "up":
            pos = order.index(pre_titles[0][1])
            new = (order[pos - 1] or None) if pos > 0 else None
        else:
            new = None
        self._form_scroll_group = new
        return new

    def _form_group_direction(self, group_title: str, elements: list[dict] | None) -> str | None:
        """'below' / 'above' when ``group_title`` lies past the groups on screen."""
        mem = getattr(self, "_form_memory", None)
        if not isinstance(mem, dict) or not group_title:
            return None
        groups = mem.get("groups") or []
        want = self._label_fold(group_title)
        pos = next((i for i, g in enumerate(groups) if self._label_fold(g.get("title")) == want), None)
        if pos is None:
            return None
        texts = self._visible_text_folds(elements)
        # An option listed in several groups (the same drinks per cup) does not
        # tell which of them is on screen (run a0238577): only options of one
        # group count, plus the groups the visible rows are placed in.
        option_groups: dict[str, set[int]] = {}
        for i, g in enumerate(groups):
            for o in g.get("options") or []:
                option_groups.setdefault(self._label_fold(o), set()).add(i)
        unique = {o for o, gs in option_groups.items() if len(gs) == 1}
        titles = [self._label_fold(g.get("title")) for g in groups]
        owners: set[int] = set()
        for e in elements or []:
            t = self._label_fold(e.get("text") or e.get("content_desc")) if isinstance(e, dict) else ""
            if t in option_groups and t not in unique:
                owner = self._owning_form_group(e, elements or [])
                if owner in titles:
                    owners.add(titles.index(owner))
        visible = sorted(
            {
                i
                for i, g in enumerate(groups)
                if (titles[i] in texts)
                or ({self._label_fold(o) for o in g.get("options") or []} & texts & unique)
            }
            | owners
        )
        if not visible or pos in visible:
            return None
        if pos > max(visible):
            return "below"
        if pos < min(visible):
            return "above"
        return None

    def _form_row_direction(self, sel: dict, elements: list[dict] | None) -> str | None:
        """'above' / 'below' for a pick whose group is on screen but whose own row is not: the rows of that
        group on screen come before or after it in the group's list (L-217: the group's title and the pick's row
        had scrolled off the top, the twin row of the next cup was on screen and no way was given)."""
        mem = getattr(self, "_form_memory", None)
        want = self._label_fold(sel.get("group"))
        name = self._label_fold(sel.get("label"))
        if not isinstance(mem, dict) or not want or not name:
            return None
        group = next((g for g in mem.get("groups") or [] if self._label_fold(g.get("title")) == want), None)
        order = [self._label_fold(o) for o in (group or {}).get("options") or []]
        if name not in order:
            return None
        pick_pos = order.index(name)
        els = [e for e in elements or [] if isinstance(e, dict)]
        carried = getattr(self, "_form_scroll_group", None)
        seen: list[int] = []
        for e in els:
            t = self._label_fold(e.get("text") or e.get("content_desc"))
            if t in order and (self._owning_form_group(e, els) or carried) == want:
                if t == name:
                    return None  # the row itself is on screen
                seen.append(order.index(t))
        if not seen:
            return None
        if pick_pos < min(seen):
            return "above"
        if pick_pos > max(seen):
            return "below"
        return None

    def _form_pick_phrase(self, sel: dict, elements: list[dict] | None, *, with_direction: bool) -> str:
        group = str(sel.get("group") or "").strip()
        text = f"{group} → '{sel['label']}'" if group else f"'{sel['label']}'"
        if with_direction:
            where = self._form_group_direction(group, elements) or self._form_row_direction(sel, elements)
            if where == "below":
                text += " (below: swipe direction='down')"
            elif where == "above":
                text += " (above: swipe direction='up')"
        return text

    def _form_pick_row_hint(self, sel: dict, elements: list[dict] | None) -> str:
        """Where the pick's own row is on this screen, when exactly one row is in its group (L-113).

        The same name can sit in several groups on one screen (a drink per cup):
        naming the row by index keeps the model from skipping it or tapping the
        other group's row. Rows of another group, or with no decidable group,
        are never pointed at.
        """
        els = [e for e in elements or [] if isinstance(e, dict) and not e.get("is_keyboard")]
        want = self._label_fold(sel.get("group"))
        name = self._label_fold(sel.get("label"))
        if not want or not name:
            return ""
        carried = getattr(self, "_form_scroll_group", None)
        rows = []
        elsewhere: list[tuple[Any, str]] = []
        for e in els:
            if self._label_fold(e.get("text") or e.get("content_desc")) != name:
                continue
            owner = self._owning_form_group(e, els) or carried
            if owner == want:
                rows.append(e)
            elif owner and isinstance(e.get("index"), int):
                elsewhere.append((e["index"], owner))
        if not rows and elsewhere and want not in self._visible_text_folds(els):
            # run f94b1dc0: only cup 2's twin row was on screen and the model tapped it for cup 1, twice
            titles = {self._label_fold(g.get("title")): str(g.get("title"))
                      for g in (getattr(self, "_form_memory", None) or {}).get("groups") or []}
            twins = ", ".join(f"[{i}] is in '{titles.get(o, o)}'" for i, o in elsewhere[:3])
            where = self._form_group_direction(str(sel.get("group")), els) or self._form_row_direction(sel, els)
            way = {"above": "up", "below": "down"}.get(str(where))
            go = f"; swipe direction='{way}' to reach '{sel.get('group')}'" if way else ""
            return f" is NOT on this screen: the same name at {twins}, do not tap it{go}"
        if len(rows) != 1 or not isinstance(rows[0].get("index"), int):
            return ""
        row = rows[0]
        if row.get("under_bar"):
            return f" is [{row['index']}] under the bottom bar: scroll down a little, then tap it"
        lb = row.get("bounds")
        control = next(
            (
                e
                for e in els
                if e is not row
                and isinstance(e.get("index"), int)
                and not (e.get("text") or e.get("content_desc"))
                and isinstance(e.get("bounds"), (list, tuple))
                and isinstance(lb, (list, tuple))
                and e["bounds"][2] <= lb[0] + 20
                and self._elements_share_row(e, row)
            ),
            None,
        )
        tail = f" (its control [{control['index']}])" if control is not None else ""
        return f" is [{row['index']}] on this screen{tail}"

    def _form_choice_reminder(self, elements: list[dict] | None) -> str | None:
        """Per-turn tail line: the user's form picks not confirmed on screen yet."""
        pending = getattr(self, "_pending_form_selections", None) or []
        todo = [s for s in pending if isinstance(s, dict) and not s.get("verified")]
        if not todo:
            return None
        shows = self._screen_shows_form(elements)
        if shows is False:
            return None
        if shows is None:
            texts = self._visible_text_folds(elements)
            if not any(self._label_fold(s.get("label")) in texts for s in pending):
                return None
        # Direction only for picks never seen: a seen row the model did not tick
        # gets no scroll-back hint (it may already be ticked without a signal).
        items = "; ".join(
            self._form_pick_phrase(s, elements, with_direction=not s.get("seen")) + self._form_pick_row_hint(s, elements)
            for s in todo[:6]
        )
        return (
            f"User's form choices still to apply: {items}. Check the screenshot first: "
            "leave any that already shows as selected."
        )

    def _picks_the_system_can_tick(self) -> bool:
        from artemis.agents.flash.form_applier import _MAX_REAPPLY

        page = getattr(self, "_form_probe_map", None)
        return bool(page and page.get("screens")) and int(getattr(self, "_form_reapply_tries", 0) or 0) < _MAX_REAPPLY and any(
            isinstance(s, dict) and not s.get("verified") and not s.get("tapped")
            for s in getattr(self, "_pending_form_selections", None) or [])

    def _form_reask_decision(
        self, norm_args: dict[str, Any], elements: list[dict] | None
    ) -> tuple[str, str]:
        """How to handle a ``form_options`` question about an already answered form.

        Returns ``("new", "")`` for a question about other groups, ``("card", reason)``
        to show the card again, or ``("auto", tool_msg)`` to hand the model the
        user's earlier answer without asking.
        """
        mem = getattr(self, "_form_memory", None)
        if norm_args.get("kind") != "form_options" or not isinstance(mem, dict) or not mem.get("groups"):
            return "new", ""
        asked: dict[str, list[str]] = {}
        for opt in norm_args.get("options") or []:
            if isinstance(opt, dict) and "kind" not in opt and opt.get("label"):
                asked.setdefault(str(opt.get("group") or "").strip(), []).append(str(opt["label"]))
        if not asked:
            return "new", ""
        mem_groups = mem["groups"]
        matched: list[dict[str, Any]] = []
        from artemis.agents.flash.user_choice import fold_choice_label

        def _same_title(asked_f: str, mem_f: str) -> bool:
            # the model often re-copies a heading with its rule or count appended
            # ("Chọn Topping ly 1 (Không bắt buộc, tối đa 20)", run e39bed2f)
            return bool(mem_f) and (asked_f == mem_f or (asked_f.startswith(mem_f) and asked_f[len(mem_f):][:1] in " (-:,"))

        for title, labels in asked.items():
            tf = self._label_fold(title)
            hit = next((g for g in mem_groups if tf and _same_title(tf, self._label_fold(g.get("title")))), None)
            if hit is None:
                # option names folded without the price the model copies next to them ("X (+7.000)")
                lf = {fold_choice_label(x) for x in labels} - {""}
                need = min(2, len(lf)) or 1
                counts = [len(lf & {fold_choice_label(o) for o in g.get("options") or []}) for g in mem_groups]
                best_n = max(counts, default=0)
                # Groups sharing one option set (a topping list per cup) tie: no guess.
                if best_n >= need and counts.count(best_n) == 1:
                    hit = mem_groups[counts.index(best_n)]
                elif best_n >= need:
                    tied = [g for g, n in zip(mem_groups, counts) if n == best_n]
                    tied_titles = {self._label_fold(g.get("title")) for g in tied}
                    tied_sels = [
                        x for x in getattr(self, "_pending_form_selections", None) or []
                        if isinstance(x, dict) and self._label_fold(x.get("group")) in tied_titles
                    ]
                    if all(g.get("chosen") for g in tied) and tied_sels and all(
                        x.get("verified") for x in tied_sels
                    ):
                        # every group it could be was answered and the system ticked those picks: a renamed
                        # re-ask ("Topping thêm" over both cups' toppings, run ee0e3765), not a new question;
                        # with picks still to apply the tie is left to the card as before (L-172)
                        for g in tied:
                            if g not in matched:
                                matched.append(g)
                        continue
            if hit is None:
                return "new", ""
            if hit not in matched:
                matched.append(hit)
        if any(not g.get("chosen") for g in matched):
            return "card", "group_left_empty"
        waiting = self._picks_the_system_can_tick()  # they explain a dimmed button (L-341)
        if not waiting and any(isinstance(g.get("max_select"), int) and len(g["chosen"]) < g["max_select"] for g in matched) and any(
            isinstance(e, dict) and e.get("unavailable") and is_bottom_cta(e, *self._screen_size(elements)) for e in elements or []
        ):
            # its main button still waits: for another item left open (L-318), or for more picks here (L-314)
            mine = {self._label_fold(o) for g in matched for o in g.get("options") or []}
            rest = [e for e in elements or [] if isinstance(e, dict) and self._label_fold(e.get("text")) not in mine]
            others = [] if mem.get("others_told") else open_required_items(rest, self._screen_size(elements)[1])
            if not others:
                return "card", "group_not_full"
            mem["others_told"] = True
            return "auto", (
                f"Not asked again yet: this form also still lacks {'; '.join(others)}. That may be why its button is "
                "dimmed: deal with it first (ask the user when the task does not say which). If the button stays "
                "dimmed after that, ask this question again."
            )
        from artemis.mcp.action_executor import _is_false

        chosen_folds = {self._label_fold(c) for g in matched for c in g.get("chosen") or []}
        for e in elements or []:
            if (
                isinstance(e, dict)
                and _is_false(e.get("enabled"))
                and self._label_fold(e.get("text") or e.get("content_desc")) in chosen_folds
            ):
                return "card", "chosen_option_disabled"
        done = mem.get("auto_answered")
        if not isinstance(done, set):
            done = mem["auto_answered"] = set()
        keys = {mem_groups.index(g) for g in matched}
        if keys & done and not waiting:
            return "card", "already_auto_answered"
        done.update(keys)
        parts = "; ".join(
            f"{g.get('title') or 'Options'} -> " + ", ".join(repr(c) for c in g.get("chosen") or [])
            for g in matched
        )
        titles = {self._label_fold(g.get("title")) for g in matched}
        sels = [
            x for x in getattr(self, "_pending_form_selections", None) or []
            if isinstance(x, dict) and self._label_fold(x.get("group")) in titles
        ]
        if sels and all(x.get("verified") for x in sels):
            return "auto", (
                f"Not asked again: the user already answered these groups: {parts}, and the system has "
                "already ticked every one of those picks on the device (confirmed). Do not tap them again: a "
                "second tap would untick a checkbox. Continue with the task, or report completion."
            )
        return "auto", (
            f"Not asked again: the user already answered these groups: {parts}. Apply those exact "
            "choices on the current screen (scroll inside the form to reach each group). The app "
            "may have jumped to a group that still lacks a pick: that is where to tap, not a reason "
            "to ask again."
        )

