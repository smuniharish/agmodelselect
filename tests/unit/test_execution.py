import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing, suppress
from threading import BoundedSemaphore
from threading import Event as ThreadEvent

import pytest
from support import language, present

from agmodelselect import (
    AGModelSelectError,
    Category,
    EmbeddingInput,
    EmbeddingOutput,
    ErrorCode,
    EventKind,
    ExecutionBinding,
    ExecutionOptions,
    FallbackPolicy,
    LanguageInput,
    LanguageOutput,
    Lifecycle,
    ModelDescriptor,
    ModelExecutionRequest,
    ModelExecutionResult,
    ModelGetRequest,
    ModelHealthCheckRequest,
    ModelKey,
    ModelLifecycleRequest,
    ModelListRequest,
    ModelRegistrationRequest,
    ModelRuntime,
    ModelSelectionRequest,
    ModelStreamRequest,
    ModelUpdateRequest,
    RankedDocument,
    RerankingInput,
    RerankingOutput,
    RetryableModelError,
    RuntimeConfig,
    Usage,
    _workers,
)
from agmodelselect import ModelOutput as Output
from agmodelselect.errors import failure

PROMPT = LanguageInput(prompt="prompt-secret")
# Blocking the event loop stops asyncio timeout guards from firing, so these tests reach
# the post-call deadline checks deterministically. The deadline leaves headroom for the
# fast paths on a loaded runner; the overrun only has to exceed it.
OVERRUN = 0.75
DEADLINE = 0.5


def setup_model(runtime, category=Category.LANGUAGE, identifier="m", model=None, **callbacks):
    descriptor = ModelDescriptor(key=ModelKey(id=identifier), name=identifier, category=category)
    runtime.register(
        ModelRegistrationRequest(
            descriptor=descriptor,
            model=model,
            binding=ExecutionBinding(**callbacks) if callbacks else None,
        )
    )
    return descriptor


@pytest.mark.parametrize(
    ("data", "output"),
    [
        (PROMPT, LanguageOutput(text="done")),
        (
            LanguageInput(category=Category.REASONING, prompt="solve"),
            LanguageOutput(category=Category.REASONING, text="solved"),
        ),
        (EmbeddingInput(texts=("one", "two")), EmbeddingOutput(vectors=((1, 2), (3, 4)))),
        (
            RerankingInput(query="one", documents=("two", "one"), top_k=1),
            RerankingOutput(rankings=(RankedDocument(index=1, score=10),)),
        ),
    ],
)
def test_category_specific_serializable_outputs(data, output):
    runtime = ModelRuntime()
    usage = Usage(input_units=1, output_units=2, unit="items")
    descriptor = setup_model(
        runtime, data.category, executor=lambda _: Output(output=output, usage=usage)
    )
    result = runtime.execute(ModelExecutionRequest(key=descriptor.key, input=data))
    assert result.output == output
    assert result.usage == usage
    assert result.error is None
    assert len(result.metadata.attempts) == 1
    assert ModelExecutionResult.model_validate_json(result.model_dump_json()) == result


def test_native_method_attachment_rejects_other_category_input():
    class Embedder:
        def embed(self, request):
            return EmbeddingOutput(vectors=tuple((float(len(text)),) for text in request.texts))

    runtime = ModelRuntime()
    descriptor = setup_model(runtime, Category.EMBEDDING, model=Embedder())
    result = runtime.execute(
        ModelExecutionRequest(key=descriptor.key, input=EmbeddingInput(texts=("ab", "c")))
    )
    assert result.output == EmbeddingOutput(vectors=((2,), (1,)))
    result = runtime.execute(ModelExecutionRequest(key=descriptor.key, input=PROMPT))
    assert present(result.error).code == ErrorCode.INVALID_CONTRACT
    assert result.output is None


