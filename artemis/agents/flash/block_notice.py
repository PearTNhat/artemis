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

"""Tells the interface when the system, not the phone, decided what became of the model's call (L-272)."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import ToolMessage

from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def step_notice(exec_result: Any) -> dict[str, str] | None:
    """``kind``: ``blocked`` (nothing was sent), ``corrected`` (sent to another target) or ``taken_over`` (the system
    did something else, such as opening a card). ``None`` for an ordinary action or an error of the device."""
    meta = getattr(exec_result, "metadata", None) or {}
    sent = getattr(exec_result, "status", "") == "success"
    for key, kind in (("guard", "taken_over" if sent else "blocked"), ("corrected", "corrected")):
        event = meta.get(key)
        if isinstance(event, dict) and event.get("guard"):
            return {"kind": kind, "guard": str(event["guard"])}
    return None


def publish_report_refusals(engine: Any, messages: list) -> None:
    """A refused "the task is done" has no step of its own: it is a note on the step that follows."""
    if engine is None or not getattr(engine, "current_session_id", None):
        return
    for m in messages:
        if not isinstance(m, ToolMessage) or m.name != "report_task_status" or m.status != "error":
            continue
        try:
            engine.record_trace(
                type="log", name="system_block", step_id=engine.current_step_id or engine.allocate_step_id(),
                payload={"tool": m.name, "message": str(m.content)},
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"The refused report could not be shown: {exc!r}")
