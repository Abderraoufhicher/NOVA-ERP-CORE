import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine, AccountsInstallment, AccountsInstallmentPayment, ChequeRequest
from app.procurement.general_ledger_models import LedgerAccount, FiscalPeriod, JournalEntry, JournalLine
from app.procurement.tax_models import CompanyTaxProfile, CompanyTaxCode, CompanyTaxRuleVersion
from app.procurement import accounts, tax, general_ledger
from app.procurement.inventory_models import InventoryWarehouse, InventoryBin, InventoryItem, InventoryMovement, InventoryBalance, InventoryValuationBalance, InventoryCostAdjustment, InventoryWACReplayAdjustment, ManualInventoryReceipt, ManualInventoryReceiptLine, InventoryCostTransaction, InventoryInvoiceCostSettlement
from app.procurement.inventory_costing import receive_cost, issue_cost, capitalize_nonrecoverable_tax, simulate_wac_replay, summarize_wac_replay, preview_nonrecoverable_inventory_tax_replay, transfer_cost, adjustment_in_cost


@pytest.fixture
def ap_tax_context(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db=Session(engine,expire_on_commit=False)
    maker=User(phone="+971500000081",full_name="AP Tax Maker",hashed_password="test",role="client")
    approver=User(phone="+971500000082",full_name="AP Tax Approver",hashed_password="test",role="client")
    company=Company(name="AP Tax Company",country="AE",currency="AED")
    db.add_all([maker,approver,company]);db.flush()
    db.add(CompanyMembership(
        company_id=company.id, user_id=maker.id, role="company_admin", is_active=True,
    ))
    db.flush()
    supplier=ProcurementSupplier(company_id=company.id,name="AP Tax Supplier",supplier_code="AP-TAX-01")
    db.add(supplier);db.flush()
    po=ManualPurchaseOrder(company_id=company.id,supplier_id=supplier.id,po_number="MPO-TAX-01",
        status="issued",currency="AED",subtotal=Decimal("100"),tax_amount=Decimal("0"),
        discount_amount=Decimal("0"),total_amount=Decimal("100"),supplier_name_snapshot=supplier.name,
        created_by=maker.id)
    db.add(po);db.flush()
    po_line=ManualPurchaseOrderItem(company_id=company.id,purchase_order_id=po.id,
        item_description="Professional service",quantity=Decimal("2"),unit="hour",
        unit_price=Decimal("50"),line_total=Decimal("100"),currency="AED")
    db.add(po_line);db.flush()
    input_account=LedgerAccount(company_id=company.id,code="1410",name="Recoverable Input Tax",
        account_type="asset",normal_balance="debit",is_active=True)
    payable=LedgerAccount(company_id=company.id,code="2100",name="Accounts Payable",
        account_type="liability",normal_balance="credit",system_key="accounts_payable",is_active=True)
    cost=LedgerAccount(company_id=company.id,code="6100",name="Professional Services",
        account_type="expense",normal_balance="debit",is_active=True)
    db.add_all([input_account,payable,cost]);db.flush()
    today=date.today()
    profile=CompanyTaxProfile(company_id=company.id,country_code="AE",filing_currency="AED",
        status="active",effective_from=today,created_by=maker.id,updated_by=maker.id)
    db.add(profile);db.flush()
    code=CompanyTaxCode(company_id=company.id,code="VAT-PUR-5",name="Purchase VAT test",
        regime_type="vat_gst",treatment="standard",supply_direction="purchase",
        recoverability_percent=Decimal("50"),price_inclusive_default=False,
        tax_point_basis="invoice_date",input_tax_account_id=input_account.id,created_by=maker.id)
    db.add(code);db.flush()
    rule=CompanyTaxRuleVersion(company_id=company.id,tax_code_id=code.id,version_number=1,
        effective_from=today,rate=Decimal("5"),calculation_method="percentage",
        rounding_mode="half_up",rounding_precision=2,price_inclusive=False,compound=False,
        status="active",created_by=maker.id,approved_by=approver.id,approved_at=datetime.now(timezone.utc))
    db.add(rule)
    invoice=AccountsInvoice(company_id=company.id,manual_purchase_order_id=po.id,supplier_id=supplier.id,
        invoice_number="SUP-TAX-01",invoice_date=datetime.now(timezone.utc),currency="AED",
        subtotal=Decimal("100"),tax_amount=Decimal("5"),total_amount=Decimal("105"),
        status="pending_review",match_status="not_matched",original_filename="supplier.pdf",
        content_type="application/pdf",file_size=4,file_data=b"test",uploaded_by=maker.id)
    db.add(invoice);db.commit()
    monkeypatch.setattr(accounts,"_member",lambda *args,**kwargs: None)
    monkeypatch.setattr(general_ledger,"require_company_access",lambda *args,**kwargs: SimpleNamespace(role="company_admin"))
    monkeypatch.setattr(accounts,"require_company_access",lambda *args,**kwargs: SimpleNamespace(role="company_admin"))
    yield {"db":db,"maker":maker,"approver":approver,"company":company,"supplier":supplier,
        "po":po,"po_line":po_line,"invoice":invoice,"code":code,"rule":rule,
        "input_account":input_account,"payable":payable,"cost":cost}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def test_ap_supplier_invoice_snapshots_tax_and_splits_recoverable_tax(ap_tax_context):
    c=ap_tax_context
    payload=accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
        manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
        unit_price=Decimal("50"),tax_code_id=c["code"].id)])
    lines=accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],payload)
    line=lines[0]
    assert Decimal(str(line.line_subtotal))==Decimal("100.0000")
    assert Decimal(str(line.tax_amount))==Decimal("5.00")
    assert Decimal(str(line.recoverable_tax_amount))==Decimal("2.50")
    assert Decimal(str(line.nonrecoverable_tax_amount))==Decimal("2.50")
    assert line.tax_rule_version_id==c["rule"].id
    assert line.tax_account_id_snapshot==c["input_account"].id
    c["invoice"].status="approved"
    period=FiscalPeriod(company_id=c["company"].id,name="FY-TEST",start_date=date.today()-timedelta(days=30),
        end_date=date.today()+timedelta(days=30),status="open")
    c["db"].add(period);c["db"].commit()
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=period.id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=line.id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal=c["db"].get(JournalEntry,result["id"])
    journal_lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==journal.id)).all()
    cost_line=next(x for x in journal_lines if x.account_id==c["cost"].id)
    input_line=next(x for x in journal_lines if x.account_id==c["input_account"].id)
    payable_line=next(x for x in journal_lines if x.account_id==c["payable"].id)
    assert Decimal(str(cost_line.debit))==Decimal("100.0000")
    nonrecoverable_line=next(x for x in journal_lines if x.description.startswith("Nonrecoverable input tax allocation"))
    assert Decimal(str(nonrecoverable_line.debit))==Decimal("2.5000")
    assert Decimal(str(input_line.debit))==Decimal("2.5000")
    assert Decimal(str(payable_line.credit))==Decimal("105.0000")


def test_ap_active_tax_profile_rejects_manual_tax_line(ap_tax_context):
    c=ap_tax_context
    payload=accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
        manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
        unit_price=Decimal("50"),tax_amount=Decimal("5"))])
    with pytest.raises(HTTPException) as exc:
        accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],payload)
    assert exc.value.status_code==422



def test_ap_tax_reconciliation_compares_snapshots_to_posted_gl(ap_tax_context, monkeypatch):
    c=ap_tax_context
    c["invoice"].status="approved"
    monkeypatch.setattr(tax,"access",lambda *args,**kwargs: c["company"])
    payload=accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
        manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
        unit_price=Decimal("50"),tax_code_id=c["code"].id)])
    line=accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],payload)[0]
    c["invoice"].status = "approved"
    period=FiscalPeriod(company_id=c["company"].id,name="FY-RECON",
        start_date=date.today()-timedelta(days=30),end_date=date.today()+timedelta(days=30),status="open")
    c["db"].add(period);c["db"].flush()
    journal=JournalEntry(company_id=c["company"].id,period_id=period.id,
        entry_number="JE-AP-TAX-RECON",entry_date=date.today(),description="AP tax reconciliation",
        currency="AED",base_currency="AED",exchange_rate=Decimal("1"),status="posted",
        reference_type="supplier_invoice",reference_id=c["invoice"].id,
        idempotency_key="ap-tax-recon-test",request_hash="a"*64,created_by=c["maker"].id)
    c["db"].add(journal);c["db"].flush()
    gl_line=JournalLine(company_id=c["company"].id,entry_id=journal.id,
        account_id=c["input_account"].id,description="Recoverable input VAT",
        debit=Decimal("2.50"),credit=Decimal("0"),base_debit=Decimal("2.50"),base_credit=Decimal("0"))
    c["db"].add_all([
        gl_line,
        JournalLine(company_id=c["company"].id,entry_id=journal.id,
            account_id=c["cost"].id,description=f"Nonrecoverable input tax allocation {line.id}",
            debit=Decimal("2.50"),credit=Decimal("0"),base_debit=Decimal("2.50"),base_credit=Decimal("0")),
    ])
    c["db"].commit()

    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    assert report["matched_count"]==1
    assert report["exception_count"]==0
    assert report["invoices"][0]["status"]=="matched"
    assert report["invoices"][0]["expected_recoverable_tax"][c["input_account"].id]=="2.5000"

    gl_line.base_debit=Decimal("2.40")
    gl_line.debit=Decimal("2.40")
    c["db"].commit()
    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    assert report["matched_count"]==0
    assert report["exception_count"]==1
    assert report["invoices"][0]["status"]=="mismatch"



def _prepare_inventory_tax_case(c, monkeypatch, issue_after_receipt=False):
    db, company, maker = c["db"], c["company"], c["maker"]
    warehouse = InventoryWarehouse(company_id=company.id, warehouse_code="TAX-WH",
        name="Tax capitalization warehouse", created_by=maker.id, is_active=True)
    item = InventoryItem(company_id=company.id, sku="TAX-INV-01",
        name="Tax capitalization item", unit="EA", minimum_stock=Decimal("0"),
        tracking_mode="none", created_by=maker.id, is_active=True)
    inventory_account = LedgerAccount(company_id=company.id, code="1200",
        name="Inventory", account_type="asset", normal_balance="debit",
        system_key="inventory", is_active=True)
    db.add_all([warehouse, item, inventory_account])
    db.flush()
    bin_row = db.scalar(select(InventoryBin).where(
        InventoryBin.company_id == company.id,
        InventoryBin.warehouse_id == warehouse.id,
        InventoryBin.is_default.is_(True),
    ))
    if bin_row is None:
        bin_row = InventoryBin(
            company_id=company.id, warehouse_id=warehouse.id, bin_code="TAX-DEFAULT",
            name="Default bin", is_default=True, is_active=True, created_by=maker.id,
        )
        db.add(bin_row)
        db.flush()
    period = FiscalPeriod(company_id=company.id, name="FY-INV-TAX",
        start_date=date.today()-timedelta(days=30),
        end_date=date.today()+timedelta(days=30), status="open")
    db.add(period)
    db.flush()
    receipt = InventoryMovement(company_id=company.id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_row.id, movement_type="receipt",
        quantity=Decimal("2"), created_by=maker.id)
    db.add(receipt)
    db.flush()
    db.add(InventoryBalance(
        company_id=company.id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_row.id, quantity=Decimal("2"),
    ))
    db.flush()
    receipt_tx = receive_cost(db, company_id=company.id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("2"),
        unit_price=Decimal("50"), purchase_currency="AED", exchange_rate=None,
        user_id=maker.id)
    monkeypatch.setattr(accounts, "_inventory_receipt_cost_for_po_line",
        lambda *args, **kwargs: {
            "quantity": Decimal("2"), "item_id": item.id,
            "transactions": [{"id": receipt_tx.id, "quantity": Decimal("2"),
                "total_cost": Decimal("100")}],
        })
    if issue_after_receipt:
        issue = InventoryMovement(company_id=company.id, warehouse_id=warehouse.id,
            item_id=item.id, bin_id=bin_row.id, movement_type="issue",
            quantity=Decimal("1"), created_by=maker.id)
        db.add(issue)
        db.flush()
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company.id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
        ).with_for_update())
        balance.quantity -= Decimal("1")
        db.flush()
        issue_cost(db, company_id=company.id, warehouse_id=warehouse.id,
            item_id=item.id, movement=issue, quantity=Decimal("1"), user_id=maker.id)
    payload=accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
        manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
        unit_price=Decimal("50"),tax_code_id=c["code"].id)])
    line=accounts._persist_invoice_lines(db,company.id,c["invoice"],payload)[0]
    c["invoice"].status="approved"
    db.flush()
    return {"warehouse":warehouse,"bin":bin_row,"item":item,"receipt_tx":receipt_tx,
        "line":line,"period":period,"inventory_account":inventory_account}


def test_grni_cannot_be_cleared_until_receipt_valuation_journal_is_posted(ap_tax_context):
    c=ap_tax_context
    db, company, maker = c["db"], c["company"], c["maker"]
    warehouse=InventoryWarehouse(company_id=company.id,warehouse_code="GRNI-WH",
        name="GRNI warehouse",created_by=maker.id,is_active=True)
    item=InventoryItem(company_id=company.id,sku="GRNI-ITEM",name="GRNI item",
        unit="hour",minimum_stock=Decimal("0"),tracking_mode="none",
        created_by=maker.id,is_active=True)
    db.add_all([warehouse,item]);db.flush()
    receipt=ManualInventoryReceipt(company_id=company.id,warehouse_id=warehouse.id,
        purchase_order_id=c["po"].id,receipt_number="GRNI-R-001",
        status="posted",received_by=maker.id)
    db.add(receipt);db.flush()
    receipt_line=ManualInventoryReceiptLine(company_id=company.id,receipt_id=receipt.id,
        purchase_order_id=c["po"].id,purchase_order_item_id=c["po_line"].id,item_id=item.id,
        quantity=Decimal("2"),unit="hour")
    db.add(receipt_line);db.flush()
    period=FiscalPeriod(company_id=company.id,name="FY-GRNI-POSTING",
        start_date=date.today()-timedelta(days=1),
        end_date=date.today()+timedelta(days=1),status="open")
    db.add(period);db.flush()
    bin_row = db.scalar(select(InventoryBin).where(
        InventoryBin.company_id == company.id,
        InventoryBin.warehouse_id == warehouse.id,
        InventoryBin.is_default.is_(True),
    ))
    if bin_row is None:
        bin_row = InventoryBin(company_id=company.id, warehouse_id=warehouse.id,
            bin_code="GRNI-DEFAULT", name="Default bin", is_default=True, created_by=maker.id)
        db.add(bin_row); db.flush()
    movement=InventoryMovement(company_id=company.id,warehouse_id=warehouse.id,
        item_id=item.id,bin_id=bin_row.id,movement_type="receipt",quantity=Decimal("2"),
        source_receipt_line_id=receipt_line.id,reference_type="manual_purchase_order",
        reference_id=c["po"].id,created_by=maker.id)
    db.add(movement);db.flush()
    db.add(InventoryBalance(company_id=company.id,warehouse_id=warehouse.id,
        item_id=item.id,bin_id=bin_row.id,quantity=Decimal("2")))
    db.flush()
    tx=receive_cost(db,company_id=company.id,warehouse_id=warehouse.id,
        item_id=item.id,movement=movement,quantity=Decimal("2"),
        unit_price=Decimal("50"),purchase_currency="AED",exchange_rate=None,
        user_id=maker.id)
    tx.source_currency = "USD"
    with pytest.raises(HTTPException) as fx_exc:
        accounts._inventory_receipt_cost_for_po_line(db,company.id,c["po_line"].id,True)
    assert fx_exc.value.status_code == 409
    assert "currency/exchange-rate" in fx_exc.value.detail
    tx.source_currency = "AED"
    db.flush()
    with pytest.raises(HTTPException) as exc:
        accounts._inventory_receipt_cost_for_po_line(db,company.id,c["po_line"].id,True)
    assert exc.value.status_code==409
    assert "both be posted" in exc.value.detail

    receipt_journal=db.get(JournalEntry,tx.journal_entry_id)
    receipt_journal.status="posted"
    db.flush()
    with pytest.raises(HTTPException) as status_exc:
        accounts._inventory_receipt_cost_for_po_line(db,company.id,c["po_line"].id,True)
    assert status_exc.value.status_code==409
    tx.accounting_status="posted"
    movement.quantity=Decimal("1")
    db.flush()
    with pytest.raises(HTTPException) as linkage_exc:
        accounts._inventory_receipt_cost_for_po_line(db,company.id,c["po_line"].id,True)
    assert linkage_exc.value.status_code==409
    assert "mismatched item, warehouse, or quantity" in linkage_exc.value.detail

    movement.quantity=Decimal("2")
    db.flush()
    result=accounts._inventory_receipt_cost_for_po_line(db,company.id,c["po_line"].id,True)
    assert result["quantity"]==Decimal("2")
    assert result["transactions"][0]["id"]==tx.id

    receipt_journal.reference_type = "manual"
    db.flush()
    with pytest.raises(HTTPException) as journal_link_exc:
        accounts._inventory_receipt_cost_for_po_line(db, company.id, c["po_line"].id, True)
    assert journal_link_exc.value.status_code == 409
    assert "journal link is missing or inconsistent" in journal_link_exc.value.detail


