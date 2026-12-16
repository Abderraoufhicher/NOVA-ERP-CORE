"""Company-scoped electronic-invoicing mode configuration.

This is a safe configuration foundation. Actual PINT/ASP submission is not
reported as available until a country provider and transport adapter exist.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.e_invoicing_models import (
    CompanyEInvoicingAuditEvent,
    CompanyEInvoicingSettings,
)
from app.procurement.e_invoicing_provider_models import EInvoicingProvider
from app.procurement.e_invoicing_adapters import get_adapter
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/e-invoicing",
    tags=["Electronic Invoicing"],
)
READ_ROLES = {"company_admin", "finance_manager", "accounts_manager", "accounts_clerk", "general_manager", "internal_auditor"}
WRITE_ROLES = {"company_admin", "finance_manager"}


class EInvoicingSettingsUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    e_invoicing_enabled: bool
    country_code: str = Field(min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$")
    standard_code: str | None = Field(default=None, max_length=40)
    provider_code: str | None = Field(default=None, max_length=80)
    environment: str = Field(default="sandbox", pattern=r"^(sandbox|production)$")


def _access(db: Session, company_id: str, user: User, write: bool = False) -> Company:
    company = db.get(Company, company_id)
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    allowed = WRITE_ROLES if write else READ_ROLES
    if company is None or not company.is_active or membership is None:
        raise HTTPException(404, "Company not found")
    if membership.role not in allowed:
        raise HTTPException(403, "Insufficient electronic-invoicing permissions")
    return company


def _settings_out(company: Company, row: CompanyEInvoicingSettings | None) -> dict:
    enabled = bool(row.e_invoicing_enabled) if row else False
    country = (row.country_code if row else company.country or "AE").upper()
    standard = row.standard_code if row else None
    provider = row.provider_code if row else None
    provider_change_locked = bool(row.provider_change_locked) if row else False
    environment = row.environment if row else "sandbox"
    # Adapter availability alone is insufficient: company-specific secrets,
    # onboarding and a successful provider health check are also required.
    adapter = get_adapter(provider) if provider else None
    adapter_available = bool(
        adapter is not None
        and adapter.country_code.upper() == country
        and adapter.standard_code == standard
    )
    integration_ready = False
    if enabled:
        readiness = "company_credentials_or_health_check_missing" if adapter_available else "provider_adapter_not_connected"
    elif country == "AE":
        readiness = "available_after_setup"
    else:
        readiness = "country_plugin_not_installed"
    return {
        "company_id": company.id,
        "e_invoicing_enabled": enabled,
        "mode": "ENABLED" if enabled else "DISABLED",
        "country_code": country,
        "standard_code": standard,
        "provider_code": provider,
        "provider_change_locked": provider_change_locked,
        "environment": environment,
        "integration_ready": integration_ready,
        "adapter_available": adapter_available,
        "readiness_status": readiness,
        "accounting_engine": "existing_ap_ar_general_ledger",
    }


@router.get("/providers")
def list_e_invoicing_providers(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return only active, currently accredited providers for this company's jurisdiction."""
    company = _access(db, company_id, user)
    country = (company.country or "AE").upper()
    rows = db.scalars(select(EInvoicingProvider).where(
        EInvoicingProvider.country_code == country,
        EInvoicingProvider.is_active.is_(True),
        EInvoicingProvider.accreditation_status == "accredited",
    ).order_by(EInvoicingProvider.display_name.asc())).all()
    return {
        "company_id": company.id,
        "country_code": country,
        "providers": [{
            "provider_code": item.provider_code,
            "display_name": item.display_name,
            "accreditation_number": item.accreditation_number,
            "website_url": item.website_url,
            "contact_email": item.contact_email,
            "contact_phone": item.contact_phone,
            "accreditation_status": item.accreditation_status,
            "supported_standards": json.loads(item.supported_standards_json or "[]"),
            "capabilities": json.loads(item.capabilities_json or "{}"),
            "official_source_url": item.official_source_url,
            "last_verified_at": item.last_verified_at.isoformat() if item.last_verified_at else None,
        } for item in rows],
    }


