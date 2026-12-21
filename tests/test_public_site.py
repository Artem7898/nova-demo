"""Verify rendered pages, lab results and published API metadata in both languages."""

import re
from html import unescape

import pytest
from django.core.exceptions import ValidationError
from django.test import override_settings

from catalog.lab.runner import RUNNERS
from catalog.models import Product

PACKAGE_VERSION = re.compile(
    r"\b(?:django[\s-]+)?nova\b[\s:·=@-]*(?:(?:version|версия)\s*)?v?\d+\.\d+\.\d+",
    re.IGNORECASE,
)


@pytest.mark.parametrize("language", ["ru", "en"])
def test_pages_and_api_do_not_publish_the_package_release(visitor, language):
    visitor.cookies["django_language"] = language
    pk = visitor.get("/api/products/").json()["results"][0]["id"]
    for url in (
        "/",
        "/catalog/",
        f"/products/{pk}/",
        "/schemas/",
        "/integrations/",
        "/api/docs/",
        "/api/schema/",
        "/admin/login/",
        "/jsi18n/",
        "/cache/stats/",
        "/lab/api/health/",
        "/lab/api/schema/product/",
    ):
        response = visitor.get(url)
        assert response.status_code == 200, url
        content = response.content.decode()
        if url == "/catalog/":
            assert content.count(f'href="/products/{pk}/"') == 2
        assert "nova_version" not in content
        assert not PACKAGE_VERSION.search(unescape(re.sub("<[^>]+>", " ", content))), url
        assert not PACKAGE_VERSION.search(content), url
    health = visitor.get("/lab/api/health/").json()
    assert "version" not in health
    assert health["services"]["database"]["status"] == "ready"


@pytest.mark.parametrize(
    "debug,allow,enabled", [(False, False, False), (False, True, True), (True, False, True)]
)
def test_pytest_control_visibility_and_translation(visitor, debug, allow, enabled):
    visitor.cookies["django_language"] = "en"
    with override_settings(DEBUG=debug, DEMO_ALLOW_TEST_RUN=allow):
        html = visitor.get("/").content.decode()
        assert ('id="run-pytest"' in html) is enabled
        assert ("Run tests (pytest)" in html) is enabled
        assert ('id="pytest-dialog"' in html) is enabled
        assert "Task limits and retention" in html
        assert "Partial saves" in html
        assert "Safe caching" in html


def test_lab_failure_does_not_expose_driver_details(visitor, csrf, monkeypatch):
    def fail(obs, payload):
        raise RuntimeError("sensitive connection string")

    monkeypatch.setitem(RUNNERS, "cache", fail)
    result = visitor.post("/lab/api/run/cache/", {}, content_type="application/json", **csrf).json()
    assert result["status"] == "failed"
    assert result["output"]["message"]
    assert "sensitive connection string" not in str(result)


def test_catalog_write_error_does_not_expose_raw_validation_message(visitor, csrf, monkeypatch):
    pk = visitor.get("/api/products/").json()["results"][0]["id"]

    def reject(*args, **kwargs):
        raise ValidationError("sensitive model value")

    monkeypatch.setattr(Product, "save", reject)
    response = visitor.patch(
        f"/api/products/{pk}/", {"price": "7.50"}, content_type="application/json", **csrf
    )
    assert response.status_code == 400
    assert b"sensitive model value" not in response.content


@pytest.mark.parametrize(
    "language,heading,action,quick_start",
    [
        ("ru", "Пять товаров.", "Сравнить SQL", "Быстрый старт"),
        ("en", "Five products.", "Compare SQL", "Quick start"),
    ],
)
def test_lab_intro_and_package_resources(visitor, language, heading, action, quick_start):
    visitor.cookies["django_language"] = language
    html = visitor.get("/").content.decode()
    assert all(label in html for label in (heading, action, quick_start))
    assert 'href="#quick-start"' in html
    assert 'href="https://pypi.org/project/django-nova/"' in html
    assert 'href="https://github.com/Artem7898/django-nova/blob/main/docs/installation.md"' in html
    assert "python -m pip install django-nova" in html
    assert set(re.findall(r'data-example="([^"]+)"', html)) == {"validation", "planner", "cache"}
    assert 'id="compare-sql"' in html
    assert 'id="quick-start"' in html
    assert 'id="clear-history"' in html


def test_section_titles_and_descriptions_are_distinct(visitor):
    pages = [
        visitor.get(url).content.decode()
        for url in ("/", "/catalog/", "/schemas/", "/integrations/")
    ]
    for pattern in (r"<title>([^<]+)</title>", r'<meta name="description" content="([^"]+)">'):
        tags = [re.findall(pattern, page) for page in pages]
        assert all(len(matches) == 1 for matches in tags)
        assert len({matches[0] for matches in tags}) == len(pages)