def test_supplier_invoice_posting_rejects_reversed_receipt_grni_journal(ap_tax_context, monkeypatch):
    c=ap_tax_context
    db, company, maker = c["db"], c["company"], c["maker"]
    monkeypatch.setattr(general_ledger, "_member", lambda *args, **kwargs: None)
    c["invoice"].status="approved"
    invoice_line=accounts._persist_invoice_lines(
        db,company.id,c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),
            unit="hour",unit_price=Decimal("50"),tax_code_id=c["code"].id)])
    )[0]
    period=FiscalPeriod(company_id=company.id,name="FY-RECEIPT-REVERSAL",
        start_date=date.today()-timedelta(days=1),
        end_date=date.today()+timedelta(days=1),status="open")
    warehouse=InventoryWarehouse(company_id=company.id,warehouse_code="REV-WH",
        name="Reversal warehouse",created_by=maker.id,is_active=True)
    item=InventoryItem(company_id=company.id,sku="REV-ITEM",name="Reversal item",
        unit="hour",minimum_stock=Decimal("0"),tracking_mode="none",
        created_by=maker.id,is_active=True)
    db.add_all([period,warehouse,item]);db.flush()
    movement=InventoryMovement(company_id=company.id,warehouse_id=warehouse.id,
        item_id=item.id,movement_type="receipt",quantity=Decimal("2"),created_by=maker.id)
    db.add(movement);db.flush()
    receipt_journal=JournalEntry(company_id=company.id,period_id=period.id,
        entry_number="JE-RECEIPT-REV-SOURCE",entry_date=date.today(),
        description="Posted receipt valuation",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="inventory_cost",
        reference_id=movement.id,request_hash="b"*64,created_by=maker.id)
    db.add(receipt_journal);db.flush()
    cost_tx=InventoryCostTransaction(company_id=company.id,warehouse_id=warehouse.id,
        item_id=item.id,movement_id=movement.id,movement_type="receipt",
        journal_entry_id=receipt_journal.id,accounting_status="posted",currency="AED",
        quantity=Decimal("2"),unit_cost=Decimal("50"),total_cost=Decimal("100"),
        quantity_before=Decimal("0"),quantity_after=Decimal("2"),
        value_before=Decimal("0"),value_after=Decimal("100"),created_by=maker.id)
    db.add(cost_tx);db.flush()
    reversal=JournalEntry(company_id=company.id,period_id=period.id,
        entry_number="JE-RECEIPT-REV-POSTED",entry_date=date.today(),
        description="Receipt reversal",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="reversal",
        reference_id=receipt_journal.id,request_hash="c"*64,created_by=maker.id)
    invoice_journal=JournalEntry(company_id=company.id,period_id=period.id,
        entry_number="JE-AP-RECEIPT-REV",entry_date=date.today(),
        description="Supplier invoice",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="draft",reference_type="supplier_invoice",
        reference_id=c["invoice"].id,request_hash="d"*64,created_by=maker.id)
    db.add_all([reversal,invoice_journal]);db.flush()
    db.add_all([
        JournalLine(company_id=company.id,entry_id=invoice_journal.id,
            account_id=c["cost"].id,description="Expense",debit=Decimal("100"),
            credit=Decimal("0"),base_debit=Decimal("100"),base_credit=Decimal("0")),
        JournalLine(company_id=company.id,entry_id=invoice_journal.id,
            account_id=c["payable"].id,description="Payable",debit=Decimal("0"),
            credit=Decimal("100"),base_debit=Decimal("0"),base_credit=Decimal("100")),
    ])
    db.add(InventoryInvoiceCostSettlement(company_id=company.id,
        invoice_id=c["invoice"].id,invoice_line_id=invoice_line.id,
        po_line_id=c["po_line"].id,
        manual_purchase_order_id=c["po"].id,
        manual_purchase_order_item_id=c["po_line"].id,
        item_id=item.id,quantity=Decimal("2"),
        currency="AED",exchange_rate=Decimal("1"),
        receipt_cost_allocations=[{"cost_transaction_id":cost_tx.id,
            "quantity":"2","amount_base":"100"}],
        grni_amount_base=Decimal("100"),invoice_amount_base=Decimal("100"),
        price_variance_base=Decimal("0"),journal_entry_id=invoice_journal.id,
        created_by=maker.id))
    db.flush()
    with pytest.raises(HTTPException) as exc:
        general_ledger.post_entry(company.id,invoice_journal.id,maker,db)
    assert exc.value.status_code==409
    assert "receipt journal has been reversed" in exc.value.detail
    assert db.get(JournalEntry,invoice_journal.id).status=="draft"


def test_ap_nonrecoverable_inventory_tax_capitalizes_into_wac_without_quantity_movement(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch)
    pool=c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id==c["company"].id,
        InventoryValuationBalance.warehouse_id==inv["warehouse"].id,
        InventoryValuationBalance.item_id==inv["item"].id))
    assert pool.quantity==Decimal("2.0000")
    assert pool.total_cost==Decimal("100.0000")
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    c["db"].refresh(pool)
    assert pool.quantity==Decimal("2.0000")
    assert pool.total_cost==Decimal("102.5000")
    assert pool.average_unit_cost==Decimal("51.25000000")
    adjustment=c["db"].scalar(select(InventoryCostAdjustment).where(
        InventoryCostAdjustment.invoice_line_id==inv["line"].id))
    assert adjustment is not None
    assert adjustment.amount_base==Decimal("2.5000")
    assert adjustment.quantity_basis==Decimal("2.0000")
    journal_lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==result["id"])).all()
    capitalized=next(x for x in journal_lines if x.account_id==inv["inventory_account"].id)
    assert capitalized.debit==Decimal("2.5000")
    assert adjustment.journal_entry_id==result["id"]

    monkeypatch.setattr(general_ledger,"_member",lambda *args,**kwargs: None)
    general_ledger.delete_draft_entry(c["company"].id,result["id"],c["maker"],c["db"])
    c["db"].refresh(pool)
    assert pool.quantity==Decimal("2.0000")
    assert pool.total_cost==Decimal("100.0000")
    assert pool.average_unit_cost==Decimal("50.00000000")
    assert c["db"].scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.invoice_line_id==inv["line"].id)) is None


def test_ap_nonrecoverable_inventory_tax_replays_issued_stock_and_splits_ap_journal(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch,issue_after_receipt=True)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    audit=c["db"].scalar(select(InventoryWACReplayAdjustment).where(
        InventoryWACReplayAdjustment.invoice_line_id==inv["line"].id))
    assert audit is not None
    assert audit.inventory_delta_base==Decimal("1.2500")
    assert audit.cogs_delta_base==Decimal("1.2500")
    assert audit.tax_amount_base==Decimal("2.5000")
    pool=c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id==c["company"].id,
        InventoryValuationBalance.warehouse_id==inv["warehouse"].id,
        InventoryValuationBalance.item_id==inv["item"].id))
    assert pool.quantity==Decimal("1.0000")
    assert pool.total_cost==Decimal("51.2500")
    lines=c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.entry_id==result["id"])).all()
    inventory_account=c["db"].scalar(select(LedgerAccount).where(
        LedgerAccount.company_id==c["company"].id,LedgerAccount.system_key=="inventory"))
    cogs_account=c["db"].scalar(select(LedgerAccount).where(
        LedgerAccount.company_id==c["company"].id,LedgerAccount.system_key=="cogs"))
    assert sum((line.base_debit for line in lines if line.account_id==inventory_account.id),Decimal("0"))==Decimal("1.2500")
    assert sum((line.base_debit for line in lines if line.account_id==cogs_account.id),Decimal("0"))==Decimal("1.2500")
    assert c["db"].scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.invoice_line_id==inv["line"].id)) is None



def test_ap_draft_inventory_tax_cannot_be_deleted_after_stock_moves_out(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    issue=InventoryMovement(company_id=c["company"].id,warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id,movement_type="issue",quantity=Decimal("1"),
        created_by=c["maker"].id)
    c["db"].add(issue);c["db"].flush()
    physical_balance = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
    ).with_for_update())
    physical_balance.quantity -= Decimal("1")
    c["db"].flush()
    issue_cost(c["db"],company_id=c["company"].id,warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id,movement=issue,quantity=Decimal("1"),user_id=c["maker"].id)
    monkeypatch.setattr(general_ledger,"_member",lambda *args,**kwargs: None)
    with pytest.raises(HTTPException) as error:
        general_ledger.delete_draft_entry(c["company"].id,result["id"],c["maker"],c["db"])
    assert error.value.status_code==409
    c["db"].rollback()
    adjustment=c["db"].scalar(select(InventoryCostAdjustment).where(
        InventoryCostAdjustment.invoice_line_id==inv["line"].id))
    assert adjustment is not None



def test_ap_tax_reconciliation_includes_inventory_tax_capitalization(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal=c["db"].get(JournalEntry,result["id"])
    journal.status="posted"
    c["db"].commit()
    monkeypatch.setattr(tax,"access",lambda *args,**kwargs:c["company"])
    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    invoice_report=report["invoices"][0]
    assert invoice_report["status"]=="matched"
    assert invoice_report["expected_nonrecoverable_inventory_tax_base"]=="2.5000"
    assert invoice_report["capitalized_inventory_tax_base"]=="2.5000"
    assert invoice_report["gl_inventory_tax_base"]=="2.5000"
    assert invoice_report["inventory_adjustment_difference_base"]=="0.0000"
    assert invoice_report["inventory_gl_difference_base"]=="0.0000"



def test_ap_inventory_tax_rejects_duplicate_receipt_allocations_over_original_quantity(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    allocation = {"cost_transaction_id": inv["receipt_tx"].id, "quantity": "1.5"}
    with pytest.raises(HTTPException) as error:
        capitalize_nonrecoverable_tax(
            c["db"],
            company_id=c["company"].id,
            item_id=inv["item"].id,
            invoice_id=c["invoice"].id,
            invoice_line_id=inv["line"].id,
            receipt_allocations=[allocation, allocation],
            amount_base=Decimal("2.50"),
            journal_entry_id="not-created",
            user_id=c["maker"].id,
        )
    assert error.value.status_code == 409
    pool = c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == c["company"].id,
        InventoryValuationBalance.warehouse_id == inv["warehouse"].id,
        InventoryValuationBalance.item_id == inv["item"].id,
    ))
    assert pool.quantity == Decimal("2.0000")
    assert pool.total_cost == Decimal("100.0000")
    assert c["db"].scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.invoice_line_id == inv["line"].id
    )) is None


def test_wac_replay_propagates_receipt_tax_through_issue_transfer_and_return():
    transactions = [
        {"id": "ct-r", "movement_id": "m-r", "warehouse_id": "wh-a", "item_id": "item",
         "currency": "AED", "movement_type": "receipt", "quantity": "10", "total_cost": "100",
         "created_at": "2026-01-01T09:00:00+00:00"},
        {"id": "ct-i", "movement_id": "m-i", "warehouse_id": "wh-a", "item_id": "item",
         "currency": "AED", "movement_type": "issue", "quantity": "4", "total_cost": "40",
         "created_at": "2026-01-02T09:00:00+00:00"},
        {"id": "ct-to", "movement_id": "m-to", "warehouse_id": "wh-a", "item_id": "item",
         "currency": "AED", "movement_type": "transfer_out", "quantity": "2", "total_cost": "20",
         "created_at": "2026-01-03T09:00:00+00:00"},
        {"id": "ct-ti", "movement_id": "m-ti", "reference_movement_id": "m-to",
         "warehouse_id": "wh-b", "item_id": "item", "currency": "AED",
         "movement_type": "transfer_in", "quantity": "2", "total_cost": "20",
         "created_at": "2026-01-03T09:00:01+00:00"},
        {"id": "ct-ret", "movement_id": "m-ret", "reference_movement_id": "m-i",
         "warehouse_id": "wh-a", "item_id": "item", "currency": "AED",
         "movement_type": "stock_return", "quantity": "1", "total_cost": "10",
         "created_at": "2026-01-04T09:00:00+00:00"},
        {"id": "ct-bi", "movement_id": "m-bi", "warehouse_id": "wh-b", "item_id": "item",
         "currency": "AED", "movement_type": "issue", "quantity": "1", "total_cost": "10",
         "created_at": "2026-01-05T09:00:00+00:00"},
    ]

    replay = simulate_wac_replay(transactions, {"ct-r": Decimal("10")})
    by_id = {row["movement_id"]: row for row in replay}

    assert by_id["m-r"]["new_total_cost"] == Decimal("110.0000")
    assert by_id["m-i"]["new_total_cost"] == Decimal("44.0000")
    assert by_id["m-to"]["new_total_cost"] == Decimal("22.0000")
    assert by_id["m-ti"]["new_total_cost"] == Decimal("22.0000")
    assert by_id["m-ret"]["new_total_cost"] == Decimal("11.0000")
    assert by_id["m-bi"]["new_total_cost"] == Decimal("11.0000")
    assert by_id["m-i"]["cost_delta"] == Decimal("4.0000")
    assert by_id["m-to"]["cost_delta"] == Decimal("2.0000")
    assert by_id["m-bi"]["cost_delta"] == Decimal("1.0000")


def test_wac_replay_rejects_transfer_without_source_valuation():
    transactions = [{
        "id": "ct-ti", "movement_id": "m-ti", "reference_movement_id": "missing",
        "warehouse_id": "wh-b", "item_id": "item", "currency": "AED",
        "movement_type": "transfer_in", "quantity": "1", "total_cost": "10",
        "created_at": "2026-01-01T09:00:00+00:00",
    }]
    with pytest.raises(ValueError, match="no earlier valued transfer-out"):
        simulate_wac_replay(transactions)


def test_wac_replay_rejects_return_quantity_above_replayed_issue():
    transactions = [
        {"id": "ct-r", "movement_id": "m-r", "warehouse_id": "wh-a", "item_id": "item",
         "currency": "AED", "movement_type": "receipt", "quantity": "1", "total_cost": "10",
         "created_at": "2025-12-31T09:00:00+00:00"},
        {"id": "ct-i", "movement_id": "m-i", "warehouse_id": "wh-a", "item_id": "item",
         "currency": "AED", "movement_type": "issue", "quantity": "1", "total_cost": "10",
         "created_at": "2026-01-01T09:00:00+00:00"},
        {"id": "ct-r1", "movement_id": "m-r1", "reference_movement_id": "m-i",
         "warehouse_id": "wh-a", "item_id": "item", "currency": "AED",
         "movement_type": "stock_return", "quantity": "1", "total_cost": "10",
         "created_at": "2026-01-02T09:00:00+00:00"},
        {"id": "ct-r2", "movement_id": "m-r2", "reference_movement_id": "m-i",
         "warehouse_id": "wh-a", "item_id": "item", "currency": "AED",
         "movement_type": "stock_return", "quantity": "0.1", "total_cost": "1",
         "created_at": "2026-01-03T09:00:00+00:00"},
    ]
    with pytest.raises(ValueError, match="exceed original issue quantity"):
        simulate_wac_replay(transactions)



def test_wac_replay_summary_separates_inventory_cogs_and_transfer_neutrality():
    transactions = [
        {"id":"ct-r","movement_id":"m-r","warehouse_id":"wh-a","item_id":"item","currency":"AED",
         "movement_type":"receipt","quantity":"10","total_cost":"100","value_after":"100",
         "created_at":"2026-01-01T09:00:00+00:00"},
        {"id":"ct-i","movement_id":"m-i","warehouse_id":"wh-a","item_id":"item","currency":"AED",
         "movement_type":"issue","quantity":"4","total_cost":"40","value_after":"60",
         "created_at":"2026-01-02T09:00:00+00:00"},
        {"id":"ct-to","movement_id":"m-to","warehouse_id":"wh-a","item_id":"item","currency":"AED",
         "movement_type":"transfer_out","quantity":"2","total_cost":"20","value_after":"40",
         "created_at":"2026-01-03T09:00:00+00:00"},
        {"id":"ct-ti","movement_id":"m-ti","reference_movement_id":"m-to","warehouse_id":"wh-b","item_id":"item","currency":"AED",
         "movement_type":"transfer_in","quantity":"2","total_cost":"20","value_after":"20",
         "created_at":"2026-01-03T09:00:01+00:00"},
        {"id":"ct-ret","movement_id":"m-ret","reference_movement_id":"m-i","warehouse_id":"wh-a","item_id":"item","currency":"AED",
         "movement_type":"stock_return","quantity":"1","total_cost":"10","value_after":"50",
         "created_at":"2026-01-04T09:00:00+00:00"},
        {"id":"ct-bi","movement_id":"m-bi","warehouse_id":"wh-b","item_id":"item","currency":"AED",
         "movement_type":"issue","quantity":"1","total_cost":"10","value_after":"10",
         "created_at":"2026-01-05T09:00:00+00:00"},
    ]
    replay = simulate_wac_replay(transactions, {"ct-r": Decimal("10")})
    summary = summarize_wac_replay(transactions, replay)
    assert summary["inventory_delta"] == Decimal("6.0000")
    assert summary["cogs_delta"] == Decimal("4.0000")
    assert summary["transfer_net_delta"] == Decimal("0.0000")
    assert summary["posting_ready"] is False
    assert len(summary["warehouse_deltas"]) == 2


