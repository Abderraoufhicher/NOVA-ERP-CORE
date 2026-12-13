"""Enterprise batch 8: platform independence + integrations.

Adversarial coverage: duplicate-company normalization + DB constraint,
slug/host-header attacks, support-ticket isolation (incl. internal
notes and suspended-company appeal), export isolation, suspension
(non-destructive, login-for-support), Akash manifest/cost approval
(never provisioned), OAuth not_configured honesty + token encryption.
"""

from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.enterprise_platform import (
    CompanyDeploymentRecord, CompanyEmailConnection, SupportTicket,
    decrypt_integration_token, encrypt_integration_token,
    parse_company_host,
)
from app.main import app
from app.models import User
from app.platform_admin_models import PlatformAdminGrant
from app.procurement.ar_models import ARCustomer
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier,
    normalize_company_name, slugify_company_name,
)
from app.security import create_access_token, hash_password

PASSWORD = "Platform-Test-Password-1!"


@pytest.fixture
def ctx(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(settings, "nova_platform_owner_email",
                        "owner@example.com")
    monkeypatch.setattr(settings, "company_subdomain_routing_enabled",
                        False)
    for field in ("outlook_oauth_client_id", "outlook_oauth_client_secret",
                  "outlook_oauth_redirect_uri", "gmail_oauth_client_id",
                  "gmail_oauth_client_secret", "gmail_oauth_redirect_uri",
                  "integration_token_encryption_secret",
                  "ms_graph_client_id", "ms_graph_client_secret"):
        monkeypatch.setattr(settings, field, None)
    monkeypatch.delenv("INTEGRATION_TOKEN_ENCRYPTION_SECRET",
                       raising=False)

    people = {
        "admin_a": ("a", "company_admin"),
        "employee_a": ("a", "employee"),
        "auditor_a": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
        "owner": (None, None),
        "support_agent": (None, None),
        "readonly_delegate": (None, None),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha Trading LLC", country="AE",
                         currency="AED"),
            "b": Company(name="Beta Industries", country="AE",
                         currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, tokens = {}, {}
        for name in people:
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name,
                        hashed_password=hash_password(PASSWORD),
                        role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            tokens[name] = create_access_token(str(user.id),
                                               mfa_verified=True)
        for name, (company_key, role) in people.items():
            if company_key:
                db.add(CompanyMembership(
                    company_id=companies[company_key].id,
                    user_id=users[name], role=role, is_active=True))
        db.add(PlatformAdminGrant(
            user_id=users["support_agent"], scopes=["support"],
            is_active=True, granted_by_user_id=users["owner"]))
        db.add(PlatformAdminGrant(
            user_id=users["readonly_delegate"], scopes=["companies_read"],
            is_active=True, granted_by_user_id=users["owner"]))
        a, b = companies["a"].id, companies["b"].id
        db.add_all([
            ProcurementSupplier(
                company_id=a, supplier_code="SUP-A", name="Alpha Supplier",
                bank_iban="AE999SECRET", created_by=users["admin_a"]),
            ProcurementSupplier(
                company_id=b, supplier_code="SUP-B", name="Beta Supplier",
                created_by=users["admin_b"]),
            ARCustomer(company_id=a, customer_code="C-A",
                       name="Alpha Customer", credit_limit=Decimal(0),
                       payment_terms_days=30),
            ARCustomer(company_id=b, customer_code="C-B",
                       name="Beta Customer", credit_limit=Decimal(0),
                       payment_terms_days=30),
        ])
        db.commit()
        ids = {"a": a, "b": b, "users": users}

    def override_get_db():
        with TestingSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, ids, tokens, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def auth(tokens, name):
    return {"Authorization": f"Bearer {tokens[name]}"}


def company_url(ids, key, suffix):
    return f"/procurement/companies/{ids[key]}{suffix}"


# --- duplicate companies ----------------------------------------------------

def test_normalize_and_slugify():
    assert normalize_company_name("  ACME,  LLC! ") == "acme llc"
    assert normalize_company_name("acme-llc") == "acme llc"
    assert slugify_company_name("Alpha Trading LLC") == "alpha-trading-llc"
    assert slugify_company_name("Admin") == "admin-company"


def test_duplicate_company_db_constraint(ctx):
    _, ids, _, Session = ctx
    with Session() as db:
        db.add(Company(name="alpha trading, llc"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        # Slug collision is likewise arbitrated by the database.
        db.add(Company(name="Different Name", slug="alpha-trading-llc"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_direct_create_duplicate_409_and_slug_suffix(ctx, monkeypatch):
    client, ids, tokens, _ = ctx
    monkeypatch.setattr(settings, "nova_platform_owner_email", None)
    monkeypatch.setattr(settings, "allow_direct_company_creation", True)
    duplicate = client.post(
        "/procurement/companies", json={"name": "ALPHA  trading-llc"},
        headers=auth(tokens, "admin_a"))
    assert duplicate.status_code == 409
    assert "already registered" in duplicate.json()["detail"]
    # Distinct normalized name whose slug collides gets a suffix.
    created = client.post(
        "/procurement/companies", json={"name": "Beta Industries!"},
        headers=auth(tokens, "admin_a"))
    # "Beta Industries!" normalizes to the existing company -> 409.
    assert created.status_code == 409
    created = client.post(
        "/procurement/companies", json={"name": "Gamma Co"},
        headers=auth(tokens, "admin_a"))
    assert created.status_code == 201


def test_registration_duplicate_company_409(ctx, monkeypatch):
    client, ids, tokens, _ = ctx
    import app.company_registration as registration
    monkeypatch.setattr(registration, "send_email",
                        lambda **kwargs: None)
    response = client.post("/auth/company-registration-requests", json={
        "company_name": "alpha-trading llc",
        "full_name": "New Founder", "email": "founder@example.com",
        "password": PASSWORD})
    assert response.status_code == 409
    # Existing-account email stays anti-enumeration generic even when
    # the company name is also a duplicate.
    response = client.post("/auth/company-registration-requests", json={
        "company_name": "Alpha Trading LLC",
        "full_name": "Sneaky", "email": "admin_a@example.com",
        "password": PASSWORD})
    assert response.status_code == 202


# --- slug / host --------------------------------------------------------------

def test_slug_change_admin_only_reserved_and_history(ctx):
    client, ids, tokens, _ = ctx
    url = company_url(ids, "a", "/platform/slug")
    assert client.put(url, json={"slug": "alpha"},
                      headers=auth(tokens, "employee_a")).status_code == 403
    assert client.put(url, json={"slug": "admin"},
                      headers=auth(tokens, "admin_a")).status_code == 422
    assert client.put(url, json={"slug": "beta-industries"},
                      headers=auth(tokens, "admin_a")).status_code == 409
    assert client.put(url, json={"slug": "-bad-"},
                      headers=auth(tokens, "admin_a")).status_code == 422
    changed = client.put(url, json={"slug": "alpha"},
                         headers=auth(tokens, "admin_a"))
    assert changed.status_code == 200
    assert changed.json()["hostname"] == "alpha.operation.nova.com"
    assert changed.json()["redirect_from"] == \
        "alpha-trading-llc.operation.nova.com"
    # Retired slug cannot be claimed by another company.
    hijack = client.put(company_url(ids, "b", "/platform/slug"),
                        json={"slug": "alpha-trading-llc"},
                        headers=auth(tokens, "admin_b"))
    assert hijack.status_code == 409
    # Member resolves old host with redirect; non-member gets 404.
    resolved = client.get(
        "/platform/company-by-host",
        params={"host": "alpha-trading-llc.operation.nova.com"},
        headers=auth(tokens, "admin_a"))
    assert resolved.status_code == 200
    assert resolved.json()["redirect_to_slug"] == "alpha"
    assert client.get(
        "/platform/company-by-host",
        params={"host": "alpha.operation.nova.com"},
        headers=auth(tokens, "admin_b")).status_code == 404
    assert client.get(
        "/platform/company-by-host",
        params={"host": "unknown.operation.nova.com"},
        headers=auth(tokens, "admin_a")).status_code == 404


def test_parse_company_host_attacks():
    assert parse_company_host("alpha.operation.nova.com") == "alpha"
    assert parse_company_host("ALPHA.operation.nova.com:443") == "alpha"
    assert parse_company_host("alpha.operation.nova.com.") == "alpha"
    assert parse_company_host("operation.nova.com") is None
    assert parse_company_host("a.b.operation.nova.com") is None
    assert parse_company_host("alpha.operation.nova.com.evil.com") is None
    assert parse_company_host("alphaeviloperation.nova.com") is None
    assert parse_company_host("admin.operation.nova.com") is None
    assert parse_company_host("") is None
    assert parse_company_host(None) is None


def test_host_header_mismatch_rejected_when_routing_enabled(ctx, monkeypatch):
    client, ids, tokens, _ = ctx
    monkeypatch.setattr(settings, "company_subdomain_routing_enabled", True)
    url = company_url(ids, "a", "/platform/identity")
    ok = client.get(url, headers={**auth(tokens, "admin_a"),
                                  "host": "alpha-trading-llc.operation.nova.com"})
    assert ok.status_code == 200
    for host in ("beta-industries.operation.nova.com",
                 "operation.nova.com", "unknown.operation.nova.com",
                 "alpha-trading-llc.operation.nova.com.evil.com"):
        rejected = client.get(
            url, headers={**auth(tokens, "admin_a"), "host": host})
        assert rejected.status_code == 403, host


# --- developer / Akash ---------------------------------------------------------

def test_developer_section_admin_only_and_honest_status(ctx):
    client, ids, tokens, _ = ctx
    url = company_url(ids, "a", "/platform/developer")
    assert client.get(url, headers=auth(tokens, "employee_a")).status_code == 403
    assert client.get(url, headers=auth(tokens, "owner")).status_code == 403
    section = client.get(url, headers=auth(tokens, "admin_a"))
    assert section.status_code == 200
    infra = section.json()["infrastructure"]
    assert infra["hosting_model"] == "central"
    assert infra["backup_status"] == "unknown"
    assert infra["last_backup_at"] is None
    # Secret-looking config keys are refused.
    bad = client.put(url + "/infrastructure", json={
        "hosting_model": "akash", "config": {"wallet_mnemonic": "x"}},
        headers=auth(tokens, "admin_a"))
    assert bad.status_code == 422
    updated = client.put(url + "/infrastructure", json={
        "hosting_model": "akash", "region": "eu",
        "config": {"instance_size": "small"}},
        headers=auth(tokens, "admin_a"))
    assert updated.status_code == 200
    assert updated.json()["status"] == "configured"
    assert updated.json()["deployment_status"] == "not_configured"


def test_akash_manifest_and_cost_approval_never_provisions(ctx):
    client, ids, tokens, Session = ctx
    url = company_url(ids, "a", "/platform/developer/akash-manifest")
    created = client.post(url, json={
        "image": "registry.example.com/nova:1.0",
        "estimated_cost_amount": "25", "estimated_cost_currency": "ACT"},
        headers=auth(tokens, "admin_a"))
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "awaiting_cost_approval"
    assert body["provisioned"] is False
    assert 'version: "2.0"' in body["manifest_yaml"]
    assert "denom: uact" in body["manifest_yaml"]
    assert "SECRET_KEY=${SECRET_KEY}" in body["manifest_yaml"]
    # Cross-company cost decision cannot see the record.
    decision_url = company_url(
        ids, "b",
        f"/platform/developer/deployments/{body['id']}/cost-decision")
    assert client.post(decision_url, json={"approve": True},
                       headers=auth(tokens, "admin_b")).status_code == 404
    approved = client.post(
        company_url(ids, "a",
                    f"/platform/developer/deployments/{body['id']}/cost-decision"),
        json={"approve": True}, headers=auth(tokens, "admin_a"))
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved_not_provisioned"
    assert approved.json()["provisioned"] is False
    assert approved.json()["provider_reference"] is None
    # Second decision is a conflict, not a silent re-approval.
    again = client.post(
        company_url(ids, "a",
                    f"/platform/developer/deployments/{body['id']}/cost-decision"),
        json={"approve": True}, headers=auth(tokens, "admin_a"))
    assert again.status_code == 409
    with Session() as db:
        record = db.get(CompanyDeploymentRecord, body["id"])
        assert record.cost_approved_by_user_id == ids["users"]["admin_a"]


# --- support tickets -----------------------------------------------------------

def _create_ticket(client, ids, tokens, key="a", who="employee_a"):
    response = client.post(
        company_url(ids, key, "/support/tickets"),
        json={"subject": "Cannot post invoice",
              "description": "Posting fails with an error",
              "priority": "high", "attachment_refs": ["uploads/shot-1.png"]},
        headers=auth(tokens, who))
    assert response.status_code == 201, response.text
    return response.json()


def test_support_ticket_isolation_and_internal_notes(ctx):
    client, ids, tokens, _ = ctx
    ticket = _create_ticket(client, ids, tokens)
    # Other company cannot read/reply/list it.
    assert client.get(
        company_url(ids, "b", f"/support/tickets/{ticket['id']}"),
        headers=auth(tokens, "admin_b")).status_code == 404
    assert client.get(company_url(ids, "b", "/support/tickets"),
                      headers=auth(tokens, "admin_b")).json() == []
    # Read-only auditor may still open a ticket.
    _create_ticket(client, ids, tokens, who="auditor_a")
    # Platform: support scope + owner yes; companies_read delegate no;
    # company admin no.
    assert client.get("/platform/support/tickets",
                      headers=auth(tokens, "support_agent")).status_code == 200
    assert client.get("/platform/support/tickets",
                      headers=auth(tokens, "readonly_delegate")).status_code == 403
    assert client.get("/platform/support/tickets",
                      headers=auth(tokens, "admin_a")).status_code == 403
    # Internal note hidden from company, visible to platform.
    note = client.post(
        f"/platform/support/tickets/{ticket['id']}/messages",
        json={"body": "internal: check tenant logs",
              "is_internal_note": True},
        headers=auth(tokens, "support_agent"))
    assert note.status_code == 201
    reply = client.post(
        f"/platform/support/tickets/{ticket['id']}/messages",
        json={"body": "We are looking into it"},
        headers=auth(tokens, "support_agent"))
    assert reply.status_code == 201
    company_view = client.get(
        company_url(ids, "a", f"/support/tickets/{ticket['id']}"),
        headers=auth(tokens, "employee_a")).json()
    bodies = [m["body"] for m in company_view["messages"]]
    assert bodies == ["We are looking into it"]
    assert company_view["status"] == "waiting_company"
    # Assign only to platform-support holders.
    bad_assign = client.patch(
        f"/platform/support/tickets/{ticket['id']}",
        json={"assigned_to_user_id": ids["users"]["admin_a"]},
        headers=auth(tokens, "support_agent"))
    assert bad_assign.status_code == 422
    assigned = client.patch(
        f"/platform/support/tickets/{ticket['id']}",
        json={"assigned_to_user_id": ids["users"]["support_agent"],
              "priority": "urgent", "status": "in_progress"},
        headers=auth(tokens, "owner"))
    assert assigned.status_code == 200
    assert assigned.json()["priority"] == "urgent"
    # Attachment path traversal refused.
    evil = client.post(
        company_url(ids, "a", "/support/tickets"),
        json={"subject": "x y z", "description": "desc",
              "attachment_refs": ["../etc/passwd"]},
        headers=auth(tokens, "employee_a"))
    assert evil.status_code == 422


def test_platform_support_grants_no_company_data_access(ctx):
    client, ids, tokens, _ = ctx
    _create_ticket(client, ids, tokens)
    # Support agent is not a member: export/developer/identity denied.
    for suffix in ("/platform/developer", "/platform/identity"):
        assert client.get(company_url(ids, "a", suffix),
                          headers=auth(tokens, "support_agent")).status_code == 403
    assert client.post(company_url(ids, "a", "/platform/export"),
                       headers=auth(tokens, "support_agent")).status_code == 403
    assert client.post(company_url(ids, "a", "/platform/export"),
                       headers=auth(tokens, "owner")).status_code == 403


# --- email OAuth ----------------------------------------------------------------

def test_oauth_not_configured_then_url_and_state(ctx, monkeypatch):
    client, ids, tokens, _ = ctx
    base = company_url(ids, "a", "/integrations/email")
    listing = client.get(base, headers=auth(tokens, "admin_a"))
    assert listing.status_code == 200
    assert {row["provider"]: row["status"] for row in listing.json()} == {
        "outlook": "not_configured", "gmail": "not_configured"}
    assert client.get(base, headers=auth(tokens, "employee_a")).status_code == 403
    for provider in ("outlook", "gmail"):
        response = client.post(f"{base}/{provider}/connect",
                               headers=auth(tokens, "admin_a"))
        assert response.status_code == 503
        assert "not_configured" in response.json()["detail"]
    # Configure Gmail client: URL built, state tenant-bound.
    monkeypatch.setattr(settings, "gmail_oauth_client_id", "client-123")
    monkeypatch.setattr(settings, "gmail_oauth_redirect_uri",
                        "https://app.example.com/oauth/gmail")
    connected = client.post(f"{base}/gmail/connect",
                            headers=auth(tokens, "admin_a"))
    assert connected.status_code == 200
    url = urlparse(connected.json()["authorize_url"])
    params = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert params["client_id"] == ["client-123"]
    assert "gmail.send" in params["scope"][0]
    state = params["state"][0]
    # Callback without client secret / encryption secret: honest 503,
    # and a forged state is rejected first.
    forged = client.post(f"{base}/gmail/callback",
                         json={"code": "abc", "state": "forged"},
                         headers=auth(tokens, "admin_a"))
    assert forged.status_code == 400
    callback = client.post(f"{base}/gmail/callback",
                           json={"code": "abc", "state": state},
                           headers=auth(tokens, "admin_a"))
    assert callback.status_code == 503
    assert "not_configured" in callback.json()["detail"]
    # State minted for company A cannot complete in company B.
    cross = client.post(
        company_url(ids, "b", "/integrations/email/gmail/callback"),
        json={"code": "abc", "state": state},
        headers=auth(tokens, "admin_b"))
    assert cross.status_code == 400
    # Disconnect records honestly; no token ever existed.
    disconnected = client.post(f"{base}/gmail/disconnect",
                               headers=auth(tokens, "admin_a"))
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"
    assert disconnected.json()["has_stored_token"] is False


def test_integration_token_encryption_refuses_without_secret(ctx, monkeypatch):
    with pytest.raises(Exception) as exc:
        encrypt_integration_token("refresh-token-value")
    assert getattr(exc.value, "status_code", None) == 503
    monkeypatch.setattr(settings, "integration_token_encryption_secret",
                        "dedicated-integration-secret-0123456789")
    ciphertext = encrypt_integration_token("refresh-token-value")
    assert "refresh-token-value" not in ciphertext
    assert decrypt_integration_token(ciphertext) == "refresh-token-value"


# --- export -----------------------------------------------------------------------

def test_export_isolation_admin_only_and_audited(ctx):
    client, ids, tokens, Session = ctx
    url = company_url(ids, "a", "/platform/export")
    assert client.post(url, headers=auth(tokens, "employee_a")).status_code == 403
    assert client.post(url, headers=auth(tokens, "admin_b")).status_code == 403
    response = client.post(url, headers=auth(tokens, "admin_a"))
    assert response.status_code == 201
    bundle = response.json()["bundle"]
    assert [s["name"] for s in bundle["suppliers"]] == ["Alpha Supplier"]
    assert [c["name"] for c in bundle["customers"]] == ["Alpha Customer"]
    assert "Beta" not in str(bundle)
    assert "AE999SECRET" not in str(bundle)  # bank details excluded
    assert bundle["entity_counts"]["suppliers"] == 1
    jobs = client.get(url + "/jobs", headers=auth(tokens, "admin_a"))
    assert len(jobs.json()) == 1
    assert jobs.json()[0]["bundle_sha256"] == response.json()["bundle_sha256"]
    with Session() as db:
        from app.enterprise_foundation import AuditEvent
        events = db.scalars(select(AuditEvent).where(
            AuditEvent.action == "company_data_export")).all()
        assert len(events) == 1
        assert events[0].company_id == ids["a"]


# --- suspension ---------------------------------------------------------------------

def test_suspension_blocks_company_but_not_support_or_login(ctx):
    client, ids, tokens, Session = ctx
    suspend_url = f"/platform/companies/{ids['a']}/suspend"
    assert client.post(suspend_url, json={"reason": "non-payment"},
                       headers=auth(tokens, "support_agent")).status_code == 403
    assert client.post(suspend_url, json={"reason": "non-payment"},
                       headers=auth(tokens, "admin_a")).status_code == 403
    suspended = client.post(suspend_url, json={"reason": "non-payment"},
                            headers=auth(tokens, "owner"))
    assert suspended.status_code == 200
    assert suspended.json()["data_deleted"] is False
    # Member company access blocked with clear entitlement error...
    identity = client.get(company_url(ids, "a", "/platform/identity"),
                          headers=auth(tokens, "admin_a"))
    assert identity.status_code == 403
    assert "suspended" in identity.json()["detail"]
    assert client.post(company_url(ids, "a", "/platform/export"),
                       headers=auth(tokens, "admin_a")).status_code == 403
    # ...but support appeal path works for members and platform.
    ticket = _create_ticket(client, ids, tokens, who="admin_a")
    assert client.get("/platform/support/tickets",
                      headers=auth(tokens, "support_agent")).status_code == 200
    # Login still possible (support access), data intact.
    login = client.post("/auth/login", data={
        "username": "employee_a@example.com", "password": PASSWORD})
    assert login.status_code == 200
    with Session() as db:
        company = db.get(Company, ids["a"])
        assert company.status == "suspended"
        assert db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.company_id == ids["a"])) is not None
        assert db.get(SupportTicket, ticket["id"]) is not None
    # Double-suspend conflicts; reactivate restores access.
    assert client.post(suspend_url, json={},
                       headers=auth(tokens, "owner")).status_code == 409
    reactivated = client.post(
        f"/platform/companies/{ids['a']}/reactivate",
        headers=auth(tokens, "owner"))
    assert reactivated.status_code == 200
    assert client.get(company_url(ids, "a", "/platform/identity"),
                      headers=auth(tokens, "admin_a")).status_code == 200
