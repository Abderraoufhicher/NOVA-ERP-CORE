from datetime import date, timedelta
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
from app.procurement.models import Company
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.bank_models import BankAccount, BankFXRevaluation
from app.procurement import bank_fx_revaluation, general_ledger


@pytest.fixture
def fx_context(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    user = User(phone="+971500000099", full_name="FX Test", hashed_password="test-password", role="client")
    company = Company(name="FX Test Company", country="AE", currency="AED")
    db.add_all([user, company])
    db.flush()
    today = date.today()
    period = FiscalPeriod(company_id=company.id, name="FX Period",
        start_date=today-timedelta(days=30), end_date=today+timedelta(days=30), status="open")
    bank_gl = LedgerAccount(company_id=company.id, code="1020", name="USD Bank",
        account_type="asset", normal_balance="debit", is_active=True)
    counter = LedgerAccount(company_id=company.id, code="4000", name="Sales",
        account_type="revenue", normal_balance="credit", is_active=True)
    fx_gain = LedgerAccount(company_id=company.id, code="7000", name="FX Gain",
        account_type="revenue", normal_balance="credit", system_key="fx_gain", is_active=True)
    fx_loss = LedgerAccount(company_id=company.id, code="7100", name="FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True)
    db.add_all([period, bank_gl, counter, fx_gain, fx_loss])
    db.flush()
    bank = BankAccount(company_id=company.id, account_code="USD-01", bank_name="Test Bank",
        display_name="USD Operating", currency="USD", ledger_account_id=bank_gl.id, status="active")
    source = JournalEntry(company_id=company.id, period_id=period.id, entry_number="JE-USD-OPEN",
        entry_date=today, description="USD bank opening transaction", currency="USD",
        base_currency="AED", exchange_rate=Decimal("3.5"), status="posted",
        reference_type="manual", idempotency_key=None, request_hash="b"*64, created_by=user.id,
        posted_by=user.id)
    db.add_all([bank, source])
    db.flush()
    db.add_all([
        JournalLine(company_id=company.id, entry_id=source.id, account_id=bank_gl.id,
            description="USD deposit", debit=100, credit=0, base_debit=350, base_credit=0),
        JournalLine(company_id=company.id, entry_id=source.id, account_id=counter.id,
            description="USD revenue", debit=0, credit=100, base_debit=0, base_credit=350),
    ])
    db.commit()
    monkeypatch.setattr(bank_fx_revaluation, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    monkeypatch.setattr(general_ledger, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    yield {"db": db, "user": user, "company": company, "period": period,
           "bank": bank, "bank_gl": bank_gl, "fx_gain": fx_gain, "fx_loss": fx_loss}
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _payload(ctx, rate):
    return bank_fx_revaluation.RevaluationPrepare(
        bank_account_id=ctx["bank"].id,
        valuation_date=date.today(),
        closing_rate=Decimal(rate),
        rate_source="approved_manual",
        rate_reference="approved treasury closing rate",
    )


def test_positive_revaluation_posts_base_only_and_preserves_foreign_quantity(fx_context):
    c = fx_context
    preview = bank_fx_revaluation.preview_revaluation(
        c["company"].id, _payload(c, "3.7"), c["user"], c["db"])
    assert Decimal(preview["delta_base"]) == Decimal("20.0000")
    prepared = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, _payload(c, "3.7"), c["user"], c["db"])
    assert prepared["status"] == "prepared"
    entry = c["db"].get(JournalEntry, prepared["journal_entry_id"])
    lines = c["db"].scalars(select(JournalLine).where(JournalLine.entry_id == entry.id)).all()
    assert len(lines) == 2
    assert all(line.is_base_only_valuation for line in lines)
    assert all(Decimal(str(line.debit)) == 0 and Decimal(str(line.credit)) == 0 for line in lines)
    posted = bank_fx_revaluation.post_revaluation(
        c["company"].id, prepared["id"], c["user"], c["db"])
    assert posted["status"] == "posted"
    foreign_lines = c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id == c["bank_gl"].id,
    )).all()
    assert sum((Decimal(str(x.debit)) - Decimal(str(x.credit)) for x in foreign_lines), Decimal("0")) == Decimal("100.0000")
    total_base = sum(
        (Decimal(str(x.base_debit)) - Decimal(str(x.base_credit))
         for x in c["db"].scalars(select(JournalLine).where(
             JournalLine.company_id == c["company"].id,
             JournalLine.account_id == c["bank_gl"].id,
         )).all()),
        Decimal("0"),
    )
    assert total_base == Decimal("370.0000")




def test_prepare_revaluation_rejects_target_outside_numeric_precision(fx_context):
    c = fx_context
    bank_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id == c["bank_gl"].id,
    ))
    counter_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id != c["bank_gl"].id,
    ))
    oversized = Decimal("90000000000000.0000")
    bank_line.debit = oversized
    bank_line.base_debit = oversized
    counter_line.credit = oversized
    counter_line.base_credit = oversized
    c["db"].commit()

    with pytest.raises(HTTPException, match="supported ledger precision"):
        bank_fx_revaluation.prepare_revaluation(
            c["company"].id, _payload(c, "2"), c["user"], c["db"],
        )

    assert c["db"].scalar(select(BankFXRevaluation.id).where(
        BankFXRevaluation.company_id == c["company"].id,
    )) is None
    assert c["db"].scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "bank_fx_revaluation",
    )) is None


def test_zero_delta_creates_audit_without_journal(fx_context):
    c = fx_context
    result = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, _payload(c, "3.5"), c["user"], c["db"])
    assert result["status"] == "no_change"
    assert result["journal_entry_id"] is None
    assert c["db"].scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "bank_fx_revaluation",
    )) is None


def test_revaluation_can_be_reversed_without_changing_foreign_balance(fx_context):
    c = fx_context
    prepared = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, _payload(c, "3.7"), c["user"], c["db"])
    bank_fx_revaluation.post_revaluation(
        c["company"].id, prepared["id"], c["user"], c["db"])
    reversal = bank_fx_revaluation.prepare_revaluation_reversal(
        c["company"].id, prepared["id"], c["period"].id, date.today(),
        c["user"], c["db"])
    general_ledger.post_entry(
        c["company"].id, reversal["reversal_entry_id"], c["user"], c["db"])
    audit = c["db"].get(BankFXRevaluation, prepared["id"])
    assert audit.status == "reversed"
    lines = c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id == c["bank_gl"].id,
    )).all()
    assert sum((Decimal(str(x.debit)) - Decimal(str(x.credit)) for x in lines), Decimal("0")) == Decimal("100.0000")
    assert sum((Decimal(str(x.base_debit)) - Decimal(str(x.base_credit)) for x in lines), Decimal("0")) == Decimal("350.0000")


def test_base_currency_bank_account_is_rejected(fx_context):
    c = fx_context
    c["bank"].currency = "AED"
    c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        bank_fx_revaluation.preview_revaluation(
            c["company"].id, _payload(c, "1.0"), c["user"], c["db"])
    assert exc.value.status_code == 422

def test_fx_journal_lookup_rejects_a_different_company(fx_context):
    ctx = fx_context
    journal = ctx["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == ctx["company"].id
    ))
    assert journal is not None
    assert bank_fx_revaluation._company_journal(
        ctx["db"], ctx["company"].id, journal.id
    ).id == journal.id
    assert bank_fx_revaluation._company_journal(
        ctx["db"], "another-company-id", journal.id
    ) is None