def test_wac_replay_summary_rejects_unbalanced_transfer_deltas():
    transactions = [
        {"movement_id":"m-to","value_after":"8"},
        {"movement_id":"m-ti","value_after":"12"},
    ]
    replay = [
        {"movement_id":"m-to","warehouse_id":"wh-a","item_id":"item","currency":"AED",
         "movement_type":"transfer_out","cost_delta":"2","value_after":"6"},
        {"movement_id":"m-ti","warehouse_id":"wh-b","item_id":"item","currency":"AED",
         "movement_type":"transfer_in","cost_delta":"3","value_after":"15"},
    ]
    with pytest.raises(ValueError, match="not neutral"):
        summarize_wac_replay(transactions, replay)


def test_wac_replay_summary_requires_original_value_snapshots():
    with pytest.raises(ValueError, match="Missing immutable value_after"):
        summarize_wac_replay(
            [{"movement_id":"m-r"}],
            [{"movement_id":"m-r","warehouse_id":"wh-a","item_id":"item","currency":"AED",
              "movement_type":"receipt","cost_delta":"1","value_after":"1"}],
        )



def test_wac_replay_summary_rejects_transfer_out_without_matching_incoming():
    transactions = [{
        "movement_id":"m-to","warehouse_id":"wh-a","item_id":"item","currency":"AED",
        "movement_type":"transfer_out","quantity":"1","total_cost":"10","value_after":"0",
        "created_at":"2026-01-01T09:00:00+00:00",
    }]
    replay = [{
        "movement_id":"m-to","warehouse_id":"wh-a","item_id":"item","currency":"AED",
        "movement_type":"transfer_out","quantity":Decimal("1"),"cost_delta":Decimal("0"),
        "value_after":Decimal("0"),
    }]
    with pytest.raises(ValueError, match="exactly one transfer-in"):
        summarize_wac_replay(transactions, replay)


def test_historical_wac_tax_preview_splits_delta_between_remaining_stock_and_cogs(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch, issue_after_receipt=True)
    physical = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
        InventoryBalance.bin_id == inv["bin"].id,
    ))
    assert physical is not None
    physical.quantity = Decimal("1")
    c["db"].flush()
    pool = c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == c["company"].id,
        InventoryValuationBalance.warehouse_id == inv["warehouse"].id,
        InventoryValuationBalance.item_id == inv["item"].id,
    ))
    before_value = Decimal(str(pool.total_cost))
    before_adjustments = c["db"].scalar(select(func.count(InventoryCostAdjustment.id))) or 0
    before_journals = c["db"].scalar(select(func.count(JournalEntry.id))) or 0

    preview = preview_nonrecoverable_inventory_tax_replay(
        c["db"], company_id=c["company"].id, item_id=inv["item"].id,
        invoice_line_id=inv["line"].id,
        receipt_allocations=[{
            "cost_transaction_id": inv["receipt_tx"].id, "quantity": "2",
        }],
        amount_base=Decimal("2.50"),
    )

    assert preview["preview_only"] is True
    assert preview["posting_ready"] is False
    assert preview["inventory_delta"] == Decimal("1.2500")
    assert preview["cogs_delta"] == Decimal("1.2500")
    assert preview["transfer_net_delta"] == Decimal("0.0000")
    assert preview["warehouse_deltas"][0]["replayed_quantity"] == Decimal("1.0000")
    assert Decimal(str(pool.total_cost)) == before_value
    assert (c["db"].scalar(select(func.count(InventoryCostAdjustment.id))) or 0) == before_adjustments
    assert (c["db"].scalar(select(func.count(JournalEntry.id))) or 0) == before_journals


def test_historical_wac_tax_preview_rejects_physical_stock_mismatch(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    physical = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
        InventoryBalance.bin_id == inv["bin"].id,
    ))
    assert physical is not None
    physical.quantity = Decimal("1")
    c["db"].flush()

    with pytest.raises(HTTPException) as error:
        preview_nonrecoverable_inventory_tax_replay(
            c["db"], company_id=c["company"].id, item_id=inv["item"].id,
            invoice_line_id=inv["line"].id,
            receipt_allocations=[{
                "cost_transaction_id": inv["receipt_tx"].id, "quantity": "2",
            }],
            amount_base=Decimal("2.50"),
        )
    assert error.value.status_code == 409
    assert "Physical stock quantity differs" in str(error.value.detail)


def test_accounts_inventory_tax_preview_route_is_read_only_and_uses_invoice_tax_snapshot(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    monkeypatch.setattr(accounts, "_member", lambda *args, **kwargs: None)

    preview = accounts.preview_invoice_inventory_tax_replay(
        company_id=c["company"].id,
        invoice_id=c["invoice"].id,
        invoice_line_id=inv["line"].id,
        payload=accounts.InventoryTaxReplayPreviewInput(exchange_rate=Decimal("1")),
        user=c["maker"],
        db=c["db"],
    )

    assert preview["tax_amount_base"] == Decimal("2.5000")
    assert preview["inventory_delta"] == Decimal("2.5000")
    assert preview["posting_ready"] is False
    pool = c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == c["company"].id,
        InventoryValuationBalance.warehouse_id == inv["warehouse"].id,
        InventoryValuationBalance.item_id == inv["item"].id,
    ))
    assert pool.total_cost == Decimal("100.0000")
    assert c["db"].scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.invoice_line_id == inv["line"].id
    )) is None


def test_historical_wac_tax_preview_rejects_unpriced_inventory_movements(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    unpriced = InventoryMovement(
        company_id=c["company"].id, warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id, movement_type="issue",
        quantity=Decimal("1"), created_by=c["maker"].id,
    )
    c["db"].add(unpriced)
    c["db"].flush()

    with pytest.raises(HTTPException) as error:
        preview_nonrecoverable_inventory_tax_replay(
            c["db"], company_id=c["company"].id, item_id=inv["item"].id,
            invoice_line_id=inv["line"].id,
            receipt_allocations=[{
                "cost_transaction_id": inv["receipt_tx"].id, "quantity": "2",
            }],
            amount_base=Decimal("2.50"),
        )
    assert error.value.status_code == 409
    assert "movement history and immutable WAC cost transactions" in str(error.value.detail)


def test_historical_wac_tax_preview_preserves_company_value_across_warehouse_transfer(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    destination = InventoryWarehouse(
        company_id=c["company"].id, warehouse_code="TAX-WH-2",
        name="Tax transfer destination", created_by=c["maker"].id, is_active=True,
    )
    c["db"].add(destination)
    c["db"].flush()
    outgoing = InventoryMovement(
        company_id=c["company"].id, warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id, movement_type="transfer_out",
        quantity=Decimal("1"), created_by=c["maker"].id,
    )
    incoming = InventoryMovement(
        company_id=c["company"].id, warehouse_id=destination.id,
        item_id=inv["item"].id, movement_type="transfer_in",
        quantity=Decimal("1"), created_by=c["maker"].id,
    )
    transfer_reference = "TAX-TRANSFER-001"
    outgoing.reference_type = incoming.reference_type = "stock_transfer"
    outgoing.reference_id = incoming.reference_id = transfer_reference
    c["db"].add_all([outgoing, incoming])
    c["db"].flush()
    source_balance = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
    ).with_for_update())
    source_balance.quantity -= Decimal("1")
    destination_bin = c["db"].scalar(select(InventoryBin).where(
        InventoryBin.company_id == c["company"].id,
        InventoryBin.warehouse_id == destination.id,
        InventoryBin.is_default.is_(True),
    ))
    if destination_bin is None:
        destination_bin = InventoryBin(
            company_id=c["company"].id, warehouse_id=destination.id,
            bin_code="TRANSFER-DEST", name="Default bin", is_default=True, created_by=c["maker"].id,
        )
        c["db"].add(destination_bin); c["db"].flush()
    c["db"].add(InventoryBalance(
        company_id=c["company"].id, warehouse_id=destination.id,
        item_id=inv["item"].id, bin_id=destination_bin.id, quantity=Decimal("1"),
    ))
    c["db"].flush()
    transfer_cost(
        c["db"], company_id=c["company"].id,
        source_warehouse_id=inv["warehouse"].id,
        destination_warehouse_id=destination.id,
        item_id=inv["item"].id, outgoing=outgoing, incoming=incoming,
        quantity=Decimal("1"), user_id=c["maker"].id,
    )
    preview = preview_nonrecoverable_inventory_tax_replay(
        c["db"], company_id=c["company"].id, item_id=inv["item"].id,
        invoice_line_id=inv["line"].id,
        receipt_allocations=[{
            "cost_transaction_id": inv["receipt_tx"].id, "quantity": "2",
        }],
        amount_base=Decimal("2.50"),
    )

    assert preview["inventory_delta"] == Decimal("2.5000")
    assert preview["cogs_delta"] == Decimal("0.0000")
    assert preview["transfer_net_delta"] == Decimal("0.0000")
    assert len(preview["warehouse_deltas"]) == 2
    assert sum((row["inventory_delta"] for row in preview["warehouse_deltas"]), Decimal("0")) == Decimal("2.5000")


def test_historical_wac_tax_preview_blocks_unreplayed_prior_value_adjustments(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    prior = InventoryCostAdjustment(
        company_id=c["company"].id, warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id, invoice_id=c["invoice"].id,
        invoice_line_id=inv["line"].id, currency="AED",
        quantity_basis=Decimal("1"), amount_base=Decimal("1"),
        unit_cost_increase=Decimal("0.5"),
        source_receipt_cost_allocations=[{
            "cost_transaction_id": inv["receipt_tx"].id, "quantity": "1",
        }],
        journal_entry_id=inv["receipt_tx"].journal_entry_id,
        created_by=c["maker"].id,
    )
    c["db"].add(prior)
    c["db"].flush()

    with pytest.raises(HTTPException) as error:
        preview_nonrecoverable_inventory_tax_replay(
            c["db"], company_id=c["company"].id, item_id=inv["item"].id,
            invoice_line_id="another-invoice-line",
            receipt_allocations=[{
                "cost_transaction_id": inv["receipt_tx"].id, "quantity": "1",
            }],
            amount_base=Decimal("2.50"),
        )
    assert error.value.status_code == 409
    assert "Prior value-only or historical WAC replay adjustments" in str(error.value.detail)


def test_historical_wac_tax_preview_blocks_ambiguous_later_stock_count_increases(ap_tax_context, monkeypatch):
    c = ap_tax_context
    inv = _prepare_inventory_tax_case(c, monkeypatch)
    count_in = InventoryMovement(
        company_id=c["company"].id, warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id, movement_type="adjustment_in",
        quantity=Decimal("1"), created_by=c["maker"].id,
    )
    c["db"].add(count_in)
    c["db"].flush()
    physical_balance = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
    ).with_for_update())
    physical_balance.quantity += Decimal("1")
    c["db"].flush()
    adjustment_in_cost(
        c["db"], company_id=c["company"].id, warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id, movement=count_in, quantity=Decimal("1"),
        user_id=c["maker"].id,
    )
    with pytest.raises(HTTPException) as error:
        preview_nonrecoverable_inventory_tax_replay(
            c["db"], company_id=c["company"].id, item_id=inv["item"].id,
            invoice_line_id=inv["line"].id,
            receipt_allocations=[{
                "cost_transaction_id": inv["receipt_tx"].id, "quantity": "2",
            }],
            amount_base=Decimal("2.50"),
        )
    assert error.value.status_code == 409
    assert "stock-count increases" in str(error.value.detail)


def test_historical_wac_replay_draft_deletion_restores_all_warehouse_values(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch,issue_after_receipt=True)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    pool=c["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id==c["company"].id,
        InventoryValuationBalance.warehouse_id==inv["warehouse"].id,
        InventoryValuationBalance.item_id==inv["item"].id))
    assert pool.total_cost==Decimal("51.2500")
    monkeypatch.setattr(general_ledger,"_member",lambda *args,**kwargs: None)
    general_ledger.delete_draft_entry(c["company"].id,result["id"],c["maker"],c["db"])
    c["db"].refresh(pool)
    assert pool.quantity==Decimal("1.0000")
    assert pool.total_cost==Decimal("50.0000")
    assert pool.average_unit_cost==Decimal("50.00000000")
    assert c["db"].scalar(select(InventoryWACReplayAdjustment.id).where(
        InventoryWACReplayAdjustment.invoice_line_id==inv["line"].id)) is None


def test_historical_wac_replay_draft_deletion_blocks_after_later_stock_movement(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch,issue_after_receipt=True)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    later=InventoryMovement(company_id=c["company"].id,warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id,movement_type="issue",quantity=Decimal("1"),
        created_by=c["maker"].id)
    c["db"].add(later);c["db"].flush()
    physical_balance = c["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == c["company"].id,
        InventoryBalance.warehouse_id == inv["warehouse"].id,
        InventoryBalance.item_id == inv["item"].id,
    ).with_for_update())
    physical_balance.quantity -= Decimal("1")
    c["db"].flush()
    issue_cost(c["db"],company_id=c["company"].id,warehouse_id=inv["warehouse"].id,
        item_id=inv["item"].id,movement=later,quantity=Decimal("1"),user_id=c["maker"].id)
    monkeypatch.setattr(general_ledger,"_member",lambda *args,**kwargs: None)
    with pytest.raises(HTTPException) as error:
        general_ledger.delete_draft_entry(c["company"].id,result["id"],c["maker"],c["db"])
    assert error.value.status_code==409
    c["db"].rollback()
    assert c["db"].scalar(select(InventoryWACReplayAdjustment.id).where(
        InventoryWACReplayAdjustment.invoice_line_id==inv["line"].id)) is not None


def test_historical_wac_tax_reconciliation_matches_inventory_and_cogs_split(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch,issue_after_receipt=True)
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal=c["db"].get(JournalEntry,result["id"])
    journal.status="posted"
    c["db"].commit()
    monkeypatch.setattr(tax,"access",lambda *args,**kwargs:c["company"])
    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    invoice_report=report["invoices"][0]
    assert invoice_report["status"]=="matched"
    assert invoice_report["expected_nonrecoverable_inventory_tax_base"]=="2.5000"
    assert invoice_report["capitalized_inventory_tax_base"]=="2.5000"
    assert invoice_report["gl_inventory_tax_base"]=="1.2500"
    assert invoice_report["gl_nonrecoverable_tax_allocation_base"]=="2.5000"
    assert invoice_report["expected_inventory_asset_delta_base"]=="1.2500"
    assert invoice_report["gl_inventory_asset_delta_base"]=="1.2500"
    assert invoice_report["expected_replay_cogs_delta_base"]=="1.2500"
    assert invoice_report["gl_replay_cogs_delta_base"]=="1.2500"


def test_historical_wac_tax_supplier_invoice_reversal_is_blocked(ap_tax_context, monkeypatch):
    c=ap_tax_context
    inv=_prepare_inventory_tax_case(c,monkeypatch,issue_after_receipt=True)
    monkeypatch.setattr(general_ledger,"_member",lambda *args,**kwargs: None)
    receipt_journal_id = inv["receipt_tx"].journal_entry_id
    assert receipt_journal_id
    general_ledger.post_entry(c["company"].id,receipt_journal_id,c["maker"],c["db"])
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=inv["period"].id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=inv["line"].id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal=c["db"].get(JournalEntry,result["id"])
    general_ledger.post_entry(c["company"].id,journal.id,c["maker"],c["db"])
    with pytest.raises(HTTPException) as error:
        general_ledger.reverse_entry(
            c["company"].id,journal.id,
            general_ledger.ReverseEntryInput(period_id=inv["period"].id,entry_date=journal.entry_date),
            c["maker"],c["db"],
        )
    assert error.value.status_code==409
    assert "capitalized nonrecoverable tax" in str(error.value.detail)


def test_inventory_settlement_source_fields_use_the_matching_invoice_line():
    invoice = SimpleNamespace(
        id="invoice-1", purchase_order_id=None, manual_purchase_order_id="manual-po-1",
    )
    first_line = SimpleNamespace(
        id="line-1", invoice_id="invoice-1", purchase_order_id=None,
        purchase_order_item_id=None, manual_purchase_order_id="manual-po-1",
        manual_purchase_order_item_id="manual-item-1",
    )
    second_line = SimpleNamespace(
        id="line-2", invoice_id="invoice-1", purchase_order_id=None,
        purchase_order_item_id=None, manual_purchase_order_id="manual-po-1",
        manual_purchase_order_item_id="manual-item-2",
    )
    first_settlement = {"po_line_id": "manual-item-1", "item_id": "stock-1"}
    second_settlement = {"po_line_id": "manual-item-2", "item_id": "stock-2"}

    first = accounts._inventory_settlement_source_fields(invoice, first_line, first_settlement)
    second = accounts._inventory_settlement_source_fields(invoice, second_line, second_settlement)

    assert first["manual_purchase_order_item_id"] == "manual-item-1"
    assert second["manual_purchase_order_item_id"] == "manual-item-2"
    assert first["manual_purchase_order_item_id"] != second["manual_purchase_order_item_id"]
    with pytest.raises(HTTPException) as error:
        accounts._inventory_settlement_source_fields(invoice, first_line, second_settlement)
    assert error.value.status_code == 409



