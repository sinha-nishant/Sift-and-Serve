"""Every AI call's usage recorded as an `ai_calls` row (`ai_usage`): on success, on a
`max_tokens` stop and on a stream that fails after it started, with the scope's kind and Recipe
(Recipe chat's and the technique pass's too), never the prompt or the answer, and a failing
write never breaking the call. Against a fake OpenRouter: no network, no database."""

import asyncio
import dataclasses
import logging
import threading
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import anthropic
import httpx2
import pytest
from chat_brownie import version_content
from chat_fakes import FakeAsyncOpenRouter, answer_reply, failing_stream_reply
from fakes import TEST_KEY, FakeAI, FakeOpenRouter, answer_response, status_response, stream_error_response

from recipes_api import ai_usage
from recipes_api.ai import MAX_TOKENS, PROCESSING_MODEL, AIError, AIResult, OpenRouterClient, create_json, openrouter_sdk
from recipes_api.ai_usage import CallUsage, Recorder
from recipes_api.chat_ai import MAX_TOKENS as CHAT_MAX_TOKENS
from recipes_api.chat_ai import OpenRouterChatAI, collect
from recipes_api.chat_turn import stream_call
from recipes_api.techniques import label_version

PROMPT = "SECRET-PROMPT pasted recipe text"
SYSTEM = "SECRET-SYSTEM prompt"
ANSWER = '{"title": "SECRET-ANSWER Brownies"}'


@pytest.fixture
def rows() -> Iterator[list[CallUsage]]:
    written: list[CallUsage] = []
    recorder = Recorder(written.append)
    ai_usage.install(recorder)
    try:
        yield written
    finally:
        ai_usage.uninstall()


def flush() -> None:
    recorder = ai_usage._recorder
    assert recorder is not None
    recorder.flush()


def call(client: OpenRouterClient) -> AIResult:
    return client.stream_json(
        system=SYSTEM, user=PROMPT, schema={}, on_thinking=lambda _: None, on_text=lambda _: None, effort="medium"
    )


def test_a_streamed_call_is_recorded_with_its_kind_recipe_and_usage(rows: list[CallUsage]) -> None:
    openrouter = FakeOpenRouter([answer_response(ANSWER)])

    with ai_usage.scope(recipe_id=42):
        with ai_usage.scope(kind="processing.method"):
            result = call(openrouter.client())
    flush()

    assert result.text == ANSWER
    [row] = rows
    assert (row.kind, row.recipe_id, row.version_id, row.demo) == ("processing.method", 42, None, False)
    assert (row.model, row.effort, row.max_tokens) == (PROCESSING_MODEL, "medium", MAX_TOKENS)
    assert (row.input_tokens, row.output_tokens) == (4583, 8255)
    assert (row.cache_read_tokens, row.cache_write_tokens) == (3500, 0)
    assert row.stop_reason == "end_turn"
    assert row.cost == 0.0123


def test_a_call_cut_off_at_max_tokens_is_recorded_with_that_stop_reason(rows: list[CallUsage]) -> None:
    openrouter = FakeOpenRouter([answer_response('{"tit', stop_reason="max_tokens")])

    with ai_usage.scope(kind="revision.expert"):
        assert call(openrouter.client()).stop_reason == "max_tokens"
    flush()

    [row] = rows
    assert (row.kind, row.stop_reason, row.max_tokens) == ("revision.expert", "max_tokens", MAX_TOKENS)


def test_only_the_attempt_that_answered_is_recorded(rows: list[CallUsage]) -> None:
    openrouter = FakeOpenRouter([status_response(503), answer_response(ANSWER)])
    call(openrouter.client())
    flush()
    assert len(rows) == 1
    assert rows[0].kind == ai_usage.UNLABELLED


def test_no_prompt_or_answer_text_is_stored(rows: list[CallUsage]) -> None:
    openrouter = FakeOpenRouter([answer_response(ANSWER, thinking=["SECRET-THINKING"])])
    with ai_usage.scope(kind="processing.parse", recipe_id=1):
        call(openrouter.client())
    flush()

    [row] = rows
    stored = " ".join(str(v) for v in dataclasses.asdict(row).values())
    assert "SECRET" not in stored


def test_a_failing_write_never_breaks_the_call(caplog: pytest.LogCaptureFixture) -> None:
    def broken(_: CallUsage) -> None:
        raise ConnectionError("database down")

    recorder = Recorder(broken)
    ai_usage.install(recorder)
    try:
        with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
            result = call(FakeOpenRouter([answer_response(ANSWER)]).client())
            recorder.flush()
    finally:
        ai_usage.uninstall()

    assert result.text == ANSWER
    assert "Couldn't record an AI call's usage: ConnectionError" in caplog.text