def test_binding_resolution_supports_async_and_signatureless_callables():
    class AsyncEcho:
        async def generate(self, request):
            return LanguageOutput(text=request.prompt)

    async def promote(request):
        return LanguageOutput(text="promoted")

    async def stream(request):
        yield LanguageOutput(text="chunk")

    runtime = ModelRuntime()
    native = setup_model(runtime, identifier="native", model=AsyncEcho())
    promoted = setup_model(runtime, identifier="promoted", executor=promote)
    for key, text in ((native.key, PROMPT.prompt), (promoted.key, "promoted")):
        request = ModelExecutionRequest(key=key, input=PROMPT)
        assert language(runtime.execute(request).output).text == text
        assert language(asyncio.run(runtime.aexecute(request)).output).text == text
    # Builtins such as ``max`` expose no Python signature; they are accepted without probing.
    opaque = setup_model(runtime, identifier="opaque", executor=max)
    assert runtime.get(ModelGetRequest(key=opaque.key)).execution_attached
    stream_only = setup_model(runtime, identifier="stream-only", model=object(), streamer=stream)
    assert runtime.get(ModelGetRequest(key=stream_only.key)).model.lifecycle == Lifecycle.VALIDATED
    assert not runtime.get(ModelGetRequest(key=stream_only.key)).execution_attached


def test_binding_resolution_rejects_ambiguous_or_failing_contracts():
    class Exploding:
        @property
        def generate(self):
            raise RuntimeError("probe-secret")

    async def first(request):
        return LanguageOutput(text="first")

    runtime = ModelRuntime()
    for identifier, model, callbacks in (
        ("exploding", Exploding(), {}),
        ("ambiguous", None, {"executor": first, "async_executor": first}),
    ):
        with pytest.raises(AGModelSelectError) as error:
            setup_model(runtime, identifier=identifier, model=model, **callbacks)
        assert error.value.info.code == ErrorCode.INVALID_CONTRACT
        assert "secret" not in str(error.value)
    assert runtime.list(ModelListRequest()).total == 0


@pytest.mark.parametrize(
    ("data", "output"),
    [
        (PROMPT, EmbeddingOutput(vectors=((1,),))),
        (EmbeddingInput(texts=("a", "b")), EmbeddingOutput(vectors=((1,), (1, 2)))),
        (EmbeddingInput(texts=("a", "b")), EmbeddingOutput(vectors=((1,),))),
        (
            RerankingInput(query="q", documents=("d", "e")),
            RerankingOutput(rankings=(RankedDocument(index=0, score=1),) * 2),
        ),
        (
            RerankingInput(query="q", documents=("d",)),
            RerankingOutput(rankings=(RankedDocument(index=1, score=1),)),
        ),
        (PROMPT, "plain text is not a normalized output"),
        (PROMPT, {"category": "language", "text": object()}),
    ],
)
def test_reject_incompatible_backend_output(data, output):
    runtime = ModelRuntime()
    descriptor = setup_model(runtime, data.category, executor=lambda _: output)
    result = runtime.execute(ModelExecutionRequest(key=descriptor.key, input=data))
    assert present(result.error).code == ErrorCode.INVALID_OUTPUT
    assert result.output is None


def test_sync_and_async_prefer_their_respective_executor():
    async def fetch(request):
        await asyncio.sleep(0)
        return LanguageOutput(text="async")

    runtime = ModelRuntime()
    descriptor = setup_model(
        runtime, executor=lambda _: LanguageOutput(text="sync"), async_executor=fetch
    )
    request = ModelExecutionRequest(key=descriptor.key, input=PROMPT)
    assert language(runtime.execute(request).output).text == "sync"
    assert language(asyncio.run(runtime.aexecute(request)).output).text == "async"

    async def should_raise():
        with pytest.raises(AGModelSelectError, match="async API"):
            runtime.execute(request)

    asyncio.run(should_raise())