def test_supplier_invoice_reversal_retires_grni_settlement_only_when_posted(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db, company, maker = c["db"], c["company"], c["maker"]
    c["invoice"].status = "approved"
    invoice_line = accounts._persist_invoice_lines(
        db, company.id, c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,
            quantity=Decimal("2"), unit="hour", unit_price=Decimal("50"),
            tax_code_id=c["code"].id,
        )]),
    )[0]
    item = InventoryItem(
        company_id=company.id, sku="REV-GRNI-ITEM", name="GRNI reversal item",
        unit="EA", minimum_stock=Decimal("0"), tracking_mode="none",
        created_by=maker.id, is_active=True,
    )
    period = FiscalPeriod(
        company_id=company.id, name="FY-GRNI-REVERSAL",
        start_date=date.today() - timedelta(days=1),
        end_date=date.today() + timedelta(days=1), status="open",
    )
    db.add_all([item, period])
    db.flush()

    original = JournalEntry(
        company_id=company.id, period_id=period.id,
        entry_number="JE-GRNI-REVERSAL-SOURCE", entry_date=date.today(),
        description="Posted supplier invoice for GRNI reversal test",
        currency="AED", base_currency="AED", exchange_rate=Decimal("1"),
        status="posted", reference_type="supplier_invoice",
        reference_id=c["invoice"].id, idempotency_key="grni-reversal-source",
        request_hash="a" * 64, created_by=maker.id,
    )
    db.add(original)
    db.flush()
    db.add_all([
        JournalLine(
            company_id=company.id, entry_id=original.id, account_id=c["cost"].id,
            description="Supplier invoice cost", debit=Decimal("100"),
            credit=Decimal("0"), base_debit=Decimal("100"), base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=company.id, entry_id=original.id, account_id=c["payable"].id,
            description="Supplier payable", debit=Decimal("0"),
            credit=Decimal("100"), base_debit=Decimal("0"), base_credit=Decimal("100"),
        ),
    ])
    settlement = InventoryInvoiceCostSettlement(
        company_id=company.id, invoice_id=c["invoice"].id,
        invoice_line_id=invoice_line.id, po_line_id=c["po_line"].id,
        manual_purchase_order_id=c["po"].id,
        manual_purchase_order_item_id=c["po_line"].id,
        item_id=item.id, quantity=Decimal("2"), currency="AED",
        exchange_rate=Decimal("1"), receipt_cost_allocations=[],
        grni_amount_base=Decimal("100"), invoice_amount_base=Decimal("100"),
        price_variance_base=Decimal("0"), journal_entry_id=original.id,
        created_by=maker.id,
    )
    db.add(settlement)
    db.commit()

    reversal = general_ledger.reverse_entry(
        company.id, original.id,
        general_ledger.ReverseEntryInput(
            period_id=period.id, entry_date=date.today(),
        ),
        maker, db,
    )
    assert reversal["status"] == "draft"
    db.refresh(settlement)
    assert settlement.is_reversed is False

    general_ledger.post_entry(company.id, reversal["id"], maker, db)
    db.refresh(settlement)
    db.refresh(c["invoice"])
    assert settlement.is_reversed is True
    assert c["invoice"].status == "reversed"

def test_ap_base_currency_balancing_preserves_existing_credit_components():
    lines = [
        {"base_debit": Decimal("0.7500"), "base_credit": Decimal("0")},
        {"base_debit": Decimal("0"), "base_credit": Decimal("0.2500")},
    ]
    payable_credit = accounts._balance_ap_invoice_base_totals(
        lines, Decimal("0.5000"), Decimal("1"),
    )
    assert payable_credit == Decimal("0.5000")
    total_debits = sum((line["base_debit"] for line in lines), Decimal("0"))
    total_credits = sum((line["base_credit"] for line in lines), Decimal("0")) + payable_credit
    assert total_debits == total_credits


def test_ap_base_currency_rounding_is_absorbed_by_control_account_only():
    lines = [
        {"base_debit": Decimal("100.0001"), "base_credit": Decimal("0")},
        {"base_debit": Decimal("0"), "base_credit": Decimal("10.0000")},
    ]
    payable_credit = accounts._balance_ap_invoice_base_totals(
        lines, Decimal("90.0000"), Decimal("1"),
    )
    assert payable_credit == Decimal("90.0001")
    assert lines[0]["base_debit"] == Decimal("100.0001")
    assert lines[1]["base_credit"] == Decimal("10.0000")


def test_ap_withholding_posts_net_supplier_payable_and_liability(ap_tax_context, monkeypatch):
    c=ap_tax_context
    withholding_account=LedgerAccount(
        company_id=c["company"].id,code="2250",name="Withholding Tax Payable",
        account_type="liability",normal_balance="credit",is_active=True,
    )
    c["db"].add(withholding_account)
    c["db"].flush()
    c["code"].treatment="withholding"
    c["code"].regime_type="withholding"
    c["code"].withholding_payable_account_id=withholding_account.id
    c["invoice"].tax_amount=Decimal("0")
    c["invoice"].total_amount=Decimal("95")
    c["db"].flush()

    lines=accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
            unit_price=Decimal("50"),tax_code_id=c["code"].id)]))
    line=lines[0]
    assert Decimal(str(line.withholding_amount))==Decimal("5.00")
    assert Decimal(str(line.recoverable_tax_amount))==Decimal("0.00")
    assert Decimal(str(line.nonrecoverable_tax_amount))==Decimal("0.00")
    assert line.withholding_payable_account_id_snapshot==withholding_account.id
    assert Decimal(str(line.line_total))==Decimal("100.00")

    c["invoice"].status="approved"
    period=FiscalPeriod(company_id=c["company"].id,name="FY-WHT",
        start_date=date.today()-timedelta(days=30),end_date=date.today()+timedelta(days=30),status="open")
    c["db"].add(period);c["db"].commit()
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=period.id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=line.id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal_lines=c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.entry_id==result["id"])).all()
    cost_line=next(x for x in journal_lines if x.account_id==c["cost"].id)
    withholding_line=next(x for x in journal_lines if x.account_id==withholding_account.id)
    payable_line=next(x for x in journal_lines if x.account_id==c["payable"].id)
    assert Decimal(str(cost_line.debit))==Decimal("100.0000")
    assert Decimal(str(withholding_line.credit))==Decimal("5.0000")
    assert Decimal(str(payable_line.credit))==Decimal("95.0000")
    assert sum((Decimal(str(x.base_debit or 0)) for x in journal_lines),Decimal("0")) == sum(
        (Decimal(str(x.base_credit or 0)) for x in journal_lines),Decimal("0")
    )
    journal=c["db"].get(JournalEntry,result["id"])
    journal.status="posted"
    c["db"].commit()
    monkeypatch.setattr(tax,"access",lambda *args,**kwargs:c["company"])
    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    assert report["matched_count"]==1
    assert report["invoices"][0]["status"]=="matched"
    assert report["invoices"][0]["expected_withholding_total_base"]=="5.0000"
    assert report["invoices"][0]["actual_withholding_total_base"]=="5.0000"


def test_ap_withholding_installments_must_equal_net_payable(ap_tax_context, monkeypatch):
    c=ap_tax_context
    withholding_account=LedgerAccount(
        company_id=c["company"].id,code="2251",name="Withholding Payable",
        account_type="liability",normal_balance="credit",is_active=True,
    )
    c["db"].add(withholding_account);c["db"].flush()
    c["code"].treatment="withholding"
    c["code"].regime_type="withholding"
    c["code"].withholding_payable_account_id=withholding_account.id
    c["invoice"].tax_amount=Decimal("0")
    c["invoice"].total_amount=Decimal("95")
    c["invoice"].status="approved"
    accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
            unit_price=Decimal("50"),tax_code_id=c["code"].id)]))
    monkeypatch.setattr(accounts,"_member",lambda *args,**kwargs:None)
    with pytest.raises(HTTPException) as gross:
        accounts.schedule_installments(c["company"].id,c["invoice"].id,
            accounts.InstallmentSchedule(installments=[accounts.InstallmentCreate(
                amount=Decimal("100"),due_date=date.today()+timedelta(days=30))]),
            c["db"],c["maker"])
    assert gross.value.status_code==422
    rows=accounts.schedule_installments(c["company"].id,c["invoice"].id,
        accounts.InstallmentSchedule(installments=[accounts.InstallmentCreate(
            amount=Decimal("95"),due_date=date.today()+timedelta(days=30))]),
        c["db"],c["maker"])
    assert Decimal(str(rows[0]["amount"]))==Decimal("95")



def test_ap_reverse_charge_posts_input_and_output_tax_without_inflating_supplier_payable(ap_tax_context, monkeypatch):
    c=ap_tax_context
    output_account=LedgerAccount(
        company_id=c["company"].id,code="2150",name="Reverse Charge Output Tax",
        account_type="liability",normal_balance="credit",is_active=True,
    )
    c["db"].add(output_account);c["db"].flush()
    c["code"].treatment="reverse_charge"
    c["code"].output_tax_account_id=output_account.id
    c["invoice"].tax_amount=Decimal("0")
    c["invoice"].total_amount=Decimal("100")
    c["db"].flush()

    line=accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
            unit_price=Decimal("50"),tax_code_id=c["code"].id)]))[0]
    assert Decimal(str(line.tax_amount))==Decimal("5.00")
    assert Decimal(str(line.line_total))==Decimal("100.00")
    assert Decimal(str(line.recoverable_tax_amount))==Decimal("2.50")
    assert Decimal(str(line.nonrecoverable_tax_amount))==Decimal("2.50")
    assert line.output_tax_account_id_snapshot==output_account.id

    c["invoice"].status="approved"
    period=FiscalPeriod(company_id=c["company"].id,name="FY-RC",
        start_date=date.today()-timedelta(days=30),end_date=date.today()+timedelta(days=30),status="open")
    c["db"].add(period);c["db"].commit()
    result=accounts.prepare_invoice_ledger_posting(c["company"].id,c["invoice"].id,
        accounts.InvoiceLedgerPosting(period_id=period.id,payable_account_id=c["payable"].id,
            exchange_rate=Decimal("1"),allocations=[accounts.InvoiceLedgerAllocation(
                invoice_line_id=line.id,account_id=c["cost"].id,amount=Decimal("100"))]),
        c["db"],c["maker"])
    journal_lines=c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.entry_id==result["id"])).all()
    cost_line=next(x for x in journal_lines if x.account_id==c["cost"].id and x.description.startswith("Invoice cost allocation"))
    nonrecoverable_line=next(x for x in journal_lines if x.description.startswith("Nonrecoverable input tax allocation"))
    input_line=next(x for x in journal_lines if x.account_id==c["input_account"].id)
    output_line=next(x for x in journal_lines if x.account_id==output_account.id)
    payable_line=next(x for x in journal_lines if x.account_id==c["payable"].id)
    assert Decimal(str(cost_line.debit))==Decimal("100.0000")
    assert Decimal(str(nonrecoverable_line.debit))==Decimal("2.5000")
    assert Decimal(str(input_line.debit))==Decimal("2.5000")
    assert Decimal(str(output_line.credit))==Decimal("5.0000")
    assert Decimal(str(payable_line.credit))==Decimal("100.0000")
    assert sum((Decimal(str(x.base_debit or 0)) for x in journal_lines),Decimal("0")) == sum(
        (Decimal(str(x.base_credit or 0)) for x in journal_lines),Decimal("0")
    )

    journal=c["db"].get(JournalEntry,result["id"])
    journal.status="posted"
    c["db"].commit()
    monkeypatch.setattr(tax,"access",lambda *args,**kwargs:c["company"])
    report=tax.ap_tax_reconciliation(c["company"].id,c["maker"],c["db"])
    assert report["matched_count"]==1
    item=report["invoices"][0]
    assert item["status"]=="matched"
    assert item["expected_reverse_charge_total_base"]=="5.0000"
    assert item["actual_reverse_charge_total_base"]=="5.0000"
    assert item["expected_nonrecoverable_expense_tax_base"]=="2.5000"
    assert item["gl_nonrecoverable_expense_tax_base"]=="2.5000"


def test_ap_reverse_charge_requires_snapshotted_output_tax_liability_account(ap_tax_context):
    c=ap_tax_context
    c["code"].treatment="reverse_charge"
    c["code"].output_tax_account_id=None
    c["invoice"].tax_amount=Decimal("5")
    c["invoice"].total_amount=Decimal("100")
    c["db"].flush()
    with pytest.raises(HTTPException) as exc:
        accounts._persist_invoice_lines(c["db"],c["company"].id,c["invoice"],
            accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
                manual_purchase_order_item_id=c["po_line"].id,quantity=Decimal("2"),unit="hour",
                unit_price=Decimal("50"),tax_code_id=c["code"].id)]))
    assert exc.value.status_code==422


def test_supplier_installment_posts_realized_fx_loss_against_invoice_carrying_value(ap_tax_context):
    c = ap_tax_context
    c["invoice"].currency = "USD"
    c["invoice"].total_amount = Decimal("100")
    c["invoice"].subtotal = Decimal("100")
    c["invoice"].status = "approved"
    period = FiscalPeriod(company_id=c["company"].id, name="FX-AP-TEST",
        start_date=date.today()-timedelta(days=30), end_date=date.today()+timedelta(days=30), status="open")
    cash = LedgerAccount(company_id=c["company"].id, code="1005", name="Operating Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True)
    fx_loss = LedgerAccount(company_id=c["company"].id, code="7105", name="FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True)
    fx_gain = LedgerAccount(company_id=c["company"].id, code="7005", name="FX Gain",
        account_type="revenue", normal_balance="credit", system_key="fx_gain", is_active=True)
    c["db"].add_all([period, cash, fx_loss, fx_gain]); c["db"].flush()
    invoice_entry = JournalEntry(
        company_id=c["company"].id, period_id=period.id, entry_number="JE-AP-FX-INVOICE",
        entry_date=date.today(), description="Posted USD supplier invoice", currency="USD",
        base_currency="AED", exchange_rate=Decimal("3.5"), status="posted",
        reference_type="supplier_invoice", reference_id=c["invoice"].id,
        request_hash="a"*64, created_by=c["maker"].id, posted_by=c["maker"].id,
    )
    c["db"].add(invoice_entry); c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id, entry_id=invoice_entry.id, account_id=c["cost"].id,
            description="Supplier expense", debit=100, credit=0, base_debit=350, base_credit=0),
        JournalLine(company_id=c["company"].id, entry_id=invoice_entry.id, account_id=c["payable"].id,
            description="Supplier payable", debit=0, credit=100, base_debit=0, base_credit=350),
    ])
    c["invoice"].invoice_date = datetime.now(timezone.utc)
    installment = AccountsInstallment(invoice_id=c["invoice"].id, amount=Decimal("100"),
        due_date=date.today(), status="paid", external_payment_reference="BANK-FX-001",
        paid_at=datetime.now(timezone.utc), recorded_by=c["maker"].id)
    c["db"].add(installment)
    c["db"].commit()
    result = accounts.prepare_installment_ledger_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.InstallmentLedgerPosting(period_id=period.id, payable_account_id=c["payable"].id,
            cash_account_id=cash.id, exchange_rate=Decimal("3.7")),
        c["db"], c["maker"],
    )
    lines = c["db"].scalars(select(JournalLine).where(JournalLine.entry_id == result["id"])).all()
    fx_line = next(x for x in lines if x.is_base_only_valuation)
    assert Decimal(str(fx_line.base_debit)) == Decimal("20.0000")
    assert Decimal(str(fx_line.base_credit)) == 0
    posted = general_ledger.post_entry(c["company"].id, result["id"], c["maker"], c["db"])
    assert posted["status"] == "posted"
    assert sum(Decimal(str(x.base_debit)) for x in lines) == sum(Decimal(str(x.base_credit)) for x in lines)


def test_ap_installment_is_pending_until_supplier_payment_journal_posts(ap_tax_context, monkeypatch):
    c = ap_tax_context
    monkeypatch.setattr(general_ledger, "_member", lambda *args, **kwargs: None)
    c["invoice"].status = "approved"
    period = FiscalPeriod(
        company_id=c["company"].id, name="AP-PAY-STATUS",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1000", name="Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    c["db"].add_all([period, cash])
    c["db"].flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-STATUS-INV", entry_date=date.today(),
        description="Posted supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=c["invoice"].id,
        request_hash="a"*64, created_by=c["maker"].id, posted_by=c["maker"].id,
        posted_at=datetime.now(timezone.utc),
    )
    c["db"].add(invoice_journal)
    c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id, entry_id=invoice_journal.id,
                    account_id=c["cost"].id, description="Expense", debit=105, credit=0,
                    base_debit=105, base_credit=0),
        JournalLine(company_id=c["company"].id, entry_id=invoice_journal.id,
                    account_id=c["payable"].id, description="AP", debit=0, credit=105,
                    base_debit=0, base_credit=105),
    ])
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id, amount=Decimal("105"),
        due_date=date.today(), status="planned",
    )
    c["db"].add(installment)
    c["db"].commit()
    recorded = accounts.record_installment_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.PaymentRecord(external_payment_reference="BANK-AP-STATUS-01"),
        c["db"], c["maker"],
    )
    assert recorded["status"] == "payment_pending_ledger"
    prepared = accounts.prepare_installment_ledger_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.InstallmentLedgerPosting(
            period_id=period.id, payable_account_id=c["payable"].id,
            cash_account_id=cash.id, exchange_rate=Decimal("1"),
        ),
        c["db"], c["maker"],
    )
    assert c["db"].get(AccountsInstallment, installment.id).status == "payment_pending_ledger"
    posted = general_ledger.post_entry(
        c["company"].id, prepared["id"], c["maker"], c["db"],
    )
    assert posted["status"] == "posted"
    assert c["db"].get(AccountsInstallment, installment.id).status == "paid"



