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

"""A panel the app put over the page to promote something is not what the user asked for (L-322).

Two signs of a panel: a grab bar, or the page behind it darkened (L-346). Each new panel is judged once by its own
question to the model, because a panel can also be a step of the task (an address, a branch, a size, a permission). An
offer is closed by the system: its X, its grab bar, a drag down for a sheet, or a tap on an empty spot of the darkened
page (L-348). Never BACK: on a popup that goes away by itself it leaves the page (GrabMore, run 8e3f3281).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import io
from pathlib import Path
from typing import Any

from PIL import Image

from artemis.agents.flash.svg_choice import _letters, _text
from artemis.agents.flash.system_ask import dialog_buttons
from artemis.agents.flash.user_rules import unpack_note
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.vision.popup_panel import close_mark, empty_spot, framed, panel_box, scrims_of
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

OFFER_PANEL_PROMPT = """A phone app shows a panel that slid up over the page the user was on. Decide what the panel is.

USER'S GOAL: {goal}
USER'S LATER INSTRUCTIONS: {notes}
LAST ACTION, just before the panel appeared: {action}

TEXT ON THE PANEL, top to bottom:
{screen}

- "offer": the app put it there by itself to promote something: a sale, a deal, a recommendation, a new feature. Its entries may look like what the goal wants, but the user's own way there (a search, a section, a form) is on the page under it.
- "step": it asks for something needed to go on: an address, a branch, a time, a size, options, a sorting, a notice to read. A panel about the very thing the last action tapped (its branches, its options, its details) is a step, even when it carries an ad label or prices.
- "consent": it asks the user to agree to something beyond the goal, or to refuse it: sending data, terms, turning on a feature, a permission, notifications, a subscription. Confirming what the goal itself does (add, remove, leave, replace, send) is a step.
"goal_names_it": true only when the words of the goal or of an instruction ask for this offer itself (this sale, these deals), not when they only name the kind of thing sold in it.
"button_commits": true when tapping the panel's button would by itself pay, buy, subscribe or agree to something; false when it only opens a page or closes the panel.

