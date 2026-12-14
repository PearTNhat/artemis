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

"""Run-level loop breaker for the Flash runner.

A weak model can redo the same steps forever (re-add an item it does not see,
re-tap a hint label). Prompts and notices do not stop it, so this is enforced
in code: every model action gets a signature = (screen *content and element
states*, tool, target point / key / typed text, and the same of the action
before it). The same signature a 2nd time -> warning notice; a 3rd time -> the
run stops as failed with the reason.

The screen part is its content (labels of the foreground app), not just its
layout, so legitimate repetition that changes what is shown (tap "+" to raise a
quantity, swipe down a list, type into successive fields) never matches.
"""

from __future__ import annotations

from typing import Any

from artemis.workflow.targets import screen_content_key

WARN_AT = 2
STOP_AT = 3
_IGNORED = frozenset(
    {
        "wait_for_text",
        "wait_until_gone",
        "wait_for_screen_change",
        "wait_for_delay",
        "wait",
        "ask_user_choice",
        "report_task_status",
    }
)


def guard_screen(ctx: Any) -> dict[str, Any] | None:
    """The screen the loop guard keys on: the raw tree of the latest capture, or in SVG mode (no tree is
    published) the SVG observation's elements. Without this fallback every SVG run fed the guard None, so it
    never counted an action (swipe down/up 20 times, ask_explorer 30 times: runs f6b2afe6, b2456e20)."""
    raw = getattr(ctx, "last_raw_observation", None) if ctx is not None else None
    if raw:
        return raw
    svg = getattr(ctx, "last_svg_observation", None) if ctx is not None else None
    if isinstance(svg, dict) and svg.get("elements"):
        return {"elements": svg["elements"], "width": svg.get("w"), "height": svg.get("h")}
    return None


def _pt(p: Any) -> str:
    return f"{int(p[0]) // 25},{int(p[1]) // 25}"


def action_key(name: str, args: dict[str, Any], resolved_point: Any = None) -> str:
    args = args or {}
    point = resolved_point if isinstance(resolved_point, (list, tuple)) and len(resolved_point) == 2 else None
    if point is None:
        tgt = args.get("target") or args.get("coordinates")
        if isinstance(tgt, (list, tuple)) and len(tgt) == 2:
            point = tgt
    pt = _pt(point) if point is not None else ""
    seq = args.get("sequence")
    if isinstance(seq, list):
        pt = ";".join(_pt(p) for p in seq if isinstance(p, (list, tuple)) and len(p) == 2)
    targets = args.get("targets")
    if isinstance(targets, list) and targets:
        # click_sequence by element index: without this every call keyed the
        # same "click_sequence||" and two different sequences counted as a loop.
        pt = "t:" + ",".join(str(t) for t in targets)
    extra = str(args.get("text") or args.get("key") or args.get("direction") or args.get("app_name") or "")
    return f"{name}|{pt}|{extra.strip().casefold()}"


class LoopGuard:
    def __init__(self, warn_at: int = WARN_AT, stop_at: int = STOP_AT):
        self.warn_at = warn_at
        self.stop_at = stop_at
        self.counts: dict[str, int] = {}
        self.prev = ""
        self._history: list[tuple[str, str]] = []
        self._cycle_counts: dict[tuple[str, str, str, str], int] = {}
        self.notice: str | None = None
        self.stop_reason: str | None = None

    @staticmethod
    def _act_desc(act: str) -> str:
        return act.replace("|", " ", 1).strip()

    def note(self, name: str, args: dict[str, Any], pre_raw: dict[str, Any] | None, resolved_point: Any = None) -> None:
        """Counts one executed model action taken on the screen ``pre_raw``."""
        if name in _IGNORED or self.stop_reason:
            return
        screen = screen_content_key(pre_raw)
        if screen is None:
            return
        act = action_key(name, args, resolved_point)
        # 2-screen A <-> B oscillation check: allow one screen to have a ticking clock/price
        # by requiring a0 != a1, a2 == a0, a3 == a1, and at least one recurring screen.
        self._history.append((screen, act))
        if len(self._history) >= 4:
            (s0, a0), (s1, a1), (s2, a2), (s3, a3) = self._history[-4:]
            if a0 != a1 and a2 == a0 and a3 == a1 and (s2 == s0 or s3 == s1):
                anchors = []
                if s2 == s0:
                    anchors.append((s0, a0, "*", a1))
                if s3 == s1:
                    anchors.append(("*", a0, s1, a1))
                cyc_n = max(self._cycle_counts.get(k, 1) + 1 for k in anchors)
                for k in anchors:
                    self._cycle_counts[k] = cyc_n
                d0, d1 = self._act_desc(a0), self._act_desc(a1)
                if cyc_n >= self.stop_at:
                    self.stop_reason = (
                        f"Loop detected: oscillating back and forth between two screens ({d0} <-> {d1})"
                        f" {cyc_n} times without progress; the run was stopped instead of looping forever."
                    )
                    return
                if cyc_n >= self.warn_at:
                    self.notice = (
                        f"[Loop warning] You are going back and forth between two screens ({d0} <-> {d1})"
                        " without making progress. Stop repeating this cycle and try a different element,"
                        " coordinates, or strategy. One more cycle stops the run."
                    )
                    self.prev = act
                    return

        # The step before is part of the key: a real loop repeats the whole
        # path (same step after the same step); fixing a form and tapping its
        # confirm button again comes after a different step.
        key = f"{screen}|{act}|after:{self.prev}"
        prev_act = self.prev
        self.prev = act  # the previous step's action only: its screen may hold a ticking clock
        n = self.counts.get(key, 0) + 1
        self.counts[key] = n
        what = f"{name} {action_key(name, args, resolved_point).split('|', 1)[1]}".strip()
        oscillating = (
            len(self._history) >= 3
            and self._history[-3][1] == act
            and prev_act != act
            and prev_act != ""
        )
        if n >= self.stop_at:
            if oscillating:
                self.stop_reason = (
                    f"Loop detected: oscillating back and forth ({what} <-> {self._act_desc(prev_act)})"
                    f" {n} times without progress; the run was stopped instead of looping forever."
                )
            else:
                self.stop_reason = (
                    f"Loop detected: the same action ({what}) was taken {n} times on the same screen content"
                    " without getting anywhere; the run was stopped instead of looping forever."
                )
        elif n >= self.warn_at:
            if oscillating:
                self.notice = (
                    f"[Loop warning] You are going back and forth between two screens"
                    f" ({what} <-> {self._act_desc(prev_act)}) without making progress."
                    " Try a different element or coordinate. One more cycle stops the run."
                )
            else:
                self.notice = (
                    f"[Loop warning] You already did exactly this ({what}) on this same screen earlier in"
                    " this run. Repeating it will not change the outcome: if the task is already done (an"
                    " item you added may be further down a scrolling list), verify and call"
                    " report_task_status; otherwise try something different. One more identical"
                    " repetition stops the run."
                )

    def pop_notice(self) -> str | None:
        n, self.notice = self.notice, None
        return n
