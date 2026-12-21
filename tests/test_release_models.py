"""Regression contracts exercised against the installed Nova distribution."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, models, transaction
from django.test.utils import isolate_apps
from nova import NovaModel, TypedField
from nova.core.exceptions import NovaValidationError
from nova.ecosystem import to_drf_serializer
from nova.validation.pydantic_bridge import generate_pydantic_schema
from pydantic import Field, field_validator
from rest_framework.exceptions import ValidationError as SerializerError

from catalog.lab.runner import dataset
from catalog.models import Product, Tag
from catalog.schemas import ProductContract, TagRead


@pytest.fixture
def product(db):
    with dataset(1) as (_, products):
        yield products[0]


def test_partial_write_checks_projected_row(product):
    product.price = Decimal("0.01")
    product.save(update_fields=["price"])
    # Simulate an out-of-band write, leaving the caller with a stale but valid name.
    row = Product.objects.filter(pk=product.pk)
    row.update(name="X")
    product.price = Decimal("12")
    with pytest.raises(NovaValidationError) as failure:
        product.save(update_fields=["price"])
    assert failure.value.details["name"] == "string_too_short"
    assert row.values_list("name", "price").get() == ("X", Decimal("0.01"))

    product.save(update_fields=["name", "price"])
    assert row.values_list("name", "price").get() == (product.name, Decimal("12"))


def test_projected_clean_cannot_mutate_callers_json(product, monkeypatch):
    original = Product.clean

    def sync_metadata(self):
        original(self)
        self.metadata["specs"]["edition"] = self.name

    monkeypatch.setattr(Product, "clean", sync_metadata)
    product.name = "Changed"
    with pytest.raises(NovaValidationError, match="full save"):
        product.save(update_fields=["metadata"])
    # The second clean saw the old name, but its changes stay on the projection.
    assert product.metadata["specs"]["edition"] == "Changed"
    stored = Product.objects.get(pk=product.pk)
    assert stored.metadata["specs"]["edition"] == "2026"
    product.save(update_fields=["name", "metadata"])
    product.refresh_from_db()
    assert product.metadata["specs"]["edition"] == product.name == "Changed"


@pytest.mark.parametrize("replacement", [True, "1", [1]])
def test_partial_write_distinguishes_json_types(product, monkeypatch, replacement):
    product.metadata = {"key": 1, "other": 2}
    product.save()

    def reorder(self):
        self.metadata = {"other": 2, "key": 1}

    monkeypatch.setattr(Product, "clean", reorder)
    product.save(update_fields=["price"])

    def change_type(self):
        self.metadata["key"] = replacement

    monkeypatch.setattr(Product, "clean", change_type)
    product.price = Decimal("99")
    with pytest.raises(NovaValidationError, match="full save"):
        product.save(update_fields=["price"])
    product.refresh_from_db()
    assert product.price == Decimal("129")
    assert type(product.metadata["key"]) is int


def test_typed_quantity_db_constraint(transactional_db):
    # A temporary model in an isolated app registry exercises real DDL and writes.
    with isolate_apps():

        class Stock(models.Model):
            quantity = TypedField[int](models.PositiveIntegerField())

            class Meta:
                app_label = "stock_contract"

        with connection.schema_editor() as editor:
            editor.create_model(Stock)
        try:
            stock = Stock.objects.create(quantity="0042")
            stock.refresh_from_db()
            assert stock.quantity == 42
            Stock.objects.filter(pk=stock.pk).update(quantity=0)
            # QuerySet.update bypasses model validation. Only the DB can reject this write.
            with pytest.raises(IntegrityError), transaction.atomic():
                Stock.objects.filter(pk=stock.pk).update(quantity=-1)
            stock.refresh_from_db()
            assert stock.quantity == 0
        finally:
            with connection.schema_editor() as editor:
                editor.delete_model(Stock)


def test_typed_field_schema_conversion_and_bad_defaults():
    with isolate_apps():

        class Shipment(NovaModel):
            quantity = TypedField[int](models.PositiveIntegerField(default="1.5"))
            delay = TypedField[timedelta](models.DurationField())

            class Meta(NovaModel.Meta):
                app_label = "shipment_contract"

        schema = generate_pydantic_schema(Shipment)
        item = schema.model_validate({"quantity": "0042", "delay": "1 00:00:01"})
        assert item.model_dump()["quantity"] == 42
        assert item.model_dump()["delay"] == timedelta(days=1, seconds=1)
        zero = schema.model_validate({"quantity": "0", "delay": "00:00:00"})
        assert zero.model_dump()["quantity"] == 0
        assert zero.model_dump()["delay"] == timedelta()
        with pytest.raises(ValueError, match="quantity"):
            schema.model_validate({"quantity": "1.5", "delay": "00:00:01"})
        with pytest.raises(ValueError, match="quantity"):
            schema.model_validate({"delay": "00:00:01"})
        with pytest.raises(ValueError, match="delay"):
            schema.model_validate({"quantity": "1", "delay": "invalid"})


def test_django_error_does_not_echo_data_or_raw_code(product, monkeypatch):
    def reject(self):
        raise ValidationError({"name": ValidationError(f"Private: {self.name}", code=self.name)})

    monkeypatch.setattr(Product, "clean", reject)
    product.name = "Sensitive customer"
    with pytest.raises(NovaValidationError) as caught:
        product.save()
    assert caught.value.details == {"name": "invalid"}
    assert product.name not in str(caught.value)
    assert caught.value.__context__ is None
    product.refresh_from_db()
    assert product.name == "Lab product 1"


def test_pydantic_and_serializer_errors_hide_input(product, monkeypatch):
    class ApprovedName(ProductContract):
        @field_validator("name")
        @classmethod
        def check_name(cls, value):
            if value.startswith("Private"):
                raise ValueError(f"Rejected {value}")
            return value

    monkeypatch.setattr(Product._nova_config, "pydantic_schema", ApprovedName)
    private_name = "Private customer"
    serializer = to_drf_serializer(Product)(product, data={"name": private_name}, partial=True)
    assert not serializer.is_valid()
    assert serializer.errors["name"][0].code == "value_error"
    assert private_name not in str(serializer.errors)

    product.name = private_name
    with pytest.raises(NovaValidationError) as caught:
        product.save()
    assert caught.value.details == {"name": "value_error"}
    assert private_name not in str(caught.value)
    assert caught.value.__context__ is None
    product.refresh_from_db()
    assert product.name == "Lab product 1"


@pytest.fixture
def tag_serializer(product, monkeypatch):
    # Only the test projection exposes tags, never the public CRUD endpoint.
    class TaggedProduct(ProductContract):
        tags: list[TagRead] = Field(default_factory=list)

    monkeypatch.setattr(Product._nova_config, "pydantic_schema", TaggedProduct)
    return to_drf_serializer(Product)


def test_patch_tag_replace_omit_and_clear(product, tag_serializer):
    tag = Tag.objects.create(name="replacement")
    for data, expected in [
        ({"tags": [f" {tag.pk} "]}, [tag.pk]),
        ({"name": "Updated"}, [tag.pk]),
        ({"tags": []}, []),
    ]:
        serializer = tag_serializer(product, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        product.refresh_from_db()
        assert list(product.tags.values_list("pk", flat=True)) == expected
    assert product.name == "Updated"


@pytest.mark.parametrize("bad_key", ["", True, "1.5", 2**63])
def test_invalid_tag_cannot_replace_existing_links(product, tag_serializer, bad_key):
    pk = product.tags.get().pk
    serializer = tag_serializer(product, data={"tags": [pk, bad_key]}, partial=True)
    assert not serializer.is_valid()
    assert "tags" in serializer.errors
    assert product.tags.get().pk == pk


def test_fractional_key_rejected_before_lookup_and_save_override(product, tag_serializer):
    original = product.tags.get().pk
    # If Django truncated the incoming key it would resolve to a real, different tag.
    other = Tag.objects.create(name="wrong target")
    key = other.pk + 0.5
    serializer = tag_serializer(product, data={"tags": [key]}, partial=True)
    assert not serializer.is_valid()
    assert "tags" in serializer.errors
    override = tag_serializer(product, data={"name": "Updated"}, partial=True)
    override.is_valid(raise_exception=True)
    with pytest.raises(SerializerError) as caught:
        override.save(tags=[key])
    assert "tags" in caught.value.detail
    product.refresh_from_db()
    assert product.name == "Lab product 1"
    assert product.tags.get().pk == original


def test_generated_schema_keeps_scalar_and_related_variants_separate():
    from nova import SchemaRegistry
    from pydantic import ValidationError as SchemaError

    scalar = generate_pydantic_schema(Product)
    related = generate_pydantic_schema(Product, include_relations=True)
    assert SchemaRegistry.get(Product) is scalar
    assert SchemaRegistry.get(Product, include_relations=True) is related
    assert "category" not in scalar.model_fields
    assert "category" in related.model_fields
    data = {"name": "Item", "price": "1.20", "metadata": False}
    assert scalar.model_validate(data).model_dump()["metadata"] is False
    with pytest.raises(SchemaError) as failure:
        scalar.model_validate({**data, "metadata": None})
    assert failure.value.errors()[0]["loc"][0] == "metadata"


def test_index_preview_quotes_identifiers_in_both_directions():
    from nova.db import CreateIndexConcurrently

    op = CreateIndexConcurrently("shop.Order", 'Id"x', ["group", "value"])
    assert '"Id""x" ON "shop"."Order" ("group", "value")' in op.sql
    assert op.reverse_sql == 'DROP INDEX IF EXISTS "shop"."Id""x"'
    for table, columns in (("Order", []), ("shop..Order", ["value"]), ("Order", [""])):
        with pytest.raises(ValueError):
            CreateIndexConcurrently(table, "idx", columns)
