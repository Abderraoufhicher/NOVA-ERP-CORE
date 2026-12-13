import pytest
from datetime import date
from decimal import Decimal
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.copilot import router as copilot_router, detect_copilot_language, _provider_answer
from app.procurement.copilot_data import _is_purchase_strategy_request
from app.procurement.copilot_enterprise_data import company_intelligence_evidence
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.accounts_models import AccountsInvoice, AccountsInstallment
from app.procurement.inventory_models import InventoryWarehouse
from app.procurement.copilot_models import CompanyCopilotKnowledge, CompanyCopilotMessage
from app.procurement.developer_extensions import router as developer_extensions_router, CompanyCustomModule
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier, ProcurementRFQ, PurchaseRequest
from app.procurement.inventory_models import InventoryBalance, InventoryItem
from app.procurement.purchase_orders import PurchaseOrder
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.security import create_access_token


@pytest.fixture
def copilot_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(copilot_router)
    application.include_router(developer_extensions_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        owner_a = User(email="copilot-a@example.com", email_verified=True, full_name="Owner A", hashed_password="unused", role="client")
        owner_b = User(email="copilot-b@example.com", email_verified=True, full_name="Owner B", hashed_password="unused", role="client")
        company_a = Company(name="Isolated Company A")
        company_b = Company(name="Isolated Company B")
        employee = User(email="copilot-employee@example.com", email_verified=True, full_name="Employee", hashed_password="unused", role="client")
        db.add_all([owner_a, owner_b, employee, company_a, company_b])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company_a.id, user_id=owner_a.id, role="company_admin", is_active=True),
            CompanyMembership(company_id=company_b.id, user_id=owner_b.id, role="company_admin", is_active=True),
            CompanyMembership(company_id=company_a.id, user_id=employee.id, role="employee", is_active=True),
        ])
        db.commit()
        ids = {"a": company_a.id, "b": company_b.id}
        tokens = {"a": create_access_token(str(owner_a.id), mfa_verified=True), "b": create_access_token(str(owner_b.id), mfa_verified=True), "employee": create_access_token(str(employee.id), mfa_verified=True)}

    with TestClient(application) as client:
        yield client, ids, tokens, engine

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, token):
    client.headers.update({"Authorization": "Bearer " + token})


def test_copilot_is_company_isolated_and_conversation_is_user_owned(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["a"])
    answer = client.post(f"/procurement/companies/{ids['a']}/copilot/chat",
                         json={"message": "What modules do you know?", "language": "en"})
    assert answer.status_code == 200, answer.text
    conversation_id = answer.json()["conversation_id"]
    assert answer.json()["company_id"] == ids["a"]
    assert answer.json()["read_only"] is True

    auth(client, tokens["b"])
    foreign_knowledge = client.get(f"/procurement/companies/{ids['a']}/copilot/knowledge")
    foreign_chat = client.get(f"/procurement/companies/{ids['a']}/copilot/conversations/{conversation_id}")
    assert foreign_knowledge.status_code == 403
    assert foreign_chat.status_code == 403


def test_copilot_reindexes_when_company_module_is_added(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["a"])
    before = client.get(f"/procurement/companies/{ids['a']}/copilot/knowledge")
    assert before.status_code == 200, before.text
    api_areas = before.json()["catalog"]["platform"]["api_modules"]
    assert any(area["name"] == "Company Copilot" for area in api_areas)
    before_version = before.json()["version"]

    created = client.post(f"/procurement/companies/{ids['a']}/developer/modules", json={
        "name": "Fleet Operations",
        "description": "Company vehicle and fleet management",
        "fields": [{"key": "vehicle_code", "label": "Vehicle code", "type": "text", "required": True}],
    })
    assert created.status_code == 201, created.text

    after = client.get(f"/procurement/companies/{ids['a']}/copilot/knowledge")
    assert after.status_code == 200, after.text
    assert after.json()["version"] > before_version
    assert any(module["name"] == "Fleet Operations" for module in after.json()["catalog"]["company_modules"])


