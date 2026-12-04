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
"""L-112: the same drink picked for two cups; the tap lands on the other cup's row.

Element lists of trace a0238577 (Grab "COMBO 3 LY"): the user picked "Oreo Mint
(Đá Đập) The Mát L" for both "Chọn Ly 2" and "Chọn Ly 3". At turn 10 the model
tapped the row just above the "Chọn topping" title (cup 3) saying "for cup 2";
the CTA was then refused 3 times without telling where cup 2's row was.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from artemis.agents.flash.runner import FlashRunner

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens" / "grab_combo3_same_drink_two_cups_a0238577.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
OREO = "Oreo Mint (Đá Đập) The Mát L"
OK = SimpleNamespace(status="success", text_summary="Tapped.", metadata={})


def _runner():
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    picks = {"Chọn Ly 1": ["Triple Luck Matcha L"], "Chọn Ly 2": [OREO], "Chọn Ly 3": [OREO], "Chọn topping": ["Sợi Pha Lê"]}
    r._form_memory = {
        "groups": [{"title": t, "options": opts, "chosen": picks.get(t, [])} for t, opts in DATA["groups"].items()],
        "auto_answered": set(),
    }
    r._pending_form_selections = [
        {"group": g, "label": lb, "verified": False, "seen": False, "no_effect_near_bottom": False}
        for g, lbs in picks.items()
        for lb in lbs
    ]
    return r


def _sel(r, group):
    return next(s for s in r._pending_form_selections if s["group"] == group)


def test_tap_on_cup3_row_credits_cup3_and_tells_cup2_is_above():
    r = _runner()
    note = r._update_form_selection_evidence(
        DATA["before_tap"], DATA["after_tap"], "click",
        {"target": 42, "target_description": f"{OREO} radio button"}, OK, None,
    )
    assert _sel(r, "Chọn Ly 3").get("tapped")
    assert not _sel(r, "Chọn Ly 2").get("tapped")
    assert note and "'Chọn Ly 3'" in note and "'Chọn Ly 2' → " in note and "direction='up'" in note


def test_direction_ignores_options_shared_by_several_groups():
    """Cup 2's drinks are all cup 3's drinks too: they do not make cup 2 'on screen'."""
    r = _runner()
    assert r._form_group_direction("Chọn Ly 2", DATA["after_tap"]) == "above"
    assert r._form_group_direction("Chọn Ly 3", DATA["after_tap"]) is None  # its rows are on screen


def test_guard_reason_says_not_tapped():
    r = _runner()
    r._update_form_selection_evidence(
        DATA["before_tap"], DATA["after_tap"], "click",
        {"target": 42, "target_description": f"{OREO} radio button"}, OK, None,
    )
    _sel(r, "Chọn Ly 1").update(verified=True)
    _sel(r, "Chọn topping").update(verified=True)
    _sel(r, "Chọn Ly 3").update(verified=True)
    _sel(r, "Chọn Ly 2").update(seen=True)  # passed on an earlier screen, as in the run
    cta = next(e for e in DATA["after_tap"] if e["text"].startswith("Add to Basket"))
    msg = r._check_pending_form_selections_guard("click", {"target": cta["index"]}, None, index_elements=DATA["after_tap"])
    assert msg and "Chọn Ly 2 → 'Oreo Mint (Đá Đập) The Mát L' (above: swipe direction='up')" in msg
    assert r._last_guard_event["reasons"] == ["seen_not_tapped"]


def test_reminder_points_each_cup_to_its_own_row():
    """Turn 5: both cups' rows are on screen; the model skipped cup 2's (L-113)."""
    r = _runner()
    for sel in r._pending_form_selections:
        sel["seen"] = True
    _sel(r, "Chọn Ly 1").update(verified=True)
    msg = r._form_choice_reminder(DATA["turn5_both_rows"])
    assert "Chọn Ly 2 → 'Oreo Mint (Đá Đập) The Mát L' is [13] on this screen (its control [41])" in msg
    assert "Chọn Ly 3 → 'Oreo Mint (Đá Đập) The Mát L' is [29] under the bottom bar" in msg


def test_reminder_names_no_row_when_its_group_is_undecidable():
    r = _runner()
    rows = [e for e in DATA["turn5_both_rows"] if not e["text"].startswith("Chọn")]  # no group title at all
    for sel in r._pending_form_selections:
        sel["seen"] = True
    msg = r._form_choice_reminder(rows) or ""
    assert "is [" not in msg
