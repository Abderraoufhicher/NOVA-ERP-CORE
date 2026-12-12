"""Local file-queue bridge between NOVA API and the offline developer runner.

Governance (batch 4, H11): arbitrary-Python execution on the shared runner is
a platform capability, not a per-company default.

- Platform gate: submissions require DEVELOPER_RUNNER_ENABLED=true in the
  server environment; disabled by default (503).
- Per-company quotas: DEVELOPER_RUNNER_DAILY_LIMIT executions per company
  per UTC day (default 50) and DEVELOPER_RUNNER_MAX_CONCURRENT queued jobs
  per company (default 2); excess submissions get 429.

Quota counting uses the queue filesystem because the API layer does not pass
its DB session to this module: pending inbox jobs = concurrent, and small
API-written receipt files under receipts/ (one per accepted submission,
pruned after 2 days) = daily. Receipts are used instead of worker outbox
results, whose format is owned by the external runner and may not carry
company_id. The authoritative audit trail remains CompanyDevelopmentAudit
(isolated_source_test_queued rows); moving daily counting to that table in
the API layer would remove the filesystem dependency. Counting is
check-then-write, so simultaneous submissions can race slightly past a
limit; the global queue cap still bounds load.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import HTTPException

QUEUE_ROOT = Path(os.getenv("NOVA_DEVELOPER_RUNNER_QUEUE", "/developer-jobs"))
MAX_FILES = 20
MAX_BYTES = 256 * 1024
MAX_PENDING_GLOBAL = 50


def runner_enabled() -> bool:
    """Platform opt-in for arbitrary-code execution; fail closed."""
    return os.getenv("DEVELOPER_RUNNER_ENABLED", "").strip().casefold() in (
        "1", "true", "yes", "on",
    )


def _env_limit(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, "").strip()))
    except ValueError:
        return default


def daily_limit() -> int:
    return _env_limit("DEVELOPER_RUNNER_DAILY_LIMIT", 50)


def max_concurrent() -> int:
    return _env_limit("DEVELOPER_RUNNER_MAX_CONCURRENT", 2)


def source_bundle_hash(files: dict[str, str]) -> str:
    """Stable SHA-256 over the validated bundle, for audit correlation."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(files[name].encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def _company_job_files(directory: Path, company_id: str) -> list[Path]:
    """Job/result files in *directory* belonging to *company_id*.

    Unreadable or foreign files are ignored for per-company counting (the
    global pending cap still counts every inbox file).
    """
    matches = []
    if not directory.is_dir():
        return matches
    for path in directory.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("company_id") == company_id:
            matches.append(path)
    return matches


def _enforce_governance(company_id: str) -> None:
    if not runner_enabled():
        raise HTTPException(
            status_code=503,
            detail=(
                "The developer source-test runner is disabled on this "
                "platform. A platform operator must set "
                "DEVELOPER_RUNNER_ENABLED=true to enable code execution."
            ),
        )
    pending = _company_job_files(QUEUE_ROOT / "inbox", company_id)
    if len(pending) >= max_concurrent():
        raise HTTPException(
            status_code=429,
            detail=(
                "This company already has the maximum number of queued "
                "source-test jobs; wait for one to finish before submitting."
            ),
        )
    today = datetime.now(timezone.utc).date()
    todays = [
        path for path in _company_job_files(QUEUE_ROOT / "receipts", company_id)
        if datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date() == today
    ]
    if len(todays) >= daily_limit():
        raise HTTPException(
            status_code=429,
            detail=(
                "This company has reached its daily source-test execution "
                "limit; try again tomorrow (UTC)."
            ),
        )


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


def _write_receipt(payload: dict) -> None:
    """Record an accepted submission for daily-quota counting/audit.

    Written before the job file; a submission that then fails to enqueue
    still counts against the daily limit (conservative). Receipts older
    than 2 days are pruned best-effort.
    """
    receipts = QUEUE_ROOT / "receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - 2 * 24 * 3600
    for stale in receipts.glob("*.json"):
        try:
            if stale.stat().st_mtime < cutoff:
                stale.unlink()
        except OSError:
            pass
    receipt = {key: payload[key] for key in (
        "job_id", "company_id", "request_id", "submitted_by",
        "submitted_at", "source_sha256", "file_count",
    )}
    (receipts / f"{payload['job_id']}.json").write_text(
        json.dumps(receipt, ensure_ascii=False), encoding="utf-8"
    )


def enqueue_source_test(company_id: str, request_id: str, user_id: int, files: dict[str, str]) -> str:
    # Platform gate + per-company quotas first: no queue probing or source
    # validation work for tenants while execution is disabled/exhausted.
    _enforce_governance(company_id)
    if not runner_available():
        raise RuntimeError("The customer-hosted isolated runner is not online")
    clean = validate_source_bundle(files)
    inbox = QUEUE_ROOT / "inbox"
    if not inbox.is_dir():
        raise RuntimeError("The isolated runner queue is not mounted")
    pending = list(inbox.glob("*.json"))
    if len(pending) >= MAX_PENDING_GLOBAL:
        raise RuntimeError("The isolated runner queue is full")
    job_id = uuid4().hex
    payload = {
        "job_id": job_id,
        "company_id": company_id,
        "request_id": request_id,
        "submitted_by": user_id,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "source_sha256": source_bundle_hash(clean),
        "file_count": len(clean),
        "files": clean,
    }
    _write_receipt(payload)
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
