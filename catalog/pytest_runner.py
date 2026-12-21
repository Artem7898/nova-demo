"""Run a fixed, offline subset of the release tests in an isolated Python process."""

import os
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import suppress
from pathlib import Path

from django.conf import settings

SUITE = (
    "tests/test_release_models.py",
    "tests/test_release_runtime.py",
    "tests/test_release_query.py",
)
TIMEOUT = 60
MAX_OUTPUT = 64 * 1024
MAX_REPORT = 1024 * 1024

# Drop entire assignments, including values with spaces or quoted dictionary entries.
_SENSITIVE = re.compile(
    r"""(?:\b[A-Z_][A-Z_0-9]*(?:['"]\s*:|\s*=(?!=))|"""
    r"""(?i:\b[\w-]{0,64}(?:passw(?:or)?d|secret|key|token|authorization|cookie|credential|"""
    r"""dsn|database_url)[\w-]{0,64}['"]?\s*[:=]|\bbearer\s+|\b\w{1,16}://))"""
)
_PATH = re.compile(r"""(?<![\w.])(?:[a-zA-Z]:[\\/]|/|\\\\)[^\s'"<>]*""")
_VERSION = re.compile(r"(?i)\b((?:django[- ])?nova)[ -]+v?\d+\.\d+\.\d+[\w.-]*")


def _clean(text: str) -> str:
    lines = [
        "[redacted]" + ("\n" if line.endswith("\n") else "")
        if _SENSITIVE.search(line)
        else _PATH.sub("[path]", line)
        for line in text.splitlines(keepends=True)
    ]
    return _VERSION.sub(r"\1", "".join(lines))


def _summarize(report: Path) -> dict:
    with report.open("rb") as stream:
        data = stream.read(MAX_REPORT + 1)
    if len(data) > MAX_REPORT:
        raise ValueError("Oversized report")
    cases = ET.fromstring(data).findall(".//testcase")
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    failures = []
    for case in cases:
        if case.find("skipped") is not None:
            counts["skipped"] += 1
        elif case.find("failure") is None and case.find("error") is None:
            counts["passed"] += 1
        for problem in case.findall("failure") + case.findall("error"):
            counts["failed" if problem.tag == "failure" else "errors"] += 1
            reason = problem.get("message") or problem.tag
            failures.append(
                {
                    "name": _clean(case.get("name", "pytest"))[:180],
                    "reason": " ".join(_clean(reason).split())[:240],
                }
            )
    return {**counts, "failures": failures}


def _execute(directory: Path, report: Path, deadline: float) -> tuple[int | None, bytes, bool]:
    """Drain both streams continuously, retaining at most MAX_OUTPUT bytes."""
    command = [
        sys.executable,
        "-IB",
        "-m",
        "pytest",
        "-c",
        "pyproject.toml",
        "-q",
        "-rA",
        "--tb=short",
        "--color=no",
        "-p",
        "pytest_django.plugin",
        "-p",
        "no:cacheprovider",
        f"--junitxml={report}",
        *SUITE,
    ]
    # No inherited deployment settings, credentials, external services or plugin options.
    environment = {
        "HOME": str(directory),
        "TMPDIR": str(directory),
        "DJANGO_SETTINGS_MODULE": "config.test_settings",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    output = bytearray()
    truncated = False
    with (
        subprocess.Popen(
            command,
            cwd=settings.BASE_DIR,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as process,
        selectors.DefaultSelector() as selector,
    ):
        assert process.stdout is not None
        selector.register(process.stdout, selectors.EVENT_READ)
        try:
            while (remaining := deadline - time.monotonic()) > 0 and selector.select(remaining):
                chunk = os.read(process.stdout.fileno(), 16384)
                if not chunk:
                    return (
                        process.wait(timeout=max(0, deadline - time.monotonic())),
                        bytes(output),
                        truncated,
                    )
                space = MAX_OUTPUT - len(output)
                output.extend(chunk[:space])
                truncated |= len(chunk) > space
        except subprocess.TimeoutExpired:
            pass
        finally:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
    return None, bytes(output), truncated


def run_tests() -> dict:
    started = time.monotonic()
    result = {
        "status": "error",
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "errors": 1,
        "failures": [],
        "output": "",
        "truncated": False,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="nova-pytest-") as tmp:
            directory = Path(tmp)
            report = directory / "results.xml"
            code, output, truncated = _execute(directory, report, started + TIMEOUT)
            clean = _clean(output.decode("utf-8", "replace")).encode("utf-8")
            result.update(
                output=clean[:MAX_OUTPUT].decode("utf-8", "ignore"),
                truncated=truncated or len(clean) > MAX_OUTPUT,
            )
            if code is None:
                result["status"] = "timeout"
            else:
                result.update(_summarize(report))
                if result["failed"] or result["errors"]:
                    result["status"] = "failed"
                elif code == 0 and result["passed"]:
                    result["status"] = "passed"
                else:
                    result["errors"] = 1
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError):
        # Never expose a local exception, command or host path to a visitor.
        result["status"] = "error"
    result["duration"] = round(time.monotonic() - started, 3)
    return result