def test_a_recorder_that_raises_on_put_never_breaks_the_call(caplog: pytest.LogCaptureFixture) -> None:
    class Broken(Recorder):
        def put(self, call: CallUsage) -> None:
            raise RuntimeError("boom")

    ai_usage.install(Broken(lambda _: None))
    try:
        with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
            result = call(FakeOpenRouter([answer_response(ANSWER)]).client())
    finally:
        ai_usage.uninstall()

    assert result.text == ANSWER
    assert "Couldn't record an AI call's usage: RuntimeError" in caplog.text


def test_a_slow_write_doesnt_hold_up_the_call() -> None:
    release = threading.Event()
    written: list[CallUsage] = []

    def slow(row: CallUsage) -> None:
        release.wait(5)
        written.append(row)

    recorder = Recorder(slow)
    ai_usage.install(recorder)
    try:
        result = call(FakeOpenRouter([answer_response(ANSWER)]).client())
        assert result.text == ANSWER and written == []  # returned before the write
        release.set()
        recorder.flush()
    finally:
        ai_usage.uninstall()
    assert len(written) == 1


def test_a_full_queue_drops_the_row(caplog: pytest.LogCaptureFixture) -> None:
    release = threading.Event()
    def stuck(_: CallUsage) -> None:
        release.wait(5)

    recorder = Recorder(stuck, size=1)
    ai_usage.install(recorder)
    try:
        with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
            for _ in range(4):
                ai_usage.record(model="m", effort="low", max_tokens=1, usage={}, stop_reason="end_turn")
    finally:
        release.set()
        ai_usage.uninstall()
    assert "the queue is full" in caplog.text


def test_nothing_is_recorded_without_a_recorder() -> None:
    assert ai_usage._recorder is None
    ai_usage.record(model="m", effort="low", max_tokens=1, usage={}, stop_reason="end_turn")


def test_a_non_streamed_call_is_recorded_from_its_request_and_answer(rows: list[CallUsage]) -> None:
    body: dict[str, Any] = {
        "content": [{"type": "text", "text": ANSWER}],
        "stop_reason": "max_tokens",
        "usage": {"input_tokens": 900, "output_tokens": 16000, "cache_read_input_tokens": 0, "cost": 0.4},
    }
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=body)))
    client = openrouter_sdk(TEST_KEY, http_client=http)

    with ai_usage.scope(kind="revision.research", recipe_id=9):
        create_json(
            client,
            model="anthropic/claude-opus-5.5",
            max_tokens=16_000,
            system=SYSTEM,
            messages=[{"role": "user", "content": PROMPT}],
            output_config={"effort": "low"},
        )
    flush()

    [row] = rows
    assert (row.kind, row.recipe_id, row.model, row.effort, row.max_tokens) == (
        "revision.research", 9, "anthropic/claude-opus-5.5", "low", 16_000
    )
    assert (row.input_tokens, row.output_tokens, row.stop_reason, row.cost) == (900, 16000, "max_tokens", 0.4)
    assert row.cache_write_tokens is None  # not reported


def test_the_scope_goes_along_to_another_thread() -> None:
    seen: list[ai_usage.Scope] = []
    with ai_usage.scope(recipe_id=5, demo=True):
        task = ai_usage.in_scope(lambda: seen.append(ai_usage.current()))
    thread = threading.Thread(target=task)
    thread.start()
    thread.join()
    assert seen == [ai_usage.Scope(recipe_id=5, demo=True)]


def test_a_stream_that_fails_after_it_started_is_an_error_row_with_what_it_used(rows: list[CallUsage]) -> None:
    openrouter = FakeOpenRouter([stream_error_response(), answer_response(ANSWER)])

    with ai_usage.scope(kind="processing.method", recipe_id=3):
        assert call(openrouter.client()).text == ANSWER
    flush()

    failed, answered = rows
    assert (failed.kind, failed.recipe_id, failed.stop_reason) == ("processing.method", 3, ai_usage.ERROR)
    assert (failed.input_tokens, failed.output_tokens, failed.cache_read_tokens) == (4583, 1, 3500)
    assert failed.cost is None  # no message_delta came
    assert answered.stop_reason == "end_turn"


def test_a_streamed_call_records_the_max_tokens_it_asked_for(rows: list[CallUsage]) -> None:
    client = FakeOpenRouter([answer_response(ANSWER)]).client()
    client.stream_json(
        system=SYSTEM, user=PROMPT, schema={}, on_thinking=lambda _: None, on_text=lambda _: None, max_tokens=2_000
    )
    flush()
    assert rows[0].max_tokens == 2_000


