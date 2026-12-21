"""Use real Nova backends with request-local storage and bounded work."""

import asyncio
from decimal import Decimal

from django.utils.translation import gettext
from nova.cache.backends.memcached import MemcachedCacheBackend
from nova.cache.backends.redis import RedisCacheBackend
from nova.tasks.engine import NovaTaskEngine


class LocalStore:
    """Byte transport for this experiment. Nova handles encoding and namespaces."""

    def __init__(self):
        self.data: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.data.get(key)

    def set(self, key: str, value: bytes, expire: int = 0) -> None:
        if expire:
            raise ValueError("LocalStore supports persistent values only")
        self.data[key] = value

    def delete(self, key: str) -> bool:
        return self.data.pop(key, None) is not None

    def flush_all(self) -> None:
        raise AssertionError("Global cache clear is forbidden")

    def write(self, key: str, token: bytes, *, only_if_absent: bool) -> bool:
        if only_if_absent and key in self.data:
            return False
        self.data[key] = token
        return True


def safe_cache(obs, payload):
    from nova.cache.backends.serializers import SafeSerializer

    store = LocalStore()
    cache = MemcachedCacheBackend(client=store, generation_writer=store)
    other = MemcachedCacheBackend(client=store, generation_writer=store, namespace="other")
    redis = RedisCacheBackend(client=store, key_prefix="lab")
    price = Decimal("19.50")

    def write_prices():
        cache.set("price", price)
        other.set("price", price)
        redis.set("price", price)

    obs.measure("Memcached + Redis · SET", write_prices)
    obs.check(
        cache.get("price") == other.get("price") == redis.get("price") == price,
        gettext("Оба бэкенда сохранили Decimal без потери точности"),
    )
    # Inspect the wire values sent to the transport, excluding namespace tokens.
    serializer = SafeSerializer()
    values = [serializer.loads(raw) for key, raw in store.data.items() if key.endswith(":price")]
    obs.check(len(values) == 3, gettext("Все три записи читаются через SafeSerializer"))
    obs.measure("Memcached · clear()", cache.clear)
    obs.check(
        cache.get("price") is None and other.get("price") == price,
        gettext("Очистка одного пространства сохранила цену в соседнем"),
    )
    return {
        "transport": "in-process",
        "format": "SafeSerializer",
        "memcached": {"default": cache.get("price"), "other": str(other.get("price"))},
        "redis": str(redis.get("price")),
    }


def task_limits(obs, payload):
    async def work():
        return 42

    async def run():
        engine = NovaTaskEngine(max_pending=1, max_results=1, result_ttl=0.05)
        await engine.start()
        try:
            job = engine.submit(work)
            result = engine.get_status(job)
            try:
                engine.submit(work)
            except asyncio.QueueFull:
                full = True
            else:
                full = False
        finally:
            await engine.stop()
        await asyncio.sleep(0.06)
        return full, result, engine.get_status(job) is None

    full, result, expired = obs.measure("QueueFull → SUCCESS → TTL", lambda: asyncio.run(run()))
    obs.check(full, gettext("Вторая задача отклонена при заполненной очереди"))
    obs.check(
        result is not None and result.status == "SUCCESS" and result.result == 42,
        gettext("Первая задача выполнилась успешно"),
    )
    obs.check(expired, gettext("По истечении TTL результат больше недоступен"))
    return {"max_pending": 1, "queue_full": full, "result_ttl_ms": 50, "expired": expired}