def test_retries_and_explicit_fallback_preserve_error_history():
    calls = []

    def fail(request):
        calls.append("primary")
        raise RetryableModelError("credential-secret")

    def succeed(request):
        calls.append("backup")
        return LanguageOutput(text="hello")

    events = []
    runtime = ModelRuntime(RuntimeConfig(event_sink=events.append))
    setup_model(runtime, identifier="a", executor=fail)
    setup_model(runtime, identifier="b", executor=succeed)
    decision = runtime.select(ModelSelectionRequest(fallback=FallbackPolicy(max_alternatives=1)))
    assert not calls
    basic = runtime.execute(ModelExecutionRequest(plan=decision.plan, input=PROMPT))
    assert present(basic.error).code == ErrorCode.BACKEND_FAILURE
    assert calls == ["primary"]
    calls.clear()
    result = runtime.execute(
        ModelExecutionRequest(
            plan=decision.plan,
            input=PROMPT,
            options=ExecutionOptions(idempotent=True, max_attempts=2, allow_fallback=True),
        )
    )
    assert language(result.output).text == "hello"
    assert result.metadata.used_fallback
    assert calls == ["primary", "primary", "backup"]
    assert [
        present(item.error).code if item.error else None for item in result.metadata.attempts
    ] == [
        ErrorCode.BACKEND_FAILURE,
        ErrorCode.BACKEND_FAILURE,
        None,
    ]
    assert {event.kind for event in events} >= {
        EventKind.FALLBACK_PLANNED,
        EventKind.FALLBACK_USED,
        EventKind.STARTED,
        EventKind.COMPLETED,
    }
    assert "secret" not in result.model_dump_json()
    assert "secret" not in repr(events)


def test_invalidated_fallback_plan_never_executes_replaced_binding():
    runtime = ModelRuntime()
    primary = setup_model(runtime, identifier="a", executor=lambda _: LanguageOutput(text="old"))
    backup = setup_model(runtime, identifier="b", executor=lambda _: LanguageOutput(text="backup"))
    plan = runtime.select(ModelSelectionRequest(fallback=FallbackPolicy(max_alternatives=1))).plan
    runtime.update(
        ModelUpdateRequest(
            descriptor=primary,
            binding=ExecutionBinding(executor=lambda _: pytest.fail("stale target")),
        )
    )
    request = ModelExecutionRequest(plan=plan, input=PROMPT)
    assert present(runtime.execute(request).error).code == ErrorCode.CONFLICT
    result = runtime.execute(
        request.model_copy(
            update={"options": ExecutionOptions(idempotent=True, allow_fallback=True)}
        )
    )
    assert result.key == backup.key
    assert language(result.output).text == "backup"


def test_normal_errors_are_redacted_and_not_retried(caplog):
    calls = []

    def backend(request):
        calls.append(request.prompt)
        raise RuntimeError("credential-secret")

    def sink(event):
        raise RuntimeError("sink-secret")

    runtime = ModelRuntime(RuntimeConfig(event_sink=sink))
    descriptor = setup_model(runtime, executor=backend)
    result = runtime.execute(
        ModelExecutionRequest(
            key=descriptor.key,
            input=PROMPT,
            options=ExecutionOptions(max_attempts=3, idempotent=True),
        )
    )
    assert present(result.error).code == ErrorCode.BACKEND_FAILURE
    assert calls == [PROMPT.prompt]
    assert "secret" not in result.model_dump_json()
    assert "secret" not in caplog.text
    assert "event sink failed" in caplog.text


def test_sync_timeout_does_not_retry_or_fallback():
    released = ThreadEvent()
    entered = ThreadEvent()

    def blocking(request):
        entered.set()
        released.wait(5)
        return LanguageOutput(text="late")

    runtime = ModelRuntime()
    setup_model(runtime, identifier="a", executor=blocking)
    setup_model(runtime, identifier="b", executor=lambda _: pytest.fail("unexpected fallback"))
    plan = runtime.select(ModelSelectionRequest(fallback=FallbackPolicy(max_alternatives=1))).plan
    try:
        result = runtime.execute(
            ModelExecutionRequest(
                plan=plan,
                input=PROMPT,
                options=ExecutionOptions(
                    timeout=0.1, max_attempts=2, idempotent=True, allow_fallback=True
                ),
            )
        )
        assert entered.is_set()
        assert not released.is_set()
        assert present(result.error).code == ErrorCode.TIMEOUT
        assert len(result.metadata.attempts) == 1
    finally:
        released.set()


