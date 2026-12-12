"""H4: executing a cheque must settle its installment.

Before the fix, execute only flipped the cheque status, leaving the
installment "planned" so it could be paid again through the payment
endpoints (supplier paid twice).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, ProcurementSupplier
from app.procurement.accounts_models import (
    AccountsInstallment,
    AccountsInstallmentPayment,
    AccountsInvoice,
    ChequeRequest,
)
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry
from app.procurement import accounts


@pytest.fixture
def cheque_context(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    maker = User(phone="+971500000301", full_name="Cheque Maker", hashed_password="x", role="client")
    executor = User(phone="+971500000302", full_name="Cheque Executor", hashed_password="x", role="client")
    company = Company(name="Cheque Settlement Co", country="AE", currency="AED")
    db.add_all([maker, executor, company])
    db.flush()
    supplier = ProcurementSupplier(company_id=company.id, name="Cheque Supplier", supplier_code="CHQ-01")
    db.add(supplier)
    db.flush()
    invoice = AccountsInvoice(
        company_id=company.id, supplier_id=supplier.id, invoice_number="SUP-CHQ-01",
        invoice_date=datetime.now(timezone.utc), currency="AED",
        subtotal=Decimal("105"), tax_amount=Decimal("0"), total_amount=Decimal("105"),
        status="approved", match_status="not_matched", original_filename="supplier.pdf",
        content_type="application/pdf", file_size=4, file_data=b"test", uploaded_by=maker.id,
    )
    db.add(invoice)
    db.flush()
    period = FiscalPeriod(
        company_id=company.id, name="FY-CHQ",
        start_date=date.today() - timedelta(days=30),
        end_date=date.today() + timedelta(days=30), status="open",
    )
    db.add(period)
    db.flush()
    journal = JournalEntry(
        company_id=company.id, period_id=period.id, entry_number="JE-CHQ-01",
        entry_date=date.today(), description="Supplier invoice", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="c" * 64, created_by=maker.id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30), status="planned",
    )
    db.add_all([journal, installment])
    db.flush()
    request = ChequeRequest(
        company_id=company.id, invoice_id=invoice.id, installment_id=installment.id,
        request_number="CHQ-TEST-0001", supplier_name_snapshot=supplier.name,
        invoice_number_snapshot=invoice.invoice_number, amount=Decimal("105.0000"),
        currency="AED", reason="Supplier payment by cheque", status="approved",
        created_by=maker.id,
    )
    db.add(request)
    db.commit()
    monkeypatch.setattr(
        accounts, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"),
    )
    yield {
        "db": db, "maker": maker, "executor": executor, "company": company,
        "invoice": invoice, "installment": installment, "request": request,
    }
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _payments(c):
    return c["db"].scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == c["company"].id,
        AccountsInstallmentPayment.installment_id == c["installment"].id,
    )).all()


def _execute(c, cheque_number="10001"):
    return accounts.execute_cheque_request(
        c["company"].id, c["request"].id,
        accounts.ChequeRequestExecution(cheque_number=cheque_number),
        c["db"], c["executor"],
    )


def test_execute_cheque_settles_installment(cheque_context):
    c = cheque_context
    result = _execute(c)
    assert result["status"] == "executed"
    assert result["cheque_number"] == "10001"

    payments = _payments(c)
    assert len(payments) == 1
    payment = payments[0]
    assert Decimal(str(payment.amount)) == Decimal("105.0000")
    assert payment.status == "recorded_external"
    assert payment.external_payment_reference == "CHEQUE-CHQ-TEST-0001-10001"
    assert payment.currency == "AED"
    assert payment.recorded_by == c["executor"].id

    c["db"].refresh(c["installment"])
    assert c["installment"].status == "payment_pending_ledger"
    assert c["installment"].external_payment_reference == payment.external_payment_reference
    assert c["installment"].paid_at is not None
    assert accounts._active_installment_payment_total(
        c["db"], c["company"].id, c["installment"].id,
    ) == Decimal("105.0000")

    out = accounts._installment_out(c["installment"], c["db"])
    assert out["status"] == "payment_pending_ledger"
    assert out["pending_ledger_amount"] == "105.0000"

    eligible = accounts.list_cheque_eligible_invoices(
        c["company"].id, c["db"], c["executor"],
    )
    eligible_installments = [
        item for invoice in eligible for item in invoice["installments"]
    ]
    assert all(item["id"] != c["installment"].id for item in eligible_installments)


def test_payment_after_cheque_execution_is_rejected(cheque_context):
    c = cheque_context
    _execute(c)

    with pytest.raises(HTTPException) as partial:
        accounts.record_installment_partial_payment(
            c["company"].id, c["invoice"].id, c["installment"].id,
            accounts.InstallmentPaymentCreate(
                amount=Decimal("105.0000"),
                external_payment_reference="BANK-TRANSFER-AFTER-CHEQUE",
            ),
            c["db"], c["executor"],
        )
    assert partial.value.status_code == 409

    with pytest.raises(HTTPException) as legacy:
        accounts.record_installment_payment(
            c["company"].id, c["invoice"].id, c["installment"].id,
            accounts.PaymentRecord(external_payment_reference="BANK-TRANSFER-AFTER-CHEQUE-2"),
            c["db"], c["executor"],
        )
    assert legacy.value.status_code == 409
    assert len(_payments(c)) == 1


def test_payment_blocked_while_cheque_approved(cheque_context):
    c = cheque_context
    with pytest.raises(HTTPException) as partial:
        accounts.record_installment_partial_payment(
            c["company"].id, c["invoice"].id, c["installment"].id,
            accounts.InstallmentPaymentCreate(
                amount=Decimal("105.0000"),
                external_payment_reference="BANK-TRANSFER-WHILE-CHEQUE-APPROVED",
            ),
            c["db"], c["executor"],
        )
    assert partial.value.status_code == 409
    assert _payments(c) == []


def test_reexecute_is_idempotent(cheque_context):
    c = cheque_context
    first = _execute(c)
    second = _execute(c)
    assert second["status"] == "executed"
    assert second["executed_at"] == first["executed_at"]
    assert len(_payments(c)) == 1

    with pytest.raises(HTTPException) as different:
        _execute(c, cheque_number="10002")
    assert different.value.status_code == 409
    assert len(_payments(c)) == 1


def test_legacy_executed_cheque_settles_on_retry(cheque_context):
    c = cheque_context
    # Simulate a cheque executed before settlement recording existed.
    c["request"].status = "executed"
    c["request"].cheque_number = "10001"
    c["request"].executed_by = c["executor"].id
    c["request"].executed_at = datetime.now(timezone.utc)
    c["db"].commit()

    result = _execute(c)
    assert result["status"] == "executed"
    assert len(_payments(c)) == 1
    c["db"].refresh(c["installment"])
    assert c["installment"].status == "payment_pending_ledger"