def test_reversed_supplier_invoice_does_not_consume_three_way_match_quantity(ap_tax_context):
    c = ap_tax_context
    c["po"].tax_amount = Decimal("5")
    c["po"].total_amount = Decimal("105")
    line = accounts._persist_invoice_lines(
        c["db"], c["company"].id, c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,
            quantity=Decimal("2"),
            unit="hour",
            unit_price=Decimal("50"),
            tax_code_id=c["code"].id,
        )]),
    )[0]
    c["invoice"].status = "reversed"
    accounts._refresh_match(c["db"], c["invoice"])
    assert c["invoice"].match_status == "matched"

    replacement_invoice = AccountsInvoice(
        company_id=c["company"].id,
        manual_purchase_order_id=c["po"].id,
        supplier_id=c["supplier"].id,
        invoice_number="SUP-TAX-REPLACEMENT",
        invoice_date=datetime.now(timezone.utc),
        currency="AED",
        subtotal=Decimal("100"),
        tax_amount=Decimal("5"),
        total_amount=Decimal("105"),
        status="pending_review",
        original_filename="replacement.pdf",
        content_type="application/pdf",
        file_size=4,
        file_data=b"test",
        uploaded_by=c["maker"].id,
    )
    c["db"].add(replacement_invoice)
    c["db"].flush()
    replacement_lines = accounts._persist_invoice_lines(
        c["db"], c["company"].id, replacement_invoice,
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,
            quantity=Decimal("2"),
            unit="hour",
            unit_price=Decimal("50"),
            tax_code_id=c["code"].id,
        )]),
    )
    assert len(replacement_lines) == 1



def test_ap_tax_inclusive_invoice_matches_po_on_net_line_value(ap_tax_context):
    c = ap_tax_context
    c["po"].subtotal = Decimal("100")
    c["po"].tax_amount = Decimal("5")
    c["po"].total_amount = Decimal("105")
    c["rule"].price_inclusive = True
    line = accounts._persist_invoice_lines(
        c["db"], c["company"].id, c["invoice"],
        accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
            manual_purchase_order_item_id=c["po_line"].id,
            quantity=Decimal("2"),
            unit="hour",
            unit_price=Decimal("52.5"),
            tax_code_id=c["code"].id,
            price_inclusive=True,
        )]),
    )[0]
    assert Decimal(str(line.line_subtotal)) == Decimal("100.0000")
    assert Decimal(str(line.tax_amount)) == Decimal("5.00")
    accounts._refresh_match(c["db"], c["invoice"])
    assert c["invoice"].match_status == "awaiting_receipt"
    assert "Waiting for sufficient posted receipts" in c["invoice"].match_notes



def test_ap_withholding_and_reverse_charge_do_not_create_false_po_tax_variance(ap_tax_context):
    c = ap_tax_context
    c["po"].tax_amount = Decimal("0")
    c["po"].total_amount = Decimal("100")

    withholding_account = LedgerAccount(
        company_id=c["company"].id,
        code="2252",
        name="Withholding Liability",
        account_type="liability",
        normal_balance="credit",
        is_active=True,
    )
    output_account = LedgerAccount(
        company_id=c["company"].id,
        code="2152",
        name="Reverse Charge Output Tax",
        account_type="liability",
        normal_balance="credit",
        is_active=True,
    )
    c["db"].add_all([withholding_account, output_account])
    c["db"].flush()

    for index, treatment in enumerate(("withholding", "reverse_charge"), start=1):
        c["code"].treatment = treatment
        # Reverse charge is a tax treatment under the VAT/GST regime, not a regime itself.
        c["code"].regime_type = "withholding" if treatment == "withholding" else "vat_gst"
        c["code"].withholding_payable_account_id = (
            withholding_account.id if treatment == "withholding" else None
        )
        c["code"].output_tax_account_id = (
            output_account.id if treatment == "reverse_charge" else None
        )
        invoice = c["invoice"] if index == 1 else AccountsInvoice(
            company_id=c["company"].id,
            manual_purchase_order_id=c["po"].id,
            supplier_id=c["supplier"].id,
            invoice_number="SUP-TAX-RC",
            invoice_date=datetime.now(timezone.utc),
            currency="AED",
            subtotal=Decimal("100"),
            tax_amount=Decimal("5"),
            total_amount=Decimal("100"),
            status="pending_review",
            original_filename="reverse-charge.pdf",
            content_type="application/pdf",
            file_size=4,
            file_data=b"test",
            uploaded_by=c["maker"].id,
        )
        invoice.tax_amount = Decimal("0")
        invoice.total_amount = Decimal("95") if treatment == "withholding" else Decimal("100")
        c["db"].add(invoice) if index == 2 else None
        c["db"].flush()
        accounts._persist_invoice_lines(
            c["db"], c["company"].id, invoice,
            accounts.InvoiceLinesCreate(lines=[accounts.InvoiceLineInput(
                manual_purchase_order_item_id=c["po_line"].id,
                quantity=Decimal("2"),
                unit="hour",
                unit_price=Decimal("50"),
                tax_code_id=c["code"].id,
            )]),
        )
        accounts._refresh_match(c["db"], invoice)
        assert invoice.match_status == "awaiting_receipt"
        if index == 1:
            invoice.status = "rejected"


def test_ap_aging_honors_reversal_date_for_reversed_invoice_history(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    invoice_date = today - timedelta(days=10)
    c["invoice"].status = "reversed"
    period = FiscalPeriod(
        company_id=c["company"].id,
        name="AP aging reversal period",
        start_date=today - timedelta(days=30),
        end_date=today + timedelta(days=30),
        status="open",
    )
    db.add(period)
    db.flush()
    original = JournalEntry(
        company_id=c["company"].id,
        period_id=period.id,
        entry_number="JE-AP-AGING-ORIGINAL",
        entry_date=invoice_date,
        description="Supplier invoice",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="supplier_invoice",
        reference_id=c["invoice"].id,
        request_hash="a" * 64,
        created_by=c["maker"].id,
        posted_by=c["maker"].id,
    )
    db.add(original)
    db.flush()
    reversal = JournalEntry(
        company_id=c["company"].id,
        period_id=period.id,
        entry_number="JE-AP-AGING-REVERSAL",
        entry_date=today,
        description="Supplier invoice reversal",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="reversal",
        reference_id=original.id,
        request_hash="b" * 64,
        created_by=c["maker"].id,
        posted_by=c["maker"].id,
    )
    db.add(reversal)
    db.commit()

    before_reversal = accounts.supplier_ap_aging(
        c["company"].id, invoice_date, db, c["maker"],
    )
    assert len(before_reversal["invoices"]) == 1
    assert before_reversal["invoices"][0]["invoice_id"] == c["invoice"].id
    assert before_reversal["invoices"][0]["outstanding"] == "105.0000"

    after_reversal = accounts.supplier_ap_aging(
        c["company"].id, today, db, c["maker"],
    )
    assert after_reversal["invoices"] == []


def test_ap_base_currency_conversion_uses_gl_half_up_rounding():
    assert accounts._ap_base_currency_amount(
        Decimal("1.0000"), Decimal("1.23445"),
    ) == Decimal("1.2345")
    assert accounts._ap_base_currency_amount(
        Decimal("1.0000"), Decimal("1.23444"),
    ) == Decimal("1.2344")


def test_ap_supplier_payment_posts_realized_fx_loss_against_invoice_carrying_value(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    c["invoice"].status = "approved"
    c["invoice"].currency = "USD"
    period = FiscalPeriod(
        company_id=c["company"].id, name="AP-REALIZED-FX",
        start_date=today-timedelta(days=5), end_date=today+timedelta(days=5), status="open",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1001", name="USD Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    fx_loss = LedgerAccount(
        company_id=c["company"].id, code="7100", name="FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True,
    )
    db.add_all([period, cash, fx_loss])
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-FX-INVOICE", entry_date=today,
        description="Posted USD supplier invoice", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.5"), status="posted",
        reference_type="supplier_invoice", reference_id=c["invoice"].id,
        request_hash="c"*64, created_by=c["maker"].id, posted_by=c["maker"].id,
        posted_at=datetime.now(timezone.utc),
    )
    db.add(invoice_journal)
    db.flush()
    db.add_all([
        JournalLine(company_id=c["company"].id, entry_id=invoice_journal.id,
                    account_id=c["cost"].id, description="Expense", debit=105, credit=0,
                    base_debit=Decimal("367.5000"), base_credit=0),
        JournalLine(company_id=c["company"].id, entry_id=invoice_journal.id,
                    account_id=c["payable"].id, description="AP", debit=0, credit=105,
                    base_debit=0, base_credit=Decimal("367.5000")),
    ])
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id, amount=Decimal("105"),
        due_date=today, status="planned",
    )
    db.add(installment)
    db.commit()

    accounts.record_installment_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.PaymentRecord(external_payment_reference="USD-AP-FX-01"), db, c["maker"],
    )
    prepared = accounts.prepare_installment_ledger_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.InstallmentLedgerPosting(
            period_id=period.id, payable_account_id=c["payable"].id,
            cash_account_id=cash.id, exchange_rate=Decimal("3.6"),
        ), db, c["maker"],
    )
    payment_lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == prepared["id"],
    )).all()
    fx_line = next(line for line in payment_lines if line.is_base_only_valuation)
    assert fx_line.account_id == fx_loss.id
    assert Decimal(str(fx_line.base_debit)) == Decimal("10.5000")
    posted = general_ledger.post_entry(c["company"].id, prepared["id"], c["maker"], db)
    assert posted["status"] == "posted"
    # A posted reversal must reopen the source installment while preserving the original journal.
    monkeypatch.setattr(general_ledger, "_member", lambda *args, **kwargs: None)
    reversal = general_ledger.reverse_entry(
        c["company"].id, prepared["id"],
        general_ledger.ReverseEntryInput(period_id=period.id, entry_date=today),
        c["maker"], db,
    )
    reversed_posting = general_ledger.post_entry(
        c["company"].id, reversal["id"], c["maker"], db,
    )
    assert reversed_posting["status"] == "posted"
    db.refresh(installment)
    assert installment.status == "planned"
    assert installment.paid_at is None
    assert installment.external_payment_reference is None

    accounts.record_installment_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.PaymentRecord(external_payment_reference="USD-AP-FX-02"), db, c["maker"],
    )
    replacement = accounts.prepare_installment_ledger_payment(
        c["company"].id, c["invoice"].id, installment.id,
        accounts.InstallmentLedgerPosting(
            period_id=period.id, payable_account_id=c["payable"].id,
            cash_account_id=cash.id, exchange_rate=Decimal("3.55"),
        ), db, c["maker"],
    )
    assert replacement["id"] != prepared["id"]
    assert replacement["status"] == "draft"


def test_supplier_statement_reports_original_and_base_currency_balances(ap_tax_context):
    c = ap_tax_context
    today = date.today()
    period = FiscalPeriod(
        company_id=c["company"].id, name="AP-STATEMENT-FX",
        start_date=today-timedelta(days=5), end_date=today+timedelta(days=5), status="open",
    )
    c["db"].add(period)
    c["db"].flush()
    journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-STATEMENT-FX", entry_date=today,
        description="Foreign currency supplier invoice", currency="USD",
        base_currency="AED", exchange_rate=Decimal("3.5"), status="posted",
        reference_type="supplier_invoice", reference_id=c["invoice"].id,
        request_hash="d"*64, created_by=c["maker"].id, posted_by=c["maker"].id,
    )
    c["db"].add(period)
    c["db"].flush()
    journal.period_id = period.id
    c["db"].add(journal)
    c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id, entry_id=journal.id,
                    account_id=c["cost"].id, description="Expense", debit=100, credit=0,
                    base_debit=350, base_credit=0),
        JournalLine(company_id=c["company"].id, entry_id=journal.id,
                    account_id=c["payable"].id, description="AP", debit=0, credit=100,
                    base_debit=0, base_credit=350),
    ])
    c["db"].commit()

    statement = accounts.supplier_statement(
        c["company"].id, c["supplier"].id, None, None, c["db"], c["maker"],
    )
    assert statement["base_currency"] == "AED"
    assert statement["balances_by_currency"]["USD"]["closing_balance"] == "100.0000"
    assert statement["base_currency_balances"]["closing_balance"] == "350.0000"
    transaction = statement["transactions"][0]
    assert transaction["currency"] == "USD"
    assert Decimal(transaction["base_debit"]) == Decimal("0")
    assert transaction["base_credit"] == "350.0000"
    assert transaction["base_amount"] == "350.0000"




def test_ap_partial_payment_recording_reserves_amount_without_marking_installment_paid(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-PARTIAL-RECORD",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-INV", entry_date=date.today(),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="a"*64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    db.add_all([invoice_journal, installment])
    db.commit()

    first = accounts.record_installment_partial_payment(
        c["company"].id, invoice.id, installment.id,
        accounts.InstallmentPaymentCreate(
            amount=Decimal("30.0000"),
            external_payment_reference="BANK-TRANSFER-001",
        ),
        db, c["maker"],
    )
    assert Decimal(first["amount"]) == Decimal("30.0000")
    assert first["status"] == "recorded_external"
    assert installment.status == "planned"
    assert accounts._active_installment_payment_total(db, c["company"].id, invoice.id, installment.id) == Decimal("30.0000")

    retry = accounts.record_installment_partial_payment(
        c["company"].id, invoice.id, installment.id,
        accounts.InstallmentPaymentCreate(
            amount=Decimal("30.0000"),
            external_payment_reference="BANK-TRANSFER-001",
        ),
        db, c["maker"],
    )
    assert retry["id"] == first["id"]
    assert accounts._active_installment_payment_total(db, c["company"].id, invoice.id, installment.id) == Decimal("30.0000")

    with pytest.raises(HTTPException) as overpayment:
        accounts.record_installment_partial_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.InstallmentPaymentCreate(
                amount=Decimal("70.0001"),
                external_payment_reference="BANK-TRANSFER-002",
            ),
            db, c["maker"],
        )
    assert overpayment.value.status_code == 422
    assert accounts._active_installment_payment_total(db, c["company"].id, invoice.id, installment.id) == Decimal("30.0000")





