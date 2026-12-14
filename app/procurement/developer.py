"""Company-scoped NOVA Developer intake, analysis and approval API.

The free planner is deterministic and offline. It creates an implementation plan,
not arbitrary executable code. Sandbox generation remains declarative and company-scoped.
"""
import json
import os
import re
from datetime import datetime, timezone
from typing import Literal

import httpx

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import set_actor_context, get_db, set_tenant_context
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.developer_models import CompanyDevelopmentRequest, CompanyDevelopmentAudit
from app.procurement.developer_ecc import attach_engineering_workflow, build_ecc_context
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_permission, has_company_module_write_permission

router = APIRouter(prefix="/procurement", tags=["NOVA Developer"])

READ_ROLES = ("company_admin", "procurement_manager", "procurement_user")
REQUEST_ROLES = ("company_admin", "procurement_manager")
APPROVAL_ROLES = ("company_admin",)


class DevelopmentRequestCreate(BaseModel):
    request_text: str = Field(min_length=10, max_length=12000)
    language: str = Field(default="ar", pattern="^(ar|fr|en)$")


class DevelopmentDecision(BaseModel):
    note: str | None = Field(default=None, max_length=2000)



class DeveloperAIField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=80)
    type: Literal["text", "number", "date", "boolean", "select"]
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)


class DeveloperAIModule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    fields: list[DeveloperAIField] = Field(min_length=1, max_length=20)


class DeveloperAIPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=5, max_length=1200)
    domain: str = Field(min_length=2, max_length=80)
    modules: list[DeveloperAIModule] = Field(min_length=1, max_length=8)
    implementation_steps: list[str] = Field(min_length=1, max_length=8)
    security_controls: list[str] = Field(min_length=1, max_length=12)
    risks: list[str] = Field(default_factory=list, max_length=12)
    requires_owner_approval: bool


class DeveloperAIReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_status: Literal["pass", "needs_changes"]
    summary: str = Field(min_length=5, max_length=1200)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=12)
    test_cases: list[str] = Field(min_length=1, max_length=16)
    security_findings: list[str] = Field(default_factory=list, max_length=12)
    blocking_findings: list[str] = Field(default_factory=list, max_length=12)
    requires_owner_approval: bool