def test_disabled_models_and_spent_deadlines_are_never_dispatched():
    calls = []

    def backend(request):
        calls.append(request.prompt)
        return LanguageOutput(text="ran")

    def slow_sink(event):
        # Event sinks run inline, so a slow sink consumes the caller's execution budget.
        if event.kind == EventKind.STARTED:
            time.sleep(OVERRUN)

    runtime = ModelRuntime(RuntimeConfig(event_sink=slow_sink))
    descriptor = setup_model(runtime, executor=backend)
    request = ModelExecutionRequest(key=descriptor.key, input=PROMPT)
    spent = runtime.execute(
        request.model_copy(update={"options": ExecutionOptions(timeout=DEADLINE)})
    )
    assert present(spent.error).code == ErrorCode.TIMEOUT
    runtime.transition(ModelLifecycleRequest(key=descriptor.key, state=Lifecycle.DISABLED))
    assert present(runtime.execute(request).error).code == ErrorCode.UNAVAILABLE
    assert not calls


def test_output_returned_after_the_deadline_is_discarded():
    async def overrun(request):
        time.sleep(OVERRUN)  # noqa: ASYNC251
        return LanguageOutput(text="late")

    runtime = ModelRuntime()
    descriptor = setup_model(runtime, async_executor=overrun)
    result = asyncio.run(
        runtime.aexecute(
            ModelExecutionRequest(
                key=descriptor.key, input=PROMPT, options=ExecutionOptions(timeout=DEADLINE)
            )
        )
    )
    assert present(result.error).code == ErrorCode.TIMEOUT
    assert result.output is None


def test_async_timeout_and_cancellation_clean_up():
    async def scenario():
        started, cleaned = asyncio.Event(), asyncio.Event()

        async def blocking(request):
            started.set()
            try:
                await asyncio.Future()
            finally:
                cleaned.set()

        events = []
        runtime = ModelRuntime(RuntimeConfig(event_sink=events.append))
        descriptor = setup_model(runtime, async_executor=blocking)
        request = ModelExecutionRequest(key=descriptor.key, input=PROMPT)
        task = asyncio.create_task(runtime.aexecute(request))
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cleaned.is_set()
        assert events[-1].error == ErrorCode.CANCELLED
        cleaned.clear()
        result = await runtime.aexecute(
            request.model_copy(update={"options": ExecutionOptions(timeout=0.01)})
        )
        assert cleaned.is_set()
        assert present(result.error).code == ErrorCode.TIMEOUT

    asyncio.run(scenario())


def test_sync_worker_limit_rejects_concurrent_work_and_recovers(monkeypatch):
    monkeypatch.setattr(_workers, "_SLOTS", BoundedSemaphore(1))

    async def scenario():
        entered = asyncio.Event()
        release = ThreadEvent()
        loop = asyncio.get_running_loop()

        def blocking(request):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            return LanguageOutput(text="done")

        runtime = ModelRuntime()
        desc = setup_model(runtime, executor=blocking)
        request = ModelExecutionRequest(key=desc.key, input=PROMPT)

        first = asyncio.create_task(runtime.aexecute(request))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert present((await runtime.aexecute(request)).error).code == ErrorCode.BUSY
        finally:
            release.set()
            assert language((await first).output).text == "done"
        assert language((await runtime.aexecute(request)).output).text == "done"

    asyncio.run(scenario())


def test_worker_slot_is_released_when_submission_fails(monkeypatch):
    stopped = ThreadPoolExecutor(max_workers=1)
    stopped.shutdown()
    monkeypatch.setattr(_workers, "_POOL", stopped)
    monkeypatch.setattr(_workers, "_SLOTS", BoundedSemaphore(1))
    runtime = ModelRuntime()
    descriptor = setup_model(runtime, executor=lambda _: pytest.fail("must not run"))
    request = ModelExecutionRequest(key=descriptor.key, input=PROMPT)
    # A leaked slot would turn the second failure into BUSY.
    for _ in range(2):
        assert present(runtime.execute(request).error).code == ErrorCode.BACKEND_FAILURE


