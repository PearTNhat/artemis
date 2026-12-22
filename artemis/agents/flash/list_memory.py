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

"""Every item of the list seen while scrolling, and the way back to it (L-249).

Run a082a63b: three shops on screen, two on the card; four swipes later the card had only the last screen; the shop
the user then named was three screens up and nobody scrolled back.

The memory belongs to one list: a tap, typing, Back or another app starts a new one. It is filled from observations
the run makes anyway.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from artemis.agents.flash.form_applier import extract_swipe_coords, record_internal_step
from artemis.agents.flash.pick_applier import resolve_pick_tap_target
from artemis.agents.flash.scroll_anchor import same_scroll_position
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

MORE_LABEL = "Xem thêm lựa chọn"
_MAX_ITEMS = 60
_MAX_BACK_SWIPES = 25
_MORE_SWIPES = 4  # screens read for one "show more"
_ENOUGH_NEW = 4
MOVED, END, FAILED, LEFT = "moved", "end", "failed", "left"
# same drag as the form probe: no fling, so a swipe never jumps over a row
_NO_FLING = {"max_span_norm": 450, "duration": 700, "hold_ms": 150}


def _key(fold: str) -> str:
    return "".join(re.findall(r"\w+", fold or ""))


def _is_cut(label: str) -> bool:
    return bool(re.search(r"(?:\.{1,}|…)\s*$", label or ""))


def same_item(a: str, b: str, fold: Any) -> bool:
    """Two readings of one name on two screens: OCR marks differ, and the screen may cut the end."""
    ka, kb = _key(fold(a)), _key(fold(b))
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if re.findall(r"\d+", fold(a)) != re.findall(r"\d+", fold(b)) and not (_is_cut(a) or _is_cut(b)):
        return False
    short, long_, cut = (ka, kb, _is_cut(a)) if len(ka) <= len(kb) else (kb, ka, _is_cut(b))
    if len(short) >= 10 and long_.startswith(short) and (cut or len(short) >= 0.75 * len(long_)):
        return True
    return len(short) >= 10 and SequenceMatcher(None, ka, kb).ratio() >= 0.93


class ListMemory:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.page = 0
        self.ended = False  # the bottom of the list was reached
        self.full = False  # an item was left out: the card says so instead of offering more

    def labels(self) -> list[str]:
        return [it["label"] for it in sorted(self.items, key=lambda it: it["page"])]

    def find(self, label: str, fold: Any) -> dict[str, Any] | None:
        exact = [it for it in self.items if _key(fold(it["label"])) == _key(fold(label))]
        hits = exact or [it for it in self.items if same_item(it["label"], label, fold)]
        return hits[0] if len(hits) == 1 else None

    def rename(self, label: str, name: str | None, fold: Any) -> None:
        """The row was read by the wrong line: ``name`` is the right one, ``None`` when it is not in view."""
        row = self.find(label, fold)
        if row is None:
            return
        at = self.items.index(row)
        del self.items[at]
        if name and not any(same_item(it["label"], name, fold) for it in self.items):
            self.items.insert(at, {**row, "label": name})

    def add_screen(self, labels: list[str], fold: Any) -> None:
        """Two rows on one screen are two items, however alike their names are."""
        taken: set[int] = set()
        left = []
        for label in labels:
            hit = next((i for i, it in enumerate(self.items) if i not in taken
                        and _key(fold(it["label"])) == _key(fold(label))), None)
            if hit is None:
                left.append(label)
            else:
                taken.add(hit)
        for label in left:
            hits = [i for i, it in enumerate(self.items) if i not in taken and same_item(it["label"], label, fold)]
            if len(hits) == 1:
                taken.add(hits[0])
                if len(label) > len(self.items[hits[0]]["label"]):
                    self.items[hits[0]]["label"] = label
            elif len(self.items) < _MAX_ITEMS:
                self.items.append({"label": label, "page": self.page})
                taken.add(len(self.items) - 1)
            else:
                self.full = True


def complete_options(options: list[dict[str, Any]], labels: list[str], fold: Any) -> list[dict[str, Any]]:
    """The model's options plus the items of the same list it left out, in list order. Unchanged when fewer than
    half of its options are in the list: the card is then about something else."""
    options = [o for o in options if isinstance(o, dict) and o.get("label")]
    left = list(options)
    rows: list[dict[str, Any]] = []
    matched = 0
    for label in labels:
        hit = next((o for o in left if _key(fold(o["label"])) == _key(fold(label))), None)
        hit = hit or next((o for o in left if same_item(str(o["label"]), label, fold)), None)
        if hit is not None:
            left.remove(hit)
            matched += 1
        rows.append(hit if hit is not None else {"label": label})
    if not matched or matched * 2 < len(options):
        return options
    return [{**o, "id": str(i + 1)} for i, o in enumerate([*rows, *left][:_MAX_ITEMS])]


def with_more_option(kind: str, options: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    if kind != "pick_item" or not options:
        return options, None
    ids = {str(o.get("id")) for o in options}
    mid = next(str(n) for n in range(len(options) + 1, len(options) * 2 + 3) if str(n) not in ids)
    return [*options, {"id": mid, "label": MORE_LABEL}], mid


def without_more_option(answer: dict[str, Any], mid: str | None) -> dict[str, Any]:
    """"Show more" is an instruction, not a pick; next to a real pick it is ignored."""
    if mid is None or answer.get("type") not in ("option", "options"):
        return answer
    ids = [str(i) for i in answer.get("option_ids") or [answer.get("option_id")]]
    if mid not in ids:
        return answer
    if len(ids) == 1:
        return {"choice_id": answer.get("choice_id"), "type": "custom", "text": MORE_LABEL, "more": True}
    keep = [k for k, i in enumerate(ids) if i != mid]
    out = dict(answer)
    for key in ("option_ids", "labels", "details"):
        if isinstance(out.get(key), list):
            out[key] = [out[key][k] for k in keep if k < len(out[key])]
    return out


def _worded(elements: Any) -> set[str]:
    return {t for e in elements or [] if isinstance(e, dict)
            and len(t := _key(str(e.get("text") or "").lower())) >= 4 and not str(e.get("text")).startswith("(")}


def swipe_outcome(before: Any, after: Any, summary: str, height: int) -> str:
    """``END``: the swipe was sent and the list stood still. ``LEFT``: nothing of the old screen is left. A drag of
    less than half a screen always keeps something, so this is another page and its items are not of this list."""
    if "no visible change" in str(summary or "").lower() or _shown(before) == _shown(after):
        return END
    if not _worded(before) & _worded(after):
        return LEFT
    return END if same_scroll_position(before, after, height) else MOVED


def _shown(elements: Any) -> set[tuple[str, str]]:
    return {(str(e.get("text")), str(e.get("bounds"))) for e in elements or [] if isinstance(e, dict)}


class ListMemoryMixin:
    """Collects the list on screen and scrolls back to an item of it."""

    def _list_labels(self) -> list[str]:
        memory = getattr(self, "_list_memory", None)
        dropped = getattr(self, "_not_list_items", None) or ()
        labels = memory.labels() if isinstance(memory, ListMemory) else []
        return [lb for lb in labels if self._label_fold(lb) not in dropped] if dropped else labels

    def _forget_list(self) -> None:
        self._list_memory = None

    def _see_screen(self, state: Any) -> None:
        """Once a turn: what the list and the amount bar show now."""
        elements = getattr(state, "indexed_elements", None)
        self._see_list(elements)
        self._track_cart_bar(elements)

    def _see_list(self, elements: Any, step: int = 0) -> None:
        """Add the items on screen. ``step``: +1 after a scroll toward the bottom, -1 toward the top."""
        if not isinstance(elements, list) or not getattr(self, "user_choice_enabled", False):
            return
        from artemis.agents.flash.item_choice_guard import addable_items
        from artemis.agents.flash.svg_choice import doubtful_rows
        from artemis.agents.flash.user_choice import find_comparable_items

        memory = getattr(self, "_list_memory", None)
        if not isinstance(memory, ListMemory):
            memory = ListMemory()
        memory.page += step
        w, h = self._screen_size(elements)
        labels = list(find_comparable_items(elements, w, h) or [])
        labels += [a for a in addable_items(elements, w, h) if not any(same_item(a, lb, self._label_fold) for lb in labels)]
        page_name = getattr(self, "_latest_pick", None)
        if labels and page_name and self._pick_matches(page_name, labels[0]):
            labels = labels[1:]  # the header of the shop the user picked, above its products
        if labels:
            self._note_doubtful_rows(doubtful_rows(elements, w, h))
            memory.add_screen(labels, self._label_fold)
            self._note_seen_items(labels)
        self._list_memory = memory

    def _complete_pick_options(self, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        labels = self._list_labels()
        return complete_options(options, labels, self._label_fold) if labels else options

    def _list_swipe_override(self, name: str, args: Any, elements: Any) -> dict[str, Any] | None:
        """The model's own page swipe over a list of items: a fling can carry a whole screen of them past
        unread (run 1a916c5c step 14 kept no row of the screen before)."""
        if name != "swipe" or not isinstance(args, dict) or args.get("direction") not in ("up", "down"):
            return None
        if not getattr(self, "user_choice_enabled", False) or any(
                args.get(k) is not None for k in ("start", "end", "coordinates", "from", "to")):
            return None
        from artemis.agents.flash.user_choice import find_comparable_items

        els = [e for e in elements or [] if isinstance(e, dict)]
        return dict(_NO_FLING) if els and find_comparable_items(els, *self._screen_size(els)) else None

    async def _list_swipe(self, direction: str, state: Any, tc_id: str) -> str:
        """One scroll of the list. Only ``MOVED`` adds items."""
        outcome = await self._plain_swipe(direction, state, tc_id)
        if outcome == MOVED:
            self._see_list(getattr(state, "indexed_elements", None), 1 if direction == "down" else -1)
        return outcome

    async def _plain_swipe(self, direction: str, state: Any, tc_id: str) -> str:
        """One scroll without fling: ``MOVED``, ``END``, ``FAILED`` or ``LEFT``."""
        shot = getattr(state, "latest_screenshot", None)
        before = list(getattr(state, "indexed_elements", None) or [])
        self.ctx._form_probe_swipe_override = dict(_NO_FLING)
        try:
            res = await self.executor.execute("swipe", {"direction": direction}, tc_id, state)
        finally:
            self.ctx._form_probe_swipe_override = None
        self._raise_if_device_offline(exec_result=res)
        sent = getattr(res, "status", "") == "success"
        record_internal_step(
            self.ctx, action="swipe",
            args={"direction": direction, "target_description": f"System scroll {direction}", "phase": "system_scroll"},
            coordinates=extract_swipe_coords(res), pre_shot=shot,
            post_shot=getattr(res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None),
            result_text=str(getattr(res, "text_summary", "") or ""), status="dispatched" if sent else "failed",
            phase="system_scroll", post_ui_tree=getattr(res, "ui_elements_text", None))
        if not sent:
            return FAILED
        after = getattr(state, "indexed_elements", None)
        return swipe_outcome(before, after, getattr(res, "text_summary", ""), self._screen_size(after or before)[1])

    async def _more_of_list(self, state: Any, tc_id: str) -> str:
        """Scroll down until a few new items were read. ``MOVED`` when the card can be shown again."""
        self._see_list(getattr(state, "indexed_elements", None))
        memory = self._list_memory
        known = len(memory.items)
        below = max([it["page"] for it in memory.items], default=memory.page) - memory.page
        outcome, still = MOVED, 0
        try:
            for k in range(_MORE_SWIPES + max(0, below)):
                outcome = await self._list_swipe("down", state, f"{tc_id}_more_{k + 1}")
                # a list that loads its next part stands still once: only the second time is the end
                still = still + 1 if outcome == END else 0
                if outcome in (FAILED, LEFT) or still == 2 or memory.full or len(memory.items) - known >= _ENOUGH_NEW:
                    break
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Show more stopped: {exc!r}")
            outcome = FAILED
        if still == 2:
            memory.ended = True
        # items read before the failure are worth a card; without any the model takes over
        if outcome == LEFT or (outcome == FAILED and len(memory.items) == known):
            return outcome
        return MOVED

    async def _ask_from_list(self, show: Any, norm_args: dict[str, Any], state: Any, tc_id: str,
                             screenshot: Any) -> tuple[dict[str, Any], float]:
        """The pick card. "Show more" scrolls and shows it again, without a model turn (L-250)."""
        waited = 0.0
        question = norm_args["question"]
        while True:
            await self._settle_doubtful_rows()
            named = [o for o in norm_args["options"] if self._label_fold(o.get("label")) not in self._not_list_items]
            if named and len(named) < len(norm_args["options"]):
                norm_args["options"] = self._complete_pick_options(named)
                self._offered_pick_options = [dict(o) for o in norm_args["options"]]
            memory = getattr(self, "_list_memory", None)
            done = isinstance(memory, ListMemory) and (memory.ended or memory.full)
            options, more_id = (norm_args["options"], None) if done else with_more_option("pick_item", norm_args["options"])
            answer, seconds = await show(options, question, screenshot)
            waited += seconds
            answer = without_more_option(answer, more_id)
            if not done and answer.get("type") == "custom" and not answer.get("more"):
                self._pick_text_read = None
                if await self._asks_for_more(str(answer.get("text") or "")):
                    answer = {**answer, "more": True}
            if not answer.get("more"):
                return answer, waited
            known = len(norm_args["options"])
            if await self._more_of_list(state, tc_id) != MOVED:
                return answer, waited
            # an index belongs to the screen it was read from
            kept = [{k: v for k, v in o.items() if k != "index"} for o in norm_args["options"]]
            norm_args["options"] = self._complete_pick_options(kept)
            self._offered_pick_options = [dict(o) for o in norm_args["options"]]
            screenshot = getattr(state, "latest_screenshot", None) or screenshot
            new = len(norm_args["options"]) - known
            memory = self._list_memory
            what = f"thêm {new} mục" if new > 0 else "không thấy mục mới"
            limit = f"; chỉ giữ {_MAX_ITEMS} mục" if memory.full else "; đã hết danh sách" if memory.ended else ""
            question = f"{norm_args['question']} ({what}{limit})"

    async def _probe_list(self, state: Any, tc_id: str, swipes: int = 4) -> list[str]:
        """Look further down the list before the system shows its card."""
        self._see_list(getattr(state, "indexed_elements", None))
        try:
            for k in range(swipes):
                if await self._list_swipe("down", state, f"{tc_id}_list_{k + 1}") != MOVED:
                    break
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"List probe stopped: {exc!r}")
        return self._list_labels()

    def _pick_index_on_screen(self, label: str, elements: Any) -> int | None:
        """The index of the row to open, ``None`` when the item is not on screen. The exact name wins over a
        similar one: two branches of a shop differ only at the end."""
        els = [e for e in elements or [] if isinstance(e, dict)]
        fold = self._label_fold
        exact = [e for e in els if _key(fold(e.get("text"))) == _key(fold(label)) and isinstance(e.get("index"), int)]
        if len(exact) == 1:
            return exact[0]["index"]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        el = resolve_pick_tap_target(label, els, fold_fn=self._pick_match_fold, match_fn=self._pick_matches,
                                     screen_h=int(getattr(dev, "device_height", 0) or 0))
        if not el:
            return None
        own = _key(fold(el.get("text")))
        if own != _key(fold(label)) and any(_key(fold(other)) == own for other in self._list_labels()):
            return None  # that row is another item of the list
        return el.get("index")

    def _in_list(self, label: str) -> bool:
        memory = getattr(self, "_list_memory", None)
        return isinstance(memory, ListMemory) and memory.find(label, self._label_fold) is not None

    async def _scroll_to_item(self, label: str, state: Any, tc_id: str) -> int | None:
        """Scroll the remembered list until the item is on screen; its index, or ``None`` when it was not found."""
        memory = getattr(self, "_list_memory", None)
        item = memory.find(label, self._label_fold) if isinstance(memory, ListMemory) else None
        if item is None:
            return None
        direction = "up" if item["page"] <= memory.page else "down"
        turned = False
        try:
            for k in range(min(_MAX_BACK_SWIPES, 2 * abs(memory.page - item["page"]) + 8)):
                index = self._pick_index_on_screen(label, getattr(state, "indexed_elements", None))
                if index is not None:
                    return index
                outcome = await self._list_swipe(direction, state, f"{tc_id}_back_{k + 1}")
                if outcome != MOVED:
                    if turned or outcome != END:
                        return None
                    turned, direction = True, "down" if direction == "up" else "up"
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Scroll back to '{label}' stopped: {exc!r}")
        return self._pick_index_on_screen(label, getattr(state, "indexed_elements", None))