def test_copilot_strategy_uses_existing_private_asi1_gateway(monkeypatch):
    from unittest.mock import MagicMock, patch

    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://nova-procurement-agents.onrender.com")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    fake_response = MagicMock()
    fake_response.json.return_value = {"answer": "# Strategic plan\\n\\nEvidence-led recommendations.", "provider": "ASI:One", "model": "asi1", "status": "completed"}
    fake_client = MagicMock()
    fake_client.__enter__.return_value.post.return_value = fake_response

    with patch("app.procurement.copilot.httpx.Client", return_value=fake_client):
        answer = _provider_answer(
            [{"role": "user", "content": "Build a procurement strategy"}],
            {"company_modules": []}, "en", "procurement_manager",
            operational_context="Verified facts: 2 active suppliers; 4 RFQs.",
            task_type="procurement_strategy",
        )

    assert "Evidence-led recommendations" in answer
    call = fake_client.__enter__.return_value.post.call_args
    assert call.args[0].endswith("/api/copilot/answer")
    assert call.kwargs["headers"]["Authorization"] == "Bearer " + "T" * 48
    assert call.kwargs["json"]["evidence"].startswith("<untrusted_tenant_data>")
    assert "Verified facts:" in call.kwargs["json"]["evidence"]
    assert call.kwargs["json"]["role"] == "procurement_manager"