def test_async_streaming_completion_early_close_timeout_and_invalid_chunk():
    async def scenario():
        cleaned = asyncio.Event()

        async def stream(request):
            try:
                yield LanguageOutput(text="first")
                if request.prompt == "block":
                    await asyncio.Future()
                if request.prompt == "invalid":
                    yield EmbeddingOutput(vectors=((1,),))
                yield LanguageOutput(text="last")
            finally:
                cleaned.set()

        events = []
        runtime = ModelRuntime(RuntimeConfig(event_sink=events.append))
        descriptor = setup_model(runtime, streamer=stream)
        request = ModelStreamRequest(key=descriptor.key, input=PROMPT)
        assert [language(item.output).text async for item in runtime.astream(request)] == [
            "first",
            "last",
        ]
        assert cleaned.is_set()
        assert events[-1].kind == EventKind.COMPLETED
        cleaned.clear()
        async with aclosing(runtime.astream(request)) as chunks:
            assert language((await anext(chunks)).output).text == "first"
        assert cleaned.is_set()
        assert events[-1].error == ErrorCode.CANCELLED
        for prompt, code in (("block", ErrorCode.TIMEOUT), ("invalid", ErrorCode.INVALID_OUTPUT)):
            cleaned.clear()
            with pytest.raises(AGModelSelectError) as error:
                async for _ in runtime.astream(
                    ModelStreamRequest(
                        key=descriptor.key, input=LanguageInput(prompt=prompt), timeout=0.05
                    )
                ):
                    pass
            assert error.value.info.code == code
            assert cleaned.is_set()
        assert (
            present(
                (
                    await runtime.aexecute(ModelExecutionRequest(key=descriptor.key, input=PROMPT))
                ).error
            ).code
            == ErrorCode.UNAVAILABLE
        )

    asyncio.run(scenario())


def test_streamers_must_return_async_generators():
    runtime = ModelRuntime()

    async def plain_coroutine(request):
        return LanguageOutput(text="not a stream")

    with pytest.raises(AGModelSelectError) as error:
        setup_model(runtime, streamer=plain_coroutine)
    assert error.value.info.code == ErrorCode.INVALID_CONTRACT
    desc = setup_model(runtime, streamer=lambda request: plain_coroutine(request))
    listed = setup_model(
        runtime, identifier="listed", streamer=lambda request: [LanguageOutput(text="x")]
    )

    async def scenario():
        for key in (desc.key, listed.key):
            chunks = runtime.astream(ModelStreamRequest(key=key, input=PROMPT))
            with pytest.raises(AGModelSelectError) as error:
                await anext(chunks)
            assert error.value.info.code == ErrorCode.INVALID_OUTPUT

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("prompt", "code"),
    [
        ("slow-consumer", ErrorCode.TIMEOUT),
        ("late-chunk", ErrorCode.TIMEOUT),
        ("late-end", ErrorCode.TIMEOUT),
        ("own-timeout", ErrorCode.BACKEND_FAILURE),
        ("crash", ErrorCode.BACKEND_FAILURE),
    ],
)
def test_stream_deadlines_and_backend_errors_are_normalized(prompt, code):
    async def stream(request):
        yield LanguageOutput(text="first")
        if request.prompt in {"late-chunk", "late-end"}:
            time.sleep(OVERRUN)  # noqa: ASYNC251
        if request.prompt == "own-timeout":
            raise TimeoutError("backend-secret")
        if request.prompt == "crash":
            raise RuntimeError("backend-secret")
        if request.prompt != "late-end":
            yield LanguageOutput(text="second")

    async def scenario():
        events = []
        runtime = ModelRuntime(RuntimeConfig(event_sink=events.append))
        descriptor = setup_model(runtime, streamer=stream)
        received = []

        async def consume():
            async for chunk in runtime.astream(
                ModelStreamRequest(
                    key=descriptor.key, input=LanguageInput(prompt=prompt), timeout=DEADLINE
                )
            ):
                received.append(language(chunk.output).text)
                if prompt == "slow-consumer":
                    await asyncio.sleep(OVERRUN)

        with pytest.raises(AGModelSelectError) as error:
            await consume()
        assert received == ["first"]
        assert error.value.info.code == code
        assert events[-1].error == code
        assert "secret" not in str(error.value)

    asyncio.run(scenario())


