from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.e_invoicing import (
    EInvoicingSettingsUpdate,
    assert_outbound_invoice_channel_ready,
    assert_incoming_supplier_invoice_channel_ready,
    get_e_invoicing_settings,
    list_e_invoicing_providers,
    update_e_invoicing_settings,
)
from app.procurement.e_invoicing_provider_models import EInvoicingProvider
from app.procurement.e_invoicing_models import (
    CompanyEInvoicingAuditEvent,
    CompanyEInvoicingSettings,
)


@pytest.fixture
def e_invoicing_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    owner = User(
        phone="+971500000041",
        full_name="E-Invoicing Owner",
        hashed_password="test-password",
        role="client",
    )
    company = Company(name="E-Invoicing Test Company", country="AE", currency="AED")
    db.add_all([owner, company])
    db.flush()
    db.add(EInvoicingProvider(
        provider_code="TEST_ASP", display_name="Test Accredited ASP", country_code="AE",
        accreditation_status="accredited", is_active=True,
        supported_standards_json='["UAE_PINT_AE"]', capabilities_json="{}",
        official_source_url="https://example.invalid/test-fixture", accreditation_number="TEST-123",
        website_url="https://asp.example.invalid", contact_email="support@asp.example.invalid", contact_phone="+971500000000",
    ))
    db.add(CompanyMembership(
        company_id=company.id,
        user_id=owner.id,
        role="company_admin",
        is_active=True,
    ))
    db.commit()
    yield {"db": db, "owner": owner, "company": company}
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_company_without_e_invoicing_settings_uses_standard_mode(e_invoicing_context):
    ctx = e_invoicing_context
    result = get_e_invoicing_settings(ctx["company"].id, ctx["owner"], ctx["db"])
    assert result["e_invoicing_enabled"] is False
    assert result["mode"] == "DISABLED"
    assert result["country_code"] == "AE"
    # No electronic settings row is required for existing companies.
    assert ctx["db"].scalar(select(CompanyEInvoicingSettings)) is None
    # Standard issuance is not intercepted.
    assert_outbound_invoice_channel_ready(ctx["db"], ctx["company"].id)


def test_enabled_company_is_fail_closed_until_country_and_asp_transport_are_connected(e_invoicing_context):
    ctx = e_invoicing_context
    result = update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=True,
            country_code="AE",
            standard_code="UAE_PINT_AE",
            provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"],
        ctx["db"],
    )
    assert result["e_invoicing_enabled"] is True
    assert result["mode"] == "ENABLED"
    assert result["integration_ready"] is False
    assert result["adapter_available"] is False
    assert result["readiness_status"] == "provider_adapter_not_connected"
    with pytest.raises(HTTPException) as exc:
        assert_outbound_invoice_channel_ready(ctx["db"], ctx["company"].id)
    assert exc.value.status_code == 409
    assert "PDF-only issuance is blocked" in exc.value.detail


def test_enabled_mode_requires_supported_standard_and_provider_code(e_invoicing_context):
    ctx = e_invoicing_context
    with pytest.raises(HTTPException) as missing_provider:
        update_e_invoicing_settings(
            ctx["company"].id,
            EInvoicingSettingsUpdate(
                e_invoicing_enabled=True,
                country_code="AE",
                standard_code="UAE_PINT_AE",
                provider_code=None,
                environment="sandbox",
            ),
            ctx["owner"],
            ctx["db"],
        )
    assert missing_provider.value.status_code == 422

    with pytest.raises(HTTPException) as wrong_standard:
        update_e_invoicing_settings(
            ctx["company"].id,
            EInvoicingSettingsUpdate(
                e_invoicing_enabled=True,
                country_code="AE",
                standard_code="OTHER",
                provider_code="TEST_ASP",
                environment="sandbox",
            ),
            ctx["owner"],
            ctx["db"],
        )
    assert wrong_standard.value.status_code == 422


def test_mode_changes_are_audited_and_disable_restores_standard_channel(e_invoicing_context):
    ctx = e_invoicing_context
    enabled = update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=True,
            country_code="AE",
            standard_code="UAE_PINT_AE",
            provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"],
        ctx["db"],
    )
    assert enabled["e_invoicing_enabled"] is True

    disabled = update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=False,
            country_code="AE",
            standard_code="UAE_PINT_AE",
            provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"],
        ctx["db"],
    )
    assert disabled["e_invoicing_enabled"] is False
    assert disabled["mode"] == "DISABLED"
    assert disabled["provider_change_locked"] is True
    assert_outbound_invoice_channel_ready(ctx["db"], ctx["company"].id)
    events = ctx["db"].scalars(select(CompanyEInvoicingAuditEvent).order_by(
        CompanyEInvoicingAuditEvent.created_at
    )).all()
    assert len(events) == 2
    assert events[0].actor_id == ctx["owner"].id
    assert events[0].action == "settings_updated"


