"""Narrow, tenant-scoped API for the central NOVA procurement agent runtime.

The service principal is not a member of customer companies. Each request names
one active company and this router limits the principal to company discovery,
read-only quotation history, and idempotent agent-event ingestion.
"""
from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, set_tenant_context
from app.models import AgentEvent, User
from app.procurement.models import (
    Company,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQ,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
)
from app.schemas import AgentEventCreate, AgentEventOut
from app.security import get_current_user

router = APIRouter(prefix="/agent-service", tags=["Central Procurement Agent Service"])
SERVICE_EMAIL = "agents-service@nova.local"


def require_agent_service(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    """Authenticate the private bridge using the already-shared bridge secret.

    API-key/JWT authentication remains as a backward-compatible fallback.
    The shared secret is accepted only on this narrow router, never on user APIs.
    """
    expected = os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "").strip()
    provided = request.headers.get("X-NOVA-Agent-Bridge-Token", "").strip()
    user = None
    if expected and len(expected) >= 32 and provided and hmac.compare_digest(provided, expected):
        user = db.scalar(
            select(User).where(
                User.email == SERVICE_EMAIL,
                User.role == "service",
            )
        )
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Central agent service identity is not provisioned.",
            )
    else:
        authorization = request.headers.get("authorization", "")
        bearer_token = (
            authorization[7:].strip()
            if authorization.lower().startswith("bearer ")
            else None
        )
        api_key = request.headers.get("X-API-Key")
        user = get_current_user(
            request=request,
            token=bearer_token,
            api_key=api_key,
            db=db,
        )
    if user.role != "service" or user.email != SERVICE_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Central procurement agent service identity required.",
        )
    return user


def require_active_company(db: Session, company_id: str) -> Company:
    company = db.scalar(
        select(Company).where(
            Company.id == company_id,
            Company.is_active.is_(True),
        )
    )
    if company is None:
        raise HTTPException(status_code=404, detail="Active company not found.")
    # The service principal is authenticated and restricted to this API path;
    # bind every tenant-specific service operation to the validated company.
    set_tenant_context(db, company_id)
    return company


@router.get("/companies")
def list_agent_companies(
    db: Session = Depends(get_db),
    _service: User = Depends(require_agent_service),
) -> list[dict[str, str]]:
    """List active tenant identifiers for routing only; no company data is returned."""
    companies = db.scalars(
        select(Company).where(Company.is_active.is_(True)).order_by(Company.name)
    ).all()
    return [
        {
            "id": company.id,
            "name": company.name,
            "country": company.country,
            "currency": company.currency,
        }
        for company in companies
    ]


