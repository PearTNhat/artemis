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

"""What one Flash turn sent to the model, kept whole so ``scripts/replay_turn.py`` can ask it again.

Written before the call to ``<session trace dir>/requests/turn_NNN.json``, only while AI I/O debug is on.
Pictures are stored once each, next to it, under their hash.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import BaseMessage, messages_from_dict, messages_to_dict

from artemis.utils.ai_io_logger import is_ai_io_debug_enabled

REQUESTS_DIR = "requests"
_FILE = "file:"


def request_path(run_dir: Path | str, turn: int) -> Path:
    return Path(run_dir) / REQUESTS_DIR / f"turn_{turn:03d}.json"


def picture_name(picture: bytes | None) -> str | None:
    """The name the data engine stores this picture under (``traces/images``)."""
    return hashlib.sha256(picture).hexdigest() if picture else None


def _plain(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else str(value)


def _map_pictures(value: Any, change: Any) -> Any:
    """A copy of ``value`` with ``change`` applied to every base64 picture string."""
    if isinstance(value, list):
        return [_map_pictures(v, change) for v in value]
    if not isinstance(value, dict):
        return value
    if value.get("type") == "image" and isinstance(value.get("base64"), str):
        return {**value, "base64": change(value["base64"])}
    if value.get("type") == "image_url" and isinstance((value.get("image_url") or {}).get("url"), str):
        head, sep, data = value["image_url"]["url"].partition("base64,")
        return {**value, "image_url": {**value["image_url"], "url": head + sep + change(data)}} if sep else value
    return {k: _map_pictures(v, change) for k, v in value.items()}


def save_request(directory: Path | str | None, turn: int, messages: list[BaseMessage], tools: list[Any],
                 options: dict[str, Any], screen: dict[str, Any] | None = None) -> Path | None:
    """Writes one request and the ``screen`` it was about; never raises (logging must not break a run)."""
    if directory is None or not is_ai_io_debug_enabled():
        return None
    try:
        path = request_path(directory, turn)
        path.parent.mkdir(parents=True, exist_ok=True)

        def store(data: str) -> str:
            name = hashlib.sha256(data.encode()).hexdigest()[:16] + ".img"
            file = path.parent / name
            if not file.exists():
                file.write_bytes(base64.b64decode(data))
            return _FILE + name

        body = {"turn": turn, "options": options, "tools": [dict(t) for t in tools],
                "messages": _map_pictures(messages_to_dict(messages), store), "screen": screen}
        path.write_text(json.dumps(body, ensure_ascii=False, default=_plain), encoding="utf-8")
        return path
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def load_request(path: Path) -> dict[str, Any]:
    """``turn``, ``options``, ``tools`` and ``messages`` as they were sent."""
    body = json.loads(path.read_text(encoding="utf-8"))

    def fetch(ref: str) -> str:
        return base64.b64encode((path.parent / ref[len(_FILE):]).read_bytes()).decode() if ref.startswith(_FILE) else ref

    return {**body, "messages": messages_from_dict(_map_pictures(body["messages"], fetch))}
