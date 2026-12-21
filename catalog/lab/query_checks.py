"""Schema projection and per-query database routing for the lab."""

from contextvars import copy_context

from asgiref.sync import async_to_sync
from django.db import DEFAULT_DB_ALIAS
from django.utils.translation import gettext
from nova.async_orm import AsyncNovaManager
from nova.conf import nova_settings
from nova.db.router import NovaDatabaseRouter, replica_state

from catalog.models import Product


def auto_plan(obs, payload):
    from .runner import dataset

    with dataset(1) as (category, products):
        product = products[0]
        qs = Product.objects.get_queryset().using(DEFAULT_DB_ALIAS).filter(pk=product.pk)
        row = obs.measure("auto()", lambda: qs.auto().get())
        obs.check(
            row.get_deferred_fields() == {"created_at"},
            gettext("План откладывает чтение даты, которой нет в схеме товара"),
        )

        def project():
            item = qs.only("name", "created_at").select_related("category").auto().get()
            return item.name, item.created_at, item.category.name

        name, created_at, category_name = obs.measure("only + select_related + auto", project)
        obs.check(
            (name, created_at, category_name) == (product.name, product.created_at, category.name),
            gettext("Явно запрошенная дата и связанная категория доступны"),
        )
        obs.check(
            obs.steps[-1]["sql_count"] == 1,
            gettext("Товар и категория загружены одним SQL-запросом"),
        )
        return {
            "plan": qs.get_plan().explain(),
            "explicit_fields": ["name", "created_at"],
            "category": category_name,
            "name": name,
        }


def routing(obs, payload):
    from .runner import dataset

    with dataset(1) as (_, products):
        product = products[0]
        # Model the origin of a row without needing a replica or changing its data.
        replica_row = Product.from_db(nova_settings.replica_db_alias, ["id"], [product.pk])

        def choose_writer():
            with Product.objects.get_queryset().using_replica():
                alias = NovaDatabaseRouter().db_for_write(Product, instance=replica_row)
                return alias, replica_state.should_use_replica()

        writer, read_replica = obs.measure(
            "db_for_write", lambda: copy_context().run(choose_writer)
        )
        obs.check(
            writer == DEFAULT_DB_ALIAS and not read_replica,
            gettext("Запись объекта с реплики направлена в основную БД"),
        )
        manager = AsyncNovaManager[Product]()
        manager.model = Product
        qs = manager.db_manager(writer).get_queryset().filter(pk=product.pk)
        rows = obs.measure("aauto + alist", lambda: async_to_sync(qs.aauto().alist)())
        obs.check(
            len(rows) == 1 and rows[0].pk == product.pk and rows[0]._state.db == writer,
            gettext("Асинхронный менеджер прочитал товар из выбранной БД"),
        )
        return {
            "write_route": writer,
            "read_alias": rows[0]._state.db,
            "rows": len(rows),
            "replica_connected": False,
        }
