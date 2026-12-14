"""Company-owner-gated API for submitting source drafts to the offline runner."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.developer_models import CompanyDevelopmentRequest, CompanyDevelopmentAudit
from app.procurement.developer_extensions import ADMIN_ROLES, membership, now
from app.procurement.developer_runner_queue import (
    enqueue_source_test, read_source_test_result, validate_source_bundle,
)
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_write_permission

router = APIRouter(prefix="/procurement", tags=["NOVA Developer Isolated Runner"])


class SourceTestSubmission(BaseModel):
    files: dict[str, str] = Field(min_length=1, max_length=20)


def _approved_request(db: Session, company_id: str, request_id: str):
    item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(404, "Development request not found")
    if item.status != "approved_for_sandbox":
        raise HTTPException(409, "The company owner must approve this request for sandbox work first")
    return item


@router.post("/companies/{company_id}/developer/requests/{request_id}/run-source-tests", status_code=202)
def run_source_tests(
    company_id: str,
    request_id: str,
    payload: SourceTestSubmission,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Queue a bounded Python draft for isolated testing; this never publishes code."""
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Only the company owner/admin can submit source test jobs")
    request_item = _approved_request(db, company_id, request_id)
    try:
        files = validate_source_bundle(payload.files)
        job_id = enqueue_source_test(company_id, request_id, user.id, files)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    plan = dict(request_item.proposed_plan or {})
    plan["isolated_source_test"] = {
        "job_id": job_id, "status": "queued", "file_count": len(files),
        "source_execution": True, "production_changed": False,
        "submitted_at": now().isoformat(),
    }
    request_item.proposed_plan = plan
    request_item.updated_at = now()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id, request_id=request_item.id, actor_id=user.id,
        action="isolated_source_test_queued",
        details={"job_id": job_id, "file_count": len(files), "scope": "company_only"},
    ))
    db.commit()
    return {
        "job_id": job_id, "status": "queued",
        "message": "Source draft queued for isolated tests. No production files were changed.",
        "production_changed": False,
    }


@router.get("/companies/{company_id}/developer/requests/{request_id}/source-test-result")
def get_source_test_result(
    company_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company owner/admin can read source test results")
    request_item = _approved_request(db, company_id, request_id)
    job = (request_item.proposed_plan or {}).get("isolated_source_test") or {}
    job_id = job.get("job_id")
    if not job_id:
        raise HTTPException(404, "No isolated source test has been submitted")
    try:
        result = read_source_test_result(job_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    if result is None:
        return {"job_id": job_id, "status": "queued", "completed": False}
    safe_result = {
        key: result.get(key) for key in (
            "job_id", "status", "phase", "exit_code", "stdout", "stderr",
            "duration_ms", "completed_at", "error",
        ) if key in result
    }
    plan = dict(request_item.proposed_plan or {})
    plan["isolated_source_test"] = {
        **job, "status": safe_result.get("status", "unknown"),
        "completed_at": safe_result.get("completed_at"),
        "result_summary": {
            "phase": safe_result.get("phase"),
            "exit_code": safe_result.get("exit_code"),
            "duration_ms": safe_result.get("duration_ms"),
        },
    }
    request_item.proposed_plan = plan
    request_item.updated_at = now()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id, request_id=request_item.id, actor_id=user.id,
        action="isolated_source_test_completed",
        details={"job_id": job_id, "status": safe_result.get("status")},
    ))
    db.commit()
    return {"completed": True, "production_changed": False, **safe_result}


router.dependencies.append(Depends(require_company_module_access("developer")))
