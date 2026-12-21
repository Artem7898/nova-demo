"""Exercise database selection and schema-based query projection without live replicas."""

import asyncio
import subprocess
import sys

import pytest
from asgiref.sync import async_to_sync
from django.db import connections
from django.db.models import Prefetch
from django.db.utils import ConnectionHandler, ConnectionRouter
from django.test import override_settings
from django.utils.connection import ConnectionDoesNotExist
from nova import NovaConfig
from nova.async_orm import AsyncNovaManager
from nova.conf import nova_settings
from nova.core.exceptions import NovaConfigurationError
from nova.db.router import NovaDatabaseRouter, replica_state
from nova.query import QueryPlan
from pydantic import BaseModel

from catalog.lab.runner import dataset
from catalog.models import Category, Product, Tag
from catalog.schemas import CategoryRead


@pytest.mark.django_db
@pytest.mark.parametrize("projection", ["only", "defer"])
def test_auto_keeps_join_key_and_explicit_columns(projection, django_assert_num_queries):
    with dataset(1) as (category, products):
        query = Product.objects.get_queryset().filter(pk=products[0].pk)
        assert query.auto().get().get_deferred_fields() == {"created_at"}
        if projection == "only":
            qs = query.only("name", "created_at")
        else:
            qs = query.defer("category_id", "metadata")
        with django_assert_num_queries(1):
            item = qs.select_related("category").auto().get()
            assert item.category.name == category.name
            assert item.category_id == category.pk
            assert "metadata" in item.get_deferred_fields()
            if projection == "only":
                assert item.created_at == products[0].created_at


@pytest.mark.django_db
def test_auto_rejects_missing_schema_relation(monkeypatch, django_assert_num_queries):
    class MissingRelation(BaseModel):
        supplier: CategoryRead

    monkeypatch.setattr(Product, "_nova_config", NovaConfig(pydantic_schema=MissingRelation))
    with django_assert_num_queries(0), pytest.raises(NovaConfigurationError, match="supplier"):
        Product.objects.get_queryset().auto()


class RejectImplicitReads:
    """An unbound prefetch would be routed to a different database."""

    def db_for_read(self, model, **hints):
        return "other" if model is Tag else None


@pytest.mark.django_db
def test_nested_prefetch_uses_explicit_alias_and_preserves_filter(django_assert_num_queries):
    with dataset(3) as (category, products):
        tag = products[0].tags.get()
        selected = Product.objects.using("default").filter(pk=products[0].pk).only("name")
        plan = QueryPlan(prefetch_related=["products__tags"])
        custom = Prefetch("products", queryset=selected)
        with (
            override_settings(DATABASE_ROUTERS=[RejectImplicitReads()]),
            django_assert_num_queries(3),
        ):
            qs = Category.objects.get_queryset().using("default").prefetch_related(custom)
            row = qs.apply_plan(plan).get(pk=category.pk)
            (item,) = row.products.all()
            assert item.pk == products[0].pk and item.category_id == category.pk
            assert list(item.tags.all()) == [tag]
            assert "price" in item.get_deferred_fields()


@pytest.mark.django_db
def test_async_manager_queries_selected_database_and_honors_hints():
    alias = "local_copy"
    other = ConnectionHandler(
        {"default": {}, alias: {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
    )[alias]
    connections[alias] = other
    try:
        with other.schema_editor() as editor:
            editor.create_model(Tag)
        Tag.objects.using("default").bulk_create([Tag(pk=17, name="Main")])
        Tag.objects.using(alias).bulk_create([Tag(pk=17, name="Copy")])
        manager = AsyncNovaManager[Tag]()
        manager.model = Tag

        async def read():
            qs = manager.db_manager(alias).get_queryset().filter(pk=17)
            (item,) = await qs.aauto().alist()
            by_hint = manager.db_manager(hints={"instance": item})
            return item, await by_hint.aget(pk=17)

        item, hinted = async_to_sync(read)()
        assert item.name == hinted.name == "Copy"
        assert item._state.db == hinted._state.db == alias
        assert Tag.objects.get(pk=17).name == "Main"
    finally:
        del connections[alias]
        other.close()


@pytest.mark.django_db
def test_async_manager_does_not_fall_back_on_unknown_alias():
    manager = AsyncNovaManager[Tag]()
    manager.model = Tag
    with pytest.raises(ConnectionDoesNotExist, match="missing_db"):
        async_to_sync(manager.db_manager("missing_db").get_queryset().aget)(pk=17)


@pytest.mark.parametrize("lag,healthy", [(0, True), (500, True), (501, False), (-1, False)])
def test_router_uses_primary_for_unhealthy_replica_and_all_writes(monkeypatch, lag, healthy):
    monkeypatch.setattr(nova_settings, "replica_max_lag_ms", 500)
    monkeypatch.setattr("nova.db.router._lag_tracker.get_lag", lambda: lag)
    router = ConnectionRouter([NovaDatabaseRouter()])
    item = Product.from_db("replica", ["id"], [17])
    with Product.objects.get_queryset().using_replica():
        assert router.db_for_read(Product, instance=item) == ("replica" if healthy else "default")
        assert router.db_for_write(Product, instance=item) == "default"
        assert router.db_for_read(Product, instance=item) == "default"
    assert not replica_state.should_use_replica()


def test_nested_replica_scope_restores_on_error_and_write_cancels_all_scopes():
    qs = Product.objects.get_queryset()
    with qs.using_replica():
        with pytest.raises(ValueError), qs.using_replica():
            raise ValueError("interrupted")
        assert replica_state.should_use_replica()
        with qs.using_replica():
            NovaDatabaseRouter().db_for_write(Product)
        assert not replica_state.should_use_replica()
    assert not replica_state.should_use_replica()


def test_async_sibling_does_not_inherit_replica_scope():
    async def compare():
        entered, measured = asyncio.Event(), asyncio.Event()

        async def reader():
            with Product.objects.get_queryset().using_replica():
                entered.set()
                await measured.wait()
                return replica_state.should_use_replica()

        async def sibling():
            await entered.wait()
            measured.set()
            return replica_state.should_use_replica()

        return await asyncio.gather(reader(), sibling())

    assert asyncio.run(compare()) == [True, False]


def test_router_picks_up_configured_aliases_after_early_import():
    # Import before django.setup() in a fresh interpreter to avoid reloading the app registry.
    program = """
import django
from django.conf import settings
from nova.db.router import NovaDatabaseRouter
settings.configure(
    INSTALLED_APPS=["django.contrib.contenttypes", "nova"],
    NOVA_PRIMARY_DB_ALIAS="main",
    NOVA_REPLICA_DB_ALIAS="copy",
)
django.setup()
from django.contrib.contenttypes.models import ContentType
row = ContentType.from_db("copy", ["id"], [1])
router = NovaDatabaseRouter()
print(router.db_for_write(ContentType, instance=row), router.db_for_read(ContentType))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", program],
        env={},
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert result.stdout.strip() == "main main"
