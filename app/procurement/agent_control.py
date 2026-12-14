"""Company-scoped NOVA procurement workflow control and reporting API.

The six cards represent workflow roles in NOVA, not independent agent processes.
Operating instructions are persisted as company-scoped guidance; they are not
claimed to be active in workflow execution until an execution adapter consumes them.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import set_actor_context, get_db, set_tenant_context
from app.models import AgentEvent, User
from app.procurement.models import (
    AgentInstructionProfile,
    Company,
    CompanyMembership,
    ProcurementRFQ,
    PurchaseRequest,
    RFQAgentRun,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
)
from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
from app.security import get_current_user
from app.procurement.router import has_company_module_permission, has_company_module_write_permission
from app.procurement.router import require_company_module_access

router = APIRouter(prefix="/procurement", tags=["Agent Control"])

WRITE_ROLES = ("company_admin", "procurement_manager")
READ_ROLES = ("company_admin", "procurement_manager", "procurement_user")
AGENTS = {
    "procurement_manager": "Procurement Manager Agent",
    "quotation_analysis": "Quotation Analysis Agent",
    "negotiation": "Negotiation Agent",
    "purchase_orders": "Purchase Orders Agent",
    "supplier_follow_up": "Supplier Follow-up Agent",
    "inventory_demand_forecasting": "Inventory & Demand Forecasting Agent",
}
SOURCE_AGENT_ALIASES = {
    "procurement_manager": "procurement_manager",
    "quotation_analysis": "quotation_analysis",
    "negotiation": "negotiation",
    "purchase_orders": "purchase_orders",
    "purchase_order": "purchase_orders",
    "supplier_follow_up": "supplier_follow_up",
    "supplier_followup": "supplier_follow_up",
    "inventory_demand_forecasting": "inventory_demand_forecasting",
    "inventory_forecast": "inventory_demand_forecasting",
}


class AgentInstructionUpdate(BaseModel):
    instructions: str = Field(min_length=1, max_length=12000)


def _membership(db: Session, company_id: str, user: User, write: bool = False):
    set_actor_context(db, user.id)
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(status_code=404, detail="Company not found")
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None or (membership.role not in READ_ROLES and not has_company_module_permission(membership, "agents")):
        raise HTTPException(status_code=403, detail="Active procurement company membership is required")
    if write and membership.role not in WRITE_ROLES and not has_company_module_write_permission(db, company_id, "agents"):
        raise HTTPException(status_code=403, detail="Only company admins and procurement managers can change agent instructions")
    # Bind this request Session to the company only after its active membership
    # and role have been verified; never trust the path parameter by itself.
    set_tenant_context(db, membership.company_id)
    return membership


def _event_out(event: AgentEvent):
    payload = event.payload if isinstance(event.payload, dict) else {}
    return {
        "id": event.id,
        "event_type": event.event_type,
        "request_id": event.request_id,
        "rfq_id": event.rfq_id,
        "source_agent": event.source_agent,
        "payload": payload,
        "created_at": event.created_at,
    }


def _timestamp(value: datetime | None) -> float:
    """Compare SQLite naive and PostgreSQL aware timestamps consistently."""
    if value is None:
        return 0.0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def _event_status(event: AgentEvent) -> str:
    payload = event.payload if isinstance(event.payload, dict) else {}
    return str(
        payload.get("status")
        or payload.get("activation")
        or payload.get("phase")
        or event.event_type
        or "reported"
    )


def _event_detail(event: AgentEvent) -> str:
    payload = event.payload if isinstance(event.payload, dict) else {}
    for field in ("summary", "result_summary", "detail", "message", "explanation"):
        value = payload.get(field)
        if value:
            return str(value)
    # Preserve useful payload information when the event has no prose summary.
    return json.dumps(payload, ensure_ascii=False, default=str) if payload else event.event_type


@router.get("/companies/{company_id}/agent-control")
def get_agent_control(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership = _membership(db, company_id, user)
    instructions = {
        item.agent_key: item.instructions
        for item in db.scalars(select(AgentInstructionProfile).where(
            AgentInstructionProfile.company_id == company_id
        )).all()
    }
    events = list(db.scalars(select(AgentEvent).where(
        AgentEvent.company_id == company_id
    ).order_by(AgentEvent.created_at.desc(), AgentEvent.id.desc()).limit(250)).all())

    # Event names are not uniform: specialist workflows emit event types such as
    # quotation_analysis and request_status, not only agent_status. Match by the
    # source role and use the newest event of ANY type for each workflow card.
    latest_events = {}
    for event in events:
        key = SOURCE_AGENT_ALIASES.get(event.source_agent)
        if key and key not in latest_events:
            latest_events[key] = event

    # RFQ-native executions remain a second source of status. The newer of the
    # event log and RFQ run wins; old activation events must not mask later runs.
    workflow_runs = db.execute(
        select(RFQAgentRun, ProcurementRFQ.rfq_number)
        .join(ProcurementRFQ, ProcurementRFQ.id == RFQAgentRun.rfq_id)
        .where(ProcurementRFQ.company_id == company_id)
        .order_by(RFQAgentRun.updated_at.desc())
    ).all()
    latest_runs = {}
    for run, rfq_number in workflow_runs:
        if run.agent_key in AGENTS and run.agent_key not in latest_runs:
            latest_runs[run.agent_key] = {
                "status": run.status,
                "detail": run.result_summary or "",
                "updated_at": run.updated_at,
                "rfq_number": rfq_number,
            }

    rfq_numbers = {
        rfq_id: rfq_number
        for rfq_id, rfq_number in db.execute(
            select(ProcurementRFQ.id, ProcurementRFQ.rfq_number).where(
                ProcurementRFQ.company_id == company_id
            )
        ).all()
    }

    workflow_areas = {
        "procurement_manager": "Purchase requests and RFQ orchestration",
        "quotation_analysis": "Supplier quotation records and comparison workflow",
        "negotiation": "Commercial review and negotiation workflow",
        "purchase_orders": "Purchase-order lifecycle",
        "supplier_follow_up": "Supplier communications and RFQ follow-up",
        "inventory_demand_forecasting": "Inventory and demand data",
    }
    agents = []
    for key, label in AGENTS.items():
        event = latest_events.get(key)
        run = latest_runs.get(key)
        event_is_newer = event is not None and (
            run is None or _timestamp(event.created_at) >= _timestamp(run["updated_at"])
        )
        if event_is_newer:
            status_value = _event_status(event)
            detail = _event_detail(event)
            last_seen_at = event.created_at
            last_rfq_number = rfq_numbers.get(event.rfq_id) if event.rfq_id else None
            if not last_rfq_number and run:
                last_rfq_number = run["rfq_number"]
            last_event_type = event.event_type
            last_request_id = event.request_id
        elif run:
            status_value = run["status"] or "reported"
            detail = run["detail"] or "RFQ workflow execution recorded."
            last_seen_at = run["updated_at"]
            last_rfq_number = run["rfq_number"]
            last_event_type = None
            last_request_id = None
        else:
            status_value = "not_run"
            detail = "No execution record is available for this role yet."
            last_seen_at = None
            last_rfq_number = None
            last_event_type = None
            last_request_id = None

        agents.append({
            "agent_key": key,
            "name": label,
            "status": status_value,
            "status_detail": detail,
            "last_seen_at": last_seen_at,
            "last_rfq_number": last_rfq_number,
            "last_event_type": last_event_type,
            "last_request_id": last_request_id,
            "workflow_area": workflow_areas[key],
            "execution_mode": "native_procurement_workflow",
            "is_independent_agent_process": False,
            "instructions": instructions.get(key, ""),
        })

    return {
        "company_id": company_id,
        "agents": agents,
        "recent_events": [_event_out(event) for event in events[:40]],
        "can_manage": membership.role in WRITE_ROLES or has_company_module_write_permission(db, company_id, "agents"),
        "runtime": {
            "configured": True,
            "status": "native_workflows",
            "message": "This center controls six logical procurement roles through NOVA's existing workflows and the shared command orchestrator; it does not create duplicate agent processes.",
        },
        "instructions_sync": "applied_to_ai_command_planning",
    }


@router.get("/companies/{company_id}/agent-reports")
def get_agent_reports(
    company_id: str,
    limit: int = 200,
    agent_key: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return company-scoped, agent-filterable reports with canonical procurement references."""
    _membership(db, company_id, user)
    limit = max(1, min(limit, 500))
    query = select(AgentEvent).where(AgentEvent.company_id == company_id)
    if agent_key:
        if agent_key not in AGENTS:
            raise HTTPException(status_code=422, detail="Unknown procurement agent filter")
        aliases = [source for source, key in SOURCE_AGENT_ALIASES.items() if key == agent_key]
        query = query.where(AgentEvent.source_agent.in_(aliases))
    events = db.scalars(query.order_by(AgentEvent.created_at.desc(), AgentEvent.id.desc()).limit(limit)).all()

    output = []
    for event in events:
        item = _event_out(event)
        payload = event.payload if isinstance(event.payload, dict) else {}
        input_data = payload.get("agent_input") if isinstance(payload.get("agent_input"), dict) else {}
        result_data = payload.get("agent_result") if isinstance(payload.get("agent_result"), dict) else {}
        purchase_request_reference = (
            payload.get("purchase_request_number") or payload.get("pr_number")
            or input_data.get("purchase_request_number") or input_data.get("pr_number")
            or input_data.get("purchase_request_id") or input_data.get("request_number")
        )
        request = None
        if event.request_id or purchase_request_reference:
            request = db.scalar(select(PurchaseRequest).where(
                PurchaseRequest.company_id == company_id,
                or_(
                    PurchaseRequest.id == str(event.request_id),
                    PurchaseRequest.id == str(purchase_request_reference or ""),
                    PurchaseRequest.request_number == str(event.request_id),
                    PurchaseRequest.request_number == str(purchase_request_reference or ""),
                ),
            ))
        rfq = None
        rfq_reference = event.rfq_id or input_data.get("rfq_id") or payload.get("rfq_id")
        if rfq_reference:
            rfq = db.scalar(select(ProcurementRFQ).where(
                ProcurementRFQ.id == str(rfq_reference),
                ProcurementRFQ.company_id == company_id,
            ))
        if rfq is None and request is not None:
            rfq = db.scalar(select(ProcurementRFQ).where(
                ProcurementRFQ.company_id == company_id,
                ProcurementRFQ.purchase_request_id == request.id,
            ).order_by(ProcurementRFQ.created_at.desc()))
        if request is None and rfq is not None:
            request = db.scalar(select(PurchaseRequest).where(
                PurchaseRequest.id == rfq.purchase_request_id,
                PurchaseRequest.company_id == company_id,
            ))

        po_rows = []
        supplier_names = set()
        if rfq is not None:
            po_rows = db.execute(select(
                PurchaseOrder.po_number,
                PurchaseOrder.supplier_name_snapshot,
            ).where(
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.rfq_id == rfq.id,
            ).order_by(PurchaseOrder.created_at.desc())).all()
            supplier_names.update(
                row[0] for row in db.execute(
                    select(ProcurementSupplier.name)
                    .join(ProcurementRFQSupplier, ProcurementRFQSupplier.supplier_id == ProcurementSupplier.id)
                    .where(
                        ProcurementRFQSupplier.rfq_id == rfq.id,
                        ProcurementSupplier.company_id == company_id,
                    )
                ).all() if row[0]
            )
            supplier_names.update(row[1] for row in po_rows if row[1])

        for key in ("supplier_name", "recommended_supplier", "selected_supplier"):
            value = payload.get(key) or input_data.get(key) or result_data.get(key)
            if isinstance(value, str) and value.strip():
                supplier_names.add(value.strip())
        for key in ("supplier_names", "suppliers"):
            value = payload.get(key) or input_data.get(key) or result_data.get(key)
            if isinstance(value, list):
                supplier_names.update(str(name).strip() for name in value if str(name).strip())

        item["references"] = {
            "purchase_request_number": request.request_number if request else (
                purchase_request_reference or None
            ),
            "purchase_order_numbers": list(dict.fromkeys(
                [row[0] for row in po_rows if row[0]]
                + ([payload.get("purchase_order_number") or payload.get("po_number")] if (payload.get("purchase_order_number") or payload.get("po_number")) else [])
            )),
            "rfq_number": rfq.rfq_number if rfq else payload.get("rfq_number"),
            "suppliers": sorted(supplier_names, key=str.casefold),
            "reference_missing": not bool(request or rfq or purchase_request_reference),
        }
        output.append(item)
    return output


