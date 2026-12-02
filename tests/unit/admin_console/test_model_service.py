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

import json
from unittest.mock import patch, MagicMock

import pytest

from apps.admin_console.services.model_service import ModelService


@pytest.fixture(autouse=True)
def _google_config():
    """Pin the provider: the real config file on a dev machine may use the Gemini CLI."""
    with patch.object(
        ModelService, "_get_llm_provider_and_model", return_value=("google", "gemini-3.8-flash")
    ):
        yield


def test_get_active_model_info_pro_architecture():
    """Verify that pro profile returns Pro architecture while keeping real LLM model."""
    info = ModelService.get_active_model_info("pro")
    assert info["name"] == "Pro"
    assert info["architecture"] == "ARTEMIS Pro"
    assert info["provider"] == "google"
    assert "id" in info


def test_get_active_model_info_flash_architecture():
    """Verify that flash profile returns Flash architecture."""
    info = ModelService.get_active_model_info("flash")
    assert info["name"] == "Flash"
    assert info["architecture"] == "ARTEMIS Flash"
    assert info["provider"] == "google"


def test_resolve_session_profile_from_device_info():
    """Verify profile resolution from device_info JSON."""
    row = {"device_info": json.dumps({"profile": "pro"})}
    assert ModelService.resolve_session_profile(row) == "pro"

    row_flash = {"device_info": json.dumps({"profile": "flash"})}
    assert ModelService.resolve_session_profile(row_flash) == "flash"


def test_resolve_session_profile_from_agent_names():
    """Verify profile resolution from agent/trace names."""
    row = {"device_info": None}
    assert ModelService.resolve_session_profile(row, agent_names=["planner", "operator"]) == "pro"
    assert ModelService.resolve_session_profile(row, agent_names=["flashrunner"]) == "flash"


def test_get_active_model_info_explicit_override():
    """Explicit model_id/provider overrides the active config fallback."""
    info = ModelService.get_active_model_info(
        "flash", model_id="qwen3-vl:8b-32k", provider="openai"
    )
    assert info["name"] == "Flash"
    assert info["id"] == "qwen3-vl:8b-32k"
    assert info["provider"] == "openai"

    unknown = ModelService.get_active_model_info("pro", model_id="", provider="")
    assert unknown["name"] == "Pro"
    assert unknown["id"] == ""
    assert unknown["provider"] == ""


def test_parse_llm_source_and_resolve_session_model():
    """Parse provider:model_id from llm_usage sources and device_info."""
    assert ModelService.parse_llm_source("openai:qwen3-vl:8b-32k") == ("openai", "qwen3-vl:8b-32k")
    assert ModelService.parse_llm_source("agy:gemini-3.8-flash-low") == ("agy", "gemini-3.8-flash-low")
    assert ModelService.parse_llm_source("agy_oneshot:gemini-3.8-flash-low") == ("agy", "gemini-3.8-flash-low")
    assert ModelService.parse_llm_source("lens:step_capsule:google:gemini-3.6-flash") == ("google", "gemini-3.6-flash")

    row = {"device_info": json.dumps({"model_id": "gemini-3.1-flash-lite", "model_provider": "google"})}
    assert ModelService.resolve_session_model(row, llm_model_entry=("openai", "qwen3-vl:8b-32k")) == (
        "google",
        "gemini-3.1-flash-lite",
    )
    assert ModelService.resolve_session_model({"device_info": None}, llm_model_entry=("openai", "qwen3-vl:8b-32k")) == (
        "openai",
        "qwen3-vl:8b-32k",
    )


def test_session_repository_get_session_llm_models_map(tmp_path):
    """Batch-resolve per-session models from llm_usage and retry fallback traces."""
    import sqlite3
    from apps.admin_console.database.repositories.session_repository import SessionRepository

    db_path = tmp_path / "data_engine.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE sessions (session_id TEXT PRIMARY KEY)")
    conn.execute(
        "CREATE TABLE traces (trace_id TEXT PRIMARY KEY, session_id TEXT, step_id TEXT, "
        "parent_trace_id TEXT, type TEXT, name TEXT, timestamp REAL, duration REAL, status TEXT, payload TEXT)"
    )
    conn.executemany(
        "INSERT INTO traces (trace_id, session_id, type, name, timestamp, payload) VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("t1", "s-qwen", "llm_call", "llm_usage", 1.0, json.dumps({"source": "lens:step_capsule:gemini-3.6-flash", "node": "lens"})),
            ("t2", "s-qwen", "llm_call", "llm_usage", 2.0, json.dumps({"source": "openai:qwen3-vl:8b-32k", "node": "FlashRunner"})),
            ("t3", "s-err", "llm_call", "ChatGoogleGenerativeAI", 1.0, json.dumps({"error": "Error calling model 'gemini-3.1-flash-lite'"})),
        ],
    )
    conn.commit()
    conn.close()

    repo = SessionRepository(db_path=db_path)
    models = repo.get_session_llm_models_map(["s-qwen", "s-err", "s-missing"])
    assert models["s-qwen"] == ("openai", "qwen3-vl:8b-32k")
    assert models["s-err"] == ("google", "gemini-3.1-flash-lite")
    assert "s-missing" not in models