def test_cheque_request_requires_installment_link(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("105.0000")
    monkeypatch.setattr(
        accounts,
        "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )

    with pytest.raises(HTTPException) as missing_installment:
        accounts.create_cheque_request(
            c["company"].id,
            accounts.ChequeRequestCreate(
                invoice_id=invoice.id,
                amount=Decimal("105.0000"),
                reason="Supplier payment by cheque",
            ),
            db,
            c["maker"],
        )
    assert missing_installment.value.status_code == 422

    installment = AccountsInstallment(
        invoice_id=invoice.id,
        amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30),
        status="planned",
    )
    db.add(installment)
    db.commit()
    created = accounts.create_cheque_request(
        c["company"].id,
        accounts.ChequeRequestCreate(
            invoice_id=invoice.id,
            installment_id=installment.id,
            amount=Decimal("105.0000"),
            reason="Supplier payment by cheque",
        ),
        db,
        c["maker"],
    )
    assert created["installment_id"] == installment.id
    assert created["status"] == "pending_procurement_approval"



@pytest.mark.asyncio
async def test_cheque_attachment_upload_requires_request_still_pending(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    installment = AccountsInstallment(
        invoice_id=invoice.id,
        amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30),
        status="planned",
    )
    db.add(installment)
    db.flush()
    request = ChequeRequest(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        request_number="CHQ-ATTACHMENT-STATE",
        supplier_name_snapshot=c["supplier"].name,
        invoice_number_snapshot=invoice.invoice_number,
        amount=Decimal("105.0000"),
        currency="AED",
        reason="Supplier payment by cheque",
        status="approved",
        created_by=c["maker"].id,
    )
    db.add(request)
    db.commit()
    monkeypatch.setattr(
        accounts,
        "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )

    class PdfUpload:
        filename = "support.pdf"
        content_type = "application/pdf"

        async def read(self, size):
            return b"%PDF-1.4\\nvalid test fixture"

    with pytest.raises(HTTPException) as conflict:
        await accounts.upload_cheque_request_attachment(
            c["company"].id, request.id, PdfUpload(), db, c["maker"],
        )
    assert conflict.value.status_code == 403
    assert db.scalar(select(func.count()).select_from(accounts.ChequeRequestAttachment)) == 0

def test_cheque_request_rejects_installment_with_active_external_payment(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("105.0000")
    installment = AccountsInstallment(
        invoice_id=invoice.id,
        amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30),
        status="planned",
    )
    db.add(installment)
    db.flush()
    db.add(AccountsInstallmentPayment(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        amount=Decimal("25.0000"),
        currency="AED",
        payment_date=date.today(),
        external_payment_reference="CHEQUE-CONFLICT-EXTERNAL-PAYMENT",
        status="recorded_external",
        recorded_by=c["maker"].id,
    ))
    db.commit()
    monkeypatch.setattr(
        accounts,
        "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )

    with pytest.raises(HTTPException) as conflict:
        accounts.create_cheque_request(
            c["company"].id,
            accounts.ChequeRequestCreate(
                invoice_id=invoice.id,
                installment_id=installment.id,
                amount=Decimal("105.0000"),
                reason="Supplier payment by cheque",
            ),
            db,
            c["maker"],
        )
    assert conflict.value.status_code == 409


def test_cheque_execution_rechecks_active_external_installment_payment(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("105.0000")
    period = FiscalPeriod(
        company_id=c["company"].id,
        name="FY-CHEQUE-ACTIVE-PAYMENT",
        start_date=date.today() - timedelta(days=5),
        end_date=date.today() + timedelta(days=5),
        status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id,
        period_id=period.id,
        entry_number="JE-CHEQUE-ACTIVE-PAYMENT",
        entry_date=date.today(),
        description="Supplier invoice",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="supplier_invoice",
        reference_id=invoice.id,
        request_hash="c" * 64,
        created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id,
        amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30),
        status="planned",
    )
    db.add_all([invoice_journal, installment])
    db.flush()
    request = ChequeRequest(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        request_number="CHQ-ACTIVE-PAYMENT",
        supplier_name_snapshot=c["supplier"].name,
        invoice_number_snapshot=invoice.invoice_number,
        amount=Decimal("105.0000"),
        currency="AED",
        reason="Supplier payment by cheque",
        status="approved",
        created_by=c["maker"].id,
    )
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        amount=Decimal("25.0000"),
        currency="AED",
        payment_date=date.today(),
        external_payment_reference="CHEQUE-EXECUTION-CONFLICT",
        status="recorded_external",
        recorded_by=c["maker"].id,
    )
    db.add_all([request, payment])
    db.commit()
    monkeypatch.setattr(
        accounts,
        "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )

    with pytest.raises(HTTPException) as conflict:
        accounts.execute_cheque_request(
            c["company"].id,
            request.id,
            accounts.ChequeRequestExecution(cheque_number="CHQ-10001"),
            db,
            c["maker"],
        )
    assert conflict.value.status_code == 409
    db.refresh(request)
    assert request.status == "approved"
    assert request.cheque_number is None


def test_supplier_partial_and_legacy_payment_recording_block_pending_invoice_reversal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-PENDING-REVERSAL",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PENDING-REVERSAL-INV", entry_date=date.today(),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="e"*64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    db.add_all([invoice_journal, installment])
    db.flush()
    reversal_draft = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PENDING-REVERSAL-DRAFT", entry_date=date.today(),
        description="Pending supplier invoice reversal", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="draft",
        reference_type="reversal", reference_id=invoice_journal.id,
        request_hash="f"*64, created_by=c["maker"].id,
    )
    db.add(reversal_draft)
    db.commit()

    with pytest.raises(HTTPException) as partial:
        accounts.record_installment_partial_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.InstallmentPaymentCreate(
                amount=Decimal("25.0000"),
                external_payment_reference="PENDING-REVERSAL-PARTIAL",
            ),
            db, c["maker"],
        )
    assert partial.value.status_code == 409

    with pytest.raises(HTTPException) as legacy:
        accounts.record_installment_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.PaymentRecord(external_payment_reference="PENDING-REVERSAL-LEGACY"),
            db, c["maker"],
        )
    assert legacy.value.status_code == 409
    assert accounts._active_installment_payment_total(db, c["company"].id, invoice.id, installment.id) == Decimal("0")



def test_legacy_payment_journal_preparation_rejects_pending_invoice_reversal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-PREPARE-PENDING-REVERSAL",
        start_date=today-timedelta(days=5), end_date=today+timedelta(days=5),
        status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PREPARE-PENDING-REVERSAL-INV", entry_date=today,
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="7"*64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=today+timedelta(days=30), status="payment_pending_ledger",
        external_payment_reference="LEGACY-PENDING-REVERSAL-PAYMENT",
        paid_at=datetime.now(timezone.utc), recorded_by=c["maker"].id,
    )
    db.add_all([invoice_journal, installment])
    db.flush()
    pending_reversal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PREPARE-PENDING-REVERSAL-DRAFT", entry_date=today,
        description="Pending supplier invoice reversal", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="draft",
        reference_type="reversal", reference_id=invoice_journal.id,
        request_hash="8"*64, created_by=c["maker"].id,
    )
    db.add(pending_reversal)
    cash_account = LedgerAccount(
        company_id=c["company"].id, code="1010", name="Cash at Bank",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    db.add(cash_account)
    db.commit()

    with pytest.raises(HTTPException) as conflict:
        accounts.prepare_installment_ledger_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.InstallmentLedgerPosting(
                period_id=period.id,
                payable_account_id=c["payable"].id,
                cash_account_id=cash_account.id,
                exchange_rate=Decimal("1"),
            ),
            db, c["maker"],
        )
    assert conflict.value.status_code == 409
    assert db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "supplier_payment",
        JournalEntry.reference_id == installment.id,
    )) == 0


def test_legacy_installment_payment_reference_cannot_be_overwritten(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-LEGACY-REF-GUARD",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-LEGACY-REF-GUARD", entry_date=date.today(),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="3"*64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal(str(invoice.total_amount)),
        due_date=date.today()+timedelta(days=30), status="planned",
        external_payment_reference="LEGACY-TRANSFER-REFERENCE",
    )
    db.add_all([period, invoice_journal, installment])
    db.commit()

    with pytest.raises(HTTPException) as duplicate:
        accounts.record_installment_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.PaymentRecord(external_payment_reference="NEW-TRANSFER-REFERENCE"),
            db, c["maker"],
        )
    assert duplicate.value.status_code == 409
    assert installment.external_payment_reference == "LEGACY-TRANSFER-REFERENCE"


def test_partial_payment_rejects_legacy_reference_on_another_installment(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-OTHER-LEGACY-REF",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-OTHER-LEGACY-REF", entry_date=date.today(),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="4"*64, created_by=c["maker"].id,
    )
    target = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("50.0000"),
        due_date=date.today()+timedelta(days=15), status="planned",
    )
    legacy = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("50.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
        external_payment_reference="LEGACY-OTHER-INSTALLMENT",
    )
    db.add_all([period, invoice_journal, target, legacy])
    db.commit()

    with pytest.raises(HTTPException) as ambiguous:
        accounts.record_installment_partial_payment(
            c["company"].id, invoice.id, target.id,
            accounts.InstallmentPaymentCreate(
                amount=Decimal("10.0000"),
                external_payment_reference="NEW-PARTIAL-TRANSFER",
            ),
            db, c["maker"],
        )
    assert ambiguous.value.status_code == 409
    assert accounts._active_installment_payment_total(db, c["company"].id, invoice.id, target.id) == Decimal("0")

def test_partial_supplier_payment_posts_realized_fx_and_reversal_reopens_only_that_payment(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    company = c["company"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.currency = "USD"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=company.id, name="FY-PARTIAL-FX",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    cash = LedgerAccount(
        company_id=company.id, code="1001", name="Cash USD",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    fx_loss = LedgerAccount(
        company_id=company.id, code="6901", name="Realized FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    db.add_all([period, cash, fx_loss, installment])
    db.flush()
    invoice_journal = JournalEntry(
        company_id=company.id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-FX-INV", entry_date=date.today(),
        description="Supplier invoice", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.5"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="c"*64, created_by=c["maker"].id,
    )
    payment_journal = JournalEntry(
        company_id=company.id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-FX-PAY", entry_date=date.today(),
        description="Partial supplier payment", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.6"), status="draft",
        reference_type="supplier_payment", reference_id="partial-payment-fx-placeholder",
        idempotency_key="ap-payment:partial-payment-fx-placeholder",
        request_hash="d"*64, created_by=c["maker"].id,
    )
    db.add_all([invoice_journal, payment_journal])
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=company.id, invoice_id=invoice.id, installment_id=installment.id,
        amount=Decimal("25.0000"), currency="USD", payment_date=date.today(),
        external_payment_reference="USD-PARTIAL-FX-001", status="draft_journal",
        exchange_rate=Decimal("3.6"), carrying_base_amount=Decimal("87.5000"),
        cash_account_id=cash.id, journal_entry_id=payment_journal.id,
        recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.flush()
    payment_journal.reference_id = payment.id
    payment_journal.idempotency_key = f"ap-payment:{payment.id}"
    db.add_all([
        JournalLine(
            company_id=company.id, entry_id=payment_journal.id, account_id=c["payable"].id,
            description="Partial AP settlement", debit=Decimal("25"), credit=Decimal("0"),
            base_debit=Decimal("87.5"), base_credit=Decimal("0"), is_base_only_valuation=False,
        ),
        JournalLine(
            company_id=company.id, entry_id=payment_journal.id, account_id=cash.id,
            description="Cash paid", debit=Decimal("0"), credit=Decimal("25"),
            base_debit=Decimal("0"), base_credit=Decimal("90"), is_base_only_valuation=False,
        ),
        JournalLine(
            company_id=company.id, entry_id=payment_journal.id, account_id=fx_loss.id,
            description="Realized FX loss", debit=Decimal("0"), credit=Decimal("0"),
            base_debit=Decimal("2.5"), base_credit=Decimal("0"), is_base_only_valuation=True,
        ),
    ])
    db.commit()
    monkeypatch.setattr(general_ledger, "_member", lambda *args, **kwargs: None)

    posted = general_ledger.post_entry(company.id, payment_journal.id, c["maker"], db)
    assert posted["status"] == "posted"
    assert payment.status == "posted"
    assert installment.status == "partially_paid"
    replayed_payment = general_ledger.post_entry(company.id, payment_journal.id, c["maker"], db)
    assert replayed_payment["status"] == "posted"
    assert payment.status == "posted"

    reversal = JournalEntry(
        company_id=company.id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-FX-REV", entry_date=date.today(),
        description="Reverse partial supplier payment", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.6"), status="draft",
        reference_type="reversal", reference_id=payment_journal.id,
        request_hash="e"*64, created_by=c["maker"].id,
    )
    db.add(reversal)
    db.flush()
    db.add_all([
        JournalLine(
            company_id=company.id, entry_id=reversal.id, account_id=c["payable"].id,
            description="Reverse partial AP settlement", debit=Decimal("0"), credit=Decimal("25"),
            base_debit=Decimal("0"), base_credit=Decimal("87.5"), is_base_only_valuation=False,
        ),
        JournalLine(
            company_id=company.id, entry_id=reversal.id, account_id=cash.id,
            description="Reverse cash paid", debit=Decimal("25"), credit=Decimal("0"),
            base_debit=Decimal("90"), base_credit=Decimal("0"), is_base_only_valuation=False,
        ),
        JournalLine(
            company_id=company.id, entry_id=reversal.id, account_id=fx_loss.id,
            description="Reverse realized FX loss", debit=Decimal("0"), credit=Decimal("0"),
            base_debit=Decimal("0"), base_credit=Decimal("2.5"), is_base_only_valuation=True,
        ),
    ])
    db.commit()
    reversed_result = general_ledger.post_entry(company.id, reversal.id, c["maker"], db)
    assert reversed_result["status"] == "posted"
    replayed_reversal = general_ledger.post_entry(company.id, reversal.id, c["maker"], db)
    assert replayed_reversal["status"] == "posted"
    assert payment.status == "reversed"
    assert payment.reversal_entry_id == reversal.id
    assert installment.status == "planned"



def test_ap_gl_reconciliation_flags_unposted_partial_supplier_payments(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    c["db"].add(installment)
    c["db"].flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=invoice.id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency=invoice.currency, payment_date=date.today(),
        external_payment_reference="AP-RECON-PENDING-001",
        status="recorded_external", recorded_by=c["maker"].id,
    )
    c["db"].add(payment)
    c["db"].commit()

    report = accounts.supplier_ap_gl_reconciliation(
        c["company"].id, date.today(), c["db"], c["maker"],
    )
    assert report["status"] == "review_required"
    assert report["partial_payment_unresolved_count"] == 1
    assert report["partial_payment_counts"]["awaiting_ledger"] == 1
    assert report["partial_payment_details"][0]["classification"] == "awaiting_ledger"
    assert report["partial_payment_details"][0]["external_payment_reference"] == "AP-RECON-PENDING-001"


def test_period_close_counts_unposted_partial_supplier_payments(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=invoice.id,
        installment_id="pending-installment-placeholder", amount=Decimal("25.0000"),
        currency="AED", payment_date=date.today(),
        external_payment_reference="CLOSE-CHECK-001",
        status="recorded_external", recorded_by=c["maker"].id,
    )
    c["db"].add(installment)
    c["db"].flush()
    payment.installment_id = installment.id
    c["db"].add(payment)
    c["db"].commit()

    assert general_ledger._count_supplier_installments_awaiting_ledger(
        c["db"], c["company"].id, date.today(), date.today(),
    ) == 1
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-PARTIAL-CLOSE-POSTED",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    c["db"].add(period)
    cash = LedgerAccount(
        company_id=c["company"].id, code="1002", name="Partial Payment Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    c["db"].add(cash)
    c["db"].flush()
    posted_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-CLOSE-POSTED", entry_date=date.today(),
        description="Posted partial payment", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_payment", reference_id=payment.id,
        request_hash="f"*64, created_by=c["maker"].id,
    )
    c["db"].add(posted_journal)
    c["db"].flush()
    payment.status = "posted"
    payment.journal_entry_id = posted_journal.id
    payment.exchange_rate = Decimal("1")
    payment.carrying_base_amount = Decimal("25.0000")
    payment.cash_account_id = cash.id
    installment.status = "paid"
    installment.paid_at = datetime.now(timezone.utc)
    c["db"].commit()
    assert general_ledger._count_supplier_installments_awaiting_ledger(
        c["db"], c["company"].id, date.today(), date.today(),
    ) == 0




def test_period_close_flags_posted_partial_payment_with_draft_journal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-PARTIAL-CLOSE-INCONSISTENT",
        start_date=today-timedelta(days=5),
        end_date=today+timedelta(days=5), status="open",
    )
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id, amount=Decimal("100.0000"),
        due_date=today+timedelta(days=30), status="partially_paid",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1019", name="Inconsistent Payment Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    db.add_all([period, installment, cash])
    db.flush()
    journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-CLOSE-INCONSISTENT", entry_date=today,
        description="Unposted source journal", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="draft",
        reference_type="supplier_payment", reference_id="partial-close-inconsistent",
        request_hash="5"*64, created_by=c["maker"].id,
    )
    db.add(journal)
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=c["invoice"].id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency="AED", payment_date=today,
        external_payment_reference="CLOSE-INCONSISTENT-001",
        status="draft_journal", exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"),
        cash_account_id=cash.id, journal_entry_id=journal.id,
        recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.flush()
    journal.reference_id = payment.id
    db.commit()

    assert general_ledger._count_supplier_installments_awaiting_ledger(
        db, c["company"].id, today, today,
    ) == 1


def test_period_close_flags_legacy_payment_reference_without_date(ap_tax_context):
    c = ap_tax_context
    today = date.today()
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id, amount=Decimal("100.0000"),
        due_date=today+timedelta(days=30), status="planned",
        external_payment_reference="LEGACY-UNKNOWN-DATE",
    )
    c["db"].add(installment)
    c["db"].commit()

    assert general_ledger._count_supplier_installments_awaiting_ledger(
        c["db"], c["company"].id, today, today,
    ) == 1

def test_ap_aging_flags_partial_payment_posted_after_historical_cutoff(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    cutoff = date.today()
    invoice.status = "approved"
    invoice.currency = "AED"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-AGING-CUTOFF-PARTIAL",
        start_date=cutoff-timedelta(days=10),
        end_date=cutoff+timedelta(days=10), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-AGING-CUTOFF-INV", entry_date=cutoff-timedelta(days=2),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="1"*64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=cutoff+timedelta(days=30), status="partially_paid",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1018", name="Cutoff Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    db.add_all([period, invoice_journal, installment, cash])
    db.flush()
    payment_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-AGING-CUTOFF-PAY", entry_date=cutoff+timedelta(days=1),
        description="Partial supplier payment", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_payment", reference_id="aging-cutoff-payment",
        request_hash="2"*64, created_by=c["maker"].id,
    )
    db.add(payment_journal)
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=invoice.id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency="AED", payment_date=cutoff,
        external_payment_reference="AGING-CUTOFF-PARTIAL",
        status="posted", exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"),
        cash_account_id=cash.id, journal_entry_id=payment_journal.id,
        recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.flush()
    payment_journal.reference_id = payment.id
    db.add(JournalLine(
        company_id=c["company"].id, entry_id=payment_journal.id,
        account_id=c["payable"].id, description="Partial AP settlement",
        debit=Decimal("25"), credit=Decimal("0"),
        base_debit=Decimal("25"), base_credit=Decimal("0"),
    ))
    db.commit()

    report = accounts.supplier_ap_aging(
        c["company"].id, cutoff, db, c["maker"],
    )
    detail = next(row for row in report["invoices"] if row["installment_id"] == installment.id)
    assert detail["outstanding"] == "100.0000"
    assert detail["pending_ledger_amount"] == "25.0000"
    assert detail["payment_status"] == "awaiting_ledger_post"

def test_supplier_statement_resolves_partial_payment_journal_to_supplier(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-PARTIAL-STATEMENT",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    c["db"].add(period)
    cash = LedgerAccount(
        company_id=c["company"].id, code="1003", name="Statement Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    c["db"].add(cash)
    c["db"].flush()
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=date.today()+timedelta(days=30), status="partially_paid",
    )
    c["db"].add(installment)
    c["db"].flush()
    journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-PARTIAL-STATEMENT", entry_date=date.today(),
        description="Partial supplier payment", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_payment", reference_id="partial-payment-placeholder",
        request_hash="b"*64, created_by=c["maker"].id,
    )
    c["db"].add(journal)
    c["db"].flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=invoice.id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency="AED", payment_date=date.today(),
        external_payment_reference="BANK-PARTIAL-STATEMENT",
        status="posted", exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"),
        cash_account_id=cash.id, journal_entry_id=journal.id,
        recorded_by=c["maker"].id,
    )
    c["db"].add(payment)
    c["db"].flush()
    journal.reference_id = payment.id
    c["db"].add(JournalLine(
        company_id=c["company"].id, entry_id=journal.id,
        account_id=c["payable"].id, description="Partial AP settlement",
        debit=Decimal("25"), credit=Decimal("0"),
        base_debit=Decimal("25"), base_credit=Decimal("0"),
    ))
    c["db"].commit()

    report = accounts.supplier_statement(
        c["company"].id, c["supplier"].id, None, None, c["db"], c["maker"],
    )
    payment_rows = [row for row in report["transactions"] if row["document_type"] == "supplier_payment"]
    assert len(payment_rows) == 1
    assert payment_rows[0]["document_reference"] == "BANK-PARTIAL-STATEMENT"
    assert payment_rows[0]["debit"] == "25.0000"