@router.put("/companies/{company_id}/agent-instructions/{agent_key}")
def update_agent_instructions(company_id: str, agent_key: str, payload: AgentInstructionUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _membership(db, company_id, user, write=True)
    if agent_key not in AGENTS:
        raise HTTPException(status_code=404, detail="Unknown NOVA procurement agent")
    instruction_text = payload.instructions.strip()
    if not instruction_text:
        raise HTTPException(status_code=422, detail="Instructions cannot be blank")
    profile = db.scalar(select(AgentInstructionProfile).where(
        AgentInstructionProfile.company_id == company_id,
        AgentInstructionProfile.agent_key == agent_key,
    ))
    if profile is None:
        profile = AgentInstructionProfile(
            company_id=company_id,
            agent_key=agent_key,
            instructions=instruction_text,
            updated_by=user.id,
        )
        db.add(profile)
    else:
        profile.instructions = instruction_text
        profile.updated_by = user.id
        profile.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(profile)
    return {
        "agent_key": profile.agent_key,
        "instructions": profile.instructions,
        "updated_at": profile.updated_at,
        "sync_status": "applied_to_ai_command_planning",
        "message": "Instructions are saved per company and supplied as operating guidance when planning natural-language agent commands. They cannot override safety rules or human approval requirements.",
    }


TASKS = {"rfq_team_start", "quotes", "negotiation", "po", "followup", "inventory", "forecast"}


class AgentTaskRequest(BaseModel):
    payload: dict = Field(min_length=1)


class AgentCommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=12000)
    agent_key: str = Field(default="procurement_manager", min_length=1, max_length=64)
    language: str = Field(default="ar", pattern="^(ar|fr|en)$")