def test_copilot_uses_local_fallback_without_provider_credentials(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    result = client.post(f"/procurement/companies/{ids['a']}/copilot/chat",
                         json={"message": "How does security work?", "language": "en"})
    assert result.status_code == 200, result.text
    assert result.json()["mode"] == "asi1_unavailable_local_fallback"
    assert "read-only" in result.json()["answer"]


def test_active_non_admin_employee_can_use_read_only_copilot(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["employee"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "What modules do you know?", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["read_only"] is True



def test_copilot_reads_company_scoped_supplier_count_without_external_llm(copilot_client, monkeypatch):
    client, ids, tokens, engine = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    with Session(engine) as db:
        db.add_all([
            ProcurementSupplier(company_id=ids["a"], name="Company A Supplier", is_active=True),
            ProcurementSupplier(company_id=ids["b"], name="Company B Supplier", is_active=True),
        ])
        db.commit()
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "How many suppliers are registered?", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "live_data_read_only"
    assert "1" in response.json()["answer"]
    assert "Company B Supplier" not in response.json()["answer"]


def test_copilot_blocks_operational_procurement_data_for_employee(copilot_client):
    client, ids, tokens, engine = copilot_client
    with Session(engine) as db:
        db.add(ProcurementSupplier(company_id=ids["a"], name="Restricted Supplier", is_active=True))
        db.commit()
    auth(client, tokens["employee"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "How many suppliers are registered?", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "role_restricted"
    assert "not authorized" in response.json()["answer"]



def test_copilot_provides_live_company_scoped_procurement_overview(copilot_client, monkeypatch):
    client, ids, tokens, engine = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    with Session(engine) as db:
        db.add_all([
            ProcurementSupplier(company_id=ids["a"], name="Overview Supplier A", is_active=True),
            ProcurementSupplier(company_id=ids["b"], name="Overview Supplier B", is_active=True),
        ])
        db.commit()
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "Give me a procurement overview and risks", "language": "en"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "live_data_read_only"
    assert "Active suppliers: 1" in data["answer"]
    assert "RFQs: 0" in data["answer"]
    assert "No active suppliers are registered" not in data["answer"]
    assert "Overview Supplier B" not in data["answer"]
    assert "Attention points:" in data["answer"]


def test_copilot_overview_respects_employee_role(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["employee"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "Give me a procurement overview", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "role_restricted"
    assert "not authorized" in response.json()["answer"]


def test_warehouse_manager_can_read_only_authorized_inventory_summary(copilot_client):
    client, ids, tokens, engine = copilot_client
    with Session(engine) as db:
        warehouse_user = User(
            email="warehouse-manager@example.com", email_verified=True,
            full_name="Warehouse Manager", hashed_password="unused", role="client",
        )
        db.add(warehouse_user)
        db.flush()
        db.add(CompanyMembership(
            company_id=ids["a"], user_id=warehouse_user.id,
            role="warehouse_manager", is_active=True,
        ))
        warehouse = InventoryWarehouse(
            company_id=ids["a"], warehouse_code="WH-WM", name="Warehouse",
            created_by=warehouse_user.id,
        )
        item = InventoryItem(
            company_id=ids["a"], sku="WM-ITEM", name="Cement",
            unit="bag", minimum_stock=Decimal("20"), created_by=warehouse_user.id,
        )
        db.add_all([warehouse, item])
        db.flush()
        db.add(InventoryBalance(
            company_id=ids["a"], warehouse_id=warehouse.id,
            item_id=item.id, quantity=Decimal("5"),
        ))
        db.commit()
        token = create_access_token(str(warehouse_user.id), mfa_verified=True)

    auth(client, token)
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "Show inventory and stock overview", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "live_data_read_only"
    assert "Active inventory items: 1" in response.json()["answer"]
    assert "Cement" in response.json()["answer"]


def test_copilot_never_invents_missing_historical_prices(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "Analyze historical prices for steel bars and negotiation", "language": "en"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "live_data_read_only"
    assert data.get("data_source") == "company_quotation_history"
    assert "No matching historical unit-price records" in data["answer"]
    assert "AED" not in data["answer"]


def test_copilot_supplier_intelligence_respects_role(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["employee"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "Show supplier performance and responsiveness", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "role_restricted"
    assert "not authorized" in response.json()["answer"].casefold()


PRIMARY_COPILOT_LANGUAGES = (
    "ar", "en", "fr", "es", "zh", "hi", "pt", "ru", "de", "ja", "ko",
    "it", "tr", "id", "ur", "fil", "fa", "pl", "nl", "cs", "sv",
)


def test_copilot_local_fallback_supports_all_primary_languages(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])

    for language in PRIMARY_COPILOT_LANGUAGES:
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": "How does security work?", "language": language},
        )
        assert response.status_code == 200, f"{language}: {response.text}"
        data = response.json()
        assert data["read_only"] is True
        assert data["answer"].strip(), f"Empty local Copilot response for {language}"


def test_copilot_live_procurement_overview_is_localized_for_all_primary_languages(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])

    expected_first_lines = {
        "ar": "نظرة شاملة على المشتريات",
        "en": "Procurement overview",
        "fr": "Vue d'ensemble des achats",
        "es": "Resumen de compras",
        "zh": "采购概览",
        "hi": "खरीद अवलोकन",
        "pt": "Visão geral de compras",
        "ru": "Обзор закупок",
        "de": "Beschaffungsübersicht",
        "ja": "調達概要",
        "ko": "구매 개요",
        "it": "Panoramica acquisti",
        "tr": "Satın alma özeti",
        "id": "Ringkasan pengadaan",
        "ur": "خریداری کا جائزہ",
        "fil": "Pangkalahatang tanaw sa procurement",
        "fa": "نمای کلی خرید",
        "pl": "Przegląd zakupów",
        "nl": "Inkoopoverzicht",
        "cs": "Přehled nákupu",
        "sv": "Inköpsöversikt",
    }
    for language, expected in expected_first_lines.items():
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": "Give me a procurement overview and risks", "language": language},
        )
        assert response.status_code == 200, f"{language}: {response.text}"
        data = response.json()
        assert data["mode"] == "live_data_read_only"
        assert data["answer"].splitlines()[0].startswith(expected), language


def test_copilot_rejects_locales_not_in_nova_language_registry(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["a"])
    for language in ("bn", "vi", "sw"):
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": "How does security work?", "language": language},
        )
        assert response.status_code == 422, f"{language}: {response.text}"


def test_copilot_recognizes_native_count_and_security_intents(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    examples = {
        "es": ("¿Cuántos módulos hay?", "¿Cómo funciona la seguridad?"),
        "zh": ("有多少个模块？", "安全和权限如何管理？"),
        "hi": ("कितने मॉड्यूल हैं?", "सुरक्षा और अनुमति कैसे काम करती है?"),
        "pt": ("Quantos módulos existem?", "Como funciona a segurança?"),
        "ru": ("Сколько модулей?", "Как работает безопасность?"),
        "de": ("Wie viele Module gibt es?", "Wie funktioniert die Sicherheit?"),
        "ja": ("モジュールはいくつありますか？", "セキュリティと権限はどうなっていますか？"),
        "ko": ("모듈이 몇 개 있나요?", "보안과 권한은 어떻게 작동하나요?"),
        "it": ("Quanti moduli ci sono?", "Come funziona la sicurezza?"),
        "tr": ("Kaç modül var?", "Güvenlik ve yetkiler nasıl çalışır?"),
        "id": ("Ada berapa modul?", "Bagaimana keamanan bekerja?"),
        "ur": ("کتنے ماڈیول ہیں؟", "سیکیورٹی اور اجازت کیسے کام کرتی ہے؟"),
        "fa": ("چند ماژول وجود دارد؟", "امنیت و مجوزها چگونه کار می‌کنند؟"),
        "fil": ("Ilang module ang mayroon?", "Paano gumagana ang seguridad?"),
        "pl": ("Ile jest modułów?", "Jak działa bezpieczeństwo?"),
        "nl": ("Hoeveel modules zijn er?", "Hoe werkt de beveiliging?"),
        "cs": ("Kolik je modulů?", "Jak funguje zabezpečení?"),
        "sv": ("Hur många moduler finns det?", "Hur fungerar säkerheten?"),
    }
    for language, (count_question, security_question) in examples.items():
        count_response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": count_question, "language": language},
        )
        assert count_response.status_code == 200, f"{language}: {count_response.text}"
        assert count_response.json()["mode"] == "asi1_unavailable_local_fallback"
        security_response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": security_question, "language": language},
        )
        assert security_response.status_code == 200, f"{language}: {security_response.text}"
        assert security_response.json()["mode"] == "asi1_unavailable_local_fallback"
        assert security_response.json()["answer"].strip()


@pytest.mark.parametrize(
    ("message", "fallback", "expected"),
    [
        ("ما عدد الموردين النشطين؟", "en", "ar"),
        ("¿Cuántos proveedores activos hay?", "en", "es"),
        ("Combien de fournisseurs actifs ?", "en", "fr"),
        ("Wie viele aktive Lieferanten gibt es?", "en", "de"),
        ("Сколько активных поставщиков?", "en", "ru"),
        ("请显示采购概览", "en", "zh"),
        ("सक्रिय आपूर्तिकर्ता कितने हैं?", "en", "hi"),
        ("فعال سپلائرز کتنے ہیں؟", "en", "ur"),
        ("تعداد تأمین‌کنندگان فعال چقدر است؟", "en", "fa"),
        ("¿Cuántos proveedores activos hay?", "ru", "es"),
        ("How many active suppliers are there?", "ar", "en"),
        ("give plan for purchase strategy", "en", "en"),
        ("purchase strategy and supplier management", "en", "en"),
        ("plano estratégico de compras e abastecimento", "en", "pt"),
    ],
)
def test_copilot_detects_message_language_independently(message, fallback, expected):
    assert detect_copilot_language(message, fallback) == expected


def test_copilot_answer_language_is_independent_of_interface_locale(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "اعرض ملخص المشتريات والمخاطر", "language": "en"},
    )
    assert response.status_code == 200, response.text
    answer = response.json()["answer"]
    assert any(0x0600 <= ord(ch) <= 0x06FF for ch in answer)


def test_copilot_understands_purchase_strategy_as_a_strategy_request(copilot_client, monkeypatch):
    client, ids, tokens, engine = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    with Session(engine) as db:
        owner_id = db.query(User.id).filter(User.email == "copilot-a@example.com").scalar()
        db.add(InventoryItem(company_id=ids["a"], sku="STEEL-01", name="Steel bar", unit="kg", minimum_stock=100, is_active=True, created_by=owner_id))
        supplier = ProcurementSupplier(company_id=ids["a"], name="Test Steel Ltd", is_active=True)
        db.add(supplier)
        db.flush()
        manual_po = ManualPurchaseOrder(
            company_id=ids["a"], supplier_id=supplier.id, po_number="MPO-TEST-001",
            currency="USD", subtotal=Decimal("2500"), total_amount=Decimal("2500"),
            supplier_name_snapshot="Test Steel Ltd", created_by=owner_id,
        )
        db.add(manual_po)
        db.flush()
        db.add(ManualPurchaseOrderItem(
            company_id=ids["a"],
            purchase_order_id=manual_po.id, item_description="Steel bar",
            category="Structural Steel", quantity=Decimal("10"), unit="MT",
            unit_price=Decimal("250"), line_total=Decimal("2500"), currency="USD",
        ))
        db.commit()
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "give plan for purchase strategy", "language": "en"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "live_data_read_only"
    assert data["data_source"] == "company_purchase_strategy_read_only"
    assert "Procurement Strategy & Supply Management Plan" in data["answer"]
    assert "Steel bar:" in data["answer"]
    assert "0 kg on hand vs. minimum 100" in data["answer"]
    assert "Recommended strategy — operating pillars" in data["answer"]
    assert "30 / 60 / 90-day execution roadmap" in data["answer"]
    assert "Procurement KPIs and definitions" in data["answer"]
    assert "Recorded purchase-order value by currency and status" in data["answer"]
    assert "Purchase-order line spend by category and currency" in data["answer"]
    assert "Supplier spend concentration by currency" in data["answer"]
    assert "Purchase orders: **1**" in data["answer"]
    assert "Test Steel Ltd" in data["answer"]
    assert "Structural Steel (USD)" in data["answer"]
    assert "2,500.00" in data["answer"]
    assert "/procurement/companies/" not in data["answer"]

    # A different tenant must not see the manual PO, supplier, category or value.
    auth(client, tokens["b"])
    other_company = client.post(
        f"/procurement/companies/{ids['b']}/copilot/chat",
        json={"message": "give plan for purchase strategy", "language": "en"},
    )
    assert other_company.status_code == 200, other_company.text
    other_answer = other_company.json()["answer"]
    assert "Test Steel Ltd" not in other_answer
    assert "Structural Steel" not in other_answer
    assert "2,500.00" not in other_answer
    assert "Purchase orders: **0**" in other_answer


def test_copilot_strategy_intent_handles_typos_and_arabic(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    for message, language in (
        ("give plan for purcahse stratgey", "en"),
        ("أعطني خطة لاستراتيجية المشتريات", "ar"),
        ("create a sourcing roadmap", "en"),
        ("estrategia de compras", "es"),
        ("reduce procurement costs and improve supplier performance", "en"),
        ("make purchasing more efficient", "en"),
        ("استراتيجية التوريد ورفع كفاءة المشتريات", "ar"),
        ("efficacité et optimisation des achats", "fr"),
        ("strategic sourcing roadmap", "en"),
        ("خطة استراتيجية للمشتريات وخفض التكاليف", "ar"),
        ("تحسين إدارة الموردين والمخزون", "ar"),
        ("plan stratégique des achats", "fr"),
        ("采购策略和降低采购成本", "zh"),
        ("plano de compras e redução de custos", "pt"),
        ("Einkaufsstrategie und Effizienz", "de"),
        ("satın alma planı ve verimlilik", "tr"),
        ("rencana pengadaan dan efisiensi", "id"),
        ("خریداری کی حکمت عملی", "ur"),
        ("strategia zakupowa", "pl"),
        ("inköpsplan och effektivisering", "sv"),
        ("खरीद योजना और दक्षता", "hi"),
        ("調達戦略とコスト削減", "ja"),
        ("구매 전략 및 비용 절감", "ko"),
    ):
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": message, "language": language},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data_source"] == "company_purchase_strategy_read_only", f"strategy intent not recognized for: {message!r}; got {response.json()['data_source']!r}"


def test_copilot_strategy_followup_reuses_context_and_refreshes_evidence(copilot_client, monkeypatch):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])

    first = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "give plan for purchase strategy", "language": "en"},
    )
    assert first.status_code == 200, first.text
    conversation_id = first.json()["conversation_id"]

    followup = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "make it more detailed", "conversation_id": conversation_id},
    )
    assert followup.status_code == 200, followup.text
    assert followup.json()["data_source"] == "company_purchase_strategy_read_only"
    assert "30 / 60 / 90-day execution roadmap" in followup.json()["answer"]