def test_ap_partial_payment_carrying_allocations_are_immutable_and_cumulative(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.currency = "USD"
    invoice.total_amount = Decimal("1.0000")
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("1.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-CARRY-ALLOC",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1029", name="AP Allocation Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    c["db"].add_all([installment, period, cash])
    c["db"].flush()
    payments = []
    for index, amount in enumerate(
        (Decimal("0.3333"), Decimal("0.3333"), Decimal("0.3334")), start=1,
    ):
        journal = JournalEntry(
            company_id=c["company"].id, period_id=period.id,
            entry_number=f"JE-AP-CARRY-{index}", entry_date=date.today(),
            description="AP carrying allocation test", currency="USD", base_currency="AED",
            exchange_rate=Decimal("1.23445"), status="draft",
            reference_type="supplier_payment", reference_id="pending",
            idempotency_key=f"ap-payment:pending-{index}", request_hash=str(index)*64,
            created_by=c["maker"].id,
        )
        c["db"].add(journal)
        c["db"].flush()
        payment = AccountsInstallmentPayment(
            company_id=c["company"].id, invoice_id=invoice.id,
            installment_id=installment.id, amount=amount,
            currency="USD", payment_date=date.today(),
            external_payment_reference=f"PART-{index}", status="draft_journal",
            exchange_rate=Decimal("1.23445"),
            carrying_base_amount=Decimal("0.4114") if index == 1 else (
                Decimal("0.4115") if index == 2 else Decimal("0.4116")
            ),
            cash_account_id=cash.id, journal_entry_id=journal.id,
            recorded_by=c["maker"].id,
            created_at=datetime(2026, 12, 10, 10, index, tzinfo=timezone.utc),
        )
        c["db"].add(payment)
        c["db"].flush()
        journal.reference_id = payment.id
        journal.idempotency_key = f"ap-payment:{payment.id}"
        payments.append(payment)
    c["db"].flush()

    allocations = []
    for payment in payments:
        allocated = accounts._installment_payment_carrying_base_amount(
            c["db"], invoice, installment, payment, Decimal("1.23445"),
        )
        allocations.append(allocated)

    assert allocations == [Decimal("0.4114"), Decimal("0.4115"), Decimal("0.4116")]
    assert sum(allocations, Decimal("0")) == Decimal("1.2345")
    # Saved carrying snapshots are immutable: preparing/replaying each
    # payment validates against them but never recalculates or overwrites.
    assert [Decimal(str(payment.carrying_base_amount)) for payment in payments] == allocations


def test_ap_partial_payment_carrying_allocation_uses_cumulative_prior_amounts(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.total_amount = Decimal("1.0000")
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("1.0000"),
        due_date=date.today()+timedelta(days=30), status="planned",
    )
    c["db"].add(installment)
    c["db"].flush()
    first, second = [
        AccountsInstallmentPayment(
            company_id=c["company"].id, invoice_id=invoice.id,
            installment_id=installment.id, amount=Decimal("0.5000"),
            currency="USD", payment_date=date.today(),
            external_payment_reference=f"ORDER-{index}", status="recorded_external",
            recorded_by=c["maker"].id,
            created_at=datetime(2026, 12, 10, 10, index, tzinfo=timezone.utc),
        )
        for index in (1, 2)
    ]
    c["db"].add_all([first, second])
    c["db"].flush()
    first_allocation = accounts._installment_payment_carrying_base_amount(
        c["db"], invoice, installment, first, Decimal("1.23445"),
    )
    assert first_allocation == Decimal("0.6172")
    # The calculation alone does not persist a snapshot...
    assert first.carrying_base_amount is None
    # ...so preparing the subsequent payment is blocked until the prior
    # payment's snapshot is saved (draft-journal lifecycle).
    with pytest.raises(HTTPException) as prior_missing:
        accounts._installment_payment_carrying_base_amount(
            c["db"], invoice, installment, second, Decimal("1.23445"),
        )
    assert prior_missing.value.status_code == 409
    # Save the first snapshot through the draft-journal lifecycle (journal,
    # exchange rate and cash account are required alongside the snapshot).
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-CARRY-PRIOR",
        start_date=date.today()-timedelta(days=5),
        end_date=date.today()+timedelta(days=5), status="open",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1030", name="AP Prior Snapshot Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    c["db"].add_all([period, cash])
    c["db"].flush()
    journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-CARRY-PRIOR", entry_date=date.today(),
        description="AP carrying prior snapshot test", currency="USD",
        base_currency="AED", exchange_rate=Decimal("1.23445"), status="draft",
        reference_type="supplier_payment", reference_id=first.id,
        idempotency_key=f"ap-payment:{first.id}", request_hash="7"*64,
        created_by=c["maker"].id,
    )
    c["db"].add(journal)
    c["db"].flush()
    first.journal_entry_id = journal.id
    first.exchange_rate = Decimal("1.23445")
    first.cash_account_id = cash.id
    first.carrying_base_amount = first_allocation
    first.status = "draft_journal"
    c["db"].flush()
    second_allocation = accounts._installment_payment_carrying_base_amount(
        c["db"], invoice, installment, second, Decimal("1.23445"),
    )
    assert second_allocation == Decimal("0.6173")
    assert Decimal(str(first.carrying_base_amount)) == first_allocation


def test_ap_installment_carrying_value_allocation_absorbs_cumulative_rounding(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.total_amount = Decimal("1.0000")
    installments = [
        AccountsInstallment(
            invoice_id=invoice.id, amount=Decimal("0.3334") if index == 3 else Decimal("0.3333"),
            due_date=date.today() + timedelta(days=index), status="planned",
        )
        for index in range(1, 4)
    ]
    c["db"].add_all(installments)
    c["db"].flush()

    allocations = [
        accounts._ap_installment_carrying_base_amount(
            c["db"], invoice, installment, Decimal("1.23445"),
        )
        for installment in installments
    ]
    assert allocations == [
        Decimal("0.4114"), Decimal("0.4115"), Decimal("0.4116"),
    ]
    assert sum(allocations, Decimal("0")) == Decimal("1.2345")
    independently_rounded = sum(
        (
            accounts._ap_base_currency_amount(
                Decimal(str(installment.amount)), Decimal("1.23445"),
            )
            for installment in installments
        ),
        Decimal("0"),
    )
    assert independently_rounded == Decimal("1.2344")

    # Recovery shortfall case: a schedule one fourth-decimal unit short of
    # the invoice total (0.3333 x 3 = 0.9999) is normalized so the final
    # installment absorbs the remainder, giving equal carrying allocations.
    shortfall_invoice = AccountsInvoice(
        company_id=c["company"].id, manual_purchase_order_id=c["po"].id,
        supplier_id=c["supplier"].id, invoice_number="SUP-TAX-CARRY-SHORTFALL",
        invoice_date=datetime.now(timezone.utc), currency="USD",
        subtotal=Decimal("1.0000"), tax_amount=Decimal("0"),
        total_amount=Decimal("1.0000"), status="approved",
        match_status="not_matched", original_filename="shortfall.pdf",
        content_type="application/pdf", file_size=4, file_data=b"test",
        uploaded_by=c["maker"].id,
    )
    c["db"].add(shortfall_invoice)
    c["db"].flush()
    shortfall_installments = [
        AccountsInstallment(
            invoice_id=shortfall_invoice.id, amount=Decimal("0.3333"),
            due_date=date.today() + timedelta(days=index), status="planned",
        )
        for index in range(1, 4)
    ]
    c["db"].add_all(shortfall_installments)
    c["db"].flush()
    shortfall_allocations = [
        accounts._ap_installment_carrying_base_amount(
            c["db"], shortfall_invoice, installment, Decimal("1.23445"),
        )
        for installment in shortfall_installments
    ]
    assert shortfall_allocations == [
        Decimal("0.4115"), Decimal("0.4115"), Decimal("0.4115"),
    ]
    assert sum(shortfall_allocations, Decimal("0")) == Decimal("1.2345")
    assert sum(
        (
            accounts._ap_base_currency_amount(
                Decimal(str(installment.amount)), Decimal("1.23445"),
            )
            for installment in shortfall_installments
        ),
        Decimal("0"),
    ) == Decimal("1.2342")


def test_installment_output_does_not_mark_payment_paid_until_journal_is_posted(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    period = FiscalPeriod(
        company_id=c["company"].id,
        name="FY-AP-INSTALLMENT-OUTPUT-DRAFT",
        start_date=today - timedelta(days=5),
        end_date=today + timedelta(days=5),
        status="open",
    )
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id,
        amount=Decimal("100.0000"),
        due_date=today + timedelta(days=30),
        status="planned",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1098", name="Pending Payment Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    db.add_all([period, installment, cash])
    db.flush()
    journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-INSTALLMENT-OUTPUT-DRAFT", entry_date=today,
        description="Unposted partial supplier payment", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="draft",
        reference_type="supplier_payment",
        reference_id="installment-output-payment-placeholder",
        request_hash="9" * 64, created_by=c["maker"].id,
    )
    db.add(journal)
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=c["invoice"].id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency="AED", payment_date=today,
        external_payment_reference="INSTALLMENT-OUTPUT-DRAFT-001",
        status="posted", exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"), cash_account_id=cash.id,
        journal_entry_id=journal.id, recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.flush()
    journal.reference_id = payment.id
    db.commit()

    result = accounts._installment_out(installment, db)
    assert result["status"] == "payment_pending_ledger"
    assert result["paid_amount"] == "0.0000"
    assert result["pending_ledger_amount"] == "25.0000"
    assert result["payments"][0]["journal_status"] == "draft"


def test_ap_aging_flags_posted_payment_linked_to_unrelated_journal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    cutoff = date.today()
    invoice.status = "approved"
    invoice.currency = "AED"
    invoice.total_amount = Decimal("100.0000")
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-AGING-UNRELATED-PAYMENT-JOURNAL",
        start_date=cutoff - timedelta(days=5), end_date=cutoff + timedelta(days=5),
        status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-AGING-UNRELATED-INV", entry_date=cutoff - timedelta(days=1),
        description="Posted supplier invoice journal", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="a" * 64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("100.0000"),
        due_date=cutoff + timedelta(days=30), status="partially_paid",
    )
    cash = LedgerAccount(
        company_id=c["company"].id, code="1097", name="Unrelated Journal Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True,
    )
    db.add_all([invoice_journal, installment, cash])
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id, invoice_id=invoice.id,
        installment_id=installment.id, amount=Decimal("25.0000"),
        currency="AED", payment_date=cutoff,
        external_payment_reference="AGING-UNRELATED-JOURNAL-001",
        status="posted", exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"), cash_account_id=cash.id,
        journal_entry_id=invoice_journal.id, recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.commit()

    report = accounts.supplier_ap_aging(c["company"].id, cutoff, db, c["maker"])
    detail = next(row for row in report["invoices"] if row["installment_id"] == installment.id)
    assert detail["outstanding"] == "100.0000"
    assert detail["pending_ledger_amount"] == "25.0000"
    assert detail["payment_status"] == "awaiting_ledger_post"


def test_installment_output_rejects_posted_payment_linked_to_invoice_journal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    today = date.today()
    period = FiscalPeriod(
        company_id=c["company"].id,
        name="FY-AP-INSTALLMENT-OUTPUT-UNRELATED",
        start_date=today - timedelta(days=5),
        end_date=today + timedelta(days=5),
        status="open",
    )
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id,
        amount=Decimal("100.0000"),
        due_date=today + timedelta(days=30),
        status="planned",
    )
    cash = LedgerAccount(
        company_id=c["company"].id,
        code="1096",
        name="Unrelated Journal Cash",
        account_type="asset",
        normal_balance="debit",
        system_key="cash",
        is_active=True,
    )
    db.add_all([period, installment, cash])
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id,
        period_id=period.id,
        entry_number="JE-AP-INSTALLMENT-OUTPUT-UNRELATED",
        entry_date=today,
        description="Unrelated posted supplier invoice journal",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="supplier_invoice",
        reference_id=c["invoice"].id,
        request_hash="b" * 64,
        created_by=c["maker"].id,
    )
    db.add(invoice_journal)
    db.flush()
    payment = AccountsInstallmentPayment(
        company_id=c["company"].id,
        invoice_id=c["invoice"].id,
        installment_id=installment.id,
        amount=Decimal("25.0000"),
        currency="AED",
        payment_date=today,
        external_payment_reference="INSTALLMENT-OUTPUT-UNRELATED-001",
        status="posted",
        exchange_rate=Decimal("1"),
        carrying_base_amount=Decimal("25.0000"),
        cash_account_id=cash.id,
        journal_entry_id=invoice_journal.id,
        recorded_by=c["maker"].id,
    )
    db.add(payment)
    db.commit()

    result = accounts._installment_out(installment, db)

    assert result["status"] == "payment_pending_ledger"
    assert result["paid_amount"] == "0.0000"
    assert result["pending_ledger_amount"] == "25.0000"
    assert result["payments"][0]["journal_status"] is None

def test_partial_payment_idempotent_retry_does_not_accept_unrelated_journal(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("100.0000")
    today = date.today()
    period = FiscalPeriod(
        company_id=c["company"].id,
        name="FY-PARTIAL-IDEMPOTENT-JOURNAL-INTEGRITY",
        start_date=today - timedelta(days=2),
        end_date=today + timedelta(days=2),
        status="open",
    )
    invoice_journal = JournalEntry(
        company_id=c["company"].id,
        period_id=period.id,
        entry_number="JE-PARTIAL-IDEMPOTENT-INV",
        entry_date=today,
        description="Supplier invoice",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="supplier_invoice",
        reference_id=invoice.id,
        request_hash="c" * 64,
        created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id,
        amount=Decimal("100.0000"),
        due_date=today + timedelta(days=30),
        status="planned",
    )
    cash = LedgerAccount(
        company_id=c["company"].id,
        code="1098",
        name="Idempotent Retry Cash",
        account_type="asset",
        normal_balance="debit",
        system_key="cash",
        is_active=True,
    )
    db.add(period)
    db.flush()
    invoice_journal.period_id = period.id
    db.add_all([invoice_journal, installment, cash])
    db.commit()

    payload = accounts.InstallmentPaymentCreate(
        amount=Decimal("25.0000"),
        external_payment_reference="IDEMPOTENT-UNRELATED-JOURNAL-001",
    )
    first = accounts.record_installment_partial_payment(
        c["company"].id, invoice.id, installment.id, payload, db, c["maker"],
    )
    payment = db.scalar(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == c["company"].id,
        AccountsInstallmentPayment.id == first["id"],
    ))
    assert payment is not None

    # Simulate a legacy/inconsistent row whose journal FK points at the
    # supplier invoice journal instead of its own supplier-payment journal.
    payment.status = "posted"
    payment.journal_entry_id = invoice_journal.id
    payment.exchange_rate = Decimal("1")
    payment.carrying_base_amount = Decimal("25.0000")
    payment.cash_account_id = cash.id
    db.commit()

    # The serializer must reject even an explicitly supplied unrelated journal.
    serialized = accounts._supplier_payment_out(payment, invoice_journal)
    assert serialized["journal_entry_id"] is None
    assert serialized["journal_status"] is None

    retry = accounts.record_installment_partial_payment(
        c["company"].id, invoice.id, installment.id, payload, db, c["maker"],
    )

    assert retry["id"] == first["id"]
    assert retry["journal_entry_id"] is None
    assert retry["journal_status"] is None


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_supplier_invoice_uploader_cannot_review_own_invoice(ap_tax_context, monkeypatch, decision):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.status = "pending_review"
    invoice.match_status = "matched"
    monkeypatch.setattr(accounts, "_refresh_match", lambda db, row: None)

    review = getattr(accounts, f"{decision}_invoice")
    with pytest.raises(HTTPException) as forbidden:
        review(
            c["company"].id, invoice.id,
            accounts.InvoiceReview(note="Review attempt"),
            c["db"], c["maker"],
        )

    assert forbidden.value.status_code == 403
    c["db"].refresh(invoice)
    assert invoice.status == "pending_review"
    assert invoice.reviewed_by is None
    assert invoice.reviewed_at is None


