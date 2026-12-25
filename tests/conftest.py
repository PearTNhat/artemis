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

"""Repository-wide pytest fixtures and classification helpers.

The default test paths contain only deterministic tests.  Tests under the
integration and end-to-end trees remain directly runnable, and receive stable
markers here so callers can select them without relying on filename patterns.
"""

import os
from pathlib import Path

import pytest

from artemis.drivers.mock.mock_driver import MockDeviceDriver

os.environ["ARTEMIS_DEBUG_AI_IO"] = "false"  # on by default: tests would write into the traces of real runs


def _limit_native_threads(n: int) -> None:
    """For ``scripts/test_fast.py``: idle OCR threads spin and took 4x the CPU, so parallel processes starved."""
    import cv2
    import onnxruntime as ort

    cv2.setNumThreads(1)
    original = ort.InferenceSession.__init__

    def init(self, path_or_bytes, sess_options=None, *args, **kwargs):
        opts = sess_options or ort.SessionOptions()
        opts.intra_op_num_threads = n
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        original(self, path_or_bytes, opts, *args, **kwargs)

    ort.InferenceSession.__init__ = init


if os.environ.get("ARTEMIS_TEST_THREADS"):
    _limit_native_threads(int(os.environ["ARTEMIS_TEST_THREADS"]))


@pytest.fixture(autouse=True)
def _no_live_ipc(monkeypatch, request):
    """Keep tests off a running admin console.

    DataEngine discovers the IPC port from env, port files or even
    http://127.0.0.1:8000/api/status, so without this every test that builds an
    engine streams fake sessions ("search test session", ...) into the user's
    live UI. Tests that exercise IPC patch read_ipc_port themselves.
    """
    if request.node.get_closest_marker("live_ipc"):
        return
    monkeypatch.setattr("artemis.data_engine.engine.read_ipc_port", lambda: None)


@pytest.fixture(autouse=True)
def _no_commitment_block_from_env(monkeypatch):
    """A test-run safety switch in the developer's .env must not change unit tests.

    Tests of the commitment block set ARTEMIS_BLOCK_COMMITMENT_TAPS themselves.
    """
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)


@pytest.fixture(autouse=True)
def _no_live_rules_extraction(monkeypatch, request):
    """Loop tests script the model turn by turn; the start-of-run rules extraction
    (L-082) would call a real model and wait for a confirmation card. Tests of the
    rules call ``_prepare_user_rules`` themselves and opt in with ``user_rules``.
    """
    if request.node.get_closest_marker("user_rules"):
        return

    async def _skip(self, llm):
        return None

    try:
        monkeypatch.setattr(
            "artemis.agents.flash.runner.FlashRunner._prepare_user_rules", _skip
        )
    except (ImportError, AttributeError):
        pass


@pytest.fixture
def mock_driver():
    """Provide an isolated mock mobile driver."""
    return MockDeviceDriver(device_id="fixture-mock-device", width=1080, height=2400)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Attach test-layer markers according to the owning test directory."""
    for item in items:
        parts = Path(str(item.path)).parts
        if "integration" in parts:
            item.add_marker(pytest.mark.integration)
        if "e2e" in parts:
            item.add_marker(pytest.mark.e2e)


@pytest.fixture(autouse=True)
def _fresh_focus_memory(monkeypatch):
    """Observations are screenshot -> SVG only (no XML tree); no focus is carried between tests."""
    from artemis.vision import caret

    monkeypatch.setattr(caret, "sticky", caret.StickyFocus())  # no focus carried between tests
    yield
