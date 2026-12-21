"""Session-bound pytest jobs shared by workers on a single Linux host."""

import fcntl
import json
import os
import tempfile
import time
from pathlib import Path
from threading import Thread
from typing import IO
from uuid import UUID, uuid4

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from . import pytest_runner

RUN_LIMIT = 5
RESULT_TTL = 300
RUN_DIR = Path(tempfile.gettempdir()) / f"nova-demo-pytest-{os.getuid()}"


def pytest_enabled() -> bool:
    return settings.NOVA_DEMO_ALLOW_RUNS and (settings.DEBUG or settings.DEMO_ALLOW_TEST_RUN)


def _work(lock: IO, path: Path) -> None:
    with lock:
        result = pytest_runner.run_tests()
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(result), encoding="utf-8")
        temp.replace(path)


@require_POST
@csrf_protect
@never_cache
def start(request):
    if not pytest_enabled():
        return JsonResponse({"detail": "Disabled"}, status=403)
    # CSRF middleware has already consumed the multipart stream.
    has_data = (
        bool(request.POST or request.FILES)
        if request.content_type == "multipart/form-data"
        else request.body.strip() not in (b"", b"{}")
    )
    if request.GET or has_data:
        return JsonResponse({"detail": "No parameters accepted"}, status=400)

    RUN_DIR.mkdir(mode=0o700, exist_ok=True)
    info = RUN_DIR.lstat()
    if RUN_DIR.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return JsonResponse({"detail": "Unavailable"}, status=503)

    # A process-local lock would admit concurrent jobs on different Gunicorn workers.
    lock = (RUN_DIR / "lock").open("a+", encoding="utf-8")
    launched = False
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return JsonResponse({"detail": "Already running"}, status=409)

        now = time.time()
        for old in RUN_DIR.glob("*.json"):
            if now - old.stat().st_mtime > RESULT_TTL:
                old.unlink(missing_ok=True)
        lock.seek(0)
        recent = [stamp for stamp in json.loads(lock.read() or "[]") if now - stamp < 60]
        if len(recent) >= RUN_LIMIT:
            return JsonResponse({"detail": "Rate limit exceeded"}, status=429)
        lock.truncate(0)
        lock.write(json.dumps([*recent, now]))
        lock.flush()
        run_id = str(uuid4())
        path = RUN_DIR / f"{run_id}.json"
        path.write_text('{"status":"running"}', encoding="utf-8")
        Thread(target=_work, args=(lock, path), daemon=True).start()
        launched = True
    finally:
        if not launched:
            lock.close()

    request.session["pytest_run"] = run_id
    return JsonResponse({"id": run_id, "status": "running"}, status=202)


@require_GET
@never_cache
def status(request, run_id: UUID):
    if not pytest_enabled():
        return JsonResponse({"detail": "Disabled"}, status=403)
    missing = JsonResponse({"detail": "Not found"}, status=404)
    if request.session.get("pytest_run") != str(run_id):
        return missing
    path = RUN_DIR / f"{run_id}.json"
    try:
        with path.open(encoding="utf-8") as stream:
            age = time.time() - os.fstat(stream.fileno()).st_mtime
            result = json.load(stream)
    except FileNotFoundError:
        return missing
    if age > RESULT_TTL or (result["status"] == "running" and age > pytest_runner.TIMEOUT + 5):
        return missing
    return JsonResponse({"id": str(run_id), **result})