def test_cheque_eligible_invoice_does_not_expose_foreign_company_supplier_or_po(ap_tax_context, monkeypatch):
    c = ap_tax_context
    monkeypatch.setattr(accounts, "_cheque_member", lambda *args, **kwargs: None)
    db = c["db"]
    foreign_company = Company(name="Foreign AP Company", country="AE", currency="AED")
    db.add(foreign_company)
    db.flush()
    foreign_supplier = ProcurementSupplier(
        company_id=foreign_company.id, name="CONFIDENTIAL FOREIGN SUPPLIER",
        supplier_code="FOREIGN-AP-01",
    )
    db.add(foreign_supplier)
    db.flush()
    foreign_po = ManualPurchaseOrder(
        company_id=foreign_company.id, supplier_id=foreign_supplier.id,
        po_number="FOREIGN-PO-SECRET", status="issued", currency="AED",
        subtotal=Decimal("100"), tax_amount=Decimal("0"),
        discount_amount=Decimal("0"), total_amount=Decimal("100"),
        supplier_name_snapshot=foreign_supplier.name, created_by=c["maker"].id,
    )
    db.add(foreign_po)
    db.flush()
    c["invoice"].status = "approved"
    c["invoice"].supplier_id = foreign_supplier.id
    c["invoice"].manual_purchase_order_id = foreign_po.id
    db.commit()

    result = accounts.list_cheque_eligible_invoices(c["company"].id, db, c["maker"])
    assert len(result) == 1
    assert result[0]["supplier_name"] == "—"
    assert result[0]["purchase_order_number"] is None
    assert "CONFIDENTIAL FOREIGN SUPPLIER" not in str(result)
    assert "FOREIGN-PO-SECRET" not in str(result)


def test_create_cheque_request_rejects_foreign_company_purchase_order(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    monkeypatch.setattr(accounts, "_cheque_member", lambda *args, **kwargs: None)
    foreign_company = Company(name="Foreign PO Company", country="AE", currency="AED")
    db.add(foreign_company)
    db.flush()
    foreign_supplier = ProcurementSupplier(
        company_id=foreign_company.id, name="Foreign PO Supplier",
        supplier_code="FOREIGN-PO-SUP-01",
    )
    db.add(foreign_supplier)
    db.flush()
    foreign_po = ManualPurchaseOrder(
        company_id=foreign_company.id, supplier_id=foreign_supplier.id,
        po_number="FOREIGN-PO-REQUEST-SECRET", status="issued", currency="AED",
        subtotal=Decimal("100"), tax_amount=Decimal("0"),
        discount_amount=Decimal("0"), total_amount=Decimal("100"),
        supplier_name_snapshot=foreign_supplier.name, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=c["invoice"].id, amount=Decimal(str(c["invoice"].total_amount)),
        due_date=date.today(), status="planned",
    )
    db.add(foreign_po)
    db.flush()
    c["invoice"].status = "approved"
    c["invoice"].manual_purchase_order_id = foreign_po.id
    db.add(installment)
    db.commit()

    with pytest.raises(HTTPException) as foreign_po_error:
        accounts.create_cheque_request(
            c["company"].id,
            accounts.ChequeRequestCreate(
                invoice_id=c["invoice"].id, installment_id=installment.id,
                amount=Decimal(str(installment.amount)), reason="Supplier settlement",
            ),
            db, c["maker"],
        )
    assert foreign_po_error.value.status_code == 409
    assert db.scalar(select(ChequeRequest).where(
        ChequeRequest.invoice_id == c["invoice"].id
    )) is None


def test_cheque_execution_rejects_blank_cheque_number(ap_tax_context, monkeypatch):
    c = ap_tax_context
    request = ChequeRequest(
        company_id=c["company"].id,
        invoice_id=c["invoice"].id,
        request_number="CHQ-BLANK-NUMBER",
        supplier_name_snapshot=c["supplier"].name,
        invoice_number_snapshot=c["invoice"].invoice_number,
        amount=Decimal("25.0000"),
        currency="AED",
        reason="Supplier payment by cheque",
        status="approved",
        created_by=c["maker"].id,
    )
    c["db"].add(request)
    c["db"].commit()
    monkeypatch.setattr(
        accounts,
        "_cheque_member",
        lambda *args, **kwargs: None,
    )
    with pytest.raises(HTTPException) as blank:
        accounts.execute_cheque_request(
            c["company"].id,
            request.id,
            accounts.ChequeRequestExecution(cheque_number="   "),
            c["db"],
            c["maker"],
        )
    assert blank.value.status_code == 422
    c["db"].refresh(request)
    assert request.status == "approved"
    assert request.cheque_number is None


def test_invoice_upload_translates_concurrent_duplicate_constraint_to_conflict(ap_tax_context, monkeypatch):
    c = ap_tax_context
    class PDFUpload:
        filename = "supplier-invoice.pdf"
        content_type = "application/pdf"
        async def read(self, limit):
            return b"%PDF-1.7 test invoice"

    monkeypatch.setattr(accounts, "_member", lambda *args, **kwargs: None)
    original_flush = c["db"].flush
    def simulate_unique_constraint_race(*args, **kwargs):
        pending = any(isinstance(row, AccountsInvoice) and row.invoice_number == "SUP-CONCURRENT-001" for row in c["db"].new)
        if pending:
            raise IntegrityError("INSERT accounts_invoices", {}, Exception(
                "UNIQUE constraint failed: accounts_invoices.company_id, accounts_invoices.supplier_id, accounts_invoices.invoice_number"
            ))
        return original_flush(*args, **kwargs)
    monkeypatch.setattr(c["db"], "flush", simulate_unique_constraint_race)
    with pytest.raises(HTTPException) as conflict:
        asyncio.run(accounts.upload_invoice(
            c["company"].id, "SUP-CONCURRENT-001", c["supplier"].id, "AED",
            Decimal("100.0000"), Decimal("0.0000"), Decimal("100.0000"),
            c["po"].id, "manual", None, None, PDFUpload(), c["db"], c["maker"],
        ))
    assert conflict.value.status_code == 409
    assert c["db"].scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == c["company"].id,
        AccountsInvoice.invoice_number == "SUP-CONCURRENT-001",
    )) is None


def test_invoice_upload_does_not_mislabel_other_integrity_errors_as_duplicate(ap_tax_context, monkeypatch):
    c = ap_tax_context
    class PDFUpload:
        filename = "supplier-invoice.pdf"
        content_type = "application/pdf"
        async def read(self, limit):
            return b"%PDF-1.7 test invoice"

    monkeypatch.setattr(accounts, "_member", lambda *args, **kwargs: None)
    original_flush = c["db"].flush
    def simulate_foreign_key_failure(*args, **kwargs):
        pending = any(isinstance(row, AccountsInvoice) and row.invoice_number == "SUP-FK-FAIL-001" for row in c["db"].new)
        if pending:
            raise IntegrityError("INSERT accounts_invoices", {}, Exception("foreign key constraint failed"))
        return original_flush(*args, **kwargs)
    monkeypatch.setattr(c["db"], "flush", simulate_foreign_key_failure)
    with pytest.raises(IntegrityError):
        asyncio.run(accounts.upload_invoice(
            c["company"].id, "SUP-FK-FAIL-001", c["supplier"].id, "AED",
            Decimal("100.0000"), Decimal("0.0000"), Decimal("100.0000"),
            c["po"].id, "manual", None, None, PDFUpload(), c["db"], c["maker"],
        ))


def test_cheque_request_rejects_legacy_unreversed_installment_payment_and_hides_it_from_eligible_list(ap_tax_context, monkeypatch):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("105.0000")
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30), status="planned",
    )
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-CHEQUE-LEGACY-PAYMENT",
        start_date=date.today() - timedelta(days=5),
        end_date=date.today() + timedelta(days=5), status="open",
    )
    db.add_all([installment, period])
    db.flush()
    payment_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-CHEQUE-LEGACY-PAYMENT", entry_date=date.today(),
        description="Legacy supplier payment", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_payment", reference_id=installment.id,
        request_hash="9" * 64, created_by=c["maker"].id,
    )
    db.add(payment_journal)
    db.commit()
    monkeypatch.setattr(
        accounts, "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )
    eligible = accounts.list_cheque_eligible_invoices(c["company"].id, db, c["maker"])
    invoice_row = next(row for row in eligible if row["id"] == invoice.id)
    assert invoice_row["installments"] == []
    with pytest.raises(HTTPException) as conflict:
        accounts.create_cheque_request(
            c["company"].id,
            accounts.ChequeRequestCreate(
                invoice_id=invoice.id, installment_id=installment.id,
                amount=Decimal("105.0000"), reason="Supplier payment by cheque",
            ),
            db, c["maker"],
        )
    assert conflict.value.status_code == 409
    assert db.scalar(select(ChequeRequest).where(
        ChequeRequest.company_id == c["company"].id,
        ChequeRequest.installment_id == installment.id,
    )) is None


def test_legacy_installment_payment_rejects_whitespace_only_external_reference(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    invoice = c["invoice"]
    invoice.status = "approved"
    period = FiscalPeriod(
        company_id=c["company"].id, name="FY-AP-BLANK-REFERENCE",
        start_date=date.today() - timedelta(days=5),
        end_date=date.today() + timedelta(days=5), status="open",
    )
    db.add(period)
    db.flush()
    invoice_journal = JournalEntry(
        company_id=c["company"].id, period_id=period.id,
        entry_number="JE-AP-BLANK-REFERENCE", entry_date=date.today(),
        description="Supplier invoice", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_invoice", reference_id=invoice.id,
        request_hash="7" * 64, created_by=c["maker"].id,
    )
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal(str(invoice.total_amount)),
        due_date=date.today() + timedelta(days=30), status="planned",
    )
    db.add_all([invoice_journal, installment])
    db.commit()
    with pytest.raises(HTTPException) as blank:
        accounts.record_installment_payment(
            c["company"].id, invoice.id, installment.id,
            accounts.PaymentRecord(external_payment_reference="   "),
            db, c["maker"],
        )
    assert blank.value.status_code == 422
    db.refresh(installment)
    assert installment.status == "planned"
    assert installment.external_payment_reference is None


def test_cheque_request_rejects_whitespace_only_reason(ap_tax_context, monkeypatch):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.status = "approved"
    invoice.total_amount = Decimal("105.0000")
    installment = AccountsInstallment(
        invoice_id=invoice.id, amount=Decimal("105.0000"),
        due_date=date.today() + timedelta(days=30), status="planned",
    )
    c["db"].add(installment)
    c["db"].commit()
    monkeypatch.setattr(
        accounts, "require_company_access",
        lambda *args, **kwargs: type("Member", (), {"role": "company_admin"})(),
    )
    with pytest.raises(HTTPException) as blank:
        accounts.create_cheque_request(
            c["company"].id,
            accounts.ChequeRequestCreate(
                invoice_id=invoice.id, installment_id=installment.id,
                amount=Decimal("105.0000"), reason="     ",
            ),
            c["db"], c["maker"],
        )
    assert blank.value.status_code == 422
    assert c["db"].scalar(select(ChequeRequest).where(
        ChequeRequest.company_id == c["company"].id,
        ChequeRequest.installment_id == installment.id,
    )) is None


def test_invoice_upload_rejects_whitespace_only_invoice_number(ap_tax_context, monkeypatch):
    c = ap_tax_context
    class PDFUpload:
        filename = "supplier-invoice.pdf"
        content_type = "application/pdf"
        async def read(self, limit):
            return b"%PDF-1.7 test invoice"

    monkeypatch.setattr(accounts, "_member", lambda *args, **kwargs: None)
    with pytest.raises(HTTPException) as blank:
        asyncio.run(accounts.upload_invoice(
            c["company"].id, "   ", c["supplier"].id, "AED",
            Decimal("100.0000"), Decimal("0.0000"), Decimal("100.0000"),
            c["po"].id, "manual", None, None, PDFUpload(), c["db"], c["maker"],
        ))
    assert blank.value.status_code == 422
    assert c["db"].scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == c["company"].id,
        AccountsInvoice.invoice_number == "",
    )) is None



def test_invoice_upload_checks_cumulative_po_total_without_line_details(ap_tax_context):
    c = ap_tax_context
    # Existing pending invoice consumes 40 of the 100 PO total.
    c["invoice"].subtotal = Decimal("40.0000")
    c["invoice"].tax_amount = Decimal("0.0000")
    c["invoice"].total_amount = Decimal("40.0000")
    c["db"].commit()

    class PDFUpload:
        filename = "supplier-invoice.pdf"
        content_type = "application/pdf"

        async def read(self, limit):
            return b"%PDF-1.7 test invoice"

    created = asyncio.run(accounts.upload_invoice(
        c["company"].id, "SUP-CUMULATIVE-NO-LINES-001", c["supplier"].id, "AED",
        Decimal("70.0000"), Decimal("0.0000"), Decimal("70.0000"),
        c["po"].id, "manual", None, None, PDFUpload(), c["db"], c["maker"],
    ))

    assert created["status"] == "pending_review"
    assert created["match_status"] == "exception"
    assert "Cumulative supplier invoices exceed" in created["match_notes"]


def test_invoice_match_caps_gross_po_value_before_withholding(ap_tax_context):
    c = ap_tax_context
    invoice = c["invoice"]
    invoice.subtotal = Decimal("105.0000")
    invoice.tax_amount = Decimal("0.0000")
    invoice.total_amount = Decimal("95.0000")

    # Withholding reduces the supplier payable, not the gross procurement cost.
    c["db"].add(AccountsInvoiceLine(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        manual_purchase_order_id=c["po"].id,
        manual_purchase_order_item_id=c["po_line"].id,
        description="Professional service",
        quantity=Decimal("2.0000"),
        unit="hour",
        unit_price=Decimal("52.5000"),
        line_subtotal=Decimal("105.0000"),
        tax_amount=Decimal("0.0000"),
        withholding_amount=Decimal("10.0000"),
        line_total=Decimal("105.0000"),
    ))
    c["db"].commit()

    accounts._refresh_match(c["db"], invoice)

    assert invoice.match_status == "exception"
    assert "Cumulative supplier invoices exceed" in invoice.match_notes

def test_cheque_number_is_unique_within_company(ap_tax_context):
    c = ap_tax_context
    db = c["db"]
    base = dict(
        company_id=c["company"].id,
        invoice_id=c["invoice"].id,
        request_number="CHQ-UNIQUE-001",
        supplier_name_snapshot=c["supplier"].name,
        invoice_number_snapshot=c["invoice"].invoice_number,
        amount=Decimal("25.0000"),
        currency="AED",
        reason="Supplier payment by cheque",
        status="executed",
        created_by=c["maker"].id,
        cheque_number="CHQ-10001",
    )
    db.add(ChequeRequest(**base))
    db.commit()
    db.add(ChequeRequest(**{**base, "request_number": "CHQ-UNIQUE-002"}))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

def test_cheque_execution_integrity_error_only_maps_duplicate_cheque_number():
    duplicate = IntegrityError(
        "UPDATE accounts_cheque_requests",
        {},
        Exception(
            "UNIQUE constraint failed: accounts_cheque_requests.company_id, "
            "accounts_cheque_requests.cheque_number"
        ),
    )
    unrelated = IntegrityError(
        "UPDATE accounts_cheque_requests",
        {},
        Exception("NOT NULL constraint failed: accounts_cheque_requests.executed_by"),
    )

    assert accounts._is_cheque_number_unique_violation(duplicate) is True
    assert accounts._is_cheque_number_unique_violation(unrelated) is False

def test_company_full_viewer_can_read_cheque_request_history(ap_tax_context, monkeypatch):
    c = ap_tax_context
    monkeypatch.setattr(
        accounts,
        "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_full_viewer"),
    )

    result = accounts.list_cheque_requests(c["company"].id, c["db"], c["maker"])

    assert result == []

def test_cheque_request_creator_cannot_approve_own_request(ap_tax_context):
    context = ap_tax_context
    invoice = context["invoice"]
    request = ChequeRequest(
        company_id=context["company"].id,
        invoice_id=invoice.id,
        request_number="CHQ-SELF-APPROVAL-TEST",
        supplier_name_snapshot=context["supplier"].name,
        invoice_number_snapshot=invoice.invoice_number,
        amount=Decimal("10.0000"),
        currency=invoice.currency,
        reason="Supplier payment approval test",
        status="pending_procurement_approval",
        created_by=context["maker"].id,
    )
    context["db"].add(request)
    context["db"].commit()

    with pytest.raises(HTTPException) as forbidden:
        accounts._review_cheque_request(
            context["company"].id,
            request.id,
            accounts.ChequeRequestReview(note="Self approval attempt"),
            context["db"],
            context["maker"],
            "approved",
        )

    assert forbidden.value.status_code == 403
    context["db"].refresh(request)
    assert request.status == "pending_procurement_approval"
    assert request.reviewed_by is None
