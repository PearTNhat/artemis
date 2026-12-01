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

"""``/api/sessions/{id}/choices``: backfill source for user-choice Q&A history."""

import json

from apps.admin_console.services import media_service as media_service_module
from apps.admin_console.services.media_service import MediaService


def test_get_session_choices_reads_ledger_and_backfills_legacy_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(media_service_module, "TRACES_PATH", tmp_path)
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    monkeypatch.setattr(media_service_module, "IMAGES_DIR", images_dir)
    (images_dir / "abc123.jpg").write_bytes(b"jpg")

    session_dir = tmp_path / "sess-choices"
    session_dir.mkdir()
    records = [
        {
            "choice_id": "c_rules",
            "session_id": "sess-choices",
            "kind": "confirm_rules",
            "question": "Kiểm tra lại yêu cầu trước khi chạy?",
            "reason": "PHẢI LÀM:\n• điền tên",
            "options": [{"id": "1", "label": "Đúng, bắt đầu chạy"}],
            "created_at": 10.0,
            "resolved_at": 14.0,
            "waited_s": 4.0,
            "status": "resolved",
            "answer": {"choice_id": "c_rules", "type": "option", "option_id": "1", "label": "Đúng, bắt đầu chạy"},
            "answer_summary": "1. Đúng, bắt đầu chạy",
        },
        {
            "choice_id": "c_tap",
            "session_id": "sess-choices",
            "kind": "confirm_tap",
            "question": "Cho bấm Save?",
            "reason": "Luật: không lưu",
            "options": [{"id": "1", "label": "Cho bấm"}, {"id": "2", "label": "Không bấm"}],
            "screenshot_path": str(images_dir / "abc123.jpg"),
            "created_at": 20.0,
            "resolved_at": 25.0,
            "waited_s": 5.0,
            "status": "resolved",
            "answer": {"choice_id": "c_tap", "type": "option", "option_id": "2", "label": "Không bấm"},
            "answer_summary": "2. Không bấm",
        },
    ]
    (session_dir / "user_choices.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\nnot json\n",
        encoding="utf-8",
    )

    from apps.admin_console.database.repositories import step_repository as step_repo_mod

    monkeypatch.setattr(
        step_repo_mod.step_repo,
        "get_session_steps",
        lambda sid: [
            {
                "step_id": "s-legacy",
                "step_number": 3,
                "timestamp": 35.0,
                "pre_image_name": "abc123",
                "action_taken": {
                    "action": "ask_user_choice",
                    "question": "Chọn món nào?",
                    "answer_summary": "1. Trà sữa",
                },
                "extra_metadata": {
                    "user_choice": {
                        "choice_id": "c_legacy",
                        "kind": "pick_item",
                        "question": "Chọn món nào?",
                        "options": [{"id": "1", "label": "Trà sữa"}],
                        "answer": {"choice_id": "c_legacy", "type": "option", "option_id": "1", "label": "Trà sữa"},
                        "user_wait_s": 3.0,
                    }
                },
            },
            {
                # Same choice_id as c_tap -> must not duplicate
                "step_id": "s-dup",
                "step_number": 2,
                "timestamp": 25.0,
                "action_taken": {"action": "ask_user_choice"},
                "extra_metadata": {"user_choice": {"choice_id": "c_tap"}},
            },
        ],
    )

    result = MediaService.get_session_choices("sess-choices")

    assert [r["choice_id"] for r in result["records"]] == ["c_rules", "c_tap", "c_legacy"]
    assert result["records"][1]["screenshot_url"] == "/api/images/abc123.jpg"
    assert result["records"][2]["screenshot_url"] == "/api/images/abc123.jpg"
    assert result["pending_choice"] is None


def test_choices_routes_are_registered():
    from apps.admin_console.routers import media, tasks

    media_paths = {getattr(r, "path", None) for r in media.router.routes}
    task_paths = {getattr(r, "path", None) for r in tasks.router.routes}
    assert "/api/sessions/{session_id}/choices" in media_paths
    assert "/api/tasks/{session_id}/choices/{choice_id}/screenshot" in task_paths