def test_odd_request_parameters_never_break_a_non_streamed_call(rows: list[CallUsage], caplog: pytest.LogCaptureFixture) -> None:
    body: dict[str, Any] = {"content": [{"type": "text", "text": ANSWER}], "stop_reason": "end_turn", "usage": {}}
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=body)))
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        answer = create_json(
            openrouter_sdk(TEST_KEY, http_client=http),
            model="m",
            max_tokens=cast(int, "lots"),  # the fake OpenRouter takes it; the row can't
            messages=[{"role": "user", "content": PROMPT}],
        )
    flush()
    assert answer["stop_reason"] == "end_turn"
    assert rows == []
    assert "Couldn't record an AI call's usage: ValueError" in caplog.text


# ---------- Recipe chat ----------


def chat_call(client: OpenRouterChatAI) -> Any:
    return client.stream([{"type": "text", "text": SYSTEM}], [{"role": "user", "content": PROMPT}], {"type": "object"})


def test_a_chat_call_keeps_the_scope_it_was_made_in(rows: list[CallUsage]) -> None:
    openrouter = FakeAsyncOpenRouter([answer_reply(['{"reply": "Use a whisk."}'])])
    with ai_usage.scope(kind="chat.numbers", recipe_id=7, version_id=70):
        stream = chat_call(openrouter.client())
    _, result = asyncio.run(collect(stream))  # iterated after the scope ended, as the response is
    flush()

    assert result is not None
    [row] = rows
    assert (row.kind, row.recipe_id, row.version_id) == ("chat.numbers", 7, 70)
    assert (row.max_tokens, row.effort, row.stop_reason) == (CHAT_MAX_TOKENS, openrouter.client().effort, "end_turn")


def test_a_chat_call_with_no_kind_is_chat(rows: list[CallUsage]) -> None:
    asyncio.run(collect(chat_call(FakeAsyncOpenRouter([answer_reply(["{}"])]).client())))
    flush()
    assert rows[0].kind == "chat"


def test_a_chat_stream_that_fails_after_its_first_words_is_an_error_row(rows: list[CallUsage]) -> None:
    openrouter = FakeAsyncOpenRouter([failing_stream_reply(['{"could_mean": [']), answer_reply(["{}"])])

    async def go() -> None:
        async for _ in chat_call(openrouter.client()):
            pass

    with ai_usage.scope(kind="chat", recipe_id=7):
        with pytest.raises(AIError):
            asyncio.run(go())
    flush()

    [row] = rows
    assert (row.kind, row.recipe_id, row.stop_reason) == ("chat", 7, ai_usage.ERROR)
    assert (row.input_tokens, row.cache_read_tokens) == (5120, 4800)


def test_a_chat_stream_closed_by_a_reader_who_left_is_an_error_row(rows: list[CallUsage]) -> None:
    call = chat_call(FakeAsyncOpenRouter([answer_reply(['{"could_mean": [], ', '"reply": "Use', ' a whisk."}'])]).client())

    async def leave_after_the_first_words() -> None:
        async with call:
            async for _ in call:
                break

    asyncio.run(leave_after_the_first_words())
    flush()
    assert [row.stop_reason for row in rows] == [ai_usage.ERROR]


def test_a_turns_side_calls_carry_their_kind_and_the_turns_recipe() -> None:
    made: list[ai_usage.Scope] = []

    class Recording:
        def stream(self, *_: Any) -> Any:
            made.append(ai_usage.current())
            return None

    turn = cast(Any, SimpleNamespace(ai=Recording(), recipe_id=12, state=SimpleNamespace(version_id=34)))
    stream_call(turn, "chat.rewrite", [], [], {})
    assert made == [ai_usage.Scope(kind="chat.rewrite", recipe_id=12, version_id=34)]


# ---------- the technique pass ----------


def test_a_technique_pass_is_recorded_as_techniques_with_its_recipe_and_version() -> None:
    made: list[ai_usage.Scope] = []

    class Recording(FakeAI):
        def stream_json(self, **kwargs: Any) -> AIResult:
            made.append(ai_usage.current())
            raise AIError("no answer")

    content = version_content()

    class Conn:
        def __enter__(self) -> "Conn":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def execute(self, sql: str, params: Any = None) -> Any:
            return SimpleNamespace(fetchone=lambda: (5, content), fetchall=lambda: [])

    label_version(Conn, Recording([]), 50)
    assert made and set(made) == {ai_usage.Scope(kind="techniques", recipe_id=5, version_id=50)}