def _asi1_development_plan(request_text: str, language: str, existing_modules: list[str], role: str):
    """Request a structured, non-executable plan through the private ASI:One bridge."""
    bridge_base = os.getenv("NOVA_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_base.startswith("https://") or len(bridge_token) < 32:
        return None
    evidence = json.dumps({
        "existing_company_module_names": existing_modules[:100],
        "scope": "Names only. No company transaction, employee, financial, supplier or customer records were supplied.",
        "engineering_methodology": build_ecc_context(language, existing_modules, role),
    }, ensure_ascii=False)
    try:
        with httpx.Client(timeout=httpx.Timeout(78.0, connect=5.0)) as client:
            response = client.post(
                bridge_base + "/api/copilot/answer",
                json={
                    "question": request_text[:4000],
                    "evidence": evidence[:6000],
                    "language": language,
                    "role": role,
                    "task_type": "developer_plan",
                    "history": [],
                },
                headers={"Authorization": "Bearer " + bridge_token},
            )
            response.raise_for_status()
            result = response.json()
        answer = result.get("answer")
        if not (
            result.get("provider") == "ASI:One"
            and result.get("model") == "asi1"
            and result.get("status") == "completed"
            and isinstance(answer, str)
            and answer.strip()
        ):
            return None
        plan = DeveloperAIPlan.model_validate(json.loads(answer))
        if plan.requires_owner_approval is not True:
            return None
        for module in plan.modules:
            if len({field.key for field in module.fields}) != len(module.fields):
                return None
            if any(field.type != "select" and field.options for field in module.fields):
                return None
            for field in module.fields:
                if field.type == "select":
                    if (
                        not field.options
                        or len(set(field.options)) != len(field.options)
                        or any(not option.strip() or len(option) > 80 for option in field.options)
                    ):
                        return None
        return plan.model_dump()
    except (httpx.HTTPError, ValueError, TypeError, KeyError, ValidationError):
        return None


def _membership(db: Session, company_id: str, user: User):
    set_actor_context(db, user.id)
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(status_code=404, detail="Company not found")
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None or (membership.role not in READ_ROLES and not has_company_module_permission(membership, "developer")):
        raise HTTPException(status_code=403, detail="Active company membership is required")
    set_tenant_context(db, membership.company_id)
    return membership


def _out(item: CompanyDevelopmentRequest):
    return {
        "id": item.id,
        "company_id": item.company_id,
        "request_text": item.request_text,
        "language": item.language,
        "status": item.status,
        "proposed_plan": item.proposed_plan,
        "implementation_summary": item.implementation_summary,
        "test_report": item.test_report,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "approved_at": item.approved_at,
    }


def _asi1_development_review(request_text: str, language: str, plan: dict, role: str):
    """Run the ECC-inspired independent review role through the configured ASI:One bridge."""
    bridge_base = os.getenv("NOVA_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_base.startswith("https://") or len(bridge_token) < 32:
        return None
    methodology = build_ecc_context(language, [], role)
    evidence = json.dumps({
        "request": request_text[:4000],
        "proposed_plan": plan,
        "ecc_methodology": methodology,
        "review_policy": [
            "Act as an independent senior engineer, test engineer and security reviewer.",
            "Review only the supplied plan; do not invent repository inspection or test execution.",
            "Check company isolation, least privilege, input validation, data integrity and backward compatibility.",
            "Provide concrete acceptance criteria and test cases, including negative and cross-company tests.",
            "Never approve production publication; requires_owner_approval must be true.",
            "If a blocking risk remains, set review_status to needs_changes and explain it.",
            "Return only JSON matching the requested schema; no markdown fences.",
        ],
        "required_schema": {
            "review_status": "pass | needs_changes",
            "summary": "string",
            "acceptance_criteria": ["string"],
            "test_cases": ["string"],
            "security_findings": ["string"],
            "blocking_findings": ["string"],
            "requires_owner_approval": True,
        },
    }, ensure_ascii=False)
    try:
        with httpx.Client(timeout=httpx.Timeout(42.0, connect=5.0)) as client:
            response = client.post(
                bridge_base + "/api/copilot/answer",
                json={
                    "question": "Perform the independent ECC engineering and security review of this NOVA Developer plan.",
                    "evidence": evidence[:10000],
                    "language": language,
                    "role": role,
                    "task_type": "developer_ecc_review",
                    "history": [],
                },
                headers={"Authorization": "Bearer " + bridge_token},
            )
            response.raise_for_status()
            result = response.json()
        if not (
            result.get("provider") == "ASI:One"
            and result.get("model") == "asi1"
            and result.get("status") == "completed"
            and isinstance(result.get("answer"), str)
        ):
            return None
        review = DeveloperAIReview.model_validate(json.loads(result["answer"]))
        if review.requires_owner_approval is not True:
            return None
        if review.review_status == "pass" and review.blocking_findings:
            return None
        return {
            **review.model_dump(),
            "provider": "ASI:One",
            "model": "asi1",
            "role": "independent_ecc_engineering_review",
            "methodology": "nova-ecc-engineering-v1",
            "status": "reviewed_not_executed",
            "production_changed": False,
        }
    except (httpx.HTTPError, ValueError, TypeError, KeyError, ValidationError):
        return None


def _offline_development_plan(request_text: str, language: str, existing_modules: list[str]):
    """Build a transparent, zero-cost plan from supported business-intent patterns."""
    text_value = (request_text or "").casefold()
    patterns = {
        "human_resources": r"hr|human resources|employee|employees|موارد بشرية|الموظف|الموظفين|إجاز|راتب|رواتب|توظيف|عقد|عقود|بصمة|rh|ressources humaines|employé|congé|paie|recrutement|contrat",
        "production": r"production|manufactur|work.?order|shop.?floor|fabrication|atelier|تصنيع|إنتاج|الإنتاج|أمر إنتاج|أوامر الإنتاج|production order|ordre de fabrication",
        "quality": r"quality|inspection|non.?conform|capa|quality.?control|contrôle qualité|qualité|inspection qualité|جودة|فحص الجودة|فحوصات الجودة|عدم المطابقة|إجراء تصحيحي",
        "customer_service": r"customer.?service|customer.?support|support.?ticket|service.?desk|service client|assistance client|réclamation|complaint|ticket client|خدمة العملاء|خدمة الزبائن|دعم العملاء|شكوى|شكاوى|تذكرة دعم",
        "project_management": r"project|projects|مشروع|مشاريع|projet|budget|ميزانية|تكاليف|cost|task|مهام|weekly report|تقرير أسبوعي",
        "inventory": r"warehouse|inventory|stock|مخزن|مخازن|مخزون|مستودع|entrepôt",
        "finance": r"accounting|finance|invoice|budget|حسابات|مالية|فاتورة|فواتير|ميزانية",
        "sales": r"sales|vente|commercial pipeline|sales pipeline|opportunit|مبيعات|فرص البيع|مسار المبيعات|صفقات البيع|عروض أسعار العملاء",
    }
    matches = [key for key, pattern in patterns.items() if re.search(pattern, text_value, re.I)]
    domain = matches[0] if matches else "custom_business_workflow"
    suggested = {
        "human_resources": ["Employee Directory", "Leave & Approvals", "Attendance", "Payroll", "Recruitment", "Employee Contracts"],
        "production": ["Production Orders", "Production Operations", "Material Consumption"],
        "quality": ["Quality Inspections", "Nonconformance Register", "Corrective and Preventive Actions"],
        "customer_service": ["Customer Service Tickets", "Customer Interactions", "Service Level Tracking"],
        "project_management": ["Project Portfolio", "Project Tasks", "Project Cost Entries", "Project Resources", "Weekly Project Reports"],
        "inventory": ["Item Catalog", "Stock Movements", "Warehouses", "Reorder Alerts"],
        "finance": ["Accounts Register", "Invoices", "Payment Tracking", "Financial Reports"],
        "sales": ["Sales Pipeline", "Sales Activities", "Sales Reports"],
        "custom_business_workflow": ["Custom Register", "Workflow & Approvals", "Reports"],
    }[domain]
    existing_lower = {name.casefold(): name for name in existing_modules}
    reuse, create = [], []
    for name in suggested:
        existing = existing_lower.get(name.casefold())
        (reuse if existing else create).append(existing or name)

    if language == "ar":
        labels = {
            "human_resources": "الموارد البشرية", "production": "الإنتاج والتصنيع",
            "quality": "إدارة الجودة", "customer_service": "خدمة العملاء",
            "project_management": "إدارة المشاريع", "inventory": "المخزون والمستودعات",
            "finance": "المالية والحسابات", "sales": "المبيعات والعملاء",
            "custom_business_workflow": "سير عمل مخصص",
        }
        steps = ["فحص الأقسام والبيانات الحالية وتحديد ما يمكن إعادة استخدامه",
                 "تصميم الوحدات والحقول والعلاقات والصلاحيات",
                 "إنشاء نسخة تجريبية مع واجهات وسجلات قابلة للتحرير",
                 "اختبار التحقق من البيانات وعزل الشركة وسير الموافقات",
                 "عرض نتائج الاختبار والنسخة التجريبية على مالك الشركة",
                 "النشر داخل الشركة بعد موافقة منفصلة من المالك"]
    elif language == "fr":
        labels = {
            "human_resources": "Ressources humaines", "production": "Production et fabrication",
            "quality": "Gestion de la qualité", "customer_service": "Service client",
            "project_management": "Gestion de projets", "inventory": "Stocks et entrepôts",
            "finance": "Finance et comptabilité", "sales": "Ventes et clients",
            "custom_business_workflow": "Flux métier personnalisé",
        }
        steps = ["Examiner les modules et données existants", "Concevoir les modules, champs, relations et permissions",
                 "Créer une version de test modifiable", "Tester la validation, l'isolation et les approbations",
                 "Présenter les résultats au propriétaire", "Publier dans cette entreprise après approbation distincte"]
    else:
        labels = {
            "human_resources": "Human resources", "production": "Production and manufacturing",
            "quality": "Quality management", "customer_service": "Customer service",
            "project_management": "Project management", "inventory": "Inventory and warehousing",
            "finance": "Finance and accounting", "sales": "Sales and customers",
            "custom_business_workflow": "Custom business workflow",
        }
        steps = ["Inspect existing modules and data for reuse", "Design modules, fields, relationships and permissions",
                 "Create an editable sandbox version", "Test validation, tenant isolation and approval workflows",
                 "Present test results and preview to the company owner", "Deploy inside this company after separate owner approval"]

    return {
        "engine": "nova_offline_planner_v1",
        "mode": "deterministic_free_planner",
        "model_used": None,
        "notice": "This is a rule-based planning pass, not an LLM-generated implementation. No paid API is called.",
        "domain": domain,
        "domain_label": labels[domain],
        "scope": "company_only",
        "suggested_modules": suggested,
        "reuse_existing_modules": reuse,
        "modules_to_create": create,
        "implementation_steps": steps,
        "quality_gates": ["company_id enforced on every read/write", "NOVA Core is read-only and excluded",
                          "no arbitrary code execution", "automated tests must pass",
                          "owner approval required before production deployment"],
        "requires_owner_approval_before_deploy": True,
        "production_changed": False,
    }


@router.get("/companies/{company_id}/developer/requests")
def list_development_requests(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user)
    rows = db.scalars(
        select(CompanyDevelopmentRequest)
        .where(CompanyDevelopmentRequest.company_id == company_id)
        .order_by(CompanyDevelopmentRequest.created_at.desc())
        .limit(100)
    ).all()
    return [_out(row) for row in rows]


@router.post("/companies/{company_id}/developer/requests", status_code=201)
def create_development_request(company_id: str, payload: DevelopmentRequestCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = _membership(db, company_id, user)
    if membership.role not in REQUEST_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(status_code=403, detail="Only the company owner/admin or procurement manager can submit development requests")
    item = CompanyDevelopmentRequest(
        company_id=company_id,
        created_by=user.id,
        request_text=payload.request_text.strip(),
        language=payload.language,
        status="submitted",
    )
    db.add(item)
    db.flush()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=item.id,
        actor_id=user.id,
        action="request_submitted",
        details={"status": "submitted"},
    ))
    db.commit()
    db.refresh(item)
    return _out(item)


@router.post("/companies/{company_id}/developer/requests/{request_id}/analyze")
def analyze_development_request(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = _membership(db, company_id, user)
    if membership.role not in REQUEST_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(status_code=403, detail="Only company admins and procurement managers can analyze development requests")
    item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Development request not found")
    from app.procurement.developer_extensions import CompanyCustomModule, _request_module_blueprint
    names = db.scalars(select(CompanyCustomModule.name).where(
        CompanyCustomModule.company_id == company_id,
        CompanyCustomModule.is_active.is_(True),
    )).all()
    plan = _offline_development_plan(item.request_text, item.language, list(names))
    ai_plan = _asi1_development_plan(item.request_text, item.language, list(names), membership.role)
    blueprint = _request_module_blueprint(item)
    existing_names = {name.casefold() for name in names}
    blueprint_names = [blueprint["module_name"]] + [row["name"] for row in blueprint.get("related_modules", [])]
    if ai_plan:
        proposed_names = [module["name"] for module in ai_plan["modules"]]
        plan.update({
            "engine": "asi1_developer_planner_v1",
            "mode": "asi1_structured_plan",
            "provider": "ASI:One",
            "model_used": "asi1",
            "summary": ai_plan["summary"],
            "domain": ai_plan["domain"],
            "domain_label": ai_plan["domain"].replace("_", " ").title(),
            "suggested_modules": proposed_names,
            "implementation_steps": ai_plan["implementation_steps"],
            "quality_gates": list(dict.fromkeys(plan["quality_gates"] + ai_plan["security_controls"])),
            "risks": ai_plan["risks"],
            "ai_plan": ai_plan,
            "notice": "Structured development plan generated by ASI:One. Only allowlisted declarative fields can be built, and the owner must approve before sandbox creation.",
            "sandbox_generator_notice": "The approved ASI:One schema will be revalidated and materialized as declarative company-only sandbox modules; no source code is executed.",
        })
        blueprint = {
            "generator": "asi1_structured_declarative_v1",
            "module_name": ai_plan["modules"][0]["name"] if ai_plan["modules"] else "Company Extension",
            "fields": ai_plan["modules"][0]["fields"] if ai_plan["modules"] else [],
            "related_modules": [
                {"name": module["name"], "description": module["description"], "fields": module["fields"]}
                for module in ai_plan["modules"][1:]
            ],
            "scope": "company_only",
            "arbitrary_code_execution": False,
        }
        blueprint_names.extend(proposed_names)
    else:
        plan["provider_status"] = "asi1_unavailable_or_invalid_plan_using_local_fallback"
    if ai_plan:
        review = _asi1_development_review(item.request_text, item.language, ai_plan, membership.role)
        if review:
            plan["engineering_review"] = review
            plan["engineering_review_status"] = review["review_status"]
        else:
            plan["engineering_review"] = {
                "status": "not_completed",
                "provider": "ASI:One",
                "role": "independent_ecc_engineering_review",
                "reason": "Reviewer unavailable or response failed strict schema validation; manual review remains required.",
                "production_changed": False,
            }
            plan["engineering_review_status"] = "not_completed"
    else:
        plan["engineering_review"] = {
            "status": "not_run",
            "reason": "ASI:One planner was unavailable; deterministic local planning was used.",
            "production_changed": False,
        }
        plan["engineering_review_status"] = "not_run"
    plan = attach_engineering_workflow(plan)
    plan["blueprint_preview"] = blueprint
    plan["existing_name_conflicts"] = sorted({name for name in blueprint_names if name.casefold() in existing_names})
    plan["preview_only"] = True
    plan["production_changed"] = False
    plan["requires_owner_approval_before_deploy"] = True
    item.proposed_plan = {
        **(item.proposed_plan or {}),
        "analysis": plan,
        "blueprint_preview": blueprint,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
    }
    item.updated_at = datetime.now(timezone.utc)
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=item.id,
        actor_id=user.id,
        action="development_analyzed",
        details={"engine": plan["engine"], "domain": plan["domain"], "provider": plan.get("provider", "local"), "scope": "company_only"},
    ))
    db.commit()
    return plan


