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

"""What the run itself did, recorded for the completion check (L-109).

A MUST DO item can name a past step ("Chọn Topping ly 1", "Trang MUA 1 MÓN
MỚI…") that is no longer on the final screen, so the model cannot quote it
there. The system records, from its own action results (never from the
model's words):

- the label of every element a successful tap hit;
- the group title and option of each form pick that was tapped or ticked;
- the title band (top ``_TITLE_BAND`` of the screen: toolbar / page title) of
  every screen a successful action was performed on, except the titles of
  form groups still in memory. Only the title band: a list row reading
  "Mua 2 vé" on a screen where the agent tapped something else must not
  count as that step done (review of L-109).

The two kinds are kept in separate stores, so many screens never push the
tapped labels out.
"""

from typing import Any

_MAX_EVIDENCE = 300  # per store
_TITLE_BAND = 0.18  # share of the screen height holding the toolbar / page title
_TAP_ACTIONS = ("click", "click_sequence", "long_press", "input_text")


def _text_of(el: dict[str, Any]) -> str:
    return str(el.get("text") or el.get("content_desc") or "").strip()


def _target_indexes(args: dict[str, Any] | None) -> list[int]:
    targets: list[int] = []
    targ = (args or {}).get("target")
    if isinstance(targ, list):
        targets.extend(t for t in targ if isinstance(t, int) and not isinstance(t, bool))
    elif isinstance(targ, int) and not isinstance(targ, bool):
        targets.append(targ)
    targets.extend(
        t for t in ((args or {}).get("targets") or []) if isinstance(t, int) and not isinstance(t, bool)
    )
    return targets


