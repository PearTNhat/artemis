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

"""``/api/sessions/{id}/steps/{n}/debug``: one step put together from the logs of its turn."""

import json
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from apps.admin_console.routers import steps

SID = "2e915bc2-53a6-4cd4-a57a-79c984f252f7"


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = sqlite3.connect(tmp_path / "t.db")
    db.execute("create table steps (step_id, session_id, step_number, timestamp, pre_image_name, post_image_name)")
    db.executemany("insert into steps values (?,?,?,?,?,?)", [
        ("tap", SID, 1, 102.0, "a", "b"), ("scroll", SID, 2, 112.0, "b", "c"), ("old", SID, 3, 50.0, "c", None)])
    db.commit()
    run = tmp_path / SID
    (run / "requests").mkdir(parents=True)
    (run / "form_apply").mkdir()
    (run / "turns.jsonl").write_text("\n".join(map(json.dumps, [
        {"turn": 1, "llm_s": 0.8, "in_tok": 900, "actions": [
            {"tool": "click", "args": {"target": 8}, "status": "error", "msg": "Tap not sent", "call": "c1", "step": "tap",
             "guard": {"guard": "mis_aimed_tap"}}]},
        {"turn": 2, "actions": [{"tool": "ask_user_choice", "args": {}, "status": "success", "call": "c2"}]}])) + "\n{cut")
    (run / "events.jsonl").write_text("\n".join(map(json.dumps, [
        {"at": 100.0, "turn": 1, "event": "model_requested"},
        {"at": 103.5, "turn": 1, "event": "action_done", "step": "tap", "tool": "click", "guard": "mis_aimed_tap"},
        {"at": 110.0, "turn": 2, "event": "model_requested"}])))
    (run / "requests" / "turn_001.json").write_text(json.dumps({"tools": [{"name": "click"}], "messages": [
        {"type": "system", "data": {"content": "rules"}},
        {"type": "AIMessageChunk", "data": {"content": "", "tool_calls": [{"name": "click", "args": {"target": 8}}]}},
        {"type": "human", "data": {"content": [{"type": "text", "text": "[8] Tea"}, {"type": "image", "base64": "file:x"}]}},
    ]}))
    (run / "form_apply" / "c2.json").write_text(json.dumps({"total_count": 2, "events": [
        {"event": "tapped", "label": "Pearl", "kind": "checkbox", "tick": "filled"}]}))
    monkeypatch.setattr(steps, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(steps, "TRACES_PATH", tmp_path)
    app = FastAPI()
    app.include_router(steps.router)
    return TestClient(app)


def _get(client, step):
    return client.get(f"/api/sessions/{SID}/steps/{step}/debug")


def test_a_refused_tap_shows_what_the_model_got_and_which_guard_stopped_it(client):
    d = _get(client, 1).json()
    assert (d["turn"], d["by_system"], d["tools"]) == (1, False, ["click"])
    assert [m["role"] for m in d["messages"]] == ["system", "ai", "screen"]
    assert d["messages"][1]["text"] == 'click({"target": 8})' and d["messages"][2]["text"] == "[8] Tea\n[image]"
    assert (d["actions"][0]["guard"], d["actions"][0]["this_step"]) == ("mis_aimed_tap", True)
    assert [e["after_s"] for e in d["events"]] == [0.0, 3.5]


def test_a_scroll_of_the_system_belongs_to_the_turn_it_happened_in(client):
    d = _get(client, 2).json()
    assert (d["turn"], d["by_system"], d["messages"]) == (2, True, [])
    assert d["actions"][0]["form"]["level"] == "UNKNOWN" and d["actions"][0]["form"]["ticked"] == 1


def test_a_step_with_no_log_and_a_step_that_does_not_exist(client):
    assert _get(client, 3).json()["turn"] is None
    assert _get(client, 9).status_code == 404
    assert client.get("/api/sessions/..%2f..%2fetc/steps/1/debug").status_code in (404, 422)
