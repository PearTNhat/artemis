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

"""One step of a Flash run, put together from its logs: what the model got, what it asked for, what stopped it,
what came of it and how long each part took. Read by the step window of the web UI."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from artemis.utils.form_evidence import form_evidence
from artemis.utils.turn_capture import request_path
from artemis.utils.turn_log import EVENT_LOG_FILENAME, TURN_LOG_FILENAME


def _jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue  # the last line of a run that was killed
    return out


def read_logs(run_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The turns and the events a run logged."""
    return _jsonl(run_dir / TURN_LOG_FILENAME), _jsonl(run_dir / EVENT_LOG_FILENAME)


def _json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def turn_of_step(step_id: str, at: float | None, turns: list[dict[str, Any]], events: list[dict[str, Any]]) -> int | None:
    """The turn that made the step; the system's own steps (scrolls, automatic taps) are placed by their time."""
    for turn in turns:
        if any(a.get("step") == step_id for a in turn.get("actions") or []):
            return turn.get("turn")
    for event in events:
        if event.get("step") == step_id:
            return event.get("turn")
    began = [e for e in events if e.get("event") == "model_requested" and at is not None and e.get("at", 0) <= at]
    return began[-1].get("turn") if began else None


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for part in content if isinstance(content, list) else []:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict):
            parts.append(str(part.get("text") or "") if part.get("type") == "text" else f"[{part.get('type')}]")
    return "\n".join(p for p in parts if p)


def _messages(request: dict[str, Any]) -> list[dict[str, str]]:
    roles = {"system": "system", "human": "screen", "tool": "result"}
    out = []
    for message in request.get("messages") or []:
        data = message.get("data") or {}
        text = _text(data.get("content"))
        calls = [f"{c.get('name')}({json.dumps(c.get('args'), ensure_ascii=False)})" for c in data.get("tool_calls") or []]
        out.append({"role": roles.get(str(message.get("type")), "ai"), "text": "\n".join(filter(None, [text, *calls]))})
    return out


def _action(action: dict[str, Any], run_dir: Path, step_id: str) -> dict[str, Any]:
    call = str(action.get("call") or "")
    applied = _json(run_dir / "form_apply" / f"{call}.json") if call and "/" not in call else {}
    return {
        **{k: action.get(k) for k in ("tool", "args", "status", "msg", "action_s", "observe_s")},
        "guard": (action.get("guard") or {}).get("guard"),
        "no_effect": bool(action.get("no_effect")),
        "this_step": action.get("step") == step_id,
        "form": next(iter(form_evidence([applied])), None) if applied else None,
    }


def build_step_debug(db_path: Path | str, run_dir: Path, session_id: str, step_number: int) -> dict[str, Any] | None:
    """None when there is no such step; ``turn`` is None when the run kept no turn log for it."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = db.execute("select step_id, timestamp, pre_image_name, post_image_name from steps "
                         "where session_id=? and step_number=? limit 1", (session_id, step_number)).fetchone()
    finally:
        db.close()
    if row is None:
        return None
    step_id, stamp, before, after = row
    turns, events = read_logs(run_dir)
    turn = turn_of_step(step_id, stamp, turns, events)
    record = next((t for t in turns if t.get("turn") == turn), {})
    mine = [e for e in events if e.get("turn") == turn]
    request = _json(request_path(run_dir, turn)) if turn is not None else {}
    actions = [_action(a, run_dir, step_id) for a in record.get("actions") or []]
    return {
        "step": step_number,
        "turn": turn,
        "by_system": turn is not None and not any(a["this_step"] for a in actions),
        "before": before,
        "after": after,
        "model": record.get("model"),
        "tools": [str((t.get("function") or t).get("name")) for t in request.get("tools") or []],
        "messages": _messages(request),
        "actions": actions,
        "times": {k: record.get(k) for k in ("prep_s", "llm_s", "action_s", "observe_s", "user_wait_s", "other_s", "total_s")},
        "tokens": {k: record.get(k) for k in ("in_tok", "cached_tok", "out_tok")},
        "events": [{"event": e.get("event"), "tool": e.get("tool"), "guard": e.get("guard"),
                    "after_s": round(e["at"] - mine[0]["at"], 1)} for e in mine],
    }