def tapped_elements(pre_elements: list[dict[str, Any]] | None, args: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The listed elements an index tap aimed at."""
    targets = _target_indexes(args)
    return [e for e in (pre_elements or []) if isinstance(e, dict) and e.get("index") in targets]


def _top(el: dict[str, Any]) -> int | None:
    b = el.get("bounds")
    return int(b[1]) if isinstance(b, (list, tuple)) and len(b) == 4 else None


def title_band_texts(
    pre_elements: list[dict[str, Any]] | None,
    *,
    screen_h: int | None = None,
    skip_folds: set[str] | None = None,
    fold: Any = None,
) -> list[str]:
    """Texts in the title band of the screen an action ran on.

    Keyboard keys and hints are left out; ``skip_folds`` (folded by ``fold``)
    drops texts that need stronger evidence (form group titles).
    """
    els = [
        e
        for e in (pre_elements or [])
        if isinstance(e, dict) and not e.get("is_keyboard") and not e.get("is_hint") and _text_of(e)
    ]
    bottoms = [int(e["bounds"][3]) for e in els if isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
    h = int(screen_h or 0) or (max(bottoms) if bottoms else 0)
    if h <= 0:
        return []
    out: list[str] = []
    for e in els:
        top = _top(e)
        if top is None or top > h * _TITLE_BAND:
            continue
        text = _text_of(e)
        if skip_folds and fold is not None and fold(text) in skip_folds:
            continue
        out.append(text)
    return out


class CompletionEvidenceMixin:
    """Keeps the stores read by ``_completion_evidence()`` for the completion check."""

    def _add_evidence(self, attr: str, texts: list[str]) -> None:
        store = getattr(self, attr, None)
        if store is None:
            store = []
            setattr(self, attr, store)
        for text in texts:
            key = str(text or "").strip()
            if key and key not in store:
                store.append(key)
        del store[:-_MAX_EVIDENCE]

    def _record_opened_pick(self, label: str) -> None:
        """Also as MUST DO names it, without the word the list cut: else the opened item never matches (L-251)."""
        from artemis.agents.flash.pick_answer import untruncated

        name = self._plain_name(label)
        self._add_evidence("_acted_evidence", [label, untruncated(label), untruncated(name)])

    def _record_control_evidence(self, entries: list[str]) -> None:
        from artemis.agents.flash.control_states import evidence_parts

        history = getattr(self, "_control_history", None)
        if history is None:
            history = self._control_history = []
        for entry in entries:
            if evidence_parts(entry):
                history.append(entry)
        del history[:-_MAX_EVIDENCE]

    async def _control_refresh_delay(self, name: str) -> int:
        from inspect import iscoroutinefunction

        session = getattr(self.executor, "_session", None)
        settle = getattr(self.executor, "_wait_screen_settled", None)
        if session is not None and iscoroutinefunction(settle):
            if await settle(session, name, {}, 0) is not None:
                return 0
        return 400

    def _control_page_loading(self, name: str, args: dict, before: list[dict], state: Any) -> bool:
        from artemis.agents.flash.control_states import control_state, empty_body_note
        from artemis.agents.flash.tap_targets import tap_targets

        if name not in ("click", "long_press"):
            return False
        device = getattr(getattr(self, "ctx", None), "device", None)
        height = int(getattr(device, "device_height", 0) or 0)
        if not empty_body_note(getattr(state, "indexed_elements", None), height):
            return False
        width = int(getattr(device, "device_width", 0) or 0)
        targets = tap_targets(name, args or {}, before, width, height)
        return len(targets) == 1 and control_state(targets[0].element) is not None

    def _resolve_late_control(self, elements: list[dict] | None, *, expire: bool = False) -> None:
        from artemis.agents.flash.control_states import late_control_change

        pending = getattr(self, "_pending_control", None)
        if pending is None:
            return
        changes = late_control_change(pending, elements or [])
        if changes:
            if self._pending_unreadable and self._control_history[-1:] == self._pending_unreadable:
                self._control_history.pop()
            self._record_control_evidence(changes)
        if changes or expire:
            self._pending_control = None

    def _record_control_result(
        self, name: str, args: dict, before: list[dict], after: list[dict] | None,
        screen_size: tuple[int, int], *, success: bool, fresh: bool,
    ) -> None:
        from artemis.agents.flash.control_states import _ambiguous, _label, control_state
        from artemis.agents.flash.history_context import tapped_control_evidence
        from artemis.agents.flash.tap_targets import tap_targets

        if not success or name.startswith("wait_for_"):
            self._resolve_late_control(after if fresh else None, expire=True)
            return
        self._pending_control = None
        if not fresh:
            return
        entries = tapped_control_evidence(name, args, before, after, screen_size)
        self._record_control_evidence(entries)
        if name not in ("click", "long_press") or (entries and not entries[0].endswith("|unknown")):
            return
        targets = tap_targets(name, args or {}, before, *screen_size)
        el = targets[0].element if len(targets) == 1 else None
        if el and control_state(el) and _label(el) and not _ambiguous(el, before) and not _ambiguous(el, after or []):
            # The first post-tap frame can precede the actual switch transition (L-234).
            self._pending_control = dict(el)
            self._pending_unreadable = entries

    def _completion_evidence(self) -> list[str]:
        return [
            *(getattr(self, "_acted_evidence", None) or ()),
            *(getattr(self, "_acted_screen_titles", None) or ()),
            *(getattr(self, "_control_history", None) or ()),
        ]

    def _record_action_evidence(
        self,
        pre_elements: list[dict[str, Any]] | None,
        name: str,
        args: dict[str, Any],
        exec_result: Any,
    ) -> None:
        """After a successful action: its target label and the title band it ran under."""
        if name not in _TAP_ACTIONS or getattr(exec_result, "status", "") != "success":
            return
        memory = getattr(self, "_form_memory", None) or {}
        fold = getattr(self, "_label_fold", None)
        titles = (
            {fold(g.get("title")) for g in memory.get("groups") or [] if g.get("title")} - {""}
            if fold is not None
            else set()
        )
        dev = getattr(getattr(self, "ctx", None), "device", None)
        screen_h = int(getattr(dev, "device_height", 0) or 0) or None
        tapped = [
            t
            for el in tapped_elements(pre_elements, args)
            if (t := _text_of(el)) and not (fold is not None and fold(t) in titles)
        ]
        self._add_evidence("_acted_evidence", tapped)
        self._add_evidence("_tapped_labels", tapped)
        self._add_evidence(
            "_acted_screen_titles",
            title_band_texts(pre_elements, screen_h=screen_h, skip_folds=titles, fold=fold),
        )

    def _remember_seen_texts(self, elements: list[dict[str, Any]] | None) -> None:
        """Every text of a screen the system observed itself (form probe), folded; read only by the quoted-text
        reminder, which must not send the model back for a heading the probe saw (run 5b0776c4)."""
        from artemis.agents.flash.user_rules import _compact_alnum, _fold_text

        store = getattr(self, "_seen_text_folds", None)
        if store is None:
            store = self._seen_text_folds = set()
        for el in elements or []:
            t = _text_of(el) if isinstance(el, dict) else ""
            if t and len(store) < 4000:
                store.add(_compact_alnum(_fold_text(t)))

    def _record_screen_title_evidence(self, elements: list[dict[str, Any]] | None) -> None:
        """Title band of a screen the agent acted on without a tap (asked the user about it)."""
        dev = getattr(getattr(self, "ctx", None), "device", None)
        screen_h = int(getattr(dev, "device_height", 0) or 0) or None
        self._add_evidence(
            "_acted_screen_titles",
            title_band_texts(elements, screen_h=screen_h, fold=getattr(self, "_label_fold", None)),
        )

    def _record_form_pick_evidence(self) -> None:
        """Group title and option of every form pick that was tapped or ticked."""
        texts: list[str] = []
        for sel in getattr(self, "_pending_form_selections", None) or []:
            if not isinstance(sel, dict) or not (sel.get("tapped") or sel.get("verified")):
                continue
            if sel.get("group"):
                texts.append(str(sel["group"]))
            if sel.get("label"):
                texts.append(str(sel["label"]))
        if texts:
            self._add_evidence("_acted_evidence", texts)