Return ONLY one JSON object: {{"panel": "offer" | "step" | "consent", "goal_names_it": true | false, "button_commits": true | false}}"""


_CONTROLS = ("radio", "checkbox", "switch", "input")


@dataclass(frozen=True)
class Panel:
    box: tuple[int, int, int, int]
    texts: list[str]
    bar: int | None = None  # index of the grab bar
    close: int | list[int] | None = None  # the X: its index, or its point (0-1000) when it is not in the list
    asks: bool = False  # it holds something to fill in or to choose
    button: tuple[int, str] | None = None  # its only button
    commits: bool = True  # that button may pay or agree to something; until the model said it does not

    @property
    def way_out(self) -> str:
        return f"swipe target=[{self.bar}] direction='down'" if self.bar is not None else \
            f"click target={self.close if isinstance(self.close, list) else [self.close]}" if self.close is not None else \
            "a tap on the darkened page beside it"

    @property
    def still_open(self) -> str:
        said = ("The app put a promotion over the page, which the goal does not ask for, and it is still open. Nothing on "
                "the page under it can be tapped or typed into yet. ")
        if self.bar is not None or self.close is not None:
            return f"{said}Your next action closes it: {self.way_out}; do not open what it offers."
        if self.commits:
            return (f"{said}It has no X, and the tap beside it did not close it. Its button may pay, subscribe or agree to "
                    "something: do not tap it. Your next action: press_key BACK; if the panel stays, ask the user.")
        button = f"click target=[{self.button[0]}] '{self.button[1]}'" if self.button else "tap its button"
        return (f"{said}It has no X, and the tap beside it did not close it. Your next action: {button} to get past it. "
                "Then look at the new screen and go back to the goal.")


def panel_on(elements: Any, image: bytes | None = None, svg: Any = None) -> Panel | None:
    """The panel over the page: by its grab bar, or with ``image`` by the darkened page around it."""
    listed = [e for e in elements or [] if isinstance(e, dict) and e.get("bounds")]
    if not listed:
        return None
    w = max(e["bounds"][2] for e in listed)
    bar = next((e for e in listed if e.get("data_kind") == "drag-handle" and isinstance(e.get("index"), int)), None)
    if bar is not None:
        box = (0, bar["bounds"][1], w, max(e["bounds"][3] for e in listed))
    elif (found := panel_box(image, scrims_of(svg))) is not None:
        box = found
    else:
        return None

    def inside(e: dict[str, Any]) -> bool:
        b = e["bounds"]
        return e is not bar and box[1] <= (b[1] + b[3]) / 2 <= box[3] and box[0] <= (b[0] + b[2]) / 2 <= box[2]

    held = [e for e in listed if inside(e)]
    close: int | list[int] | None = None
    if image and (at := close_mark(image, box)):
        size = Image.open(io.BytesIO(image)).size
        named = [e for e in listed if isinstance(e.get("index"), int) and e["bounds"][2] - e["bounds"][0] <= 0.12 * w
                 and e["bounds"][0] <= at[0] <= e["bounds"][2] and e["bounds"][1] <= at[1] <= e["bounds"][3]]
        close = named[0]["index"] if named else [round(1000 * at[0] / size[0]), round(1000 * at[1] / size[1])]
    buttons = dialog_buttons(held)
    return Panel(box, [_text(e)[:80] for e in held if _letters(_text(e)) >= 2], bar["index"] if bar else None,
                 close, any(e.get("data_kind") in _CONTROLS for e in held),
                 (buttons[0]["index"], _text(buttons[0])[:60]) if len(buttons) == 1 else None)


class OfferPanelMixin:
    @staticmethod
    def _picture_now(state: Any) -> bytes | None:
        shot = getattr(state, "latest_screenshot", None)
        try:
            return Path(shot).read_bytes() if isinstance(shot, (str, Path)) and str(shot) else None
        except OSError:
            return None

    def _panel_now(self, state: Any) -> Panel | None:
        image = self._picture_now(state)
        seen = getattr(getattr(self, "ctx", None), "last_svg_observation", None)
        return panel_on(getattr(state, "indexed_elements", None), image, seen.get("svg") if isinstance(seen, dict) else None)

    async def _close_offer_panel(self, panel: Panel, state: Any) -> bool:
        """Close it and look: is it gone?"""
        if panel.bar is None and not await self._still_there(panel):  # some go away by themselves
            await self._reobserve_after_resume(state)
            again = self._panel_now(state)
            if again is None:
                return True
            panel = again
        for attempt in range(2):
            ways = self._ways_out(panel, state)
            if attempt >= len(ways):
                return False
            if not await self._try_way_out(*ways[attempt], panel, state):
                return False
            left = self._panel_now(state)
            if left is None:
                return True
            if not set(left.texts) & set(panel.texts):
                return False  # another panel: judged on its own
            panel = left
        return False

    async def _still_there(self, panel: Panel) -> bool:
        """By one new screenshot: a full reading of the screen takes seconds."""
        seen = getattr(getattr(self, "ctx", None), "last_svg_observation", None)
        shot = await self._capture_live_shot_bytes(None)
        box = panel_box(shot, scrims_of(seen.get("svg") if isinstance(seen, dict) else None))
        return box is not None and max(abs(a - b) for a, b in zip(box, panel.box)) <= 24

    def _ways_out(self, panel: Panel, state: Any) -> list[tuple[str, dict[str, Any]]]:
        listed = getattr(state, "indexed_elements", None) or []
        w, h = self._screen_size(listed)
        ways: list[tuple[str, dict[str, Any]]] = []
        if panel.bar is not None:
            ways.append(("swipe", {"target": panel.bar, "direction": "down"}))
        if panel.close is not None:
            ways.append(("click", {"target": panel.close}))
        if panel.bar is not None:
            return ways
        spot = empty_spot(self._picture_now(state) or b"", panel.box, [e["bounds"] for e in listed if e.get("bounds")])
        if spot:
            ways.append(("click", {"target": [round(1000 * spot[0] / w), round(1000 * spot[1] / h)]}))
        return ways

    async def _try_way_out(self, name: str, args: dict[str, Any], panel: Panel, state: Any) -> bool:
        from artemis.agents.flash.form_applier import extract_swipe_coords, record_internal_step

        listed = getattr(state, "indexed_elements", None) or []
        shot, before = getattr(state, "latest_screenshot", None), self._screen_now()
        try:
            res = await self.executor.execute(name, args, "close_offer", state)
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Offer panel not closed: {exc!r}")
            return False
        self._raise_if_device_offline(exec_result=res)
        sent = getattr(res, "status", "") == "success"
        if sent and name == "click":
            self._note_system_tap("close_offer", next((e for e in listed if e.get("index") == args["target"]), None), listed, before)
        record_internal_step(
            self.ctx, action=name,
            args={**args, "target_description": "System closes the panel", "phase": "system_scroll"},
            coordinates=extract_swipe_coords(res), pre_shot=shot,
            post_shot=getattr(res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None),
            result_text=str(getattr(res, "text_summary", "") or ""), status="dispatched" if sent else "failed",
            phase="system_scroll", post_ui_tree=getattr(res, "ui_elements_text", None),
            extra={"system_notice": {"kind": "scrolled", "why": "close_offer"}})
        return sent

    @staticmethod
    def _is_about(seen: set[str], names: list[str]) -> bool:
        """A panel often shows the short form of a name: the shop without its street."""
        return any(name == t or len(t.split()) >= 2 and _letters(t) >= 8 and name.startswith(f"{t} ")
                   for name in names if _letters(name) >= 4 for t in seen)

    async def _is_offer(self, panel: Panel) -> bool:
        return await self._panel_kind(panel) == "offer"

    async def _panel_kind(self, panel: Panel) -> str:
        """"offer", "consent" or "" (part of the way, or not known). Asked once per panel; the entries of one that scrolls stay the same panel."""
        known = getattr(self, "_told_panels", None)
        if not isinstance(known, list):
            known = self._told_panels = []
        seen = {self._label_fold(t) for t in panel.texts}
        if panel.asks or not seen or any(len(seen & old) * 2 >= len(seen) for old in known):
            return ""
        known.append(seen)
        trail = self._nav_memory().trail
        name, label = trail[-1][2:4] if trail else ("", "")
        if self._is_about(seen, [self._label_fold(label), *(getattr(self, "_chosen_pick_items", None) or ())]):
            return ""  # about the very thing just opened, such as the branches of a shop
        notes = [unpack_note(str(n))[1] for n in getattr(getattr(self, "user_rules", None), "notes", None) or []]
        data = await self._ask_pick_model(OFFER_PANEL_PROMPT.format(
            action=f"{name} on '{label[:80]}'" if label else name or "(none)",
            goal=str(getattr(self, "goal", "") or "")[:600], notes="; ".join(notes[-5:]) or "(none)",
            screen="\n".join(panel.texts[:40])))
        kind = data.get("panel") if data else ""
        self._offer_commits = not data or data.get("button_commits") is not False
        if kind == "offer":
            return kind if data.get("goal_names_it") is False else ""
        return kind if kind == "consent" else ""

    async def _settle_panel_on_sight(self, state: Any) -> str | None:
        """An offer is closed and a consent is asked before the model works on it; what the model is told (L-346)."""
        panel = self._panel_now(state)
        judged, self._panel_judged = getattr(self, "_panel_judged", None) or set(), set(panel.texts) if panel else set()
        if panel is None or judged & self._panel_judged:
            return None  # no panel, or still the same one, scrolled
        kind = await self._panel_kind(panel)
        if kind == "consent":
            return await self._ask_app_consent(panel.box, state)
        if kind != "offer":
            return None
        if await self._close_offer_panel(panel, state):
            return ("The app put a promotion over the page, which the goal does not ask for: the system closed it. "
                    "Go on with the goal on the page now on screen.")
        left = replace(self._panel_now(state) or panel, commits=self._offer_commits)
        self._frame_offer(left)
        self._offer_in_the_way = set(left.texts)
        return left.still_open

    async def _typing_behind_offer(self, name: str, args: dict[str, Any], state: Any) -> str | None:
        """Text for the page under an offer goes nowhere: the panel is closed first. Once per panel (L-350)."""
        held = getattr(self, "_offer_in_the_way", None)
        if name != "input_text" or not held:
            return None
        self._offer_in_the_way = None
        panel = self._panel_now(state)
        if panel is None or not held & set(panel.texts):
            return None
        target = args.get("target")
        field = next((e["bounds"] for e in getattr(state, "indexed_elements", None) or []
                      if e.get("index") == target and e.get("bounds")), None)
        x1, y1, x2, y2 = panel.box
        if field and x1 <= (field[0] + field[2]) / 2 <= x2 and y1 <= (field[1] + field[3]) / 2 <= y2:
            return None
        closed = await self._close_offer_panel(panel, state)
        self._last_guard_event = {"guard": "typing_behind_offer", "target": target, "screen_moved": closed}
        if closed:
            return ("Not typed: a promotion lay over that page. The system closed it: type the text again, with the "
                    "element indexes of the screen now shown.")
        left = replace(self._panel_now(state) or panel, commits=self._offer_commits)
        return f"Not typed. {left.still_open}"

    def _frame_offer(self, panel: Panel) -> None:
        """Draws the panel into the reading the model is about to get."""
        look = getattr(self.ctx, "last_look", None)
        if panel.bar is None and isinstance(look, tuple) and isinstance(look[2], str):
            self.ctx.last_look = (*look[:2], framed(look[2], panel.box))

    async def _offer_panel_note(self, elements: Any, state: Any) -> str | None:
        """A pick card is about to open for a list in a panel nobody asked for. Sent again, the user is asked."""
        panel = panel_on(elements)
        if panel is None or not await self._is_offer(panel):
            return None
        self._last_guard_event = {"guard": "offer_panel", "target": panel.bar}
        if await self._close_offer_panel(panel, state):
            self._last_guard_event["screen_moved"] = True
            return ("Not sent: that list was in a panel the app slid over the page to promote something, which the goal "
                    "does not ask for. The system closed the panel. Go on with the goal on the page now on screen: its "
                    "element indexes are new.")
        way = (panel_on(getattr(state, "indexed_elements", None)) or panel).way_out
        return (
            "Not sent: this list is in a panel the app slid over the page to promote something, which the goal does not "
            f"ask for. Close it ({way}, or press_key BACK) and go on with the goal on "
            "the page under it. If the user does need this panel, send the same action again."
        )
