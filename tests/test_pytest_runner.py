"""Exercise the public job API, including real pytest and subprocess isolation."""

import os
import time
from threading import Event
from uuid import uuid4

import pytest
from django.test import Client, override_settings

from catalog import pytest_runner, pytest_views

START = "/lab/api/pytest/"


@pytest.fixture(autouse=True)
def local_jobs(settings, tmp_path, monkeypatch):
    settings.DEBUG = False
    settings.DEMO_ALLOW_TEST_RUN = True
    settings.NOVA_DEMO_ALLOW_RUNS = True
    monkeypatch.setattr(pytest_views, "RUN_DIR", tmp_path / "jobs")


def post(visitor, csrf):
    response = visitor.post(START, b"", content_type="application/json", **csrf)
    assert response.status_code == 202
    assert response.json()["status"] == "running"
    return f"{START}{response.json()['id']}/"


def poll(visitor, url):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        response = visitor.get(url)
        assert response.status_code == 200, response
        assert "no-store" in response["Cache-Control"]
        result = response.json()
        assert result["id"] in url
        if result["status"] != "running":
            return result
        time.sleep(0.05)
    pytest.fail("Job did not finish")


def test_success_uses_isolated_sqlite_and_ignores_parent_environment(
    visitor, csrf, tmp_path, monkeypatch
):
    suite = tmp_path / "test_pass.py"
    suite.write_text(
        "import os\n"
        "from django.db import connection\n"
        "def test_demo():\n"
        "    assert connection.vendor == 'sqlite'\n"
        "    assert not os.environ.get('PRIVATE_VALUE')\n"
        "    assert not os.environ.get('NOVA_DEMO_REDIS_URL')\n"
    )
    monkeypatch.setenv("NOVA_DEMO_DB", "postgres")
    monkeypatch.setenv("NOVA_DEMO_REDIS_URL", "unusable")
    monkeypatch.setenv("PRIVATE_VALUE", "never-forward")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--invalid")
    monkeypatch.setattr(pytest_runner, "SUITE", (str(suite),))
    result = poll(visitor, post(visitor, csrf))
    assert result["status"] == "passed", result
    assert result["passed"] == 1
    assert result["skipped"] == result["failed"] == result["errors"] == 0
    assert result["duration"] > 0 and result["failures"] == []
    assert "1 passed" in result["output"]
    assert not result["truncated"]


def test_real_failure_and_error_have_sanitized_report(visitor, csrf, tmp_path, monkeypatch):
    suite = tmp_path / "test_failure.py"
    suite.write_text(
        "def test_wrong():\n"
        "    print('APP_PASSWORD=do-not-expose')\n"
        "    print('Authorization: Bearer private-value')\n"
        "    print('Location: /home/visitor/project/credentials')\n"
        "    print(r'C:\\Private\\demo\\config.ini')\n"
        "    assert False, 'value differs at /opt/demo/project'\n"
        "def test_setup(nonexistent_fixture):\n"
        "    pass\n"
    )
    monkeypatch.setattr(pytest_runner, "SUITE", (str(suite),))
    result = poll(visitor, post(visitor, csrf))
    assert result["status"] == "failed", result
    assert result["passed"] == result["skipped"] == 0
    assert result["failed"] == result["errors"] == 1
    failures = {entry["name"]: entry["reason"] for entry in result["failures"]}
    assert "value differs" in failures["test_wrong"]
    assert "nonexistent_fixture" in failures["test_setup"]
    assert "1 failed" in result["output"]
    assert "[path]" in result["output"] and "[redacted]" in result["output"]
    for leak in (
        "APP_PASSWORD",
        "do-not-expose",
        "private-value",
        "/home/visitor",
        "Private",
        "/opt/demo",
        str(tmp_path),
    ):
        assert leak not in str(result)


def test_timeout_terminates_child_and_releases_slot(visitor, csrf, monkeypatch):
    monkeypatch.setattr(pytest_runner, "TIMEOUT", 0.01)
    for _ in range(2):
        result = poll(visitor, post(visitor, csrf))
        assert result["status"] == "timeout"
        assert result["errors"] == 1


