"""Local file-queue bridge between NOVA API and the offline developer runner."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4

QUEUE_ROOT = Path(os.getenv("NOVA_DEVELOPER_RUNNER_QUEUE", "/developer-jobs"))
MAX_FILES = 20
MAX_BYTES = 256 * 1024


def validate_source_bundle(files: dict[str, str]) -> dict[str, str]:
    if not isinstance(files, dict) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("Submit between 1 and 20 Python files")
    clean = {}
    total = 0
    for name, source in files.items():
        path = PurePosixPath(str(name))
        if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
            raise ValueError("Unsafe source path")
        if path.suffix != ".py" or len(path.parts) > 5 or len(str(path)) > 160:
            raise ValueError("Only bounded relative .py paths are accepted")
        if not isinstance(source, str):
            raise ValueError("Source content must be UTF-8 text")
        total += len(source.encode("utf-8"))
        if total > MAX_BYTES:
            raise ValueError("Source bundle exceeds 256 KiB")
        clean[str(path)] = source
    return clean


def runner_available() -> bool:
    heartbeat = QUEUE_ROOT / "worker.heartbeat"
    try:
        return time.time() - heartbeat.stat().st_mtime <= 30
    except OSError:
        return False


def enqueue_source_test(company_id: str, request_id: str, user_id: int, files: dict[str, str]) -> str:
    if not runner_available():
        raise RuntimeError("The customer-hosted isolated runner is not online")
    clean = validate_source_bundle(files)
    inbox = QUEUE_ROOT / "inbox"
    if not inbox.is_dir():
        raise RuntimeError("The isolated runner queue is not mounted")
    pending = list(inbox.glob("*.json"))
    if len(pending) >= 50:
        raise RuntimeError("The isolated runner queue is full")
    job_id = uuid4().hex
    payload = {
        "job_id": job_id,
        "company_id": company_id,
        "request_id": request_id,
        "submitted_by": user_id,
        "files": clean,
    }
    fd, temporary = tempfile.mkstemp(prefix=".job-", suffix=".tmp", dir=str(inbox))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)  # Directory ACL blocks other tenants/users; runner supervisor needs read access.
        os.replace(temporary, inbox / f"{job_id}.json")
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    return job_id


def read_source_test_result(job_id: str) -> dict | None:
    if not re.fullmatch(r"[a-f0-9]{32}", str(job_id)):
        raise ValueError("Invalid job identifier")
    result_path = QUEUE_ROOT / "outbox" / f"{job_id}.json"
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if result.get("job_id") != job_id:
        raise ValueError("Runner result identifier mismatch")
    return result