@router.post("/companies/{company_id}/developer/requests/{request_id}/approve")
def approve_development_request(company_id: str, request_id: str, payload: DevelopmentDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = _membership(db, company_id, user)
    if membership.role not in APPROVAL_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(status_code=403, detail="Only the company owner/admin can approve development work")
    item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Development request not found")
    if item.status not in ("submitted", "changes_requested"):
        raise HTTPException(status_code=409, detail="This request is not awaiting approval")
    item.status = "approved_for_sandbox"
    item.approved_by = user.id
    item.approved_at = datetime.now(timezone.utc)
    item.updated_at = datetime.now(timezone.utc)
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=item.id,
        actor_id=user.id,
        action="approved_for_sandbox",
        details={"note": payload.note or "", "scope": "company_only"},
    ))
    db.commit()
    db.refresh(item)
    return _out(item)


@router.post("/companies/{company_id}/developer/requests/{request_id}/reject")
def reject_development_request(company_id: str, request_id: str, payload: DevelopmentDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = _membership(db, company_id, user)
    if membership.role not in APPROVAL_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(status_code=403, detail="Only the company owner/admin can reject development work")
    item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Development request not found")
    if item.status not in ("submitted", "changes_requested"):
        raise HTTPException(status_code=409, detail="This request is not awaiting a decision")
    item.status = "rejected"
    item.updated_at = datetime.now(timezone.utc)
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=item.id,
        actor_id=user.id,
        action="rejected",
        details={"note": payload.note or ""},
    ))
    db.commit()
    db.refresh(item)
    return _out(item)


router.dependencies.append(Depends(require_company_module_access("developer")))