def test_copilot_purchase_strategy_obeys_company_role_policy(copilot_client):
    client, ids, tokens, _ = copilot_client
    auth(client, tokens["employee"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": "give plan for purchase strategy", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "role_restricted"
    assert response.json()["data_source"] == "role_policy"



@pytest.mark.parametrize(
    ("language", "message", "expected_title", "expected_roadmap"),
    [
        ("es", "estrategia de compras y abastecimiento", "Plan estratégico de compras", "Hoja de ruta"),
        ("zh", "采购策略和供应管理计划", "采购与供应管理战略计划", "实施路线图"),
        ("hi", "खरीद योजना और दक्षता", "खरीद और आपूर्ति प्रबंधन", "कार्ययोजना"),
        ("pt", "plano estratégico de compras e abastecimento", "Plano estratégico de compras", "Roteiro de execução"),
        ("ru", "стратегический план закупок и поставок", "Стратегический план закупок", "План на 30 / 60 / 90 дней"),
        ("de", "Strategieplan für Einkauf und Lieferanten", "Strategieplan für Einkauf", "Umsetzungsplan"),
        ("ja", "調達戦略とサプライヤー管理計画", "調達・サプライヤー管理戦略計画", "実行計画"),
        ("ko", "구매 전략 및 비용 절감", "구매 및 공급망 관리 전략 계획", "실행 로드맵"),
        ("it", "strategia acquisti", "Piano strategico degli acquisti", "Piano di attuazione"),
        ("tr", "satın alma ve tedarik yönetimi stratejik planı", "Satın alma ve tedarik yönetimi", "uygulama yol haritası"),
        ("id", "rencana pengadaan", "Rencana strategis pengadaan", "Peta jalan pelaksanaan"),
        ("ur", "خریداری کی حکمت عملی اور ٹینڈر ٹیم", "خریداری اور سپلائی مینجمنٹ", "عملی نقشہ"),
        ("fil", "istratehikong plano sa procurement at suplay", "Istratehikong plano sa procurement", "plano"),
        ("fa", "برنامه راهبردی خرید و تأمین و گزارش و چگونه", "برنامه راهبردی خرید", "نقشه راه اجرایی"),
    ],
)
def test_purchase_strategy_local_fallback_is_native_language(
    copilot_client, monkeypatch, language, message, expected_title, expected_roadmap
):
    client, ids, tokens, _ = copilot_client
    monkeypatch.delenv("NOVA_COPILOT_BASE_URL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_MODEL", raising=False)
    monkeypatch.delenv("NOVA_COPILOT_API_KEY", raising=False)
    auth(client, tokens["a"])
    response = client.post(
        f"/procurement/companies/{ids['a']}/copilot/chat",
        json={"message": message, "language": language},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["data_source"] == "company_purchase_strategy_read_only"
    assert data["read_only"] is True
    assert expected_title in data["answer"], language
    assert expected_roadmap in data["answer"], language
    assert "Days 1–30" not in data["answer"], language
    assert "Recommended strategy — operating pillars" not in data["answer"], language
    assert "Test Steel Ltd" not in data["answer"]
    assert "no data" not in data["answer"].casefold()


@pytest.mark.parametrize(
    "message",
    [
        "How should we build a procurement function from scratch?",
        "Design a procurement operating model and governance framework",
        "How can we diversify suppliers and protect continuity of supply?",
        "Create a category sourcing plan for critical construction materials",
        "Establish a purchasing department and supplier management process",
        "خطة لتأسيس إدارة المشتريات وتنويع الموردين",
        "كيف نضمن استمرارية التوريد ونقلل الاعتماد على مورد واحد؟",
        "حوكمة المشتريات وتطوير سلسلة الإمداد",
        "Plan pour renforcer la continuité des approvisionnements",
        "Diversification des fournisseurs et gouvernance des achats",
        "Plan de transformation de la fonction achats",
        "Plan de continuidad del suministro y diversificación de proveedores",
        "Lieferkettenresilienz und Lieferantendiversifizierung",
        "供应连续性和供应商多元化方案",
        "आपूर्ति निरंतरता और आपूर्तिकर्ता विविधीकरण योजना",
        "공급 연속성 및 공급업체 다변화 전략",
        "調達の継続性とサプライヤーの多様化計画",
    ],
)
def test_copilot_recognizes_strategy_without_literal_strategy_keyword(message):
    assert _is_purchase_strategy_request(message), message


@pytest.mark.parametrize(
    "message",
    [
        "What time is it?",
        "Write a general company org chart",
        "Explain what a purchase order is",
        "Show me today's weather",
    ],
)
def test_copilot_does_not_route_unrelated_questions_to_strategy(message):
    assert not _is_purchase_strategy_request(message), message


def test_copilot_routes_general_business_questions_to_asi1_gateway(monkeypatch):
    from unittest.mock import MagicMock, patch

    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://nova-procurement-agents.onrender.com")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    fake_response = MagicMock()
    fake_response.json.return_value = {"answer": "A practical finance and operations answer.", "provider": "ASI:One", "model": "asi1", "status": "completed"}
    fake_client = MagicMock()
    fake_client.__enter__.return_value.post.return_value = fake_response

    with patch("app.procurement.copilot.httpx.Client", return_value=fake_client):
        answer = _provider_answer(
            [{"role": "user", "content": "How can our finance team improve cash-flow forecasting?"}],
            {"company_modules": []}, "en", "finance_manager",
        )

    assert answer == "A practical finance and operations answer."
    call = fake_client.__enter__.return_value.post.call_args
    assert call.args[0].endswith("/api/copilot/answer")
    assert call.kwargs["json"]["task_type"] == "company_assistant"
    assert call.kwargs["json"]["role"] == "finance_manager"
    assert "No authorized live company records" in call.kwargs["json"]["evidence"]



def test_generic_company_overview_uses_cross_functional_assistant(copilot_client, monkeypatch):
    from unittest.mock import patch

    client, ids, tokens, _ = copilot_client
    monkeypatch.setenv("COPILOT_EXTERNAL_AI_COMPANY_IDS", ids["a"])
    captured = {}

    def fake_provider(messages, catalog, language, role, operational_context=None, task_type=None, company_evidence=None):
        captured["task_type"] = task_type
        captured["company_evidence"] = company_evidence
        return "Cross-functional company overview"

    auth(client, tokens["a"])
    with patch("app.procurement.copilot._provider_answer", side_effect=fake_provider):
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": "Give me a company overview", "language": "en"},
        )

    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "Cross-functional company overview"
    assert captured["task_type"] == "company_assistant"
    # Generic questions carry no company evidence bundle (batch-2 fix).
    assert captured["company_evidence"] is None


def test_cross_functional_company_evidence_is_tenant_scoped_and_role_aware(copilot_client):
    client, ids, tokens, engine = copilot_client
    with Session(engine) as db:
        member_a = db.scalar(select(CompanyMembership).where(CompanyMembership.company_id == ids["a"]))
        member_b = db.scalar(select(CompanyMembership).where(CompanyMembership.company_id == ids["b"]))
        supplier = ProcurementSupplier(company_id=ids["a"], name="Tenant A Supplier", is_active=True)
        warehouse = InventoryWarehouse(
            company_id=ids["a"], warehouse_code="WH-A", name="Main Warehouse",
            created_by=member_a.user_id,
        )
        item = InventoryItem(
            company_id=ids["a"], sku="SKU-A", name="Steel Bar", unit="kg",
            minimum_stock=Decimal("10"), created_by=member_a.user_id,
        )
        db.add_all([
            EmployeeProfile(company_id=ids["a"], membership_id=member_a.id, department="Finance"),
            EmployeeProfile(company_id=ids["b"], membership_id=member_b.id, department="Engineering"),
            supplier, warehouse, item,
        ])
        db.flush()
        invoice = AccountsInvoice(
            company_id=ids["a"], supplier_id=supplier.id, invoice_number="INV-A",
            currency="AED", subtotal=Decimal("100"), total_amount=Decimal("100"),
            original_filename="invoice.pdf", content_type="application/pdf",
            file_size=10, file_data=b"%PDF-test", uploaded_by=member_a.user_id,
        )
        db.add_all([
            invoice,
            InventoryBalance(
                company_id=ids["a"], warehouse_id=warehouse.id, item_id=item.id,
                quantity=Decimal("25"),
            ),
            ManualPurchaseOrder(
                company_id=ids["a"], supplier_id=supplier.id, po_number="MPO-A",
                status="issued", currency="AED", subtotal=Decimal("50"),
                tax_amount=Decimal("0"), discount_amount=Decimal("0"),
                total_amount=Decimal("50"), supplier_name_snapshot="Tenant A Supplier",
                created_by=member_a.user_id,
            ),
        ])
        db.flush()
        db.add(AccountsInstallment(
            invoice_id=invoice.id, amount=Decimal("40"),
            due_date=date(2026, 12, 31), status="planned",
        ))
        db.commit()
        evidence = company_intelligence_evidence(db, ids["a"], "company_admin")
        hr = evidence["domains"]["human_resources"]
        assert hr["employee_profiles"] == 1
        assert hr["departments_from_employee_profiles"] == [
            {"department": "Finance", "employee_profiles": 1}
        ]
        assert "Engineering" not in str(evidence)
        finance = evidence["domains"]["finance_accounting"]
        assert finance["invoice_count"] == 1
        assert finance["installment_count"] == 1
        assert finance["installments_by_status_and_currency"] == [
            {"status": "planned", "currency": "AED", "count": 1, "total_amount": "40.0000"}
        ]
        assert finance["invoices_by_currency_and_status"][0]["total_amount"] == "100.0000"
        procurement = evidence["domains"]["procurement"]
        assert procurement["manual_purchase_orders"] == 1
        assert procurement["total_purchase_orders_across_both_workflows"] == 1
        inventory = evidence["domains"]["inventory_warehousing"]
        assert inventory["active_items"] == 1
        assert inventory["active_warehouses"] == 1
        assert inventory["on_hand_quantity_by_unit"][0]["quantity"] == "25.0000"

        employee_evidence = company_intelligence_evidence(db, ids["a"], "employee")
        assert employee_evidence["domains"]["human_resources"] == {
            "access": "not included for this role"
        }
        assert employee_evidence["domains"]["finance_accounting"] == {
            "access": "not included for this role"
        }
        # A member may see department-level structure, but not personal HR records.
        organization = employee_evidence["domains"]["organization_structure"]
        assert organization["department_count_from_employee_profiles"] == 1
        assert organization["departments"] == [
            {"department": "Finance", "employee_profiles": 1}
        ]
        assert "Engineering" not in str(organization)
        assert "leave_requests_by_status" not in str(organization)


def test_general_company_question_sends_scoped_data_to_asi_and_exposes_provider_status(copilot_client, monkeypatch):
    from unittest.mock import patch

    client, ids, tokens, engine = copilot_client
    monkeypatch.setenv("COPILOT_EXTERNAL_AI_COMPANY_IDS", ids["a"])
    with Session(engine) as db:
        member = db.scalar(select(CompanyMembership).where(CompanyMembership.company_id == ids["a"]))
        db.add(EmployeeProfile(company_id=ids["a"], membership_id=member.id, department="Operations"))
        db.add(ProcurementSupplier(company_id=ids["a"], name="Scoped Supplier", is_active=True))
        db.commit()

    captured = {}
    def fake_provider(messages, catalog, language, role, operational_context=None, task_type=None, company_evidence=None):
        captured.update({
            "task_type": task_type,
            "role": role,
            "company_evidence": company_evidence,
            "operational_context": operational_context,
        })
        return "ASI-backed company answer"

    auth(client, tokens["a"])
    with patch("app.procurement.copilot._provider_answer", side_effect=fake_provider):
        response = client.post(
            f"/procurement/companies/{ids['a']}/copilot/chat",
            json={"message": "How many suppliers are registered?", "language": "en"},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == "ASI-backed company answer"
    assert body["ai_provider"] == "ASI:One"
    assert body["ai_model"] == "asi1"
    assert body["ai_status"] == "connected"
    assert body["ai_used"] is True
    assert captured["task_type"] == "company_assistant"
    assert captured["role"] == "company_admin"
    assert captured["company_evidence"] is not None
    assert "Scoped Supplier" not in captured["company_evidence"] or "suppliers" in captured["company_evidence"]


def test_copilot_project_procurement_context_is_company_scoped_and_not_a_project_register(copilot_client):
    client, ids, tokens, engine = copilot_client
    with Session(engine) as db:
        member_a = db.scalar(select(CompanyMembership).where(CompanyMembership.company_id == ids["a"]))
        member_b = db.scalar(select(CompanyMembership).where(CompanyMembership.company_id == ids["b"]))
        request_a = PurchaseRequest(
            company_id=ids["a"], request_number="PR-A-PROJ",
            requested_by=member_a.user_id, status="approved",
        )
        request_b = PurchaseRequest(
            company_id=ids["b"], request_number="PR-B-PROJ",
            requested_by=member_b.user_id, status="approved",
        )
        db.add_all([request_a, request_b])
        db.flush()
        db.add_all([
            ProcurementRFQ(
                company_id=ids["a"], purchase_request_id=request_a.id,
                rfq_number="RFQ-A-PROJ", title="A project materials",
                project_name="Harone Site A", cost_center="CC-A",
                status="issued", created_by=member_a.user_id,
            ),
            ProcurementRFQ(
                company_id=ids["b"], purchase_request_id=request_b.id,
                rfq_number="RFQ-B-PROJ", title="B project materials",
                project_name="Confidential Site B", cost_center="CC-B",
                status="issued", created_by=member_b.user_id,
            ),
        ])
        db.commit()

        evidence = company_intelligence_evidence(db, ids["a"], "company_admin")
        project_context = evidence["domains"]["procurement"]["project_procurement_context"]
        assert project_context["rfqs_by_project_reference"] == [{
            "project_name": "Harone Site A",
            "cost_center": "CC-A",
            "status": "issued",
            "count": 1,
        }]
        assert project_context["purchase_orders_by_project_reference"] == []
        assert "Confidential Site B" not in str(project_context)
        assert "not a project" in project_context["coverage_note"].casefold()
        # Batch 7: project aggregates are connected (role-scoped);
        # payroll/individual salaries remain not connected.
        assert "projects" in evidence["domains"]
        assert any("Payroll" in item for item in evidence["not_connected"])

        employee_evidence = company_intelligence_evidence(db, ids["a"], "employee")
        assert employee_evidence["domains"]["procurement"] == {
            "access": "not included for this role"
        }
