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

"""Tests for /api/sessions pagination and search filtering."""

import sqlite3
import pytest
from fastapi import Response

from apps.admin_console.database.repositories.session_repository import SessionRepository
from apps.admin_console.routers import sessions as sessions_router


def _create_sessions_db(db_path) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY,
            start_time REAL,
            end_time REAL,
            status TEXT,
            initial_goal TEXT,
            device_info TEXT,
            pid INTEGER
        )
        """
    )
    rows = [
        ("sess-1", 100.0, 110.0, "completed", "Open Settings", "{}", None),
        ("sess-2", 200.0, 210.0, "completed", "Search Weather", "{}", None),
        ("sess-3", 300.0, 310.0, "failed", "Open Camera", "{}", None),
        ("sess-4", 400.0, 410.0, "completed", "Open Settings Wi-Fi", "{}", None),
        ("sess-5", 500.0, 510.0, "completed", "Check Clock", "{}", None),
    ]
    conn.executemany("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def test_get_sessions_page_pagination_and_search(tmp_path):
    db_path = tmp_path / "data_engine.db"
    _create_sessions_db(db_path)
    repo = SessionRepository(db_path=db_path)

    page1, total = repo.get_sessions_page(limit=2, offset=0)
    assert total == 5
    assert [r["session_id"] for r in page1] == ["sess-5", "sess-4"]

    page2, total2 = repo.get_sessions_page(limit=2, offset=2)
    assert total2 == 5
    assert [r["session_id"] for r in page2] == ["sess-3", "sess-2"]

    filtered, filtered_total = repo.get_sessions_page(limit=10, offset=0, q="settings")
    assert filtered_total == 2
    assert [r["session_id"] for r in filtered] == ["sess-4", "sess-1"]


@pytest.mark.asyncio
async def test_list_sessions_endpoint_paginated_and_legacy(tmp_path, monkeypatch):
    db_path = tmp_path / "data_engine.db"
    _create_sessions_db(db_path)
    repo = SessionRepository(db_path=db_path)

    monkeypatch.setattr(sessions_router, "session_repo", repo)
    monkeypatch.setattr(sessions_router.media_service, "build_video_index", lambda: {})
    monkeypatch.setattr(sessions_router.media_service, "resolve_video_url", lambda *a, **kw: None)
    monkeypatch.setattr(sessions_router.model_service, "get_active_model_info", lambda *a, **kw: {})
    monkeypatch.setattr(sessions_router.model_service, "resolve_session_profile", lambda *a, **kw: None)

    resp = Response()
    paginated = await sessions_router.list_sessions(response=resp, limit=2, offset=1, paginated=True)
    assert resp.headers["X-Total-Count"] == "5"
    assert paginated["total"] == 5
    assert paginated["has_more"] is True
    assert [r["session_id"] for r in paginated["items"]] == ["sess-4", "sess-3"]

    legacy = await sessions_router.list_sessions()
    assert isinstance(legacy, list)
    assert len(legacy) == 5

