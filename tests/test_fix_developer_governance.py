"""Batch-4 developer-runner governance (H11): platform gate, quotas, SoD."""
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import User
from app.procurement import developer as developer_module
from app.procurement import developer_runner_queue as queue
from app.procurement.developer_models import CompanyDevelopmentRequest
from app.procurement.models import Company, CompanyMembership

FILES = {"src/main.py": "answer = 42"}


@pytest.fixture
def queue_root(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "QUEUE_ROOT", tmp_path)
    (tmp_path / "inbox").mkdir()
    (tmp_path / "outbox").mkdir()
    (tmp_path / "worker.heartbeat").write_text("online")
    monkeypatch.delenv("DEVELOPER_RUNNER_ENABLED", raising=False)
    monkeypatch.delenv("DEVELOPER_RUNNER_DAILY_LIMIT", raising=False)
    monkeypatch.delenv("DEVELOPER_RUNNER_MAX_CONCURRENT", raising=False)
    return tmp_path


def test_runner_disabled_by_default_503(queue_root):
    with pytest.raises(HTTPException) as error:
        queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    assert error.value.status_code == 503
    assert "DEVELOPER_RUNNER_ENABLED" in error.value.detail
    assert list((queue_root / "inbox").glob("*.json")) == []


def test_runner_enabled_enqueues_with_audit_fields(queue_root, monkeypatch):
    monkeypatch.setenv("DEVELOPER_RUNNER_ENABLED", "true")
    job_id = queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    payload = json.loads((queue_root / "inbox" / f"{job_id}.json").read_text())
    assert payload["company_id"] == "company-a"
    assert payload["submitted_by"] == 17
    assert payload["submitted_at"]
    assert payload["source_sha256"] == queue.source_bundle_hash(FILES)
    receipt = json.loads((queue_root / "receipts" / f"{job_id}.json").read_text())
    assert receipt["source_sha256"] == payload["source_sha256"]
    assert "files" not in receipt


def test_concurrent_quota_per_company_429(queue_root, monkeypatch):
    monkeypatch.setenv("DEVELOPER_RUNNER_ENABLED", "true")
    queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    with pytest.raises(HTTPException) as error:
        queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    assert error.value.status_code == 429
    # Another company is unaffected by company-a's pending jobs.
    queue.enqueue_source_test("company-b", "request-b", 18, FILES)


def test_daily_quota_per_company_429(queue_root, monkeypatch):
    monkeypatch.setenv("DEVELOPER_RUNNER_ENABLED", "true")
    monkeypatch.setenv("DEVELOPER_RUNNER_DAILY_LIMIT", "2")
    monkeypatch.setenv("DEVELOPER_RUNNER_MAX_CONCURRENT", "10")
    queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    with pytest.raises(HTTPException) as error:
        queue.enqueue_source_test("company-a", "request-a", 17, FILES)
    assert error.value.status_code == 429
    assert "daily" in error.value.detail
    queue.enqueue_source_test("company-b", "request-b", 18, FILES)


def _sod_db(second_admin: bool):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    db = Session(engine)
    author = User(email="author@example.com", email_verified=True,
                  full_name="Author", hashed_password="x", role="client")
    other = User(email="other@example.com", email_verified=True,
                 full_name="Other", hashed_password="x", role="client")
    company = Company(name="Company A")
    db.add_all([author, other, company])
    db.flush()
    db.add(CompanyMembership(company_id=company.id, user_id=author.id,
                             role="company_admin", is_active=True))
    if second_admin:
        db.add(CompanyMembership(company_id=company.id, user_id=other.id,
                                 role="company_admin", is_active=True))
    request = CompanyDevelopmentRequest(
        company_id=company.id, created_by=author.id,
        request_text="Build a feature", language="en", status="submitted",
    )
    db.add(request)
    db.commit()
    return db, company, author, other, request


def _approve(db, company, request, user):
    return developer_module.approve_development_request(
        company.id, request.id,
        developer_module.DevelopmentDecision(note="ok"), db, user,
    )


def test_author_cannot_approve_own_request_with_second_admin():
    db, company, author, other, request = _sod_db(second_admin=True)
    with pytest.raises(HTTPException) as error:
        _approve(db, company, request, author)
    assert error.value.status_code == 403
    # The other admin can approve.
    result = _approve(db, company, request, other)
    assert result["status"] == "approved_for_sandbox"


def test_sole_admin_waiver_allows_self_approval():
    db, company, author, other, request = _sod_db(second_admin=False)
    result = _approve(db, company, request, author)
    assert result["status"] == "approved_for_sandbox"