@router.get("/companies/{company_id}/historical-prices")
def get_company_historical_prices(
    company_id: str,
    material: str | None = Query(default=None, max_length=200),
    specification: str | None = Query(default=None, max_length=300),
    unit: str | None = Query(default=None, max_length=30),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    limit: int = Query(default=250, ge=1, le=250),
    db: Session = Depends(get_db),
    _service: User = Depends(require_agent_service),
) -> list[dict[str, Any]]:
    """Read quotation line history strictly within the requested active company."""
    require_active_company(db, company_id)
    statement = (
        select(
            ProcurementQuotationItem,
            ProcurementQuotation,
            ProcurementRFQ,
            ProcurementRFQItem,
            ProcurementRFQSupplier,
            ProcurementSupplier,
        )
        .join(
            ProcurementQuotation,
            ProcurementQuotation.id == ProcurementQuotationItem.quotation_id,
        )
        .join(
            ProcurementRFQSupplier,
            ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id,
        )
        .join(
            ProcurementRFQ,
            ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id,
        )
        .join(
            ProcurementRFQItem,
            (ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id)
            & (ProcurementRFQItem.rfq_id == ProcurementRFQ.id),
        )
        .join(
            ProcurementSupplier,
            (ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id)
            & (ProcurementSupplier.company_id == ProcurementRFQ.company_id),
        )
        .where(
            ProcurementRFQ.company_id == company_id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementRFQSupplier.rfq_id == ProcurementRFQ.id,
            ProcurementQuotation.rfq_id == ProcurementRFQ.id,
            ProcurementQuotationItem.rfq_id == ProcurementRFQ.id,
        )
    )
    if material:
        needle = "%" + material.strip() + "%"
        statement = statement.where(
            or_(
                ProcurementQuotationItem.quoted_description.ilike(needle),
                ProcurementRFQItem.item_description.ilike(needle),
            )
        )
    if specification:
        needle = "%" + specification.strip() + "%"
        statement = statement.where(
            or_(
                ProcurementQuotationItem.quoted_specification.ilike(needle),
                ProcurementRFQItem.specification.ilike(needle),
            )
        )
    if unit:
        statement = statement.where(ProcurementQuotationItem.unit.ilike(unit.strip()))
    if currency:
        statement = statement.where(
            ProcurementQuotationItem.currency == currency.strip().upper()
        )
    rows = db.execute(
        statement.order_by(ProcurementQuotation.received_at.desc()).limit(limit)
    ).all()

    return [
        {
            "supplier_name": supplier.name,
            "quotation_number": quotation.quotation_number,
            "material": line.quoted_description or rfq_item.item_description,
            "specification": line.quoted_specification or rfq_item.specification,
            "quantity": str(line.quantity),
            "unit": line.unit,
            "unit_price": str(line.unit_price),
            "currency": line.currency,
            "delivery_days": line.lead_time_days or quotation.delivery_days,
            "received_at": (
                quotation.received_at.isoformat()
                if quotation.received_at
                else None
            ),
            "rfq_id": rfq.id,
        }
        for line, quotation, rfq, rfq_item, _rfq_supplier, supplier in rows
    ]


@router.post(
    "/events",
    response_model=AgentEventOut,
    status_code=status.HTTP_201_CREATED,
)
def ingest_agent_event(
    payload: AgentEventCreate,
    db: Session = Depends(get_db),
    _service: User = Depends(require_agent_service),
) -> AgentEvent:
    """Persist agent output only for a real, active tenant; idempotent per tenant."""
    require_active_company(db, payload.company_id)
    if payload.rfq_id is not None:
        # Agent events are tenant records: never attach an event for company A
        # to an RFQ owned by company B (or to a nonexistent RFQ).
        rfq_exists = db.scalar(
            select(ProcurementRFQ.id).where(
                ProcurementRFQ.id == payload.rfq_id,
                ProcurementRFQ.company_id == payload.company_id,
            )
        )
        if rfq_exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="RFQ not found in the event company.",
            )

    def matches(existing: AgentEvent) -> bool:
        return (
            existing.event_type == payload.event_type
            and existing.request_id == payload.request_id
            and existing.rfq_id == payload.rfq_id
            and existing.source_agent == payload.source_agent
            and existing.payload == payload.payload
        )

    existing = db.scalar(
        select(AgentEvent).where(
            AgentEvent.company_id == payload.company_id,
            AgentEvent.event_key == payload.event_key,
        )
    )
    if existing is not None:
        if not matches(existing):
            raise HTTPException(status_code=409, detail="Event key was already used for different content.")
        return existing

    event = AgentEvent(
        company_id=payload.company_id,
        event_key=payload.event_key,
        event_type=payload.event_type,
        request_id=payload.request_id,
        rfq_id=payload.rfq_id,
        source_agent=payload.source_agent,
        payload=payload.payload,
    )
    db.add(event)
    try:
        db.commit()
        db.refresh(event)
        return event
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(AgentEvent).where(
                AgentEvent.company_id == payload.company_id,
                AgentEvent.event_key == payload.event_key,
            )
        )
        if existing is None:
            raise
        if not matches(existing):
            raise HTTPException(status_code=409, detail="Event key was already used for different content.")
        return existing
