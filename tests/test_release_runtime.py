"""Exercise public cache and task contracts without any network services."""

import asyncio
from decimal import Decimal

import pytest
from django.test import override_settings
from nova.cache.backends.memcached import MemcachedCacheBackend
from nova.cache.backends.redis import RedisCacheBackend
from nova.cache.backends.serializers import PickleSerializer
from nova.core.exceptions import NovaCacheError
from nova.core.tracing import nova_span, trace_task
from nova.tasks.decorators import nova_task
from nova.tasks.engine import NovaTaskEngine
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from catalog.lab.runtime_checks import LocalStore


@pytest.mark.parametrize("backend", [RedisCacheBackend, MemcachedCacheBackend])
def test_default_cache_format_is_data_only(backend):
    store = LocalStore()
    cache = backend(client=store, generation_writer=store)
    value = {"price": Decimal("19.50"), "binary": b"\xff", "tags": ("a", "b")}
    cache.set("item", value)
    assert cache.get("item") == value
    # Replacing an existing entry with an unsupported object must not damage it.
    with pytest.raises(TypeError):
        cache.set("item", object())
    assert cache.get("item") == value
    cache.set("item", value, ttl=0)
    assert cache.get("item", "missing") == "missing"


@pytest.mark.parametrize(
    ("backend", "legacy"),
    [(RedisCacheBackend, "legacy"), (MemcachedCacheBackend, ("nova:memcached:v2", None, "legacy"))],
)
def test_default_read_treats_legacy_pickle_and_invalid_data_as_misses(backend, legacy):
    store = LocalStore()
    cache = backend(client=store, generation_writer=store)
    cache.set("item", [42])
    key = next(key for key in store.data if key.endswith("item"))
    valid = store.data[key]
    # Simulate an old writer using only a fixed, trusted value in our byte store.
    store.data[key] = PickleSerializer().dumps(legacy)
    assert cache.get("item", "missing") == "missing"
    store.data[key] = valid[:-1]
    assert cache.get("item", "missing") == "missing"


def test_clear_rotates_only_its_memcached_namespace():
    store = LocalStore()
    first = MemcachedCacheBackend(client=store, generation_writer=store)
    peer = MemcachedCacheBackend(client=store, generation_writer=store)
    first.set("item", 7)
    assert peer.get("item") == 7
    first.clear()
    assert peer.get("item") is None
    other = MemcachedCacheBackend(client=store, generation_writer=store, namespace="other")
    other.set("item", 23)
    first.set("item", 42)
    peer.clear()
    assert first.get("item") is None
    assert other.get("item") == 23


def test_unscoped_memcached_rejects_implicit_server_flush():
    store = LocalStore()
    with pytest.raises(ValueError):
        MemcachedCacheBackend(client=store, namespace="")
    cache = MemcachedCacheBackend(client=store, namespace=None)
    cache.set("item", 7)
    with pytest.raises(NovaCacheError):
        cache.clear()
    assert cache.get("item") == 7


def test_redis_failure_hides_transport_details():
    class Offline:
        def get(self, key):
            raise OSError("private transport details")

    with pytest.raises(NovaCacheError) as error:
        RedisCacheBackend(client=Offline()).get("item")
    assert "private" not in str(error.value)
    assert error.value.__cause__ is error.value.__context__ is None


@pytest.mark.parametrize("count", [True, 0, -1, 1.5])
def test_worker_count_must_be_a_positive_integer(count):
    with pytest.raises(ValueError):
        NovaTaskEngine(max_concurrent=count)


@pytest.mark.parametrize(
    "options",
    [{"max_pending": 0}, {"max_results": -1}, {"result_ttl": 0}, {"result_ttl": float("inf")}],
)
def test_invalid_retention_and_capacity_rejected(options):
    with pytest.raises(ValueError):
        NovaTaskEngine(**options)


def completed(engine: NovaTaskEngine, job: str):
    result = engine.get_status(job)
    assert result is not None and result.status == "SUCCESS"
    return result.result


async def answer():
    return 42


def test_limit_counts_running_jobs_and_frees_capacity_after_completion():
    async def run():
        engine = NovaTaskEngine(max_concurrent=1, max_pending=1)
        started = asyncio.Event()
        release = asyncio.Event()

        async def work():
            started.set()
            await release.wait()
            return 17

        await engine.start()
        try:
            job = engine.submit(work)
            await asyncio.wait_for(started.wait(), timeout=2)
            with pytest.raises(asyncio.QueueFull):
                engine.submit(answer)
        finally:
            release.set()
            await engine.stop()
        assert completed(engine, job) == 17
        await engine.start()
        again = engine.submit(answer)
        await engine.stop()
        assert completed(engine, again) == 42

    asyncio.run(run())