def test_enabled_mode_blocks_pdf_only_incoming_supplier_invoice_intake(e_invoicing_context):
    ctx = e_invoicing_context
    update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=True,
            country_code="AE",
            standard_code="UAE_PINT_AE",
            provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"],
        ctx["db"],
    )
    with pytest.raises(HTTPException) as exc:
        assert_incoming_supplier_invoice_channel_ready(ctx["db"], ctx["company"].id)
    assert exc.value.status_code == 409
    assert "PDF-only supplier invoice registration is blocked" in exc.value.detail



def test_unlisted_or_unaccredited_provider_cannot_be_selected(e_invoicing_context):
    ctx = e_invoicing_context
    with pytest.raises(HTTPException) as exc:
        update_e_invoicing_settings(
            ctx["company"].id,
            EInvoicingSettingsUpdate(
                e_invoicing_enabled=True, country_code="AE",
                standard_code="UAE_PINT_AE", provider_code="NOT_VERIFIED",
                environment="sandbox",
            ),
            ctx["owner"], ctx["db"],
        )
    assert exc.value.status_code == 422
    assert "not in the active accredited provider directory" in exc.value.detail



def test_provider_directory_exposes_only_active_accredited_company_jurisdiction(e_invoicing_context):
    ctx = e_invoicing_context
    ctx["db"].add(EInvoicingProvider(
        provider_code="PENDING_ASP", display_name="Pending Provider", country_code="AE",
        accreditation_status="pending_verification", is_active=True,
        supported_standards_json='["UAE_PINT_AE"]', capabilities_json="{}",
    ))
    ctx["db"].add(EInvoicingProvider(
        provider_code="OTHER_COUNTRY_ASP", display_name="Other Country Provider", country_code="SA",
        accreditation_status="accredited", is_active=True,
        supported_standards_json='["UAE_PINT_AE"]', capabilities_json="{}",
    ))
    ctx["db"].commit()
    result = list_e_invoicing_providers(ctx["company"].id, ctx["owner"], ctx["db"])
    assert [provider["provider_code"] for provider in result["providers"]] == ["TEST_ASP"]
    provider = result["providers"][0]
    assert provider["accreditation_number"] == "TEST-123"
    assert provider["website_url"] == "https://asp.example.invalid"
    assert provider["contact_email"] == "support@asp.example.invalid"
    assert provider["contact_phone"] == "+971500000000"



def test_production_environment_is_rejected_until_real_connector_and_secure_onboarding(e_invoicing_context):
    ctx = e_invoicing_context
    with pytest.raises(HTTPException) as exc:
        update_e_invoicing_settings(
            ctx["company"].id,
            EInvoicingSettingsUpdate(
                e_invoicing_enabled=False,
                country_code="AE",
                standard_code="UAE_PINT_AE",
                provider_code=None,
                environment="production",
            ),
            ctx["owner"],
            ctx["db"],
        )
    assert exc.value.status_code == 409
    assert "real ASP adapter" in exc.value.detail



def test_active_company_cannot_switch_asp_without_controlled_migration(e_invoicing_context):
    ctx = e_invoicing_context
    update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=True, country_code="AE",
            standard_code="UAE_PINT_AE", provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"], ctx["db"],
    )
    update_e_invoicing_settings(
        ctx["company"].id,
        EInvoicingSettingsUpdate(
            e_invoicing_enabled=False, country_code="AE",
            standard_code="UAE_PINT_AE", provider_code="TEST_ASP",
            environment="sandbox",
        ),
        ctx["owner"], ctx["db"],
    )
    ctx["db"].add(EInvoicingProvider(
        provider_code="SECOND_ASP", display_name="Second Accredited ASP", country_code="AE",
        accreditation_status="accredited", is_active=True,
        supported_standards_json='["UAE_PINT_AE"]', capabilities_json="{}",
    ))
    ctx["db"].commit()
    with pytest.raises(HTTPException) as exc:
        update_e_invoicing_settings(
            ctx["company"].id,
            EInvoicingSettingsUpdate(
                e_invoicing_enabled=True, country_code="AE",
                standard_code="UAE_PINT_AE", provider_code="SECOND_ASP",
                environment="sandbox",
            ),
            ctx["owner"], ctx["db"],
        )
    assert exc.value.status_code == 409
    assert "disabling the mode does not unlock the provider" in exc.value.detail
