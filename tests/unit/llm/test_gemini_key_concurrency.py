"""Several Gemini calls at once on one shared model: a failure blames only the key that call was sent with (L-252)."""

import asyncio

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import SecretStr

from artemis.agents.explorer.native_runner import _generate_content_with_reliability
from artemis.llm.google import key_pool
from artemis.llm.google.key_pool import GeminiKeyPool
from artemis.services.llm import _run_with_recovery


@pytest.fixture
def seven_keys(monkeypatch):
    pool = GeminiKeyPool()
    pool._keys, pool._initialized, pool._current_index = [f"key_{i}" for i in range(1, 8)], True, 0
    monkeypatch.setattr(key_pool, "_GLOBAL_KEY_POOL", pool)
    return pool


@pytest.mark.asyncio
@pytest.mark.parametrize("bad,error,blocked", [
    (1, "401 UNAUTHENTICATED. API key not valid", "_permanent_bad_keys"),
    (4, "401 UNAUTHENTICATED. API key not valid", "_permanent_bad_keys"),
    (1, "429 RESOURCE_EXHAUSTED. Requests per minute", "_disabled_keys"),
])
async def test_calls_sharing_a_model_block_only_the_keys_that_failed(seven_keys, bad, error, blocked):
    """L-252: a call blamed the key the model held after another call had already switched it."""
    pool, broken = seven_keys, {f"key_{i}" for i in range(1, bad + 1)}
    model = ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite", google_api_key=SecretStr("key_1"))

    async def call():
        key = model.google_api_key.get_secret_value()
        await asyncio.sleep(0.01)
        if key in broken:
            raise RuntimeError(error)
        return key

    used = await asyncio.wait_for(asyncio.gather(*[
        _run_with_recovery(call, provider="google", model_wrapper=model) for _ in range(7)]), 5)
    assert not set(used) & broken
    assert set(getattr(pool, blocked)) <= broken and "key_1" in getattr(pool, blocked)


@pytest.mark.asyncio
async def test_native_calls_sharing_a_client_block_only_the_key_that_failed(seven_keys):
    held = {"key": "key_1"}

    async def call():
        key = held["key"]
        await asyncio.sleep(0.01)
        if key == "key_1":
            raise RuntimeError("401 UNAUTHENTICATED. API key not valid")
        return key

    used = await asyncio.wait_for(asyncio.gather(*[
        _generate_content_with_reliability(call, on_rotate=lambda k: held.update(key=k), current_key_getter=lambda: held["key"])
        for _ in range(5)]), 5)
    assert "key_1" not in used and seven_keys._permanent_bad_keys == {"key_1"}
