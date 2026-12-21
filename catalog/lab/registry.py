"""Every card names an executable scenario and its actual boundary."""

from textwrap import indent

from django.utils.translation import gettext_lazy

GROUP_LABELS = {
    "basics": gettext_lazy("Основы"),
    "performance": gettext_lazy("Производительность"),
    "consistency": gettext_lazy("Согласованность"),
    "execution": gettext_lazy("Выполнение"),
    "adapters": gettext_lazy("Адаптеры"),
    "observability": gettext_lazy("Наблюдаемость"),
    "infrastructure": gettext_lazy("Инфраструктура"),
}


def scenario(id, title, group, description, code, payload=None, *, requirement=None, mode="live"):
    return {
        "id": id,
        "title": title,
        "group": GROUP_LABELS[group],
        "group_id": group,
        "description": description,
        # The key operations are excerpts. The shell command below them supplies
        # the fixtures, local clients, async context and cleanup used by the card.
        "code": (
            f"{indent(code, '# ')}\n\n"
            "# python manage.py shell\n"
            "from catalog.lab.runner import run_scenario\n"
            f"result = run_scenario({id!r}, {payload or {}!r})\n"
            "print(result)"
        ),
        "payload": payload or {},
        "requirement": requirement,
        "mode": mode,
    }


SCENARIOS = [
    scenario(
        "validation",
        gettext_lazy("Валидация модели"),
        "basics",
        gettext_lazy("Измените цену или название. Nova проверит данные до записи в БД."),
        "product = Product(category=category, **payload)\nproduct.save()  # Pydantic → Django → clean → constraints",
        {"name": "Studio Headphones", "price": "129.00"},
    ),
    scenario(
        "serialization",
        gettext_lazy("Сериализация"),
        "basics",
        gettext_lazy("Несохранённая модель, JSON, файл 4 КБ и преобразование Django ↔ Pydantic."),
        'product.to_dict()\nproduct.to_pydantic().model_dump(mode="json")',
    ),
    scenario(
        "planner",
        gettext_lazy("Планировщик запросов"),
        "performance",
        gettext_lazy("Сравните N+1 и план Nova на одинаковых моделях и связях."),
        "plan = build_query_plan(ProductReadPlan)\noptimized = apply_plan(queryset, plan)",
        {"rows": 5},
    ),
    scenario(
        "cache",
        "Cache hit / miss",
        "performance",
        gettext_lazy("Два чтения одного запроса: реальные SQL-счётчики и время каждого шага."),
        "cache.get_or_set(queryset)  # miss\ncache.get_or_set(queryset)  # hit",
    ),
    scenario(
        "invalidation",
        gettext_lazy("Commit и rollback"),
        "consistency",
        gettext_lazy("Изменение станет видимым после commit; rollback сохранит прежнее значение."),
        "with transaction.atomic():\n    product.save()\n# invalidation runs on_commit",
    ),
    scenario(
        "relations",
        gettext_lazy("Связанные модели"),
        "consistency",
        gettext_lazy("Изменение категории обновляет кэш запроса с select_related."),
        'category.name = "Updated"\ncategory.save()\ncache.get_or_set(queryset.select_related("category"))',
    ),
    scenario(
        "isolation",
        gettext_lazy("Изоляция результата"),
        "consistency",
        gettext_lazy("Изменение списка, модели, JSON и связи не должно менять сохранённый кэш."),
        'rows = cache.get_or_set(queryset)\nrows[0].metadata["specs"]["edition"] = "changed"\nfresh = cache.get_or_set(queryset)',
    ),
    scenario(
        "context",
        "Async context",
        "execution",
        gettext_lazy("Вложенные области, параллельные задачи и восстановление после исключения."),
        'with new_context(request_id="outer"):\n    await asyncio.gather(worker("A"), worker("B"))',
    ),
    scenario(
        "async_orm",
        "Async ORM",
        "execution",
        gettext_lazy("Настоящее асинхронное чтение модели через aget и aexists."),
        "product = await Product.objects.aget(pk=product_id)\nexists = await Product.objects.filter(pk=product_id).aexists()",
    ),
    scenario(
        "tasks",
        "Task engine & retry",
        "execution",
        gettext_lazy(
            "Изолированный engine: очередь, контролируемый сбой, повтор и результат. Завершается в запросе."
        ),
        "await engine.start()\nid = engine.submit(work, max_retries=1)\nawait engine.stop()\nengine.get_status(id)",
    ),
    scenario(
        "drf",
        "DRF adapter",
        "adapters",
        gettext_lazy(
            "Сгенерированный сериализатор: create, PATCH и отклонение отрицательной цены."
        ),
        "Serializer = to_drf_serializer(Product)\nserializer = Serializer(data=data)\nserializer.is_valid(raise_exception=True)\nserializer.save()",
    ),
    scenario(
        "admin",
        "Admin compiler",
        "adapters",
        gettext_lazy("Схема формы и реальная проверка формы, собранной compile_admin."),
        "Admin = compile_admin(Category)\nui_schema = get_admin_schema(Category)",
    ),
    scenario(
        "tracing",
        "Tracing & metrics",
        "observability",
        gettext_lazy("Настоящий OpenTelemetry span и события локального экспортера Nova Metrics."),
        'with nova_span("demo.read"):\n    registry.increment("demo.reads")',
    ),
    scenario(
        "redis",
        "Redis backend",
        "infrastructure",
        gettext_lazy("Round-trip, TTL и смена общего поколения на настоящем Redis."),
        "backend.set(key, value, ttl=30)\nbackend.rotate_generation(token)",
        requirement="redis",
    ),
    scenario(
        "redis_tools",
        "Locks, rate limit, Pub/Sub",
        "infrastructure",
        gettext_lazy("Конкурирующие блокировки, лимит запросов и доставка сообщения через Redis."),
        "await lock.acquire()\nawait async_check_rate_limit(token, 2, 10, client=client)\nawait bus.publish(event)",
        requirement="redis",
    ),
    scenario(
        "memcached",
        "Memcached backend",
        "infrastructure",
        gettext_lazy("Независимое хранение, TTL и общие поколения на настоящем Memcached."),
        "backend.set(key, value, ttl=30)\nbackend.get(key)\nbackend.rotate_generation(token)",
        requirement="memcached",
    ),
    scenario(
        "fastapi",
        "FastAPI projection",
        "adapters",
        gettext_lazy("Сборка роутера Nova и OpenAPI через ASGI. CRUD показан отдельно в DRF."),
        'app.include_router(to_fastapi_router(Category, prefix="/categories"))',
        requirement="adapters",
        mode="preview",
    ),
    scenario(
        "graphql",
        "GraphQL projection",
        "adapters",
        gettext_lazy(
            "Эксперимент: Strawberry-тип из Pydantic и выполнение ограниченного read-only запроса."
        ),
        'GraphType = to_strawberry_type(schema=ExampleContract)\nschema.execute_sync("{ example { name } }")',
        requirement="adapters",
        mode="experimental",
    ),
    scenario(
        "migrations",
        gettext_lazy("Миграции и routing"),
        "infrastructure",
        gettext_lazy(
            "Просмотр SQL CreateIndexConcurrently и состояния маршрутизатора. DDL и репликация не выполняются."
        ),
        "operation = CreateIndexConcurrently(table='catalog_product', index_name='demo_product_name_idx', columns=['name'])\nprint(operation.sql)",
        mode="preview",
    ),
    scenario(
        "partial_save",
        gettext_lazy("Частичное сохранение"),
        "basics",
        gettext_lazy(
            "Изменим только цену. Некорректное название в базе должно заблокировать запись."
        ),
        'product.price = Decimal("149.00")\nproduct.save(update_fields=["price"])\nproduct.refresh_from_db()',
    ),
    scenario(
        "typed_fields",
        gettext_lazy("TypedField и CHECK"),
        "basics",
        gettext_lazy(
            "Преобразуем строку в число и проверим ограничение PositiveIntegerField без изменения таблиц."
        ),
        'quantity = TypedField[int](models.PositiveIntegerField())\nquantity.set_attributes_from_name("quantity")\nquantity.clean("0042", None)\nquantity.db_check(connection)',
    ),
    scenario(
        "auto_plan",
        gettext_lazy("Автоматический план .auto()"),
        "performance",
        gettext_lazy("Проверим выбор полей и загрузку товара с категорией одним запросом."),
        'qs = Product.objects.using("default").filter(pk=product.pk)\nrow = qs.auto().get()\njoined = qs.only("name", "created_at").select_related("category").auto().get()',
    ),
    scenario(
        "routing",
        gettext_lazy("Выбор БД и AsyncNovaManager"),
        "infrastructure",
        gettext_lazy(
            "Проверим маршрут записи объекта с реплики и чтение из основной БД без подключения к реплике."
        ),
        'manager = AsyncNovaManager()\nmanager.model = Product\nqs = manager.db_manager("default").get_queryset().filter(pk=product.pk)\nrows = await qs.aauto().alist()',
        mode="experimental",
    ),
    scenario(
        "safe_cache",
        gettext_lazy("Безопасный кэш"),
        "consistency",
        gettext_lazy(
            "Проверим формат Redis и Memcached и очистку одного пространства ключей на локальном хранилище."
        ),
        'store = LocalStore()\ncache = MemcachedCacheBackend(client=store, generation_writer=store)\ncache.set("price", Decimal("19.50"))\ncache.clear()\nassert cache.get("price") is None',
    ),
    scenario(
        "task_limits",
        gettext_lazy("Лимиты и срок хранения задач"),
        "execution",
        gettext_lazy(
            "Заполним очередь, проверим отказ при перегрузке и дождёмся удаления результата по TTL."
        ),
        "engine = NovaTaskEngine(max_pending=1, max_results=1, result_ttl=0.05)\nawait engine.start()\njob = engine.submit(work)\nawait engine.stop()\nawait asyncio.sleep(0.06)\nassert engine.get_status(job) is None",
    ),
]
SCENARIO_MAP = {s["id"]: s for s in SCENARIOS}
