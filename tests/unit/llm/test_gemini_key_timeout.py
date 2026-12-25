"""A Gemini call that hangs moves on to another key, and the slow key stays usable (L-287)."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import SecretStr

from artemis.agents.flash import runner as flash_runner
from artemis.agents.flash.runner import FlashRunner
from artemis.llm.google import key_pool
from artemis.llm.google.key_pool import GeminiKeyPool
from artemis.llm.reliability import LLMExhaustedError
from artemis.services import llm as llm_service
from artemis.services.llm import _run_with_recovery


@pytest.fixture
def pool(monkeypatch, tmp_path):
    p = GeminiKeyPool()
    p._keys, p._initialized, p._current_index = ["key_1", "key_2", "key_3", "key_4"], True, 0
    monkeypatch.setattr(key_pool, "_GLOBAL_KEY_POOL", p)
    monkeypatch.setattr(llm_service, "PAUSE_FILE", tmp_path / ".artemis_paused")
    monkeypatch.setattr(llm_service.settings, "LLM_PAUSE_TIMEOUT_SECONDS", 0.05, raising=False)
    return p


@pytest.fixture
def waits(monkeypatch):
    slept, real_sleep = [], asyncio.sleep

    async def sleep(seconds, *args):
        slept.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(llm_service.asyncio, "sleep", sleep)
    return slept


def gemini(key="key_1"):
    return ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite", google_api_key=SecretStr(key))


def caller(model, broken, error):
    tried = []

    async def call():
        key = model.google_api_key.get_secret_value()
        tried.append(key)
        if key in broken:
            raise error
        return "ok"

    return call, tried


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [
    TimeoutError(),
    RuntimeError("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete."),
])
async def test_a_hanging_key_is_skipped_at_once_and_not_locked(pool, waits, error):
    model = gemini()
    call, tried = caller(model, {"key_1", "key_2"}, error)

    assert await _run_with_recovery(call, provider="google", model_wrapper=model) == "ok"

    assert tried == ["key_1", "key_2", "key_3"]
    assert not any(waits)
    assert not pool._disabled_keys and not pool._permanent_bad_keys
    assert pool.get_active_key() == "key_3"


@pytest.mark.asyncio
async def test_calls_in_parallel_leave_the_hanging_key_together(pool, waits):
    model = gemini()

    async def call():
        key = model.google_api_key.get_secret_value()
        await asyncio.wait_for(asyncio.Event().wait(), 0.01) if key == "key_1" else None
        return key

    used = await asyncio.gather(*[
        _run_with_recovery(call, provider="google", model_wrapper=model) for _ in range(4)])
    assert set(used) == {"key_2"}


TWELVE = [f"key_{i}" for i in range(1, 13)]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("504 DEADLINE_EXCEEDED. Deadline expired.")])
async def test_the_last_of_twelve_keys_still_gets_its_try(pool, waits, error):
    pool._keys = TWELVE
    model = gemini()
    call, tried = caller(model, set(TWELVE[:-1]), error)

    assert await _run_with_recovery(
        call, provider="google", endpoint_key="google:hang-test", model_wrapper=model) == "ok"
    assert tried == TWELVE
    assert not any(waits)


@pytest.mark.asyncio
async def test_the_call_ends_once_every_key_hung(pool, waits):
    model = gemini()
    call, tried = caller(model, set(pool._keys), TimeoutError())

    token = llm_service._FALLBACK_AVAILABLE.set(True)
    try:
        with pytest.raises(LLMExhaustedError):
            await _run_with_recovery(call, provider="google", model_wrapper=model)
    finally:
        llm_service._FALLBACK_AVAILABLE.reset(token)
    assert tried == pool._keys
    assert not pool._disabled_keys and not pool._permanent_bad_keys


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,least,most", [("google", 12 * 30, 15 * 30), ("openai", 180, 180)])
async def test_a_turn_has_time_for_every_gemini_key(pool, monkeypatch, provider, least, most):
    pool._keys = TWELVE
    limits = []

    async def wait(call, timeout_seconds, hard_timeout):
        call.close()
        limits.append(hard_timeout)

    monkeypatch.setattr(flash_runner, "invoke_llm_with_timeout_message", wait)
    llm = SimpleNamespace(endpoint=SimpleNamespace(provider=provider))
    llm.bind_tools = lambda tools: llm
    await object.__new__(FlashRunner)._invoke_model(llm, [], [])
    assert least <= limits[0] <= most


@pytest.mark.asyncio
@pytest.mark.parametrize("keys,error", [
    (["key_1"], TimeoutError()),
    (["key_1", "key_2"], RuntimeError("503 UNAVAILABLE. The model is experiencing high demand.")),
])
async def test_an_only_key_or_a_busy_model_keeps_the_key_and_backs_off(pool, waits, keys, error):
    pool._keys = keys
    model, tried = gemini(), []

    async def fails_once():
        tried.append(model.google_api_key.get_secret_value())
        if len(tried) == 1:
            raise error
        return "ok"

    assert await _run_with_recovery(fails_once, provider="google", model_wrapper=model) == "ok"
    assert tried == ["key_1", "key_1"]
    assert any(waits)


@pytest.mark.parametrize("provider,seconds", [("google", 30.0), ("openai", 60.0)])
def test_flash_gives_a_gemini_turn_30_seconds_and_a_local_model_its_own_limit(
    pool, monkeypatch, provider, seconds
):
    monkeypatch.setenv("OPENAI_API_KEY", "local")
    cfg = SimpleNamespace(provider=provider, model="some-model")
    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(
        llm_config=SimpleNamespace(get_agent=lambda name: cfg), data_engine=None)

    assert runner._init_llm().endpoint.timeout_seconds == seconds


@pytest.mark.asyncio
@pytest.mark.parametrize("n_keys,want", [(4, ["key_1", "key_2"]), (1, ["key_1", "key_1"])])
async def test_the_second_call_of_a_short_question_goes_out_on_another_key(pool, monkeypatch, n_keys, want):
    """Run fdfbd945: both calls of the safety check hung on one key for 30 s and the user was asked (L-309)."""
    from artemis.mcp import tap_safety_judge

    pool._keys = pool._keys[:n_keys]
    monkeypatch.setattr(tap_safety_judge, "_SECOND_CALL_AFTER_S", 0.05)
    model, sent = gemini(), []

    class Judge:
        base_model, endpoint = model, SimpleNamespace(provider="google")

        async def ainvoke(self, _msgs):
            key = model.google_api_key.get_secret_value()
            sent.append(key)
            if len(sent) == 1:
                await asyncio.Event().wait()
            return f"from {key}"

    assert await tap_safety_judge.ask_twice(Judge(), [], 2.0) == f"from {want[1]}"
    assert sent == want and not pool._disabled_keys and not pool._permanent_bad_keys


@pytest.mark.asyncio
async def test_a_quick_answer_keeps_the_key(pool):
    from artemis.mcp.tap_safety_judge import ask_twice

    model = gemini()

    class Judge:
        base_model, endpoint = model, SimpleNamespace(provider="google")

        async def ainvoke(self, _msgs):
            return "ok"

    assert await ask_twice(Judge(), [], 2.0) == "ok"
    assert model.google_api_key.get_secret_value() == "key_1"