def test_launching_is_nonblocking_and_exclusive_across_visitors(visitor, csrf, monkeypatch):
    entered, release = Event(), Event()
    other = Client()

    def hold():
        entered.set()
        release.wait(timeout=10)
        return {"status": "passed"}

    monkeypatch.setattr(pytest_runner, "run_tests", hold)
    url = post(visitor, csrf)
    try:
        assert entered.wait(2)
        assert visitor.get(url).json()["status"] == "running"
        assert other.get(url).status_code == 404
        assert other.post(START, {}, content_type="application/json").status_code == 409
        assert visitor.post(START, {}, content_type="application/json", **csrf).status_code == 409
    finally:
        release.set()
    assert poll(visitor, url)["status"] == "passed"
    assert other.get(url).status_code == 404


def test_rate_limit_and_expiry(visitor, csrf, monkeypatch):
    monkeypatch.setattr(pytest_runner, "run_tests", lambda: {"status": "passed"})
    monkeypatch.setattr(pytest_views, "RUN_LIMIT", 1)
    url = post(visitor, csrf)
    assert poll(visitor, url)["status"] == "passed"
    assert visitor.post(START, {}, content_type="application/json", **csrf).status_code == 429
    old = next(pytest_views.RUN_DIR.glob("*.json"))
    os.utime(old, (0, 0))
    assert visitor.get(url).status_code == 404


def test_disabled_in_production_and_with_kill_switch(visitor, csrf, monkeypatch):
    monkeypatch.setattr(pytest_runner, "run_tests", lambda: {"status": "passed"})
    with override_settings(DEBUG=False, DEMO_ALLOW_TEST_RUN=False):
        assert visitor.post(START, {}, content_type="application/json", **csrf).status_code == 403
        assert visitor.get(f"{START}{uuid4()}/").status_code == 403
    with override_settings(DEBUG=True, DEMO_ALLOW_TEST_RUN=False):
        url = post(visitor, csrf)
        assert poll(visitor, url)["status"] == "passed"
    with override_settings(DEBUG=True, NOVA_DEMO_ALLOW_RUNS=False):
        assert visitor.post(START, {}, content_type="application/json", **csrf).status_code == 403
        assert visitor.get(url).status_code == 403


def test_only_empty_csrf_protected_post_can_launch(visitor, csrf):
    assert visitor.get(START).status_code == 405
    assert visitor.post(START, {}, content_type="application/json").status_code == 403
    for url, body in ((START, {"args": ["--help"]}), (START + "?path=tests", {})):
        assert visitor.post(url, body, content_type="application/json", **csrf).status_code == 400
    assert visitor.post(START, {"file": "tests"}, **csrf).status_code == 400
    assert not pytest_views.RUN_DIR.exists()


def test_output_bound(visitor, csrf, tmp_path, monkeypatch):
    suite = tmp_path / "test_bounded.py"
    suite.write_text("def test_many():\n    print('X' * 200000)\n")
    monkeypatch.setattr(pytest_runner, "SUITE", (str(suite),))
    monkeypatch.setattr(pytest_runner, "MAX_OUTPUT", 300)
    result = poll(visitor, post(visitor, csrf))
    assert result["status"] == "passed", result
    assert result["truncated"]
    assert len(result["output"].encode()) <= 300


@pytest.mark.parametrize("report", [b"not XML", b"<testsuites></testsuites>"])
def test_unusable_report_is_never_a_pass(visitor, csrf, monkeypatch, report):
    def fake_execute(directory, path, deadline):
        path.write_bytes(report)
        return 0, b"", False

    monkeypatch.setattr(pytest_runner, "_execute", fake_execute)
    result = poll(visitor, post(visitor, csrf))
    assert result["status"] == "error" and result["errors"] == 1


def test_junit_distinguishes_skipped_test_from_pass(visitor, csrf, monkeypatch):
    def fake_execute(directory, path, deadline):
        path.write_bytes(
            b'<testsuites><testsuite><testcase name="example"/>'
            b'<testcase name="optional"><skipped/></testcase></testsuite></testsuites>'
        )
        return 0, b"1 passed, 1 skipped", False

    monkeypatch.setattr(pytest_runner, "_execute", fake_execute)
    result = poll(visitor, post(visitor, csrf))
    assert result["status"] == "passed"
    assert result["passed"] == result["skipped"] == 1
    assert result["failed"] == result["errors"] == 0
