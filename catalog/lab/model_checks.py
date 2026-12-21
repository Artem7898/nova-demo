"""Run model-write and type checks without changing the database schema."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection, models, transaction
from django.utils.translation import gettext
from nova import TypedField
from nova.core.exceptions import NovaValidationError

from catalog.models import Product


def partial_save(obs, payload):
    from .runner import dataset

    with dataset(1) as (_, products), transaction.atomic():
        product = products[0]
        product.price = Decimal("149.00")
        obs.measure('save(update_fields=["price"])', lambda: product.save(update_fields=["price"]))
        product.refresh_from_db()
        obs.check(product.price == Decimal("149.00"), gettext("Новая цена сохранена"))

        # Simulate a stale object after a write that bypassed model validation.
        # Only this experiment's temporary row is changed, inside a rolled-back transaction.
        Product.objects.filter(pk=product.pk).update(name="X")
        product.price = Decimal("199.00")
        try:
            obs.measure("save → NovaValidationError", lambda: product.save(update_fields=["price"]))
        except NovaValidationError as exc:
            details = exc.details
        else:
            details = {}
        obs.check(
            details.get("name") == "string_too_short",
            gettext("Nova проверила название из базы при изменении цены"),
        )
        product.refresh_from_db()
        obs.check(
            product.price == Decimal("149.00"), gettext("Отклонённая запись не изменила цену")
        )
        transaction.set_rollback(True)
        return {"saved_price": str(product.price), "rejected_price": "199.00", "errors": details}


def typed_fields(obs, payload):
    quantity = TypedField[int](models.PositiveIntegerField())
    quantity.set_attributes_from_name("quantity")
    converted = obs.measure("TypedField.clean", lambda: quantity.clean("0042", None))
    obs.check(
        type(converted) is int and converted == 42, gettext("Строка преобразована в целое число")
    )
    obs.check(quantity.clean(0, None) == 0, gettext("Ноль допустим"))
    try:
        quantity.clean(-1, None)
    except ValidationError as exc:
        code = exc.error_list[0].code
    else:
        code = None
    obs.check(code == "min_value", gettext("Отрицательное число отклонено"))
    check = obs.measure("db_check", lambda: quantity.db_check(connection))
    obs.check(check and "quantity" in check, gettext("Сформировано ограничение CHECK для столбца"))
    return {
        "input": "0042",
        "converted": converted,
        "error": code,
        "check_sql": check,
        "ddl_executed": False,
    }