@router.post("/companies/{company_id}/agent-commands")
def execute_agent_command(
    company_id: str,
    payload: AgentCommandRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _membership(db, company_id, user, write=True)
    if payload.agent_key not in AGENTS:
        raise HTTPException(status_code=404, detail="Unknown NOVA procurement agent")
    bridge_url = os.getenv("NOVA_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_url or len(bridge_token) < 32:
        raise HTTPException(status_code=503, detail="The private procurement agent bridge is not connected")
    profile = db.scalar(select(AgentInstructionProfile).where(
        AgentInstructionProfile.company_id == company_id,
        AgentInstructionProfile.agent_key == payload.agent_key,
    ))
    bridge_payload = {
        "company_id": company_id,
        "command": payload.command.strip(),
        "agent_key": payload.agent_key,
        "language": payload.language,
        "instructions": profile.instructions if profile else "",
    }
    encoded = json.dumps(bridge_payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > 24000:
        raise HTTPException(status_code=413, detail="Agent command exceeds 24 KB")
    req = urllib.request.Request(
        bridge_url + "/api/commands/execute",
        data=encoded,
        headers={
            "Authorization": "Bearer " + bridge_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=240) as response:
                    body = response.read().decode("utf-8")
                    result = json.loads(body) if body else {}
                    return result
            except urllib.error.HTTPError as retry_exc:
                if retry_exc.code in (502, 503, 504) and attempt < 2:
                    time.sleep(4 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as retry_exc:
                if attempt < 2:
                    time.sleep(4 * (attempt + 1))
                    continue
                raise
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("detail", "")
        except Exception:
            detail = ""
        if exc.code in (401, 403):
            raise HTTPException(status_code=502, detail="The agent bridge rejected authentication or company access.") from exc
        if exc.code == 503:
            raise HTTPException(status_code=503, detail=detail or "ASI:One or the agent bridge is not configured.") from exc
        if exc.code == 422:
            raise HTTPException(status_code=422, detail=detail or "The command could not be validated.") from exc
        raise HTTPException(status_code=502, detail="The agent bridge returned HTTP {}".format(exc.code)) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach the NOVA agent bridge after safe retries") from exc



@router.post("/companies/{company_id}/agent-tasks/{task}")
def submit_agent_task(company_id: str, task: str, request: AgentTaskRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Agent tasks can trigger external workflows and downstream writes. Require
    # the same company write role as the command-execution endpoint.
    _membership(db, company_id, user, write=True)
    if task not in TASKS:
        raise HTTPException(status_code=404, detail="Unknown or disallowed procurement agent task")
    bridge_url = os.getenv("NOVA_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_url or len(bridge_token) < 32:
        raise HTTPException(status_code=503, detail="The private uAgents bridge is not connected to NOVA Platform")
    payload = dict(request.payload)
    if not str(payload.get("request_id", "")).strip():
        raise HTTPException(status_code=422, detail="request_id is required")
    payload["company_id"] = company_id
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > 24000:
        raise HTTPException(status_code=413, detail="Agent task payload exceeds 24 KB")
    req = urllib.request.Request(
        bridge_url + ("/api/rfq-team/start" if task == "rfq_team_start" else "/api/tasks/" + task),
        data=encoded,
        headers={"Authorization": "Bearer " + bridge_token, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            body = response.read().decode("utf-8")
            result = json.loads(body) if body else {}
            return {"task": task, "status": "completed", "result": result}
    except urllib.error.HTTPError as exc:
        status = exc.code
        if status in (401, 403, 422):
            raise HTTPException(status_code=502, detail="The agent bridge rejected the request (HTTP {}). Check its credentials and task fields.".format(status)) from exc
        raise HTTPException(status_code=502, detail="The agent bridge returned HTTP {}".format(status)) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach the agent bridge or decode its response") from exc


@router.get("/companies/{company_id}/historical-prices")
def get_historical_prices(
    company_id: str,
    material: str | None = None,
    specification: str | None = None,
    unit: str | None = None,
    currency: str | None = None,
    limit: int = 250,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return company-scoped real quotation and issued-PO unit prices for agent benchmarking."""
    _membership(db, company_id, user)
    limit = max(1, min(limit, 500))
    query = (
        select(
            ProcurementQuotation.received_at,
            ProcurementSupplier.name,
            ProcurementRFQItem.item_description,
            ProcurementRFQItem.specification,
            ProcurementQuotationItem.quantity,
            ProcurementQuotationItem.unit,
            ProcurementQuotationItem.unit_price,
            ProcurementQuotationItem.currency,
            ProcurementQuotation.quotation_number,
        )
        .join(ProcurementRFQSupplier, ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id)
        .join(ProcurementSupplier, ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id)
        .join(ProcurementQuotationItem, ProcurementQuotationItem.quotation_id == ProcurementQuotation.id)
        .join(
            ProcurementRFQItem,
            (ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id)
            & (ProcurementRFQItem.rfq_id == ProcurementRFQSupplier.rfq_id),
        )
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .where(
            ProcurementRFQ.company_id == company_id,
            ProcurementSupplier.company_id == company_id,
        )
    )
    if material:
        query = query.where(ProcurementRFQItem.item_description.ilike(f"%{material.strip()}%"))
    if specification:
        query = query.where(ProcurementRFQItem.specification.ilike(f"%{specification.strip()}%"))
    if unit:
        query = query.where(ProcurementQuotationItem.unit.ilike(unit.strip()))
    if currency:
        query = query.where(ProcurementQuotationItem.currency == currency.strip().upper())
    rows = db.execute(query.order_by(ProcurementQuotation.received_at.desc()).limit(limit)).all()
    records = [
        {
            "date": row[0].date().isoformat() if row[0] else "",
            "supplier_name": row[1],
            "material": row[2],
            "specification": row[3] or "",
            "quantity": float(row[4]),
            "unit": row[5],
            "unit_price": float(row[6]),
            "currency": row[7],
            "source_type": "quotation",
            "source_reference": row[8] or "",
        }
        for row in rows
    ]

    # Issued purchase orders are the strongest evidence of prices actually agreed.
    po_query = (
        select(
            PurchaseOrder.issued_at,
            PurchaseOrder.supplier_name_snapshot,
            PurchaseOrderItem.item_description,
            PurchaseOrderItem.specification,
            PurchaseOrderItem.quantity,
            PurchaseOrderItem.unit,
            PurchaseOrderItem.unit_price,
            PurchaseOrderItem.currency,
            PurchaseOrder.po_number,
        )
        .join(PurchaseOrderItem, PurchaseOrderItem.purchase_order_id == PurchaseOrder.id)
        .where(PurchaseOrder.company_id == company_id, PurchaseOrder.status.in_(("issued", "received")))
    )
    if material:
        po_query = po_query.where(PurchaseOrderItem.item_description.ilike(f"%{material.strip()}%"))
    if specification:
        po_query = po_query.where(PurchaseOrderItem.specification.ilike(f"%{specification.strip()}%"))
    if unit:
        po_query = po_query.where(PurchaseOrderItem.unit.ilike(unit.strip()))
    if currency:
        po_query = po_query.where(PurchaseOrderItem.currency == currency.strip().upper())
    po_rows = db.execute(po_query.order_by(PurchaseOrder.issued_at.desc()).limit(limit)).all()
    records.extend(
        {
            "date": row[0].date().isoformat() if row[0] else "",
            "supplier_name": row[1],
            "material": row[2],
            "specification": row[3] or "",
            "quantity": float(row[4]),
            "unit": row[5],
            "unit_price": float(row[6]),
            "currency": row[7],
            "source_type": "purchase_order",
            "source_reference": row[8],
        }
        for row in po_rows
    )
    records.sort(key=lambda item: item["date"], reverse=True)
    return records[:limit]


router.dependencies.append(Depends(require_company_module_access("agents")))