@router.get("/settings")
def get_e_invoicing_settings(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _access(db, company_id, user)
    row = db.scalar(select(CompanyEInvoicingSettings).where(
        CompanyEInvoicingSettings.company_id == company_id
    ))
    return _settings_out(company, row)


@router.put("/settings")
def update_e_invoicing_settings(
    company_id: str,
    payload: EInvoicingSettingsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _access(db, company_id, user, write=True)
    country = payload.country_code.upper()
    standard = payload.standard_code.strip().upper() if payload.standard_code else None
    provider = payload.provider_code.strip() if payload.provider_code else None

    if country != (company.country or "").upper():
        raise HTTPException(
            409,
            "Electronic-invoicing jurisdiction must match the registered company country; use an approved company-jurisdiction change first.",
        )
    row = db.scalar(select(CompanyEInvoicingSettings).where(
        CompanyEInvoicingSettings.company_id == company_id
    ).with_for_update())

    if payload.environment == "production":
        raise HTTPException(409, "Production mode is unavailable until a real ASP adapter, secure company credentials, successful connectivity verification, and end-to-end certification are implemented.")

    provider_row = None
    if provider and (payload.e_invoicing_enabled or row is None or provider != row.provider_code):
        provider_row = db.scalar(select(EInvoicingProvider).where(
            EInvoicingProvider.provider_code == provider,
            EInvoicingProvider.country_code == country,
            EInvoicingProvider.is_active.is_(True),
            EInvoicingProvider.accreditation_status == "accredited",
        ))
        if provider_row is None:
            raise HTTPException(422, "The selected ASP is not in the active accredited provider directory for this jurisdiction.")
        supported = json.loads(provider_row.supported_standards_json or "[]")
        if standard and standard not in supported:
            raise HTTPException(422, "The selected ASP has not been verified for the configured electronic-invoicing standard.")

    if payload.e_invoicing_enabled:
        if country != "AE":
            raise HTTPException(422, "No electronic-invoicing country plugin is installed for this jurisdiction yet.")
        if standard != "UAE_PINT_AE":
            raise HTTPException(422, "The UAE electronic-invoicing standard must be UAE_PINT_AE.")
        if not provider_row:
            raise HTTPException(422, "Select an accredited ASP before enabling electronic invoicing.")

    now = datetime.now(timezone.utc)
    if row is not None and (row.provider_change_locked or row.e_invoicing_enabled) and provider != row.provider_code:
        raise HTTPException(409, "Changing this company’s ASP is locked after electronic invoicing has been activated. A controlled provider migration and pending-document reconciliation workflow is required; disabling the mode does not unlock the provider.")
    old_value = {
        "e_invoicing_enabled": bool(row.e_invoicing_enabled),
        "country_code": row.country_code,
        "standard_code": row.standard_code,
        "provider_code": row.provider_code,
        "provider_change_locked": bool(row.provider_change_locked),
        "environment": row.environment,
    } if row else {"e_invoicing_enabled": False, "country_code": company.country, "standard_code": None, "provider_code": None, "provider_change_locked": False, "environment": "sandbox"}

    if row is None:
        row = CompanyEInvoicingSettings(
            company_id=company_id,
            country_code=country,
            e_invoicing_enabled=payload.e_invoicing_enabled,
            standard_code=standard,
            provider_code=provider,
            provider_change_locked=payload.e_invoicing_enabled,
            environment=payload.environment,
            enabled_at=now if payload.e_invoicing_enabled else None,
            enabled_by=user.id if payload.e_invoicing_enabled else None,
            updated_by=user.id,
        )
        db.add(row)
    else:
        if row.e_invoicing_enabled and not payload.e_invoicing_enabled:
            # Existing electronic history must never be erased by a switch-off.
            # Once electronic documents exist, a later migration adds the
            # pending-submission / statutory-obligation guard here.
            row.enabled_at = None
            row.enabled_by = None
        elif not row.e_invoicing_enabled and payload.e_invoicing_enabled:
            row.enabled_at = now
            row.enabled_by = user.id
        row.e_invoicing_enabled = payload.e_invoicing_enabled
        if payload.e_invoicing_enabled:
            row.provider_change_locked = True
        row.country_code = country
        row.standard_code = standard
        row.provider_code = provider
        row.environment = payload.environment
        row.updated_by = user.id

    new_value = {
        "e_invoicing_enabled": payload.e_invoicing_enabled,
        "country_code": country,
        "standard_code": standard,
        "provider_code": provider,
        "provider_change_locked": bool(row.provider_change_locked),
        "environment": payload.environment,
    }
    db.add(CompanyEInvoicingAuditEvent(
        company_id=company_id,
        actor_id=user.id,
        action="settings_updated",
        old_value_json=json.dumps(old_value, sort_keys=True),
        new_value_json=json.dumps(new_value, sort_keys=True),
    ))
    db.commit()
    db.refresh(row)
    return _settings_out(company, row)


def assert_outbound_invoice_channel_ready(db: Session, company_id: str) -> None:
    """Fail closed when electronic mode is selected but transport is not live.

    The standard path remains untouched when the company has no settings row
    or has explicitly disabled electronic invoicing. Once enabled, an invoice
    cannot silently fall back to PDF-only issuance.
    """
    row = db.scalar(select(CompanyEInvoicingSettings).where(
        CompanyEInvoicingSettings.company_id == company_id
    ))
    if row is None or not row.e_invoicing_enabled:
        return
    raise HTTPException(
        409,
        "Electronic invoicing is enabled for this company, but its country plugin and ASP transport adapter are not connected yet. The invoice remains a draft; PDF-only issuance is blocked.",
    )


def assert_incoming_supplier_invoice_channel_ready(db: Session, company_id: str) -> None:
    """Prevent treating a PDF-only upload as an electronic supplier invoice.

    The electronic inbound parser is a later adapter milestone. Until it is
    installed, enabled companies must not silently register PDF-only AP source
    documents as if they were compliant structured invoices.
    """
    row = db.scalar(select(CompanyEInvoicingSettings).where(
        CompanyEInvoicingSettings.company_id == company_id
    ))
    if row is None or not row.e_invoicing_enabled:
        return
    raise HTTPException(
        409,
        "Electronic invoicing is enabled for this company, but incoming ASP document ingestion is not connected yet. PDF-only supplier invoice registration is blocked until the electronic receiver is available.",
    )