def test_health_checks_are_optional_and_record_only_valid_states(echo):
    events = []
    runtime = ModelRuntime(RuntimeConfig(event_sink=events.append))
    desc = setup_model(runtime, model=echo)
    request = ModelHealthCheckRequest(key=desc.key)
    assert not runtime.check_health(request).checked
    runtime.update(
        ModelUpdateRequest(
            descriptor=desc,
            model=echo,
            binding=ExecutionBinding(health_check=lambda _: Lifecycle.DEGRADED),
        )
    )
    checked = runtime.check_health(request)
    assert checked.checked
    assert checked.previous == Lifecycle.VALIDATED
    assert checked.model.lifecycle == Lifecycle.DEGRADED
    assert events[-1].kind == EventKind.HEALTH_CHANGED
    runtime.update(
        ModelUpdateRequest(
            descriptor=desc, binding=ExecutionBinding(health_check=lambda _: Lifecycle.REGISTERED)
        )
    )
    failed = runtime.check_health(request)
    assert failed.checked
    assert present(failed.error).code == ErrorCode.INVALID_OUTPUT
    assert failed.model.lifecycle == Lifecycle.REGISTERED


def test_health_probe_cannot_overwrite_a_concurrent_model_update(echo):
    async def scenario():
        started, resume = asyncio.Event(), asyncio.Event()

        async def probe(request):
            started.set()
            await resume.wait()
            return Lifecycle.AVAILABLE

        runtime = ModelRuntime()
        desc = setup_model(runtime, model=echo, health_check=probe)
        task = asyncio.create_task(runtime.acheck_health(ModelHealthCheckRequest(key=desc.key)))
        await asyncio.wait_for(started.wait(), timeout=5)
        runtime.update(ModelUpdateRequest(descriptor=desc, detach=True))
        resume.set()
        with pytest.raises(AGModelSelectError) as error:
            await task
        assert error.value.info.code == ErrorCode.CONFLICT

    asyncio.run(scenario())


async def _never_ready(request):
    await asyncio.Future()


async def _ignores_cancellation(request):
    with suppress(asyncio.CancelledError):
        await asyncio.Future()
    return Lifecycle.AVAILABLE


def _busy(request):
    raise failure(ErrorCode.BUSY, "probe-secret")


def _missing(request):
    raise failure(ErrorCode.NOT_FOUND, "probe-secret")


def _crash(request):
    raise RuntimeError("probe-secret")


@pytest.mark.parametrize(
    ("probe", "code"),
    [
        (_never_ready, ErrorCode.TIMEOUT),
        (_ignores_cancellation, ErrorCode.TIMEOUT),
        (_busy, ErrorCode.BUSY),
        (_missing, ErrorCode.BACKEND_FAILURE),
        (_crash, ErrorCode.BACKEND_FAILURE),
    ],
)
def test_failed_health_probes_are_normalized_and_keep_lifecycle(echo, probe, code):
    runtime = ModelRuntime()
    descriptor = setup_model(runtime, model=echo, health_check=probe)
    result = runtime.check_health(ModelHealthCheckRequest(key=descriptor.key, timeout=DEADLINE))
    assert result.checked
    assert present(result.error).code == code
    assert result.model.lifecycle == Lifecycle.VALIDATED
    assert "secret" not in result.model_dump_json()