def test_oldest_result_evicted_and_ttl_starts_on_completion(monkeypatch):
    async def run():
        engine = NovaTaskEngine(max_concurrent=1, max_results=1, result_ttl=10)
        now = 0
        monkeypatch.setattr("nova.tasks.backends.asyncio_backend.monotonic", lambda: now)
        await engine.start()
        first = engine.submit(answer)
        second = engine.submit(answer)
        now = 20
        await engine.stop()
        assert engine.get_status(first) is None
        now = 29
        assert completed(engine, second) == 42
        now = 30
        assert engine.get_status(second) is None

    asyncio.run(run())


@pytest.mark.parametrize(
    ("options", "error"),
    [
        ({"delay": -1}, ValueError),
        ({"retry_delay": float("nan")}, ValueError),
        ({"max_retries": True}, TypeError),
    ],
)
def test_bad_schedule_rejected_before_admission(options, error):
    engine = NovaTaskEngine()
    with pytest.raises(error):
        engine.submit(answer, **options)


def test_declared_task_keywords_are_preserved(monkeypatch):
    engine = NovaTaskEngine(max_concurrent=1)
    monkeypatch.setattr("nova.tasks.decorators.get_engine", lambda: engine)

    @nova_task()
    async def echo(*, self, func, delay, max_retries, retry_delay):
        return [self, func, delay, max_retries, retry_delay]

    async def run():
        await engine.start()
        try:
            job = await echo(self=0, func=1, delay=2, max_retries=3, retry_delay=4)
        finally:
            await engine.stop()
        assert completed(engine, job) == [0, 1, 2, 3, 4]

    asyncio.run(run())


@pytest.fixture
def spans(monkeypatch):
    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)
    try:
        yield exporter
    finally:
        provider.shutdown()


def test_failure_category_only_in_task_result_logs_and_tracing(spans, caplog):
    async def fail():
        raise ValueError("private input")

    async def run():
        engine = NovaTaskEngine(max_concurrent=1)
        await engine.start()
        job = engine.submit(fail, max_retries=1, retry_delay=0)
        await engine.stop()
        return engine.get_status(job)

    result = asyncio.run(run())
    assert result is not None
    assert (result.status, result.attempts, result.error) == ("FAILED", 2, "ValueError")
    attempts = [s for s in spans.get_finished_spans() if s.name == "nova.task.execute"]
    assert len(attempts) == 2
    assert all(s.status.status_code == trace.StatusCode.ERROR for s in attempts)
    assert "private input" not in caplog.text
    assert all("private input" not in s.to_json() for s in spans.get_finished_spans())


def test_span_preserves_original_exception_but_sanitizes_telemetry(spans):
    with pytest.raises(ValueError, match="private input"), nova_span("read"):
        raise ValueError("private input")
    (span,) = spans.get_finished_spans()
    assert span.status.status_code == trace.StatusCode.ERROR
    assert span.status.description == "ValueError"
    assert "private input" not in span.to_json()


def test_tracing_setting_applies_to_already_decorated_handlers(spans):
    @trace_task()
    def work():
        return 42

    with override_settings(NOVA_TRACING_ENABLED=False):
        assert work() == 42
        assert not spans.get_finished_spans()
    with override_settings(NOVA_TRACING_ENABLED=True):
        assert work() == 42
    (span,) = spans.get_finished_spans()
    assert span.status.status_code == trace.StatusCode.OK


def test_flat_cache_settings_override_only_the_supplied_legacy_keys():
    from nova import NovaSettings

    with override_settings(NOVA={"CACHE_BACKEND": "redis", "CACHE_TTL": 90}):
        config = NovaSettings()
        assert (config.cache_backend, config.cache_ttl) == ("redis", 90)
        with override_settings(NOVA_CACHE_TTL=0):
            assert NovaSettings().cache_ttl == 0
            assert NovaSettings().cache_backend == "redis"
        with override_settings(NOVA_CACHE_BACKEND="memory"):
            assert NovaSettings().cache_backend == "memory"
            assert NovaSettings().cache_ttl == 90


@pytest.mark.parametrize("asynchronous", [True, False])
def test_redis_client_keeps_binary_values_and_rejects_invalid_destinations(asynchronous):
    from nova.redis.client import client_from_url

    with override_settings(NOVA_REDIS_HEALTH_CHECK_INTERVAL=13):
        client = client_from_url(
            "redis://localhost:6379/2?decode_responses=true", asynchronous=asynchronous
        )
        options = client.connection_pool.connection_kwargs
        assert options["db"] == 2
        assert options["decode_responses"] is False
        assert options["health_check_interval"] == 13
        if asynchronous:
            asyncio.run(client.aclose())
        else:
            client.close()

    for url in ("redis://localhost:0/2", "redis://localhost/private"):
        with pytest.raises(NovaCacheError) as failure:
            client_from_url(url, asynchronous=asynchronous)
        assert url not in str(failure.value)
        assert failure.value.__context__ is None
