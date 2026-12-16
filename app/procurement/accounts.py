"""Accounts invoice workflow integrated with NOVA company memberships and POs."""

from datetime import date, datetime, timezone
import json
import re
from hashlib import sha256
from decimal import Decimal, ROUND_HALF_UP, localcontext
from io import BytesIO
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from app.procurement.inventory_models import (
    InventoryReceipt, InventoryReceiptLine,
    ManualInventoryReceipt, ManualInventoryReceiptLine,
    InventoryCostTransaction, InventoryMovement, InventoryInvoiceCostSettlement,
)
from app.procurement.purchase_orders import PurchaseOrderItem
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.accounts_models import (
    AccountsInvoice, AccountsInvoiceLine, AccountsInstallment, AccountsInstallmentPayment,
    ChequeRequest, ChequeRequestAttachment,
)
from app.procurement.bank_models import BankAccount
from app.procurement.finance_models import SupplierAdvanceApplication
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.procurement.models import ProcurementSupplier
from app.procurement.tax_models import CompanyTaxProfile, CompanyTaxCode, CompanyTaxRuleVersion
from app.procurement.tax_calculator import calculate_tax
from app.procurement.e_invoicing import assert_incoming_supplier_invoice_channel_ready
from app.procurement.inventory_costing import _company_currency, _assert_cost_transaction_journal_integrity, capitalize_nonrecoverable_tax, preview_nonrecoverable_inventory_tax_replay
from app.procurement.purchase_orders import PurchaseOrder
from app.procurement.project_models import validate_project_id
from app.procurement.quotations import require_company_access
from app.security import get_current_user

router = APIRouter(prefix="/procurement/companies/{company_id}/accounts", tags=["Accounts"])


class InventoryTaxReplayPreviewInput(BaseModel):
    exchange_rate: Decimal = Field(gt=0, max_digits=18, decimal_places=8)

def _safe_attachment_filename(value: str | None) -> str:
    name = (value or "attachment").replace("\\", "/").split("/")[-1]
    name = "".join(char for char in name if ord(char) >= 32 and ord(char) != 127)
    name = name.replace('"', "").strip()[:255]
    return name or "attachment"


def _attachment_content_disposition(value: str | None) -> str:
    name = _safe_attachment_filename(value)
    fallback = name.encode("ascii", "ignore").decode("ascii")
    fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", fallback).strip(" .") or "attachment"
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


def _is_cheque_number_unique_violation(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    sqlite_duplicate = (
        "unique constraint failed: accounts_cheque_requests.company_id, accounts_cheque_requests.cheque_number"
        in str(exc.orig).lower()
    )
    return constraint_name == "uq_cheque_request_company_cheque_number" or sqlite_duplicate


MAX_FILE_SIZE = 10 * 1024 * 1024
# Enterprise batch 5: finance_manager operates/approves finance and
# may prepare/post GL journals; general_manager reads and approves.
# Procurement roles are deliberately absent: they cannot approve or
# post supplier invoices.
# Batch 7: general_manager reads/approves but must not create or
# edit AP documents, so it leaves CLERK_ROLES; board/auditor read.
CLERK_ROLES = ("company_admin", "finance_manager",
               "accounts_manager", "accounts_clerk")
READ_ROLES = CLERK_ROLES + (
    "general_manager", "board_member", "internal_auditor")
MANAGER_ROLES = ("company_admin", "finance_manager", "accounts_manager")
APPROVER_ROLES = ("company_admin", "finance_manager", "general_manager",
                  "accounts_manager")
# Only these roles may approve an invoice above the PO-eligible amount.
OVER_PO_EXCEPTION_ROLES = ("finance_manager", "general_manager")


def _ap_base_currency_amount(amount: Decimal, exchange_rate: Decimal) -> Decimal:
    """Convert an AP amount using the same half-up precision as GL posting validation."""
    return (Decimal(str(amount)) * Decimal(str(exchange_rate))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP,
    )


def _ap_installment_carrying_base_amount(
    db: Session,
    invoice: AccountsInvoice,
    installment: AccountsInstallment,
    invoice_exchange_rate: Decimal,
) -> Decimal:
    """Allocate invoice carrying value cumulatively so installment rounding cannot drift."""
    installments = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
    ).order_by(AccountsInstallment.due_date, AccountsInstallment.id)).all()
    if not installments or all(row.id != installment.id for row in installments):
        raise HTTPException(409, "The installment is not part of the supplier invoice payment schedule")

    # A schedule created after an unallocated advance application is
    # net of that application; the remaining AP carrying value is too.
    expected_total = (
        _invoice_net_payable_amount(db, invoice)
        - _advance_applied_total(db, invoice.company_id,
                                 invoice_id=invoice.id,
                                 unallocated_only=True)
    ).quantize(Decimal("0.0001"))
    scheduled_total = sum(
        (Decimal(str(row.amount)).quantize(Decimal("0.0001")) for row in installments),
        Decimal("0"),
    )
    # Permit only a one-unit fourth-decimal shortfall; the final installment
    # absorbs that rounding remainder so total carrying value remains exact.
    if scheduled_total > expected_total or expected_total - scheduled_total > Decimal("0.0001"):
        raise HTTPException(409, "The supplier installment schedule no longer equals the invoice net payable")

    cumulative_transaction_amount = Decimal("0")
    prior_carrying_amount = Decimal("0")
    for index, row in enumerate(installments):
        cumulative_transaction_amount += Decimal(str(row.amount)).quantize(Decimal("0.0001"))
        normalized_cumulative_amount = (
            expected_total
            if index == len(installments) - 1
            else (cumulative_transaction_amount * expected_total / scheduled_total)
        )
        cumulative_carrying_amount = _ap_base_currency_amount(
            normalized_cumulative_amount, invoice_exchange_rate,
        )
        if row.id == installment.id:
            allocated = cumulative_carrying_amount - prior_carrying_amount
            if allocated <= 0:
                raise HTTPException(422, "Installment carrying value is too small to represent in company base currency")
            return allocated
        prior_carrying_amount = cumulative_carrying_amount
    raise HTTPException(409, "The installment could not be allocated to the invoice carrying value")

def _active_installment_payment_total(db: Session, company_id: str, installment_id: str) -> Decimal:
    """Count every payment reservation until its linked journal is fully reversed."""
    return sum((
        Decimal(str(payment.amount)).quantize(Decimal("0.0001"))
        for payment in db.scalars(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.installment_id == installment_id,
            AccountsInstallmentPayment.status != "reversed",
        )).all()
    ), Decimal("0"))


def _advance_applied_total(db: Session, company_id: str, *,
                           invoice_id: str | None = None,
                           installment_id: str | None = None,
                           unallocated_only: bool = False) -> Decimal:
    """Active (non-reversed) supplier-advance applications."""
    stmt = select(SupplierAdvanceApplication).where(
        SupplierAdvanceApplication.company_id == company_id,
        SupplierAdvanceApplication.status == "applied")
    if invoice_id:
        stmt = stmt.where(
            SupplierAdvanceApplication.invoice_id == invoice_id)
    if installment_id:
        stmt = stmt.where(
            SupplierAdvanceApplication.installment_id == installment_id)
    if unallocated_only:
        stmt = stmt.where(
            SupplierAdvanceApplication.installment_id.is_(None))
    return sum((Decimal(str(row.amount)).quantize(Decimal("0.0001"))
                for row in db.scalars(stmt).all()), Decimal("0"))


def _reject_payment_if_cheque_reserved(db: Session, company_id: str, installment_id: str):
    """Mirror cheque creation's duplicate check in the opposite direction.

    Cheque creation refuses an installment with an active payment; recording
    a payment must likewise refuse an installment reserved by a cheque that
    has not been rejected (pending, approved, or already executed), or the
    supplier can be paid twice.
    """
    cheque = db.scalar(select(ChequeRequest).where(
        ChequeRequest.company_id == company_id,
        ChequeRequest.installment_id == installment_id,
        ChequeRequest.status != "rejected",
    ).limit(1))
    if cheque is not None:
        if cheque.status == "executed":
            raise HTTPException(
                409,
                "This installment was already settled by an executed cheque; "
                "reconcile that cheque payment before recording another payment",
            )
        raise HTTPException(
            409,
            "An active cheque request already exists for this installment; "
            "reject it before recording another payment",
        )


def _installment_payment_carrying_base_amount(
    db: Session,
    invoice: AccountsInvoice,
    installment: AccountsInstallment,
    payment: AccountsInstallmentPayment,
    invoice_exchange_rate: Decimal,
) -> Decimal:
    """Allocate carrying value cumulatively across active partial payments."""
    payments = db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == invoice.company_id,
        AccountsInstallmentPayment.invoice_id == invoice.id,
        AccountsInstallmentPayment.installment_id == installment.id,
        AccountsInstallmentPayment.status != "reversed",
    ).order_by(
        AccountsInstallmentPayment.created_at,
        AccountsInstallmentPayment.id,
    )).all()
    if not payments or all(row.id != payment.id for row in payments):
        raise HTTPException(409, "The supplier payment is not part of this active installment")
    installment_amount = Decimal(str(installment.amount)).quantize(Decimal("0.0001"))
    installment_carrying = _ap_installment_carrying_base_amount(
        db, invoice, installment, invoice_exchange_rate,
    )
    active_total = sum(
        (Decimal(str(row.amount)).quantize(Decimal("0.0001")) for row in payments),
        Decimal("0"),
    )
    rounding_complete = Decimal("0") <= installment_amount - active_total <= Decimal("0.0001")
    cumulative = Decimal("0")
    prior_carrying = Decimal("0")
    for index, row in enumerate(payments):
        cumulative += Decimal(str(row.amount)).quantize(Decimal("0.0001"))
        if cumulative > installment_amount:
            raise HTTPException(409, "Active supplier payments exceed their installment amount")
        cumulative_carrying = (
            installment_carrying
            if rounding_complete and index == len(payments) - 1
            else _ap_base_currency_amount(cumulative, invoice_exchange_rate)
        )
        allocated = cumulative_carrying - prior_carrying
        if row.id != payment.id and row.carrying_base_amount is None:
            raise HTTPException(
                409,
                "A prior supplier payment must have a saved carrying-value snapshot before a later payment can be prepared",
            )
        if row.carrying_base_amount is not None:
            stored = Decimal(str(row.carrying_base_amount)).quantize(Decimal("0.0001"))
            if stored != allocated:
                raise HTTPException(409, "A supplier payment carrying-value allocation conflicts with its cumulative position")
        if row.id == payment.id:
            if allocated <= 0:
                raise HTTPException(422, "Payment carrying value is too small to represent in company base currency")
            # Persist only when the payment enters the draft-journal lifecycle.
            return allocated
        prior_carrying = cumulative_carrying
    raise HTTPException(409, "The supplier payment carrying value could not be allocated")


def _supplier_payment_out(row: AccountsInstallmentPayment, journal: JournalEntry | None = None):
    return {
        "id": row.id,
        "invoice_id": row.invoice_id,
        "installment_id": row.installment_id,
        "amount": str(row.amount),
        "currency": row.currency,
        "payment_date": row.payment_date,
        "external_payment_reference": row.external_payment_reference,
        "memo": row.memo,
        "status": row.status,
        "exchange_rate": str(row.exchange_rate) if row.exchange_rate is not None else None,
        "cash_account_id": row.cash_account_id,
        "bank_account_id": row.bank_account_id,
        "journal_entry_id": row.journal_entry_id,
        "reversal_entry_id": row.reversal_entry_id,
        "journal_status": journal.status if journal is not None else None,
        "recorded_by": row.recorded_by,
        "created_at": row.created_at,
    }




def _other_eligible_member_exists(db: Session, company_id: str, actor_id: int, roles) -> bool:
    """True when another active member could perform the checked action.

    Maker-checker (segregation of duties) is enforced only then: a sole
    eligible operator in a single-user company is waived through, because
    otherwise they could never approve/post/execute anything at all.
    """
    return db.scalar(select(CompanyMembership.id).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id != actor_id,
        CompanyMembership.is_active.is_(True),
        CompanyMembership.role.in_(tuple(roles)),
    ).limit(1)) is not None


def _enforce_maker_checker(db, company_id, actor: User, maker_ids, roles, action: str):
    """403 when the actor made the item and another eligible checker exists."""
    if actor.id in {m for m in maker_ids if m is not None} and _other_eligible_member_exists(
        db, company_id, actor.id, roles
    ):
        raise HTTPException(
            403,
            f"Segregation of duties: the maker cannot {action} their own item "
            "while another eligible member can do it",
        )

def _member(db: Session, company_id: str, user: User, roles=READ_ROLES):
    member = require_company_access(db, company_id, user, write=False)
    if member.role not in roles:
        raise HTTPException(403, "You do not have permission to access accounts")
    return member


def _po(db: Session, company_id: str, po_id: str, po_type: str):
    if po_type == "manual":
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == po_id,
            ManualPurchaseOrder.company_id == company_id,
        ).with_for_update())
    elif po_type == "award":
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == po_id,
            PurchaseOrder.company_id == company_id,
        ).with_for_update())
    else:
        raise HTTPException(422, "Purchase order type must be manual or award")
    if po is None:
        raise HTTPException(404, "Purchase order not found in this company")
    if po.status not in ("issued", "received"):
        raise HTTPException(409, "Only issued or fully received purchase orders can be linked to supplier invoices")
    return po




@router.post("/invoices/{invoice_id}/lines/{invoice_line_id}/inventory-tax-replay-preview")
def preview_invoice_inventory_tax_replay(
    company_id: str,
    invoice_id: str,
    invoice_line_id: str,
    payload: InventoryTaxReplayPreviewInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Preview the WAC impact of nonrecoverable inventory tax without posting."""
    _member(db, company_id, user, roles=MANAGER_ROLES)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == invoice_id,
    ))
    if invoice is None:
        raise HTTPException(404, "Supplier invoice not found in this company")
    if invoice.status != "approved":
        raise HTTPException(409, "Approve the supplier invoice before previewing its inventory tax capitalization")
    invoice_line = db.scalar(select(AccountsInvoiceLine).where(
        AccountsInvoiceLine.company_id == company_id,
        AccountsInvoiceLine.invoice_id == invoice_id,
        AccountsInvoiceLine.id == invoice_line_id,
    ))
    if invoice_line is None:
        raise HTTPException(404, "Supplier invoice line not found in this company")
    nonrecoverable = Decimal(str(invoice_line.nonrecoverable_tax_amount or 0))
    if nonrecoverable <= 0:
        raise HTTPException(409, "This invoice line has no nonrecoverable tax to capitalize")
    if invoice_line.manual_purchase_order_item_id:
        po_line_id, manual = invoice_line.manual_purchase_order_item_id, True
    elif invoice_line.purchase_order_item_id:
        po_line_id, manual = invoice_line.purchase_order_item_id, False
    else:
        raise HTTPException(409, "Invoice line is not linked to a purchase-order item")

    receipt_cost = _inventory_receipt_cost_for_po_line(db, company_id, po_line_id, manual)
    if receipt_cost is None:
        raise HTTPException(409, "No posted inventory receipts are linked to this invoice line")

    prior_settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
        InventoryInvoiceCostSettlement.company_id == company_id,
        InventoryInvoiceCostSettlement.po_line_id == po_line_id,
        InventoryInvoiceCostSettlement.is_reversed.is_(False),
    ).order_by(InventoryInvoiceCostSettlement.created_at, InventoryInvoiceCostSettlement.id)).all()
    allocated_by_receipt = {}
    for prior in prior_settlements:
        if not prior.receipt_cost_allocations:
            raise HTTPException(409, "A prior GRNI settlement has no receipt-level allocation details")
        for allocation in prior.receipt_cost_allocations:
            receipt_id = allocation["cost_transaction_id"]
            entry = allocated_by_receipt.setdefault(
                receipt_id, {"quantity": Decimal("0"), "amount": Decimal("0")}
            )
            entry["quantity"] += Decimal(str(allocation["quantity"]))
            entry["amount"] += Decimal(str(allocation["amount_base"]))

    remaining_to_allocate = Decimal(str(invoice_line.quantity))
    receipt_allocations = []
    for receipt_tx in receipt_cost["transactions"]:
        prior = allocated_by_receipt.get(
            receipt_tx["id"], {"quantity": Decimal("0"), "amount": Decimal("0")}
        )
        remaining_qty = receipt_tx["quantity"] - prior["quantity"]
        remaining_cost = receipt_tx["total_cost"] - prior["amount"]
        if remaining_qty < 0 or remaining_cost < 0:
            raise HTTPException(409, "Previously settled GRNI quantity or value exceeds its original receipt")
        if remaining_to_allocate <= 0 or remaining_qty <= 0:
            continue
        take = min(remaining_to_allocate, remaining_qty)
        receipt_allocations.append({
            "cost_transaction_id": receipt_tx["id"],
            "quantity": str(take),
            "amount_base": str(
                remaining_cost if take == remaining_qty
                else (remaining_cost * take / remaining_qty).quantize(Decimal("0.0001"))
            ),
        })
        remaining_to_allocate -= take
    if remaining_to_allocate > 0:
        raise HTTPException(409, "Available receipt quantities are insufficient for this invoice line")

    amount_base = (nonrecoverable * payload.exchange_rate).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return preview_nonrecoverable_inventory_tax_replay(
        db, company_id=company_id, item_id=receipt_cost["item_id"],
        invoice_line_id=invoice_line_id, receipt_allocations=receipt_allocations,
        amount_base=amount_base,
    )


def _approval_state(row: AccountsInvoice) -> str:
    if row.status == "pending_review":
        return ("pending_approval" if row.submitted_for_approval_at
                else "registered")
    return row.status


def _out(row: AccountsInvoice, db: Session | None = None):
    withholding_total = _invoice_withholding_total(db, row.id) if db is not None else Decimal("0")
    reverse_charge_total = _invoice_reverse_charge_total(db, row.id) if db is not None else Decimal("0")
    advance_applied = (
        _advance_applied_total(db, row.company_id, invoice_id=row.id)
        if db is not None else Decimal("0"))
    return {
        "id": row.id, "company_id": row.company_id,
        "purchase_order_id": row.purchase_order_id,
        "manual_purchase_order_id": row.manual_purchase_order_id,
        "project_id": row.project_id,
        "supplier_id": row.supplier_id, "invoice_number": row.invoice_number,
        "invoice_date": row.invoice_date, "currency": row.currency,
        "subtotal": row.subtotal, "tax_amount": row.tax_amount,
        "total_amount": row.total_amount, "withholding_total": str(withholding_total),
        "net_payable_amount": str((Decimal(str(row.total_amount)) - withholding_total).quantize(Decimal("0.0001"))),
        "reverse_charge_total": str(reverse_charge_total),
        "status": row.status,
        "approval_state": _approval_state(row),
        "submitted_for_approval_by": row.submitted_for_approval_by,
        "submitted_for_approval_at": row.submitted_for_approval_at,
        "advance_applied_amount": str(advance_applied.quantize(Decimal("0.0001"))),
        "over_po_exception": (
            {
                "approved_by": row.over_po_exception_approved_by,
                "approved_at": row.over_po_exception_approved_at,
                "reason": row.over_po_exception_reason,
                "eligible_amount": str(row.over_po_eligible_amount),
                "cumulative_amount": str(row.over_po_cumulative_amount),
            } if row.over_po_exception_approved_by else None),
        "match_status": row.match_status, "match_notes": row.match_notes,
        "original_filename": row.original_filename, "content_type": row.content_type,
        "file_size": row.file_size, "uploaded_by": row.uploaded_by,
        "reviewed_by": row.reviewed_by, "reviewed_at": row.reviewed_at,
        "review_note": row.review_note, "created_at": row.created_at,
    }


def _refresh_invoice_line_match(
    db: Session,
    row: AccountsInvoice,
    po,
    invoice_lines: list[AccountsInvoiceLine],
) -> None:
    tolerance = Decimal("0.01")
    subtotal = sum((Decimal(str(line.line_subtotal)) for line in invoice_lines), Decimal("0"))
    tax = sum((Decimal(str(line.tax_amount)) for line in invoice_lines
               if line.tax_treatment not in {"withholding", "reverse_charge"}), Decimal("0"))
    total = sum((Decimal(str(line.line_total)) for line in invoice_lines), Decimal("0"))
    if (
        abs(subtotal - Decimal(str(row.subtotal))) > tolerance
        or abs(tax - Decimal(str(row.tax_amount))) > tolerance
        or abs(total - Decimal(str(row.total_amount))) > tolerance
    ):
        row.match_status = "exception"
        row.match_notes = "Invoice line subtotal, tax or total does not reconcile with the invoice header"
        return

    awaiting = []
    price_variances = []
    for line in invoice_lines:
        gross_consideration = (
            Decimal(str(line.quantity)) * Decimal(str(line.unit_price))
            - Decimal(str(line.discount_amount or 0))
        )
        expected_subtotal = gross_consideration
        if line.tax_code_id:
            try:
                tax_snapshot = json.loads(line.tax_snapshot_json or "{}")
                snapshot_base = Decimal(str(tax_snapshot["taxable_base"]))
                snapshot_tax = Decimal(str(tax_snapshot["tax_amount"]))
                snapshot_gross = Decimal(str(tax_snapshot["gross_amount"]))
                snapshot_payable = Decimal(str(tax_snapshot.get("amount_due", snapshot_gross)))
                price_inclusive = bool(tax_snapshot["price_inclusive"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                row.match_status = "exception"
                row.match_notes = f"Tax snapshot is missing or invalid for {line.description}"
                return
            if (
                abs(snapshot_base - Decimal(str(line.line_subtotal))) > tolerance
                or abs(snapshot_tax - Decimal(str(line.tax_amount))) > tolerance
                or abs(snapshot_payable - Decimal(str(line.line_total))) > tolerance
                or (
                    price_inclusive
                    and abs(snapshot_gross - gross_consideration) > tolerance
                )
            ):
                row.match_status = "exception"
                row.match_notes = f"Invoice tax snapshot does not reconcile for {line.description}"
                return
            if price_inclusive:
                expected_subtotal = snapshot_base
        if abs(expected_subtotal - Decimal(str(line.line_subtotal))) > tolerance:
            row.match_status = "exception"
            row.match_notes = f"Invoice line calculation is inconsistent for {line.description}"
            return
        # Withholding and reverse-charge amounts are settled outside the
        # supplier consideration; they must not increase the invoice line payable.
        non_consideration_tax = line.tax_treatment in {"withholding", "reverse_charge"}
        expected_line_total = (
            Decimal(str(line.line_subtotal))
            + (Decimal("0") if non_consideration_tax else Decimal(str(line.tax_amount)))
            - Decimal(str(line.withholding_amount or 0))
        )
        if abs(expected_line_total - Decimal(str(line.line_total))) > tolerance:
            row.match_status = "exception"
            row.match_notes = f"Invoice line total is inconsistent for {line.description}"
            return

        if row.purchase_order_id:
            if not line.purchase_order_item_id or line.manual_purchase_order_item_id:
                row.match_status = "exception"
                row.match_notes = "Invoice line references the wrong purchase order type"
                return
            po_line = db.scalar(select(PurchaseOrderItem).where(
                PurchaseOrderItem.id == line.purchase_order_item_id,
                PurchaseOrderItem.purchase_order_id == row.purchase_order_id,
            ))
            if po_line is None:
                row.match_status = "exception"
                row.match_notes = "Invoice line references a PO line outside the linked purchase order"
                return
            billed_qty = db.scalar(
                select(func.coalesce(func.sum(AccountsInvoiceLine.quantity), 0))
                .join(AccountsInvoice, AccountsInvoice.id == AccountsInvoiceLine.invoice_id)
                .where(
                    AccountsInvoiceLine.company_id == row.company_id,
                    AccountsInvoiceLine.purchase_order_item_id == po_line.id,
                    AccountsInvoice.status.notin_(("rejected", "reversed")),
                    AccountsInvoice.purchase_order_id == row.purchase_order_id,
                )
            )
            received_qty = db.scalar(
                select(func.coalesce(func.sum(InventoryReceiptLine.quantity), 0))
                .join(InventoryReceipt, InventoryReceipt.id == InventoryReceiptLine.receipt_id)
                .where(
                    InventoryReceipt.company_id == row.company_id,
                    InventoryReceipt.purchase_order_id == row.purchase_order_id,
                    InventoryReceipt.status == "posted",
                    InventoryReceiptLine.purchase_order_item_id == po_line.id,
                )
            )
        else:
            if not line.manual_purchase_order_item_id or line.purchase_order_item_id:
                row.match_status = "exception"
                row.match_notes = "Invoice line references the wrong purchase order type"
                return
            po_line = db.scalar(select(ManualPurchaseOrderItem).where(
                ManualPurchaseOrderItem.id == line.manual_purchase_order_item_id,
                ManualPurchaseOrderItem.purchase_order_id == row.manual_purchase_order_id,
                ManualPurchaseOrderItem.company_id == row.company_id,
            ))
            if po_line is None:
                row.match_status = "exception"
                row.match_notes = "Invoice line references a manual PO line outside the linked purchase order"
                return
            billed_qty = db.scalar(
                select(func.coalesce(func.sum(AccountsInvoiceLine.quantity), 0))
                .join(AccountsInvoice, AccountsInvoice.id == AccountsInvoiceLine.invoice_id)
                .where(
                    AccountsInvoiceLine.company_id == row.company_id,
                    AccountsInvoiceLine.manual_purchase_order_item_id == po_line.id,
                    AccountsInvoice.status.notin_(("rejected", "reversed")),
                    AccountsInvoice.manual_purchase_order_id == row.manual_purchase_order_id,
                )
            )
            received_qty = db.scalar(
                select(func.coalesce(func.sum(ManualInventoryReceiptLine.quantity), 0))
                .join(
                    ManualInventoryReceipt,
                    ManualInventoryReceipt.id == ManualInventoryReceiptLine.receipt_id,
                )
                .where(
                    ManualInventoryReceipt.company_id == row.company_id,
                    ManualInventoryReceipt.purchase_order_id == row.manual_purchase_order_id,
                    ManualInventoryReceipt.status == "posted",
                    ManualInventoryReceiptLine.purchase_order_item_id == po_line.id,
                )
            )

        if line.unit.strip().casefold() != po_line.unit.strip().casefold():
            row.match_status = "exception"
            row.match_notes = f"Invoice unit differs from PO unit for {line.description}"
            return
        po_subtotal = Decimal(str(getattr(po, "subtotal", 0) or 0))
        po_discount = Decimal(str(getattr(po, "discount_amount", 0) or 0))
        net_po_subtotal = po_subtotal - po_discount
        if po_subtotal <= 0 or net_po_subtotal <= 0:
            row.match_status = "exception"
            row.match_notes = "Purchase order has an invalid taxable subtotal or discount"
            return
        discount_factor = net_po_subtotal / po_subtotal
        expected_unit_price = Decimal(str(po_line.unit_price)) * discount_factor
        actual_unit_price = Decimal(str(line.line_subtotal)) / Decimal(str(line.quantity))
        if abs(actual_unit_price - expected_unit_price) > tolerance:
            price_variances.append(
                f"{line.description}: PO net unit price {expected_unit_price.quantize(Decimal('0.0001'))}, "
                f"invoice unit price {actual_unit_price.quantize(Decimal('0.0001'))}"
            )
        # The invoice header tax amount already excludes withholding and
        # reverse-charge VAT. Do not subtract those separate tax snapshots a
        # second time when comparing supplier-billed tax with the PO.
        comparable_tax = Decimal(str(row.tax_amount))
        expected_tax = (
            Decimal(str(row.subtotal))
            * Decimal(str(getattr(po, "tax_amount", 0) or 0))
            / net_po_subtotal
        )
        if abs(expected_tax - comparable_tax) > Decimal("0.02"):
            row.match_status = "exception"
            row.match_notes = (
                f"Invoice tax variance exceeds 0.02 against the PO tax rate "
                f"(expected {expected_tax.quantize(Decimal('0.0001'))}, "
                f"received {comparable_tax.quantize(Decimal('0.0001'))} "
                "excluding withholding and reverse-charge tax)"
            )
            return
        billed_qty = Decimal(str(billed_qty or 0))
        received_qty = Decimal(str(received_qty or 0))
        ordered_qty = Decimal(str(po_line.quantity))
        if billed_qty > ordered_qty:
            row.match_status = "exception"
            row.match_notes = f"Cumulative invoiced quantity exceeds ordered quantity for {line.description}"
            return
        if billed_qty > received_qty:
            awaiting.append(
                f"{line.description}: invoiced {billed_qty} {po_line.unit}, received {received_qty} {po_line.unit}"
            )

    if price_variances:
        row.match_status = "price_variance"
        row.match_notes = (
            "Manager approval with a written variance justification is required for the discounted PO price; "
            "the invoice will post the difference to the inventory purchase-price-variance account. "
            + "; ".join(price_variances[:5] + awaiting[:5])
        )
    elif awaiting:
        row.match_status = "awaiting_receipt"
        row.match_notes = "Waiting for sufficient posted receipts: " + "; ".join(awaiting[:5])
    else:
        row.match_status = "matched"
        row.match_notes = (
            f"Three-way match passed for {len(invoice_lines)} invoice lines: "
            "PO quantity and unit price, posted receipt quantities, invoice subtotal and tax"
        )


def _refresh_match(db: Session, row: AccountsInvoice) -> None:
    """Reconcile supplier, PO, cumulative billing and (for award POs) posted GRNs."""
    if row.purchase_order_id:
        # Serialize cumulative invoice matching, including concurrent uploads, for this PO.
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == row.purchase_order_id,
            PurchaseOrder.company_id == row.company_id,
        ).with_for_update())
    elif row.manual_purchase_order_id:
        # Use the same PO-level lock for manual orders so concurrent uploads and
        # rematches cannot both pass against a stale cumulative invoice total.
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == row.manual_purchase_order_id,
            ManualPurchaseOrder.company_id == row.company_id,
        ).with_for_update())
    else:
        row.match_status = "exception"
        row.match_notes = "Invoice is not linked to a purchase order"
        return

    if po is None or po.supplier_id != row.supplier_id:
        row.match_status = "exception"
        row.match_notes = "Purchase order or supplier relationship is invalid"
        return
    if po.currency != row.currency:
        row.match_status = "exception"
        row.match_notes = "Invoice currency differs from purchase order currency"
        return
    withholding_total = _invoice_withholding_total(db, row.id)
    # Reverse-charge tax is self-assessed and does not alter the supplier
    # payable. Only withholding is deducted from the supplier invoice total.
    if Decimal(str(row.subtotal)) + Decimal(str(row.tax_amount)) - withholding_total != Decimal(str(row.total_amount)):
        row.match_status = "exception"
        row.match_notes = "Invoice subtotal plus supplier tax, less withholding, does not equal invoice total"
        return

    po_filter = (
        AccountsInvoice.purchase_order_id == row.purchase_order_id
        if row.purchase_order_id
        else AccountsInvoice.manual_purchase_order_id == row.manual_purchase_order_id
    )
    # Compare gross supplier invoice value with the PO ceiling. total_amount is
    # the net payable after withholding, so summing it can understate committed
    # procurement cost and allow gross invoices to exceed the PO total.
    billed_total = db.scalar(select(func.coalesce(
        func.sum(AccountsInvoice.subtotal + AccountsInvoice.tax_amount), 0
    )).where(
        AccountsInvoice.company_id == row.company_id,
        po_filter,
        AccountsInvoice.status.notin_(("rejected", "reversed")),
    ))
    if Decimal(str(billed_total or 0)) > Decimal(str(po.total_amount)):
        row.match_status = "exception"
        row.match_notes = "Cumulative supplier invoices exceed the purchase order total"
        return

    invoice_lines = db.scalars(select(AccountsInvoiceLine).where(
        AccountsInvoiceLine.company_id == row.company_id,
        AccountsInvoiceLine.invoice_id == row.id,
    )).all()
    if invoice_lines:
        _refresh_invoice_line_match(db, row, po, invoice_lines)
        return

    # Without invoice line details we cannot prove line-level quantities,
    # units, unit prices, or three-way PO/GRN matching. Keep this as an
    # explicit manager-review exception rather than silently marking it matched.
    row.match_status = "po_only"
    row.match_notes = (
        "Supplier, purchase order, currency and cumulative invoice total were checked, "
        "but invoice line details are missing. Line-level quantity, unit-price and "
        "goods-receipt matching could not be established. A manager review note is "
        "required before approval."
    )


class InvoiceReview(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    # Approve above the PO-eligible amount (cumulative billed exceeds
    # the PO total incl. tax/discount/amendments, or exceeds received
    # value). Only finance_manager / general_manager, reason required
    # and recorded on the invoice.
    over_po_exception: bool = False
    exception_reason: str | None = Field(default=None, max_length=2000)


class InvoiceLineInput(BaseModel):
    purchase_order_item_id: str | None = Field(default=None, max_length=36)
    manual_purchase_order_item_id: str | None = Field(default=None, max_length=36)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    tax_code_id: str | None = Field(default=None, max_length=36)
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    price_inclusive: bool | None = None


class InvoiceLinesCreate(BaseModel):
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=200)

class InvoiceLedgerAllocation(BaseModel):
    invoice_line_id: str | None = Field(default=None, max_length=36)
    account_id: str = Field(min_length=1, max_length=36)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class InvoiceLedgerPosting(BaseModel):
    period_id: str = Field(min_length=1, max_length=36)
    payable_account_id: str = Field(min_length=1, max_length=36)
    tax_account_id: str | None = Field(default=None, max_length=36)
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    allocations: list[InvoiceLedgerAllocation] = Field(min_length=1, max_length=200)


class InstallmentLedgerPosting(BaseModel):
    period_id: str = Field(min_length=1, max_length=36)
    payable_account_id: str = Field(min_length=1, max_length=36)
    cash_account_id: str = Field(min_length=1, max_length=36)
    bank_account_id: str | None = Field(default=None, max_length=36)
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)



def _inventory_receipt_cost_for_po_line(
    db: Session, company_id: str, po_line_id: str, manual: bool,
):
    if manual:
        line_model, receipt_model, movement_link = (
            ManualInventoryReceiptLine, ManualInventoryReceipt, InventoryMovement.source_receipt_line_id
        )
    else:
        line_model, receipt_model, movement_link = (
            InventoryReceiptLine, InventoryReceipt, InventoryMovement.receipt_line_id
        )
    if manual:
        po_item = db.scalar(select(ManualPurchaseOrderItem).where(
            ManualPurchaseOrderItem.id == po_line_id,
            ManualPurchaseOrderItem.company_id == company_id,
        ))
        order = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == po_item.purchase_order_id,
            ManualPurchaseOrder.company_id == company_id,
        )) if po_item is not None else None
        expected_reference_type = "manual_purchase_order"
    else:
        po_item = db.scalar(select(PurchaseOrderItem).where(
            PurchaseOrderItem.id == po_line_id,
            PurchaseOrderItem.company_id == company_id,
        ))
        order = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == po_item.purchase_order_id,
            PurchaseOrder.company_id == company_id,
        )) if po_item is not None else None
        expected_reference_type = "purchase_order"
    if po_item is None or order is None:
        raise HTTPException(409, "The purchase-order line or its source order is missing; receipt valuation cannot be reconciled")
    base_currency = _company_currency(db, company_id)
    source_currency = str(order.currency).strip().upper()

    received_quantity = Decimal(str(db.scalar(select(
        func.coalesce(func.sum(line_model.quantity), 0)
    ).join(receipt_model, receipt_model.id == line_model.receipt_id).where(
        receipt_model.company_id == company_id,
        receipt_model.status == "posted",
        line_model.purchase_order_item_id == po_line_id,
    )) or 0))
    if received_quantity <= 0:
        return None
    rows = db.execute(select(
        InventoryCostTransaction, InventoryMovement, line_model, receipt_model
    ).join(
        InventoryMovement, InventoryMovement.id == InventoryCostTransaction.movement_id
    ).join(
        line_model, movement_link == line_model.id
    ).join(
        receipt_model, receipt_model.id == line_model.receipt_id
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.movement_type == "receipt",
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "receipt",
        receipt_model.company_id == company_id,
        receipt_model.status == "posted",
        line_model.purchase_order_item_id == po_line_id,
    ).order_by(InventoryCostTransaction.created_at, InventoryCostTransaction.id)).all()
    cost_quantity = sum((Decimal(str(tx.quantity)) for tx, _movement, _line, _receipt in rows), Decimal("0"))
    if cost_quantity != received_quantity:
        raise HTTPException(
            409,
            "A posted goods receipt has no complete inventory cost record. Reconcile or initialize the legacy receipt valuation before preparing this supplier invoice.",
        )
    for tx, movement, receipt_line, receipt in rows:
        exchange_rate = Decimal(str(tx.exchange_rate)) if tx.exchange_rate is not None else Decimal("0")
        receipt_quantity = Decimal(str(tx.quantity))
        receipt_unit_cost = Decimal(str(tx.unit_cost))
        if not receipt_quantity.is_finite() or not receipt_unit_cost.is_finite():
            raise HTTPException(409, "A receipt valuation contains non-finite quantity or unit-cost data")
        with localcontext() as decimal_context:
            decimal_context.prec = 60
            expected_total_cost = (receipt_quantity * receipt_unit_cost).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP,
            )
        if (
            tx.item_id != receipt_line.item_id
            or movement.item_id != receipt_line.item_id
            or tx.warehouse_id != receipt.warehouse_id
            or movement.warehouse_id != receipt.warehouse_id
            or receipt.purchase_order_id != order.id
            or movement.reference_type != expected_reference_type
            or movement.reference_id != order.id
            or Decimal(str(tx.quantity)) != Decimal(str(receipt_line.quantity))
            or Decimal(str(movement.quantity)) != Decimal(str(receipt_line.quantity))
            or tx.currency != base_currency
            or tx.source_currency != source_currency
            or tx.exchange_rate is None
            or not exchange_rate.is_finite()
            or exchange_rate <= 0
            or (source_currency == base_currency and exchange_rate != Decimal("1"))
            or Decimal(str(tx.total_cost)) != expected_total_cost
        ):
            raise HTTPException(
                409,
                "A posted receipt has mismatched item, warehouse, or quantity (including purchase-order and currency/exchange-rate link inconsistencies) across its receipt line, stock movement, order, and valuation record. Reconcile it before clearing GRNI.",
            )
        if Decimal(str(tx.total_cost)) <= 0:
            continue
        if not tx.journal_entry_id:
            raise HTTPException(
                409,
                "A received inventory cost is waiting for its fiscal-period journal. Prepare the pending inventory journal before posting this supplier invoice.",
            )
        _assert_cost_transaction_journal_integrity(db, tx)
        receipt_journal = db.scalar(select(JournalEntry).where(
            JournalEntry.id == tx.journal_entry_id,
            JournalEntry.company_id == tx.company_id,
        ))
        if receipt_journal is None:
            raise HTTPException(409, "A receipt valuation journal is missing; GRNI cannot be cleared safely")
        if receipt_journal.status != "posted" or tx.accounting_status != "posted":
            raise HTTPException(
                409,
                "The inventory receipt valuation journal and cost transaction must both be posted before GRNI can be cleared by a supplier invoice.",
            )
    item_ids = {receipt_line.item_id for _tx, _movement, receipt_line, _receipt in rows}
    if len(item_ids) != 1:
        raise HTTPException(409, "One purchase-order line maps to inconsistent inventory items")
    return {
        "quantity": received_quantity,
        "item_id": next(iter(item_ids)),
        "transactions": [{
            "id": tx.id,
            "warehouse_id": tx.warehouse_id,
            "quantity": Decimal(str(tx.quantity)),
            "total_cost": Decimal(str(tx.total_cost)),
        } for tx, _movement, _line, _receipt in rows],
    }


def _inventory_settlement_source_fields(invoice, invoice_line, settlement):
    """Resolve settlement source from its own invoice line, never loop state."""
    if invoice_line is None or invoice_line.invoice_id != invoice.id:
        raise HTTPException(409, "Inventory settlement invoice line is missing or belongs to another invoice")
    regular_id = invoice_line.purchase_order_item_id
    manual_id = invoice_line.manual_purchase_order_item_id
    if bool(regular_id) == bool(manual_id):
        raise HTTPException(409, "Inventory settlement invoice line must reference exactly one purchase-order item")
    expected_line_id = regular_id or manual_id
    if (
        expected_line_id != settlement.get("po_line_id")
        or invoice_line.purchase_order_id != invoice.purchase_order_id
        or invoice_line.manual_purchase_order_id != invoice.manual_purchase_order_id
        or not settlement.get("item_id")
    ):
        raise HTTPException(409, "Inventory settlement source does not match its invoice line and purchase order")
    return {
        "purchase_order_id": invoice.purchase_order_id,
        "purchase_order_item_id": regular_id,
        "manual_purchase_order_id": invoice.manual_purchase_order_id,
        "manual_purchase_order_item_id": manual_id,
    }


def _ensure_inventory_account(db: Session, company_id: str, system_key: str):
    specs = {
        "inventory": ("1200", "Inventory", "asset", "debit"),
        "accruals": ("2200", "Goods received not invoiced", "liability", "credit"),
        "purchase_price_variance": ("5100", "Inventory purchase price variance", "expense", "debit"),
        "cogs": ("5000", "Cost of goods sold", "expense", "debit"),
        "operating_expenses": ("6000", "Operating expenses", "expense", "debit"),
        "other_income": ("4100", "Other income", "revenue", "credit"),
    }
    code, name, account_type, normal = specs[system_key]
    row = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == system_key,
    ).with_for_update())
    if row:
        if not row.is_active:
            raise HTTPException(409, f"The {system_key} account is inactive")
        return row
    company = db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    row = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == system_key,
    ).with_for_update())
    if row:
        if not row.is_active:
            raise HTTPException(409, f"The {system_key} account is inactive")
        return row
    base_code = code
    suffix = 0
    while db.scalar(select(LedgerAccount.id).where(
        LedgerAccount.company_id == company_id, LedgerAccount.code == code,
    )) is not None:
        suffix += 1
        code = f"SYS-{base_code}-{system_key[:8].upper()}" if suffix == 1 else f"SYS-{base_code}-{suffix}"
    row = LedgerAccount(
        company_id=company_id, code=code, name=name,
        account_type=account_type, normal_balance=normal, system_key=system_key,
    )
    db.add(row)
    db.flush()
    return row




def _balance_ap_invoice_base_totals(debit_lines, invoice_total, rate):
    """Return the AP control credit after balancing existing base-currency credit components."""
    total = Decimal(str(invoice_total)).quantize(Decimal("0.0001"))
    exchange_rate = Decimal(str(rate))
    base_debit_total = sum((line["base_debit"] for line in debit_lines), Decimal("0"))
    existing_base_credit_total = sum(
        (line.get("base_credit", Decimal("0")) for line in debit_lines), Decimal("0")
    )
    payable_base_credit = (total * exchange_rate).quantize(Decimal("0.0001"))
    if payable_base_credit <= 0:
        raise HTTPException(422, "Invoice payable is too small to represent in company base currency")
    rounding_delta = base_debit_total - existing_base_credit_total - payable_base_credit
    if rounding_delta:
        if abs(rounding_delta) > Decimal("0.0001") * max(1, len(debit_lines)):
            raise HTTPException(422, "Invoice base-currency rounding difference exceeds permitted precision")
        payable_base_credit += rounding_delta
        if payable_base_credit <= 0:
            raise HTTPException(422, "Invoice payable base-currency rounding cannot be allocated safely")
    return payable_base_credit


def _historical_wac_tax_journal_lines(db, company_id, invoice_line_id, preview, transaction_amount, rate):
    components = [
        ("inventory", Decimal(str(preview["inventory_delta"])), "Remaining inventory value after historical WAC replay"),
        ("cogs", Decimal(str(preview["cogs_delta"])), "Historical WAC tax impact on cost of goods sold"),
        ("operating_expenses", Decimal(str(preview["inventory_adjustment_expense_delta"])), "Historical WAC tax impact on inventory adjustment expense"),
        ("other_income", -Decimal(str(preview["inventory_adjustment_income_delta"])), "Historical WAC tax impact on inventory adjustment income"),
    ]
    components = [row for row in components if row[1] != 0]
    if not components:
        raise HTTPException(409, "Historical WAC replay produced no accounting allocation for nonrecoverable tax")
    base_total = sum((row[1] for row in components), Decimal("0")).quantize(Decimal("0.0001"))
    if base_total != Decimal(str(preview["tax_amount_base"])).quantize(Decimal("0.0001")):
        raise HTTPException(409, "Historical WAC replay accounting allocation does not reconcile to the tax amount")

    transaction_values = []
    for system_key, base_signed, description in components:
        transaction_signed = (base_signed / rate).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if transaction_signed == 0 or (transaction_signed > 0) != (base_signed > 0):
            raise HTTPException(422, "A historical WAC tax component is below transaction-currency precision; posting is blocked")
        transaction_values.append(transaction_signed)
    residual = Decimal(str(transaction_amount)).quantize(Decimal("0.0001")) - sum(transaction_values, Decimal("0"))
    largest_index = max(range(len(components)), key=lambda index: abs(components[index][1]))
    adjusted = transaction_values[largest_index] + residual
    if adjusted == 0 or (adjusted > 0) != (components[largest_index][1] > 0):
        raise HTTPException(422, "Historical WAC tax split cannot be represented safely at the selected exchange rate")
    transaction_values[largest_index] = adjusted
    if sum(transaction_values, Decimal("0")) != Decimal(str(transaction_amount)).quantize(Decimal("0.0001")):
        raise HTTPException(422, "Historical WAC tax split does not balance in invoice currency")

    lines = []
    for (system_key, base_signed, description), transaction_signed in zip(components, transaction_values):
        account = _ensure_inventory_account(db, company_id, system_key)
        lines.append({
            "account_id": account.id,
            "description": f"{description} · {invoice_line_id}",
            "debit": transaction_signed if transaction_signed > 0 else Decimal("0"),
            "credit": -transaction_signed if transaction_signed < 0 else Decimal("0"),
            "base_debit": base_signed if base_signed > 0 else Decimal("0"),
            "base_credit": -base_signed if base_signed < 0 else Decimal("0"),
        })
    return lines

def _invoice_withholding_total(db: Session, invoice_id: str) -> Decimal:
    value = db.scalar(select(func.coalesce(func.sum(AccountsInvoiceLine.withholding_amount), 0)).where(
        AccountsInvoiceLine.invoice_id == invoice_id,
    ))
    return Decimal(str(value or 0)).quantize(Decimal("0.0001"))


def _invoice_net_payable_amount(db: Session, invoice: AccountsInvoice) -> Decimal:
    """Return the recorded supplier cash obligation.

    For tax-coded invoice lines, amount_due already deducts withholding
    before the line total is persisted and reconciled to invoice.total_amount.
    Withholding is posted separately to its liability account; subtracting it
    here again would double-deduct it from installments, payments and AP.
    """
    return Decimal(str(invoice.total_amount)).quantize(Decimal("0.0001"))


def _invoice_reverse_charge_total(db: Session, invoice_id: str) -> Decimal:
    value = db.scalar(select(func.coalesce(func.sum(AccountsInvoiceLine.tax_amount), 0)).where(
        AccountsInvoiceLine.invoice_id == invoice_id,
        AccountsInvoiceLine.tax_treatment == "reverse_charge",
    ))
    return Decimal(str(value or 0)).quantize(Decimal("0.0001"))


def _invoice_line_out(row: AccountsInvoiceLine):
    return {
        "id": row.id,
        "invoice_id": row.invoice_id,
        "project_id": row.project_id,
        "purchase_order_item_id": row.purchase_order_item_id,
        "manual_purchase_order_item_id": row.manual_purchase_order_item_id,
        "description": row.description,
        "quantity": str(row.quantity),
        "unit": row.unit,
        "unit_price": str(row.unit_price),
        "line_subtotal": str(row.line_subtotal),
        "discount_amount": str(row.discount_amount),
        "tax_amount": str(row.tax_amount),
        "taxable_base": str(row.taxable_base) if row.taxable_base is not None else None,
        "tax_rate": str(row.tax_rate) if row.tax_rate is not None else None,
        "tax_treatment": row.tax_treatment, "tax_code_id": row.tax_code_id,
        "tax_rule_version_id": row.tax_rule_version_id,
        "tax_account_id_snapshot": row.tax_account_id_snapshot,
        "withholding_payable_account_id_snapshot": row.withholding_payable_account_id_snapshot,
        "output_tax_account_id_snapshot": row.output_tax_account_id_snapshot,
        "recoverable_tax_amount": str(row.recoverable_tax_amount),
        "nonrecoverable_tax_amount": str(row.nonrecoverable_tax_amount),
        "withholding_amount": str(row.withholding_amount),
        "tax_snapshot": json.loads(row.tax_snapshot_json) if row.tax_snapshot_json else None,
        "line_total": str(row.line_total),
    }


class InstallmentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    due_date: date


class InstallmentSchedule(BaseModel):
    installments: list[InstallmentCreate] = Field(min_length=1, max_length=60)


class PaymentRecord(BaseModel):
    external_payment_reference: str = Field(min_length=1, max_length=150)


class InstallmentPaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    external_payment_reference: str = Field(min_length=1, max_length=150)
    payment_date: date = Field(default_factory=date.today)
    memo: str | None = Field(default=None, max_length=1000)


@router.get("")
def list_invoices(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _member(db, company_id, user)
    rows = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id
    ).order_by(AccountsInvoice.created_at.desc())).all()
    changed = False
    for row in rows:
        if row.status == "pending_review":
            previous = (row.match_status, row.match_notes)
            _refresh_match(db, row)
            changed = changed or previous != (row.match_status, row.match_notes)
    if changed:
        db.commit()
    return [_out(row, db) for row in rows]


@router.post("", status_code=201)
async def upload_invoice(
    company_id: str,
    invoice_number: str = Form(min_length=1, max_length=100),
    supplier_id: str = Form(min_length=1, max_length=36),
    currency: str = Form(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$"),
    subtotal: Decimal = Form(gt=0),
    tax_amount: Decimal = Form(ge=0),
    total_amount: Decimal = Form(gt=0),
    purchase_order_id: str = Form(min_length=1, max_length=36),
    purchase_order_type: str = Form(pattern="^(manual|award)$"),
    project_id: str | None = Form(default=None, max_length=36),
    invoice_date: datetime | None = Form(default=None),
    lines_json: str | None = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user, CLERK_ROLES)
    assert_incoming_supplier_invoice_channel_ready(db, company_id)
    name = _safe_attachment_filename(file.filename or "invoice")
    content_type = (file.content_type or "").lower()
    if content_type not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        raise HTTPException(415, "Upload a PDF, JPG, PNG or WEBP invoice")
    payload = await file.read(MAX_FILE_SIZE + 1)
    if not payload or len(payload) > MAX_FILE_SIZE:
        raise HTTPException(413, "Invoice file must be between 1 byte and 10 MB")
    valid = (
        content_type == "application/pdf" and payload.startswith(b"%PDF-")
        or content_type == "image/jpeg" and payload.startswith(b"\xff\xd8\xff")
        or content_type == "image/png" and payload.startswith(b"\x89PNG\r\n\x1a\n")
        or content_type == "image/webp" and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"
    )
    if not valid:
        raise HTTPException(415, "File content does not match its declared format")

    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.id == supplier_id,
        ProcurementSupplier.company_id == company_id,
    ))
    if supplier is None:
        raise HTTPException(404, "Supplier not found in this company")
    po = _po(db, company_id, purchase_order_id, purchase_order_type)
    # Project link: inherit the PO's. An explicit value may only
    # confirm it -- single-project allocation, provenance cannot be
    # reassigned to another project at invoicing.
    explicit_project_id = (project_id or "").strip() or None
    if (explicit_project_id and po.project_id
            and explicit_project_id != po.project_id):
        raise HTTPException(
            422, "Invoice project must match the purchase order "
                 "project")
    invoice_project_id = explicit_project_id or po.project_id
    validate_project_id(db, company_id, invoice_project_id)
    if po.supplier_id != supplier_id:
        raise HTTPException(422, "Invoice supplier does not match the purchase order supplier")
    currency = currency.strip().upper()
    if po.currency != currency:
        match_status, match_notes = "exception", "Invoice currency differs from purchase order currency"
    elif Decimal(str(total_amount)) > Decimal(str(po.total_amount)):
        match_status, match_notes = "exception", "Invoice total exceeds purchase order total"
    else:
        match_status, match_notes = "matched", "Supplier, currency and invoice total checked against purchase order"
    if Decimal(str(subtotal)) + Decimal(str(tax_amount)) != Decimal(str(total_amount)):
        match_status, match_notes = "exception", "Invoice subtotal plus tax does not equal invoice total"

    duplicate = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.supplier_id == supplier_id,
        AccountsInvoice.invoice_number == invoice_number.strip(),
    ))
    if duplicate is not None:
        raise HTTPException(409, "This supplier invoice number already exists in this company")

    row = AccountsInvoice(
        id=str(uuid4()), company_id=company_id,
        purchase_order_id=purchase_order_id if purchase_order_type == "award" else None,
        manual_purchase_order_id=purchase_order_id if purchase_order_type == "manual" else None,
        supplier_id=supplier_id, project_id=invoice_project_id,
        invoice_number=invoice_number.strip(),
        invoice_date=invoice_date, currency=currency,
        subtotal=subtotal, tax_amount=tax_amount, total_amount=total_amount,
        status="pending_review", match_status=match_status, match_notes=match_notes,
        original_filename=name, content_type=content_type, file_size=len(payload),
        file_data=payload, uploaded_by=user.id,
    )
    db.add(row)
    try:
        db.flush()
        if lines_json:
            try:
                parsed_lines = InvoiceLinesCreate.model_validate(
                    {"lines": json.loads(lines_json)}
                )
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                raise HTTPException(422, "Invoice line details are not valid JSON") from exc
            _persist_invoice_lines(db, company_id, row, parsed_lines)
        _refresh_match(db, row)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(row)
    return _out(row, db)


@router.get("/{invoice_id}/lines")
def list_invoice_lines(
    company_id: str,
    invoice_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id,
    ))
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    rows = db.scalars(
        select(AccountsInvoiceLine)
        .where(
            AccountsInvoiceLine.company_id == company_id,
            AccountsInvoiceLine.invoice_id == invoice_id,
        )
        .order_by(AccountsInvoiceLine.id)
    ).all()
    return [_invoice_line_out(row) for row in rows]


def _persist_invoice_lines(db: Session, company_id: str, invoice: AccountsInvoice, payload: InvoiceLinesCreate):
    existing_lines = db.scalar(select(func.count(AccountsInvoiceLine.id)).where(
        AccountsInvoiceLine.company_id == company_id, AccountsInvoiceLine.invoice_id == invoice.id))
    if existing_lines:
        raise HTTPException(409, "Invoice lines have already been recorded")
    po_type = "award" if invoice.purchase_order_id else "manual"
    po_id = invoice.purchase_order_id or invoice.manual_purchase_order_id
    if not po_id:
        raise HTTPException(409, "Invoice must be linked to a purchase order")
    po = _po(db, company_id, po_id, po_type)
    profile = db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id == company_id))
    if profile and profile.status == "suspended":
        raise HTTPException(409, "The company's tax profile is suspended")
    has_tax_codes = any(line.tax_code_id for line in payload.lines)
    if has_tax_codes and not all(line.tax_code_id for line in payload.lines):
        raise HTTPException(422, "Do not mix configured tax-code lines with manual-tax lines")
    if profile and profile.status == "active" and not all(line.tax_code_id for line in payload.lines):
        raise HTTPException(422, "Every supplier invoice line must use a configured tax code while the tax profile is active")
    if has_tax_codes and (profile is None or profile.status != "active"):
        raise HTTPException(409, "Activate the company's tax profile before using tax codes on supplier invoices")
    tax_point = invoice.invoice_date.date() if isinstance(invoice.invoice_date, datetime) else invoice.invoice_date
    if has_tax_codes and tax_point is None:
        raise HTTPException(422, "A supplier invoice date is required for tax calculation")
    if has_tax_codes and profile:
        if profile.effective_from and tax_point < profile.effective_from:
            raise HTTPException(409, "Supplier invoice date precedes the active tax profile")
        if profile.effective_to and tax_point > profile.effective_to:
            raise HTTPException(409, "Supplier invoice date is outside the active tax profile period")

    seen, prepared = set(), []
    subtotal_sum = tax_sum = total_sum = Decimal("0")
    for line in payload.lines:
        if po_type == "award":
            if not line.purchase_order_item_id or line.manual_purchase_order_item_id:
                raise HTTPException(422, "Award PO invoice lines must reference an award PO line")
            line_key = line.purchase_order_item_id
            po_line = db.scalar(select(PurchaseOrderItem).where(
                PurchaseOrderItem.id == line_key, PurchaseOrderItem.purchase_order_id == po.id).with_for_update())
        else:
            if not line.manual_purchase_order_item_id or line.purchase_order_item_id:
                raise HTTPException(422, "Manual PO invoice lines must reference a manual PO line")
            line_key = line.manual_purchase_order_item_id
            po_line = db.scalar(select(ManualPurchaseOrderItem).where(
                ManualPurchaseOrderItem.id == line_key, ManualPurchaseOrderItem.purchase_order_id == po.id,
                ManualPurchaseOrderItem.company_id == company_id).with_for_update())
        if line_key in seen:
            raise HTTPException(422, "Do not repeat a purchase order line in one invoice")
        seen.add(line_key)
        if po_line is None:
            raise HTTPException(404, "Invoice line references a PO line outside this purchase order")
        if line.unit.strip().casefold() != po_line.unit.strip().casefold():
            raise HTTPException(422, f"Invoice unit does not match PO line {po_line.item_description}")
        if line.quantity <= 0:
            raise HTTPException(422, "Invoice line quantity must be positive")
        already_billed = db.scalar(
            select(func.coalesce(func.sum(AccountsInvoiceLine.quantity), 0))
            .join(AccountsInvoice, AccountsInvoice.id == AccountsInvoiceLine.invoice_id)
            .where(AccountsInvoiceLine.company_id == company_id, AccountsInvoice.status.notin_(("rejected", "reversed")),
                AccountsInvoice.id != invoice.id,
                (AccountsInvoiceLine.purchase_order_item_id == line_key if po_type == "award" else AccountsInvoiceLine.manual_purchase_order_item_id == line_key)))
        if Decimal(str(already_billed or 0)) + line.quantity > Decimal(str(po_line.quantity)):
            raise HTTPException(422, f"Cumulative invoiced quantity exceeds ordered quantity for {po_line.item_description}")

        raw_amount = (line.quantity * line.unit_price).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        snap = {"taxable_base": None, "tax_rate": None, "tax_treatment": None, "tax_code_id": None,
                "tax_rule_version_id": None, "tax_account_id_snapshot": None,
                "withholding_payable_account_id_snapshot": None, "output_tax_account_id_snapshot": None,
                "recoverable_tax_amount": Decimal("0"), "nonrecoverable_tax_amount": Decimal("0"),
                "withholding_amount": Decimal("0"), "tax_snapshot_json": None}
        if line.tax_code_id:
            if line.tax_amount:
                raise HTTPException(422, "Do not supply a manual tax amount when a tax code is selected")
            code = db.scalar(select(CompanyTaxCode).where(
                CompanyTaxCode.company_id == company_id, CompanyTaxCode.id == line.tax_code_id,
                CompanyTaxCode.status == "active"))
            if code is None:
                raise HTTPException(404, "Active tax code not found in this company")
            # Reverse charge is self-assessed: it is not added to supplier gross payable.
            rule = db.scalar(select(CompanyTaxRuleVersion).where(
                CompanyTaxRuleVersion.company_id == company_id, CompanyTaxRuleVersion.tax_code_id == code.id,
                CompanyTaxRuleVersion.status == "active", CompanyTaxRuleVersion.effective_from <= tax_point,
                (CompanyTaxRuleVersion.effective_to.is_(None)) | (CompanyTaxRuleVersion.effective_to >= tax_point)
            ).order_by(CompanyTaxRuleVersion.version_number.desc()).limit(1))
            if rule is None:
                raise HTTPException(409, "No active tax rule covers this supplier invoice date")
            try:
                result = calculate_tax(code=code, rule=rule, amount=raw_amount, discount=line.discount_amount,
                    quantity=line.quantity, direction="purchase", currency=invoice.currency,
                    base_currency=invoice.currency, exchange_rate=Decimal("1"), price_inclusive=line.price_inclusive)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            line_subtotal = Decimal(result["taxable_base"])
            # Keep the assessed tax on the line for tax reporting and posting.
            # Withholding and reverse-charge amounts are excluded from the
            # supplier invoice tax header; withholding reduces the cash payable.
            line_tax = Decimal(result["tax_amount"])
            invoice_tax_component = (
                Decimal("0") if code.treatment in {"withholding", "reverse_charge"}
                else line_tax
            )
            line_total = Decimal(result["amount_due"])
            recoverable = Decimal(result["recoverable_tax_amount"])
            nonrecoverable = Decimal(result["nonrecoverable_tax_amount"])
            input_account_id = code.input_tax_account_id
            withholding = Decimal(result["withholding_amount"])
            withholding_account_id = code.withholding_payable_account_id
            output_account_id = code.output_tax_account_id
            if recoverable > 0:
                account = db.scalar(select(LedgerAccount).where(
                    LedgerAccount.company_id == company_id, LedgerAccount.id == input_account_id,
                    LedgerAccount.is_active.is_(True))) if input_account_id else None
                if account is None or account.account_type != "asset":
                    raise HTTPException(422, f"Configure an active input-tax asset account for tax code {code.code}")
            if withholding > 0:
                account = db.scalar(select(LedgerAccount).where(
                    LedgerAccount.company_id == company_id, LedgerAccount.id == withholding_account_id,
                    LedgerAccount.is_active.is_(True))) if withholding_account_id else None
                if account is None or account.account_type != "liability":
                    raise HTTPException(422, f"Configure an active withholding-payable liability account for tax code {code.code}")
            if code.treatment == "reverse_charge" and Decimal(result["tax_amount"]) > 0:
                account = db.scalar(select(LedgerAccount).where(
                    LedgerAccount.company_id == company_id, LedgerAccount.id == output_account_id,
                    LedgerAccount.is_active.is_(True))) if output_account_id else None
                if account is None or account.account_type != "liability":
                    raise HTTPException(422, f"Configure an active output-tax liability account for reverse-charge tax code {code.code}")
            snap = {"taxable_base": line_subtotal, "tax_rate": rule.rate, "tax_treatment": code.treatment,
                "tax_code_id": code.id, "tax_rule_version_id": rule.id, "tax_account_id_snapshot": input_account_id,
                "withholding_payable_account_id_snapshot": withholding_account_id if withholding > 0 else None,
                "output_tax_account_id_snapshot": output_account_id if code.treatment == "reverse_charge" else None,
                "recoverable_tax_amount": recoverable, "nonrecoverable_tax_amount": nonrecoverable,
                "withholding_amount": withholding,
                "tax_snapshot_json": json.dumps({**result, "withholding_payable_account_id": withholding_account_id,
                    "output_tax_account_id": output_account_id}, sort_keys=True)}
        else:
            if line.discount_amount:
                raise HTTPException(422, "Line discounts require a configured tax code")
            line_subtotal = raw_amount
            line_tax = line.tax_amount.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            line_total = line_subtotal + line_tax
            invoice_tax_component = line_tax
        subtotal_sum += line_subtotal
        tax_sum += invoice_tax_component
        total_sum += line_total
        prepared.append(AccountsInvoiceLine(
            company_id=company_id, invoice_id=invoice.id,
            project_id=invoice.project_id,
            purchase_order_id=invoice.purchase_order_id,
            manual_purchase_order_id=invoice.manual_purchase_order_id,
            purchase_order_item_id=line.purchase_order_item_id,
            manual_purchase_order_item_id=line.manual_purchase_order_item_id,
            description=po_line.item_description, quantity=line.quantity, unit=line.unit.strip(),
            unit_price=line.unit_price, discount_amount=line.discount_amount,
            line_subtotal=line_subtotal, tax_amount=line_tax, line_total=line_total,
            taxable_base=snap["taxable_base"], tax_rate=snap["tax_rate"], tax_treatment=snap["tax_treatment"],
            tax_code_id=snap["tax_code_id"], tax_rule_version_id=snap["tax_rule_version_id"],
            tax_account_id_snapshot=snap["tax_account_id_snapshot"],
            withholding_payable_account_id_snapshot=snap["withholding_payable_account_id_snapshot"],
            output_tax_account_id_snapshot=snap["output_tax_account_id_snapshot"],
            recoverable_tax_amount=snap["recoverable_tax_amount"],
            nonrecoverable_tax_amount=snap["nonrecoverable_tax_amount"],
            withholding_amount=snap["withholding_amount"], tax_snapshot_json=snap["tax_snapshot_json"],
        ))
    tolerance = Decimal("0.01")
    if abs(subtotal_sum - Decimal(str(invoice.subtotal))) > tolerance:
        raise HTTPException(422, "Invoice line subtotals do not equal the invoice subtotal")
    if abs(tax_sum - Decimal(str(invoice.tax_amount))) > tolerance:
        raise HTTPException(422, "Invoice line taxes do not equal the invoice tax amount")
    if abs(total_sum - Decimal(str(invoice.total_amount))) > tolerance:
        raise HTTPException(422, "Invoice line totals do not equal the invoice total")
    db.add_all(prepared)
    db.flush()
    return prepared


@router.post("/{invoice_id}/lines", status_code=201)
def create_invoice_lines(
    company_id: str,
    invoice_id: str,
    payload: InvoiceLinesCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user, CLERK_ROLES)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id,
    ).with_for_update())
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    if invoice.status != "pending_review":
        raise HTTPException(409, "Invoice lines can only be added while the invoice is pending review")
    try:
        prepared = _persist_invoice_lines(db, company_id, invoice, payload)
        _refresh_match(db, invoice)
        db.commit()
    except Exception:
        db.rollback()
        raise
    for row in prepared:
        db.refresh(row)
    return {
        "lines": [_invoice_line_out(row) for row in prepared],
        "match_status": invoice.match_status,
        "match_notes": invoice.match_notes,
    }


@router.get("/{invoice_id}/installments")
def list_installments(company_id: str, invoice_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _member(db, company_id, user)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ))
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    rows = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice_id
    ).order_by(AccountsInstallment.due_date, AccountsInstallment.created_at)).all()
    return [_installment_out(row, db) for row in rows]


def _installment_out(row: AccountsInstallment, db: Session | None = None):
    status = row.status
    payment_journal_id = None
    payment_journal_status = None
    payments_out = []
    paid_amount = Decimal("0")
    pending_amount = Decimal("0")
    if db is not None:
        company_id = db.scalar(select(AccountsInvoice.company_id).where(AccountsInvoice.id == row.invoice_id))
        payment_rows = db.scalars(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.installment_id == row.id,
        ).order_by(AccountsInstallmentPayment.payment_date, AccountsInstallmentPayment.created_at, AccountsInstallmentPayment.id)).all()
        if payment_rows:
            for payment in payment_rows:
                journal = db.scalar(select(JournalEntry).where(
                    JournalEntry.id == payment.journal_entry_id,
                    JournalEntry.company_id == payment.company_id,
                )) if payment.journal_entry_id else None
                payments_out.append(_supplier_payment_out(payment, journal))
                amount = Decimal(str(payment.amount)).quantize(Decimal("0.0001"))
                if payment.status == "posted":
                    paid_amount += amount
                elif payment.status in ("recorded_external", "draft_journal"):
                    pending_amount += amount
            installment_amount = Decimal(str(row.amount)).quantize(Decimal("0.0001"))
            if pending_amount > 0:
                status = "payment_pending_ledger"
            elif paid_amount == installment_amount:
                status = "paid"
            elif paid_amount > 0:
                status = "partially_paid"
            else:
                status = "planned"
        elif row.status in ("payment_pending_ledger", "paid"):
            company_id = db.scalar(select(AccountsInvoice.company_id).where(AccountsInvoice.id == row.invoice_id))
            entries = db.scalars(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "supplier_payment",
                JournalEntry.reference_id == row.id,
            ).order_by(JournalEntry.created_at.desc(), JournalEntry.id.desc())).all()
            active_entry = None
            for entry in entries:
                reversal = db.scalar(select(JournalEntry.id).where(
                    JournalEntry.company_id == entry.company_id,
                    JournalEntry.reference_type == "reversal",
                    JournalEntry.reference_id == entry.id,
                    JournalEntry.status == "posted",
                ))
                if reversal is None:
                    active_entry = entry
                    break
            if active_entry is None and entries:
                status = "planned"
            elif active_entry is None:
                status = "payment_pending_ledger"
            else:
                payment_journal_id = active_entry.id
                payment_journal_status = active_entry.status
                status = "paid" if active_entry.status == "posted" else "payment_pending_ledger"
                paid_amount = Decimal(str(row.amount)) if active_entry.status == "posted" else Decimal("0")
                pending_amount = Decimal("0") if active_entry.status == "posted" else Decimal(str(row.amount))
    installment_amount = Decimal(str(row.amount)).quantize(Decimal("0.0001"))
    advance_applied = Decimal("0")
    if db is not None:
        advance_company_id = db.scalar(select(AccountsInvoice.company_id).where(
            AccountsInvoice.id == row.invoice_id))
        if advance_company_id:
            advance_applied = _advance_applied_total(
                db, advance_company_id, installment_id=row.id)
        if advance_applied > 0 and pending_amount == 0:
            if paid_amount + advance_applied >= installment_amount:
                status = "paid"
            elif paid_amount == 0:
                status = "partially_paid"
    return {
        "id": row.id, "invoice_id": row.invoice_id,
        "amount": row.amount, "due_date": row.due_date,
        "status": status,
        "paid_amount": str(paid_amount.quantize(Decimal("0.0001"))),
        "advance_applied_amount": str(advance_applied.quantize(Decimal("0.0001"))),
        "pending_ledger_amount": str(pending_amount.quantize(Decimal("0.0001"))),
        "remaining_amount": str(max(Decimal("0"), installment_amount - paid_amount - advance_applied)),
        "available_amount": str(max(Decimal("0"), installment_amount - paid_amount - pending_amount - advance_applied)),
        "payments": payments_out,
        "payment_journal_id": payment_journal_id, "payment_journal_status": payment_journal_status,
        "external_payment_reference": row.external_payment_reference,
        "paid_at": row.paid_at, "recorded_by": row.recorded_by,
        "created_at": row.created_at,
    }

@router.get("/aging")
def supplier_ap_aging(
    company_id: str,
    as_of: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Accounts-payable aging based on posted invoice/payment journals as of a cutoff date."""
    _member(db, company_id, user)
    cutoff = as_of or date.today()
    invoices = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.status.in_(("approved", "reversed")),
    ).order_by(AccountsInvoice.created_at, AccountsInvoice.id)).all()

    totals: dict[tuple[str, str], Decimal] = {}
    details = []
    for invoice in invoices:
        invoice_journals = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id == invoice.id,
            JournalEntry.status == "posted",
            JournalEntry.entry_date <= cutoff,
        ).order_by(JournalEntry.entry_date.desc(), JournalEntry.id.desc())).all()
        invoice_journal = None
        for candidate in invoice_journals:
            candidate_reversal = db.scalar(select(JournalEntry.id).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == candidate.id,
                JournalEntry.status == "posted",
                JournalEntry.entry_date <= cutoff,
            ).limit(1))
            if candidate_reversal is None:
                invoice_journal = candidate
                break
        if invoice_journal is None:
            continue

        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.id == invoice.supplier_id,
        ))
        installments = db.scalars(select(AccountsInstallment).where(
            AccountsInstallment.invoice_id == invoice.id,
        ).order_by(AccountsInstallment.due_date, AccountsInstallment.id)).all()

        if not installments:
            # Invoice total is already net of withholding and reverse
            # charge; applied supplier advances already settled part.
            unscheduled = (
                _invoice_net_payable_amount(db, invoice)
                - _advance_applied_total(db, company_id,
                                         invoice_id=invoice.id)
            ).quantize(Decimal("0.0001"))
            if unscheduled:
                key = (invoice.currency, "unscheduled")
                totals[key] = totals.get(key, Decimal("0")) + unscheduled
                details.append({
                    "invoice_id": invoice.id, "invoice_number": invoice.invoice_number,
                    "supplier_id": invoice.supplier_id, "supplier_name": supplier.name if supplier else None,
                    "currency": invoice.currency, "due_date": None, "days_overdue": None,
                    "bucket": "unscheduled", "outstanding": str(unscheduled),
                    "payment_status": "schedule_required",
                })
            continue

        for installment in installments:
            partial_payment_ids = db.scalars(select(AccountsInstallmentPayment.id).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.installment_id == installment.id,
            )).all()
            payment_reference_ids = [installment.id, *partial_payment_ids]
            payment_entries = db.scalars(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "supplier_payment",
                JournalEntry.reference_id.in_(payment_reference_ids),
                JournalEntry.status == "posted",
                JournalEntry.entry_date <= cutoff,
            )).all()
            settled = Decimal("0")
            for payment_entry in payment_entries:
                payment_net = db.scalar(
                    select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                    .join(LedgerAccount, LedgerAccount.id == JournalLine.account_id)
                    .where(
                        JournalLine.company_id == company_id,
                        JournalLine.entry_id == payment_entry.id,
                        LedgerAccount.company_id == company_id,
                        LedgerAccount.system_key == "accounts_payable",
                    )
                ) or 0
                settled += Decimal(str(payment_net))
                reversal_entries = db.scalars(select(JournalEntry).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.reference_type == "reversal",
                    JournalEntry.reference_id == payment_entry.id,
                    JournalEntry.status == "posted",
                    JournalEntry.entry_date <= cutoff,
                )).all()
                for reversal_entry in reversal_entries:
                    reversal_net = db.scalar(
                        select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                        .join(LedgerAccount, LedgerAccount.id == JournalLine.account_id)
                        .where(
                            JournalLine.company_id == company_id,
                            JournalLine.entry_id == reversal_entry.id,
                            LedgerAccount.company_id == company_id,
                            LedgerAccount.system_key == "accounts_payable",
                        )
                    ) or 0
                    settled += Decimal(str(reversal_net))

            for application in db.scalars(select(SupplierAdvanceApplication).where(
                    SupplierAdvanceApplication.company_id == company_id,
                    SupplierAdvanceApplication.installment_id == installment.id,
                    SupplierAdvanceApplication.status == "applied",
                    SupplierAdvanceApplication.application_date <= cutoff)).all():
                application_journal = db.scalar(select(JournalEntry).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.id == application.journal_entry_id,
                    JournalEntry.status == "posted",
                    JournalEntry.entry_date <= cutoff)) \
                    if application.journal_entry_id else None
                if application_journal is not None:
                    settled += Decimal(str(application.amount))
            outstanding = (Decimal(str(installment.amount)) - settled).quantize(Decimal("0.0001"))
            if outstanding == 0:
                continue
            days = max(0, (cutoff - installment.due_date).days)
            bucket = (
                "current" if installment.due_date >= cutoff else
                "1_30" if days <= 30 else "31_60" if days <= 60 else
                "61_90" if days <= 90 else "over_90"
            )
            key = (invoice.currency, bucket)
            totals[key] = totals.get(key, Decimal("0")) + outstanding
            paid_by_cutoff = (
                installment.status in ("payment_pending_ledger", "paid")
                and installment.paid_at is not None
                and installment.paid_at.date() <= cutoff
            )
            pending_partial = Decimal("0")
            cutoff_payment_rows = db.scalars(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.installment_id == installment.id,
                AccountsInstallmentPayment.payment_date <= cutoff,
            )).all()
            for payment in cutoff_payment_rows:
                if payment.status in ("recorded_external", "draft_journal"):
                    pending_partial += Decimal(str(payment.amount))
                    continue
                if payment.status == "posted":
                    payment_journal = db.scalar(select(JournalEntry).where(
                        JournalEntry.id == payment.journal_entry_id,
                        JournalEntry.company_id == company_id,
                    )) if payment.journal_entry_id else None
                    if payment_journal is None or payment_journal.status != "posted" or payment_journal.entry_date > cutoff:
                        pending_partial += Decimal(str(payment.amount))
                    continue
                if payment.status == "reversed":
                    payment_journal = db.scalar(select(JournalEntry).where(JournalEntry.id == payment.journal_entry_id, JournalEntry.company_id == company_id)) if payment.journal_entry_id else None
                    reversal_journal = db.scalar(select(JournalEntry).where(
                        JournalEntry.id == payment.reversal_entry_id,
                        JournalEntry.company_id == company_id,
                    )) if payment.reversal_entry_id else None
                    if payment_journal is None or payment_journal.entry_date > cutoff:
                        if reversal_journal is None or reversal_journal.entry_date > cutoff:
                            pending_partial += Decimal(str(payment.amount))
            pending_partial = pending_partial.quantize(Decimal("0.0001"))
            payment_status = (
                "awaiting_ledger_post" if (paid_by_cutoff or pending_partial > 0) and settled == 0 else
                "partially_settled_pending_ledger" if settled > 0 and pending_partial > 0 else
                "partially_settled" if settled > 0 and outstanding > 0 else
                "open"
            )
            details.append({
                "invoice_id": invoice.id, "invoice_number": invoice.invoice_number,
                "installment_id": installment.id, "supplier_id": invoice.supplier_id,
                "supplier_name": supplier.name if supplier else None,
                "currency": invoice.currency, "due_date": installment.due_date,
                "days_overdue": days, "bucket": bucket,
                "outstanding": str(outstanding),
                "pending_ledger_amount": str(pending_partial),
                "payment_status": payment_status,
            })

    return {
        "as_of": cutoff,
        "basis": "posted_supplier_invoice_and_supplier_payment_journals",
        "totals": [
            {"currency": currency, "bucket": bucket, "amount": str(amount)}
            for (currency, bucket), amount in sorted(totals.items())
        ],
        "invoices": details,
    }


@router.get("/suppliers/{supplier_id}/statement")
def supplier_statement(
    company_id: str,
    supplier_id: str,
    from_date: date | None = None,
    to_date: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Supplier statement from posted AP control-account journals and reversals."""
    _member(db, company_id, user)
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
        ProcurementSupplier.id == supplier_id,
    ))
    if supplier is None:
        raise HTTPException(404, "Supplier not found")
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "End date cannot precede start date")

    payable_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "accounts_payable",
    ))
    if payable_account is None:
        raise HTTPException(409, "The accounts payable control account is not configured")
    company = db.get(Company, company_id)
    if company is None or not re.fullmatch(r"[A-Z]{3}", str(company.currency or "").strip().upper()):
        raise HTTPException(409, "Set a valid company base currency before generating the supplier statement")
    base_currency = str(company.currency).strip().upper()

    entries = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= (to_date or date.max),
        JournalEntry.reference_type.in_(("supplier_invoice", "supplier_payment", "reversal")),
    ).order_by(JournalEntry.entry_date, JournalEntry.id)).all()

    transactions = []
    for entry in entries:
        source_entry = entry
        source_type = entry.reference_type
        if source_type == "reversal":
            source_entry = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.id == entry.reference_id,
                JournalEntry.status == "posted",
            ))
            if source_entry is None or source_entry.reference_type not in (
                "supplier_invoice", "supplier_payment",
            ):
                continue
            source_type = source_entry.reference_type

        if source_type == "supplier_invoice":
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id,
                AccountsInvoice.id == source_entry.reference_id,
                AccountsInvoice.supplier_id == supplier_id,
            ))
            if source_invoice is None:
                continue
            document_reference = source_invoice.invoice_number
            document_type = "supplier_invoice" if entry.id == source_entry.id else "supplier_invoice_reversal"
        else:
            partial_payment = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == source_entry.reference_id,
            ))
            if partial_payment is not None:
                installment = db.scalar(select(AccountsInstallment).where(
                    AccountsInstallment.invoice_id == partial_payment.invoice_id,
                    AccountsInstallment.id == partial_payment.installment_id,
                ))
                source_invoice = db.scalar(select(AccountsInvoice).where(
                    AccountsInvoice.company_id == company_id,
                    AccountsInvoice.id == partial_payment.invoice_id,
                    AccountsInvoice.supplier_id == supplier_id,
                ))
                payment_reference = partial_payment.external_payment_reference
            else:
                installment = db.scalar(select(AccountsInstallment).where(
                    AccountsInstallment.id == source_entry.reference_id,
                ))
                source_invoice = db.scalar(select(AccountsInvoice).where(
                    AccountsInvoice.company_id == company_id,
                    AccountsInvoice.id == installment.invoice_id if installment else "__missing__",
                    AccountsInvoice.supplier_id == supplier_id,
                )) if installment is not None else None
                payment_reference = installment.external_payment_reference if installment is not None else None
            if installment is None or source_invoice is None:
                continue
            document_reference = payment_reference or f"{source_invoice.invoice_number} / installment"
            document_type = "supplier_payment" if entry.id == source_entry.id else "supplier_payment_reversal"

        payable_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == entry.id,
            JournalLine.account_id == payable_account.id,
            JournalLine.is_base_only_valuation.is_(False),
        )).all()
        debit = sum((Decimal(str(line.debit)) for line in payable_lines), Decimal("0"))
        credit = sum((Decimal(str(line.credit)) for line in payable_lines), Decimal("0"))
        base_debit = sum((Decimal(str(line.base_debit)) for line in payable_lines), Decimal("0"))
        base_credit = sum((Decimal(str(line.base_credit)) for line in payable_lines), Decimal("0"))
        if debit == 0 and credit == 0 and base_debit == 0 and base_credit == 0:
            continue
        transactions.append({
            "entry_id": entry.id,
            "entry_number": entry.entry_number,
            "entry_date": entry.entry_date,
            "document_type": document_type,
            "document_reference": document_reference,
            "invoice_id": source_invoice.id,
            "invoice_number": source_invoice.invoice_number,
            "currency": entry.currency,
            "debit": debit,
            "credit": credit,
            "amount": credit - debit,
            "base_currency": entry.base_currency,
            "base_debit": base_debit,
            "base_credit": base_credit,
            "base_amount": base_credit - base_debit,
            "description": entry.description,
        })

    currencies = sorted({row["currency"] for row in transactions})
    balances = {}
    for currency in currencies:
        opening = sum((
            row["amount"] for row in transactions
            if row["currency"] == currency and from_date is not None
            and row["entry_date"] < from_date
        ), Decimal("0"))
        period_rows = [
            row for row in transactions
            if row["currency"] == currency
            and (from_date is None or row["entry_date"] >= from_date)
            and (to_date is None or row["entry_date"] <= to_date)
        ]
        running = opening
        for row in period_rows:
            running += row["amount"]
            row["running_balance"] = str(running)
        balances[currency] = {
            "opening_balance": str(opening),
            "period_debits": str(sum((row["debit"] for row in period_rows), Decimal("0"))),
            "period_credits": str(sum((row["credit"] for row in period_rows), Decimal("0"))),
            "closing_balance": str(running),
        }

    base_opening = sum((
        row["base_amount"] for row in transactions
        if from_date is not None and row["entry_date"] < from_date
    ), Decimal("0"))
    base_period_rows = [
        row for row in transactions
        if (from_date is None or row["entry_date"] >= from_date)
        and (to_date is None or row["entry_date"] <= to_date)
    ]
    base_running = base_opening
    for row in base_period_rows:
        base_running += row["base_amount"]
        row["running_balance_base"] = str(base_running)

    visible = [
        row for row in transactions
        if (from_date is None or row["entry_date"] >= from_date)
        and (to_date is None or row["entry_date"] <= to_date)
    ]
    visible.sort(key=lambda row: (row["entry_date"], row["entry_id"]))
    return {
        "supplier": {"id": supplier.id, "name": supplier.name},
        "base_currency": base_currency,
        "base_currency_balances": {
            "opening_balance": str(base_opening),
            "period_debits": str(sum((row["base_debit"] for row in base_period_rows), Decimal("0"))),
            "period_credits": str(sum((row["base_credit"] for row in base_period_rows), Decimal("0"))),
            "closing_balance": str(base_running),
        },
        "basis": "posted_accounts_payable_control_account_source_journals",
        "date_basis": "general_ledger_entry_date",
        "from_date": from_date,
        "to_date": to_date,
        "balances_by_currency": balances,
        "transactions": [{
            **row,
            "debit": str(row["debit"]),
            "credit": str(row["credit"]),
            "amount": str(row["amount"]),
            "base_debit": str(row["base_debit"]),
            "base_credit": str(row["base_credit"]),
            "base_amount": str(row["base_amount"]),
        } for row in visible],
        "note": "Opening and closing balances are reported by transaction currency and company base currency. Base-currency totals combine all transaction currencies. Only posted supplier invoice/payment journals and their posted reversals are included.",
    }


@router.get("/reconciliation")
def supplier_ap_gl_reconciliation(
    company_id: str,
    as_of: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reconcile the AP control-account GL balance to supplier subledger source journals."""
    _member(db, company_id, user)
    cutoff = as_of or date.today()
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    payable_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "accounts_payable",
    ))
    if payable_account is None:
        # Fresh company: provision the default chart idempotently
        # instead of depending on another Accounts/GL call having run
        # first (load-order 409). Local import avoids a module cycle.
        from app.procurement.general_ledger import ensure_default_ledger_accounts
        ensure_default_ledger_accounts(db, company_id)
        payable_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.system_key == "accounts_payable",
        ))
    if payable_account is None:
        # Default code is taken by a non-system account, so the control
        # account cannot be auto-provisioned; report an honest
        # not_configured reconciliation rather than failing the whole
        # Accounts load. Balances/counts are null, never fabricated
        # zeros that would read as a matched reconciliation.
        return {
            "as_of": cutoff,
            "status": "not_configured",
            "basis": "posted supplier_invoice and supplier_payment source journals plus posted reversals",
            "control_account_id": None,
            "control_account_code": None,
            "control_account_name": None,
            "base_currency": company.currency,
            "gl_control_balance_base": None,
            "supplier_subledger_balance_base": None,
            "difference_base": None,
            "source_journal_count": None,
            "source_reversal_count": None,
            "partial_payment_count": None,
            "partial_payment_unresolved_count": None,
            "partial_payment_counts": {},
            "partial_payment_details_truncated": False,
            "partial_payment_details": [],
            "note": "No Accounts Payable control account is configured yet; configure the chart of accounts to enable reconciliation.",
        }

    source_journals = db.scalars(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
        JournalEntry.reference_type.in_(("supplier_invoice", "supplier_payment")),
    )).all()
    source_journal_ids = list(source_journals)
    reversal_journal_ids = db.scalars(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id.in_(source_journal_ids),
    )).all() if source_journal_ids else []
    subledger_entry_ids = source_journal_ids + list(reversal_journal_ids)

    gl_balance = Decimal(str(db.scalar(select(
        func.coalesce(func.sum(JournalLine.base_credit - JournalLine.base_debit), 0)
    ).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(
        JournalLine.company_id == company_id,
        JournalLine.account_id == payable_account.id,
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
    )) or 0)).quantize(Decimal("0.0001"))

    subledger_balance = Decimal("0")
    if subledger_entry_ids:
        subledger_balance = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(JournalLine.base_credit - JournalLine.base_debit), 0)
        ).where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == payable_account.id,
            JournalLine.entry_id.in_(subledger_entry_ids),
        )) or 0)).quantize(Decimal("0.0001"))
    partial_payment_rows = db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.payment_date <= cutoff,
    ).order_by(
        AccountsInstallmentPayment.payment_date,
        AccountsInstallmentPayment.created_at,
        AccountsInstallmentPayment.id,
    )).all()
    partial_payment_ids = [payment.id for payment in partial_payment_rows]
    payment_journals = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_payment",
        JournalEntry.reference_id.in_(partial_payment_ids),
    ).order_by(JournalEntry.created_at, JournalEntry.id)).all() if partial_payment_ids else []
    journals_by_payment = {}
    for journal in payment_journals:
        journals_by_payment.setdefault(journal.reference_id, []).append(journal)
    payment_journal_ids = [journal.id for journal in payment_journals]
    payment_reversals = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id.in_(payment_journal_ids),
    ).order_by(JournalEntry.created_at, JournalEntry.id)).all() if payment_journal_ids else []
    reversals_by_journal = {}
    for reversal in payment_reversals:
        reversals_by_journal.setdefault(reversal.reference_id, []).append(reversal)
    payment_related_entry_ids = payment_journal_ids + [reversal.id for reversal in payment_reversals]
    payment_ap_lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id,
        JournalLine.account_id == payable_account.id,
        JournalLine.entry_id.in_(payment_related_entry_ids),
    )).all() if payment_related_entry_ids else []
    ap_lines_by_entry = {}
    for line in payment_ap_lines:
        ap_lines_by_entry.setdefault(line.entry_id, []).append(line)

    partial_invoice_ids = list({payment.invoice_id for payment in partial_payment_rows})
    partial_invoice_rows = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id.in_(partial_invoice_ids),
    )).all() if partial_invoice_ids else []
    partial_invoice_map = {invoice.id: invoice for invoice in partial_invoice_rows}
    partial_payment_details = []
    partial_payment_counts = {
        "awaiting_ledger": 0,
        "draft_journal": 0,
        "posted": 0,
        "reversal_pending": 0,
        "reversed": 0,
        "reversal_after_cutoff": 0,
        "posted_after_cutoff": 0,
        "inconsistent": 0,
        "ambiguous": 0,
    }
    for payment in partial_payment_rows:
        journals = journals_by_payment.get(payment.id, [])
        if len(journals) > 1:
            classification = "ambiguous"
            journal = None
            reversal = None
        elif not journals:
            journal = None
            reversal = None
            classification = "awaiting_ledger" if payment.status == "recorded_external" and payment.journal_entry_id is None else "inconsistent"
        else:
            journal = journals[0]
            reversals = reversals_by_journal.get(journal.id, [])
            if len(reversals) > 1:
                classification = "ambiguous"
                reversal = None
            else:
                reversal = reversals[0] if reversals else None
                if payment.journal_entry_id != journal.id:
                    classification = "inconsistent"
                elif journal.status == "draft":
                    classification = "draft_journal" if payment.status == "draft_journal" else "inconsistent"
                elif journal.status != "posted":
                    classification = "inconsistent"
                elif journal.entry_date > cutoff:
                    classification = "posted_after_cutoff"
                elif reversal is not None and reversal.status == "posted" and reversal.entry_date <= cutoff:
                    classification = "reversed" if payment.status == "reversed" and payment.reversal_entry_id == reversal.id else "inconsistent"
                elif reversal is not None and reversal.status == "draft":
                    classification = "reversal_pending" if payment.status == "posted" else "inconsistent"
                elif reversal is not None and reversal.status == "posted" and reversal.entry_date > cutoff:
                    classification = (
                        "reversal_after_cutoff"
                        if payment.status == "reversed" and payment.reversal_entry_id == reversal.id
                        else "inconsistent"
                    )
                elif reversal is None:
                    classification = "posted" if payment.status == "posted" else "inconsistent"
                else:
                    classification = "inconsistent"
        journal_is_posted_as_of_cutoff = (
            journal is not None and journal.status == "posted" and journal.entry_date <= cutoff
        )
        reversal_is_posted_as_of_cutoff = (
            reversal is not None and reversal.status == "posted" and reversal.entry_date <= cutoff
        )
        journal_lines = ap_lines_by_entry.get(journal.id, []) if journal_is_posted_as_of_cutoff else []
        reversal_lines = ap_lines_by_entry.get(reversal.id, []) if reversal_is_posted_as_of_cutoff else []
        original_ap_debit = sum((Decimal(str(line.base_debit)) for line in journal_lines), Decimal("0"))
        original_ap_credit = sum((Decimal(str(line.base_credit)) for line in journal_lines), Decimal("0"))
        reversal_ap_debit = sum((Decimal(str(line.base_debit)) for line in reversal_lines), Decimal("0"))
        reversal_ap_credit = sum((Decimal(str(line.base_credit)) for line in reversal_lines), Decimal("0"))
        net_ap_debit = (
            original_ap_debit - original_ap_credit + reversal_ap_debit - reversal_ap_credit
        ).quantize(Decimal("0.0001"))
        if journal_is_posted_as_of_cutoff:
            expected_carrying = Decimal(str(payment.carrying_base_amount or 0)).quantize(Decimal("0.0001"))
            original_ap_debit_txn = sum((Decimal(str(line.debit)) for line in journal_lines), Decimal("0"))
            original_ap_credit_txn = sum((Decimal(str(line.credit)) for line in journal_lines), Decimal("0"))
            if (
                payment.carrying_base_amount is None or journal.currency != payment.currency
                or journal.base_currency != company.currency or journal.exchange_rate is None
                or payment.exchange_rate is None
                or Decimal(str(journal.exchange_rate)) != Decimal(str(payment.exchange_rate))
                or journal.entry_date != payment.payment_date
                or journal.idempotency_key != f"ap-payment:{payment.id}"
                or len(journal_lines) != 1 or original_ap_debit_txn != Decimal(str(payment.amount))
                or original_ap_credit_txn != 0 or original_ap_debit != expected_carrying
                or original_ap_credit != 0
            ):
                classification = "inconsistent"
        if reversal_is_posted_as_of_cutoff:
            reversal_ap_debit_txn = sum((Decimal(str(line.debit)) for line in reversal_lines), Decimal("0"))
            reversal_ap_credit_txn = sum((Decimal(str(line.credit)) for line in reversal_lines), Decimal("0"))
            expected_carrying = Decimal(str(payment.carrying_base_amount or 0)).quantize(Decimal("0.0001"))
            if (
                payment.carrying_base_amount is None or len(reversal_lines) != 1
                or reversal_ap_debit_txn != 0 or reversal_ap_credit_txn != Decimal(str(payment.amount))
                or reversal_ap_debit != 0 or reversal_ap_credit != expected_carrying
            ):
                classification = "inconsistent"
        partial_payment_counts[classification] += 1
        invoice = partial_invoice_map.get(payment.invoice_id)
        partial_payment_details.append({
            "payment_id": payment.id,
            "invoice_id": payment.invoice_id,
            "invoice_number": invoice.invoice_number if invoice is not None else None,
            "installment_id": payment.installment_id,
            "payment_date": payment.payment_date,
            "amount": str(payment.amount),
            "currency": payment.currency,
            "external_payment_reference": payment.external_payment_reference,
            "payment_status": payment.status,
            "classification": classification,
            "carrying_base_amount": str(payment.carrying_base_amount) if payment.carrying_base_amount is not None else None,
            "journal_id": journal.id if journal is not None else None,
            "journal_status": journal.status if journal is not None else None,
            "journal_entry_date": journal.entry_date if journal is not None else None,
            "reversal_journal_id": reversal.id if reversal is not None else None,
            "reversal_status": reversal.status if reversal is not None else None,
            "reversal_entry_date": reversal.entry_date if reversal is not None else None,
            "ap_debit_base": str((original_ap_debit).quantize(Decimal("0.0001"))),
            "ap_credit_base": str((original_ap_credit).quantize(Decimal("0.0001"))),
            "reversal_ap_debit_base": str((reversal_ap_debit).quantize(Decimal("0.0001"))),
            "reversal_ap_credit_base": str((reversal_ap_credit).quantize(Decimal("0.0001"))),
            "net_ap_debit_base": str(net_ap_debit),
        })

    difference = (gl_balance - subledger_balance).quantize(Decimal("0.0001"))
    partial_payment_unresolved_count = sum(
        partial_payment_counts[key]
        for key in ("awaiting_ledger", "draft_journal", "reversal_pending", "posted_after_cutoff", "inconsistent", "ambiguous")
    )
    reconciliation_status = (
        "mismatch" if difference != 0 else
        "review_required" if partial_payment_unresolved_count > 0 else
        "matched"
    )
    return {
        "as_of": cutoff,
        "status": reconciliation_status,
        "basis": "posted supplier_invoice and supplier_payment source journals plus posted reversals",
        "control_account_id": payable_account.id,
        "control_account_code": payable_account.code,
        "control_account_name": payable_account.name,
        "base_currency": company.currency,
        "gl_control_balance_base": str(gl_balance),
        "supplier_subledger_balance_base": str(subledger_balance),
        "difference_base": str(difference),
        "source_journal_count": len(source_journal_ids),
        "source_reversal_count": len(reversal_journal_ids),
        "partial_payment_count": len(partial_payment_details),
        "partial_payment_unresolved_count": partial_payment_unresolved_count,
        "partial_payment_counts": partial_payment_counts,
        "partial_payment_details_truncated": len(partial_payment_details) > 500,
        "partial_payment_details": partial_payment_details[:500],
        "note": "This is a control-total reconciliation with a separate payment-level audit detail. Any control-total difference represents AP control-account activity not linked to supplier invoice/payment source journals; investigate before posting a correcting entry.",
    }


@router.post("/{invoice_id}/installments", status_code=201)
def schedule_installments(company_id: str, invoice_id: str, payload: InstallmentSchedule, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _member(db, company_id, user, MANAGER_ROLES)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ).with_for_update())
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    if invoice.status != "approved":
        raise HTTPException(409, "Only approved invoices can be scheduled for payment")
    existing = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice_id
    )).all()
    if existing:
        raise HTTPException(409, "A payment schedule already exists; existing installments cannot be overwritten")
    total = sum((item.amount for item in payload.installments), Decimal("0"))
    # Invoice total already represents the net supplier payable; an
    # advance applied before scheduling already settled part of it.
    expected_payable = (
        _invoice_net_payable_amount(db, invoice)
        - _advance_applied_total(db, company_id, invoice_id=invoice.id,
                                 unallocated_only=True)
    ).quantize(Decimal("0.0001"))
    if expected_payable <= 0:
        raise HTTPException(409, "This invoice is fully settled by supplier advances; no payment schedule is needed")
    if total != expected_payable:
        raise HTTPException(422, "Installment amounts must add up exactly to the supplier net payable after withholding and applied supplier advances")
    rows = []
    for item in payload.installments:
        row = AccountsInstallment(
            id=str(uuid4()), invoice_id=invoice_id, amount=item.amount,
            due_date=item.due_date, status="planned",
        )
        db.add(row)
        rows.append(row)
    db.commit()
    for row in rows:
        db.refresh(row)
    return [_installment_out(row) for row in rows]



@router.get("/{invoice_id}/installments/{installment_id}/payments")
def list_installment_payments(
    company_id: str, invoice_id: str, installment_id: str,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    _member(db, company_id, user)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id, AccountsInvoice.id == invoice_id,
    ))
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    installment = db.scalar(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
        AccountsInstallment.id == installment_id,
    ))
    if installment is None:
        raise HTTPException(404, "Installment not found")
    return _installment_out(installment, db)



@router.get("/legacy-payment-reconciliation")
def reconcile_legacy_supplier_installment_payments(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Read-only inventory of pre-ledger payment fields requiring safe migration review."""
    _member(db, company_id, user)
    invoices = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
    ).order_by(AccountsInvoice.invoice_number, AccountsInvoice.id)).all()
    invoice_map = {invoice.id: invoice for invoice in invoices}
    installments = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id.in_(list(invoice_map)),
    ).order_by(AccountsInstallment.invoice_id, AccountsInstallment.due_date, AccountsInstallment.id)).all() if invoice_map else []
    rows = []
    counts = {"posted": 0, "draft": 0, "reversed": 0, "missing_journal": 0, "ambiguous": 0, "not_legacy": 0}
    for installment in installments:
        # Installments settled through modern payment records (including
        # executed cheques) are not legacy records, even though settlement
        # also stamps the installment status/reference.
        if db.scalar(select(AccountsInstallmentPayment.id).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.installment_id == installment.id,
        ).limit(1)):
            counts["not_legacy"] += 1
            continue
        entries = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_payment",
            JournalEntry.reference_id == installment.id,
        ).order_by(JournalEntry.created_at, JournalEntry.id)).all()
        is_legacy = (
            installment.status in ("paid", "payment_pending_ledger")
            or bool(installment.external_payment_reference)
            or bool(entries)
        )
        if not is_legacy:
            counts["not_legacy"] += 1
            continue
        invoice = invoice_map[installment.invoice_id]
        linked = []
        for entry in entries:
            reversal = db.scalars(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == entry.id,
            ).order_by(JournalEntry.created_at.desc(), JournalEntry.id.desc())).first()
            linked.append({
                "journal_id": entry.id,
                "journal_status": entry.status,
                "reversal_journal_id": reversal.id if reversal else None,
                "reversal_status": reversal.status if reversal else None,
            })
        if len(entries) > 1:
            classification = "ambiguous"
        elif not entries:
            classification = "missing_journal"
        elif linked[0]["reversal_status"] == "posted":
            classification = "reversed"
        elif linked[0]["journal_status"] == "draft" or linked[0]["reversal_status"] == "draft":
            classification = "draft"
        elif linked[0]["journal_status"] == "posted":
            classification = "posted"
        else:
            classification = "ambiguous"
        counts[classification] += 1
        rows.append({
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "installment_id": installment.id,
            "installment_amount": str(installment.amount),
            "installment_status": installment.status,
            "external_payment_reference": installment.external_payment_reference,
            "paid_at": installment.paid_at,
            "classification": classification,
            "journals": linked,
            "migration_action": (
                "review_manually"
                if classification in ("ambiguous", "missing_journal", "draft")
                else "legacy_posted_or_reversed_do_not_auto_split"
            ),
        })
    return {
        "mode": "read_only",
        "automatic_conversion_performed": False,
        "counts": counts,
        "legacy_installments": rows,
    }


@router.post("/{invoice_id}/installments/{installment_id}/payments", status_code=201)
def record_installment_partial_payment(
    company_id: str, invoice_id: str, installment_id: str,
    payload: InstallmentPaymentCreate,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Record one actual supplier payment without marking the whole installment paid."""
    _member(db, company_id, user, MANAGER_ROLES)
    # Lock order is invoice journal -> invoice -> installment -> payment records.
    # The invoice-journal lock serializes this flow against invoice reversal.
    invoice_probe = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == invoice_id,
    ))
    if invoice_probe is None:
        raise HTTPException(404, "Invoice not found")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice_id,
        JournalEntry.status == "posted",
    ).with_for_update())
    if invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal before recording a payment")
    # Match supplier-invoice reversal lock order: invoice journal -> invoice -> installment.
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == invoice_id,
    ).with_for_update())
    if invoice is None or invoice.status != "approved":
        raise HTTPException(409, "Only approved supplier invoices can receive payments")
    installment = db.scalar(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
        AccountsInstallment.id == installment_id,
    ).with_for_update())
    if installment is None:
        raise HTTPException(404, "Installment not found")

    invoice_reversal = db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == invoice_journal.id,
        JournalEntry.status.in_(("draft", "posted")),
    ))
    if invoice_reversal:
        raise HTTPException(409, "The supplier invoice journal has been reversed")
    if payload.payment_date < invoice_journal.entry_date:
        raise HTTPException(422, "A supplier payment cannot be dated before the posted supplier invoice")
    reference = payload.external_payment_reference.strip()
    if not reference:
        raise HTTPException(422, "An external payment reference is required")
    existing_reference = db.scalar(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.invoice_id == invoice_id,
        AccountsInstallmentPayment.external_payment_reference == reference,
    ))
    if existing_reference is not None:
        same_request = (
            existing_reference.installment_id == installment_id
            and Decimal(str(existing_reference.amount)).quantize(Decimal("0.0001")) == payload.amount.quantize(Decimal("0.0001"))
            and existing_reference.payment_date == payload.payment_date
            and existing_reference.currency == str(invoice.currency).strip().upper()
            and (existing_reference.memo or None) == (payload.memo.strip() if payload.memo and payload.memo.strip() else None)
        )
        if same_request:
            journal = db.scalar(select(JournalEntry).where(
                JournalEntry.id == existing_reference.journal_entry_id,
                JournalEntry.company_id == company_id,
            )) if existing_reference.journal_entry_id else None
            return _supplier_payment_out(existing_reference, journal)
        raise HTTPException(409, "This external payment reference already exists on the invoice with different payment details")
    _reject_payment_if_cheque_reserved(db, company_id, installment.id)
    open_payment_period = db.scalar(select(FiscalPeriod.id).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.status == "open",
        FiscalPeriod.start_date <= payload.payment_date,
        FiscalPeriod.end_date >= payload.payment_date,
    ).with_for_update())
    if open_payment_period is None:
        raise HTTPException(409, "The payment date must belong to an open fiscal period before the external payment can be recorded")

    # Legacy one-payment installment records are intentionally not auto-converted:
    # their exact payment identity cannot be inferred safely from the old schema.
    current_partial_payments = db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.installment_id == installment.id,
    )).all()
    if (
        installment.external_payment_reference
        or (installment.status in ("paid", "payment_pending_ledger", "partially_paid") and not current_partial_payments)
    ):
        raise HTTPException(409, "This installment contains a legacy payment record; reconcile it before adding partial payments")

    scheduled = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
    ).with_for_update()).all()
    scheduled_total = sum(
        (Decimal(str(row.amount)).quantize(Decimal("0.0001")) for row in scheduled),
        Decimal("0"),
    )
    invoice_total = _invoice_net_payable_amount(db, invoice)
    unallocated_applied = _advance_applied_total(
        db, company_id, invoice_id=invoice.id, unallocated_only=True)
    if scheduled_total + unallocated_applied != invoice_total:
        raise HTTPException(409, "The installment schedule no longer equals the supplier invoice net payable")

    invoice_active_total = Decimal("0")
    for scheduled_row in scheduled:
        existing_payments = db.scalars(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.installment_id == scheduled_row.id,
        ).with_for_update()).all()
        invoice_active_total += sum((
            Decimal(str(payment.amount)).quantize(Decimal("0.0001"))
            for payment in existing_payments if payment.status != "reversed"
        ), Decimal("0"))
        if scheduled_row.id != installment.id and not existing_payments:
            if scheduled_row.external_payment_reference or scheduled_row.paid_at is not None or scheduled_row.status == "partially_paid":
                raise HTTPException(409, "Another installment contains a legacy payment reference or ambiguous partial-payment status; reconcile it before recording more payments")
            if scheduled_row.status in ("paid", "payment_pending_ledger"):
                invoice_active_total += Decimal(str(scheduled_row.amount)).quantize(Decimal("0.0001"))

    amount = payload.amount.quantize(Decimal("0.0001"))
    installment_amount = Decimal(str(installment.amount)).quantize(Decimal("0.0001"))
    current_total = _active_installment_payment_total(db, company_id, installment.id)
    applied_here = _advance_applied_total(
        db, company_id, installment_id=installment.id)
    if current_total + applied_here + amount > installment_amount:
        raise HTTPException(422, "The payment exceeds the remaining amount of this installment after applied supplier advances")
    invoice_active_total += _advance_applied_total(
        db, company_id, invoice_id=invoice.id)
    if invoice_active_total + amount > invoice_total:
        raise HTTPException(422, "The payment would exceed the remaining supplier invoice payable")

    payment = AccountsInstallmentPayment(
        id=str(uuid4()),
        company_id=company_id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        amount=amount,
        currency=str(invoice.currency).strip().upper(),
        payment_date=payload.payment_date,
        external_payment_reference=reference,
        memo=payload.memo.strip() if payload.memo and payload.memo.strip() else None,
        status="recorded_external",
        recorded_by=user.id,
    )
    db.add(payment)
    try:
        db.commit()
        db.refresh(payment)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == invoice_id,
            AccountsInstallmentPayment.external_payment_reference == reference,
        ))
        if existing is not None:
            same_request = (
                existing.installment_id == installment_id
                and Decimal(str(existing.amount)).quantize(Decimal("0.0001")) == amount
                and existing.payment_date == payload.payment_date
                and existing.currency == str(invoice.currency).strip().upper()
                and (existing.memo or None) == (payload.memo.strip() if payload.memo and payload.memo.strip() else None)
            )
            if same_request:
                journal = db.scalar(select(JournalEntry).where(
                    JournalEntry.id == existing.journal_entry_id,
                    JournalEntry.company_id == company_id,
                )) if existing.journal_entry_id else None
                return _supplier_payment_out(existing, journal)
            raise HTTPException(409, "This external payment reference already exists on the invoice with different payment details")
        raise HTTPException(409, "The supplier payment could not be recorded; refresh and reconcile the installment")
    return _supplier_payment_out(payment)


@router.post("/{invoice_id}/installments/{installment_id}/record-payment")
def record_installment_payment(company_id: str, invoice_id: str, installment_id: str, payload: PaymentRecord, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _member(db, company_id, user, MANAGER_ROLES)
    invoice_probe = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ))
    if invoice_probe is None:
        raise HTTPException(404, "Invoice not found")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice_id,
        JournalEntry.status == "posted",
    ).with_for_update())
    if invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal before recording an installment payment")
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ).with_for_update())
    if invoice is None or invoice.status != "approved":
        raise HTTPException(409, "Only approved invoices can have payments recorded")
    row = db.scalar(select(AccountsInstallment).where(
        AccountsInstallment.id == installment_id,
        AccountsInstallment.invoice_id == invoice_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Installment not found")
    _reject_payment_if_cheque_reserved(db, company_id, row.id)
    partial_payment_exists = db.scalar(select(AccountsInstallmentPayment.id).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.installment_id == row.id,
    ).limit(1))
    if partial_payment_exists or row.status == "partially_paid" or row.external_payment_reference or row.paid_at is not None:
        raise HTTPException(409, "This installment already has a partial or legacy payment record; reconcile it before recording another payment")
    if row.status in ("paid", "payment_pending_ledger"):
        raise HTTPException(409, "This installment already has an external payment recorded or awaiting ledger posting")
    # Serialize recording an external payment with reversal of the supplier
    # invoice journal. A payment must never be recorded against an unposted or
    # already reversed AP liability.
    invoice_reversal = db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == invoice_journal.id,
        JournalEntry.status.in_(("draft", "posted")),
    ))
    if invoice_reversal:
        raise HTTPException(409, "The supplier invoice journal has been reversed; payment cannot be recorded")
    row.status = "payment_pending_ledger"
    row.external_payment_reference = payload.external_payment_reference.strip()
    row.paid_at = datetime.now(timezone.utc)
    row.recorded_by = user.id
    db.commit()
    db.refresh(row)
    return _installment_out(row, db)


@router.post("/{invoice_id}/installments/{installment_id}/prepare-ledger-payment", status_code=201)
def prepare_installment_ledger_payment(
    company_id: str,
    invoice_id: str,
    installment_id: str,
    payload: InstallmentLedgerPosting,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Prepare a draft payment journal for an externally paid installment awaiting ledger posting."""
    _member(db, company_id, user, MANAGER_ROLES)
    # Keep the same lock order as invoice reversal and payment recording:
    # posted supplier-invoice journal -> invoice -> installment. Locking the
    # invoice first here can deadlock with reversal, or let a payment journal
    # race past reversal's source-payment checks.
    invoice_probe = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id,
    ))
    if invoice_probe is None:
        raise HTTPException(404, "Invoice not found")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice_id,
        JournalEntry.status == "posted",
    ).with_for_update())
    if invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal before preparing its payment journal")
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id,
    ).with_for_update())
    if invoice is None or invoice.status != "approved":
        raise HTTPException(409, "Only approved invoices can have payment journals")
    installment = db.scalar(select(AccountsInstallment).where(
        AccountsInstallment.id == installment_id,
        AccountsInstallment.invoice_id == invoice.id,
    ).with_for_update())
    if installment is None:
        raise HTTPException(404, "Installment not found")
    partial_payment_exists = db.scalar(select(AccountsInstallmentPayment.id).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.installment_id == installment.id,
    ).limit(1))
    if partial_payment_exists:
        raise HTTPException(409, "Prepare each partial supplier payment using its individual payment record")
    if installment.status not in ("payment_pending_ledger", "paid"):
        raise HTTPException(409, "Record the installment payment before preparing its ledger journal")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice.id,
        JournalEntry.status == "posted",
    ))
    if invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal before preparing its payment journal")
    invoice_reversal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == invoice_journal.id,
        JournalEntry.status.in_(("draft", "posted")),
    ))
    if invoice_reversal:
        raise HTTPException(409, "The supplier invoice journal has been reversed; review the invoice before preparing payment")

    existing_entries = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_payment",
        JournalEntry.reference_id == installment.id,
    ).order_by(JournalEntry.created_at, JournalEntry.id)).all()
    for existing in existing_entries:
        reversal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == existing.id,
        ))
        if reversal is not None:
            if reversal.status != "posted":
                raise HTTPException(409, "Complete posting the existing payment reversal before preparing a replacement journal")
            # A fully reversed journal no longer blocks a corrected replacement.
            continue
        if existing.status == "draft" and installment.status == "paid":
            installment.status = "payment_pending_ledger"
            db.commit()
            db.refresh(installment)
        elif existing.status == "posted" and installment.status == "payment_pending_ledger":
            installment.status = "paid"
            db.commit()
            db.refresh(installment)
        return {"id": existing.id, "entry_number": existing.entry_number,
                "status": existing.status, "message": "A ledger journal already exists for this payment"}

    # Normalize legacy rows that were marked paid before their GL journal existed.
    if installment.status == "paid":
        installment.status = "payment_pending_ledger"
        db.flush()

    company = db.get(Company, company_id)
    if company is None or not re.fullmatch(r"[A-Z]{3}", str(company.currency or "").strip().upper()):
        raise HTTPException(409, "Set a valid three-letter company base currency before preparing the supplier invoice journal")
    base_currency = str(company.currency).strip().upper()
    currency = str(invoice.currency).strip().upper()
    rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
    if currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must be 1 when payment currency equals company base currency")
    invoice_rate = Decimal(str(invoice_journal.exchange_rate)).quantize(Decimal("0.00000001"))

    account_ids = [payload.payable_account_id, payload.cash_account_id]
    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id.in_(account_ids),
        LedgerAccount.is_active.is_(True),
    )).all()
    account_map = {account.id: account for account in accounts}
    if len(account_map) != 2:
        raise HTTPException(422, "One or more selected payment accounts are inactive or outside this company")
    payable = account_map[payload.payable_account_id]
    cash = account_map[payload.cash_account_id]
    if (payable.system_key != "accounts_payable" or payable.account_type != "liability"
            or payable.normal_balance != "credit"):
        raise HTTPException(422, "Select the configured Accounts Payable control account")
    if (cash.system_key not in ("cash", "bank") or cash.account_type != "asset"
            or cash.normal_balance != "debit"):
        raise HTTPException(422, "Select a configured cash or bank asset account")
    if cash.system_key == "bank":
        # A bank GL account used for a foreign-currency supplier payment must
        # map to an active bank subledger account in that same transaction currency.
        # Otherwise the payment journal would change a currency balance that the
        # bank statement/reconciliation workflow cannot represent correctly.
        bank_accounts = db.scalars(select(BankAccount).where(
            BankAccount.company_id == company_id,
            BankAccount.ledger_account_id == cash.id,
            BankAccount.status == "active",
        )).all()
        if not bank_accounts:
            raise HTTPException(
                409,
                "Link the selected bank GL account to an active Bank Account before using it for supplier payments",
            )
        if not any(str(account.currency).strip().upper() == currency for account in bank_accounts):
            raise HTTPException(
                422,
                "The selected bank GL account has no active bank account in the supplier payment currency",
            )

    paid_date = installment.paid_at.date() if isinstance(installment.paid_at, datetime) else date.today()
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= paid_date <= period.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the payment date")

    amount = Decimal(str(installment.amount)).quantize(Decimal("0.0001"))
    base_amount = _ap_base_currency_amount(amount, rate)
    if base_amount <= 0:
        raise HTTPException(422, "Payment is too small to represent in company base currency")
    entry_id = str(uuid4())
    entry_number = f"JE-{paid_date:%Y%m%d}-{entry_id[:8].upper()}"
    request_hash = sha256(
        f"payment:{installment.id}:{period.id}:{payload.payable_account_id}:{payload.cash_account_id}:{rate}".encode()
    ).hexdigest()
    journal = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=entry_number, entry_date=paid_date,
        description=f"Supplier payment {invoice.invoice_number} · {installment.external_payment_reference or installment.id}",
        currency=currency, base_currency=base_currency, exchange_rate=rate,
        status="draft", reference_type="supplier_payment", reference_id=installment.id,
        idempotency_key=f"ap-payment:{installment.id}:{entry_id}", request_hash=request_hash,
        created_by=user.id,
    )
    db.add(journal)
    payable_base = _ap_installment_carrying_base_amount(
        db, invoice, installment, invoice_rate,
    )
    if payable_base <= 0:
        raise HTTPException(422, "Supplier payable carrying value is too small to represent in company base currency")
    fx_delta = (base_amount - payable_base).quantize(Decimal("0.0001"))
    db.add_all([
        JournalLine(
            company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=payload.payable_account_id,
            description=f"Settle supplier payable {invoice.invoice_number}",
            debit=amount, credit=Decimal("0"),
            base_debit=payable_base, base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=payload.cash_account_id,
            description=f"Payment reference {installment.external_payment_reference or ''}".strip(),
            debit=Decimal("0"), credit=amount,
            base_debit=Decimal("0"), base_credit=base_amount,
        ),
    ])
    if fx_delta > 0:
        fx_loss = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "fx_loss",
            LedgerAccount.is_active.is_(True), LedgerAccount.account_type == "expense",
            LedgerAccount.normal_balance == "debit",
        ))
        if fx_loss is None:
            raise HTTPException(409, "Configure an active FX loss expense account before settling at a different exchange rate")
        db.add(JournalLine(company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=fx_loss.id,
            description=f"Realized FX loss on supplier payment {invoice.invoice_number}",
            debit=0, credit=0, base_debit=fx_delta, base_credit=0,
            is_base_only_valuation=True))
    elif fx_delta < 0:
        fx_gain = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "fx_gain",
            LedgerAccount.is_active.is_(True), LedgerAccount.account_type == "revenue",
            LedgerAccount.normal_balance == "credit",
        ))
        if fx_gain is None:
            raise HTTPException(409, "Configure an active FX gain revenue account before settling at a different exchange rate")
        db.add(JournalLine(company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=fx_gain.id,
            description=f"Realized FX gain on supplier payment {invoice.invoice_number}",
            debit=0, credit=0, base_debit=0, base_credit=abs(fx_delta),
            is_base_only_valuation=True))
    try:
        db.commit()
        db.refresh(journal)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_payment",
            JournalEntry.reference_id == installment.id,
        ))
        if existing:
            return {"id": existing.id, "entry_number": existing.entry_number,
                    "status": existing.status, "message": "A ledger journal already exists for this payment"}
        raise HTTPException(409, "Payment journal could not be created")
    return {"id": journal.id, "entry_number": journal.entry_number,
            "status": journal.status,
            "message": "Payment journal draft created; review and post it from General Ledger"}



@router.post("/{invoice_id}/installments/{installment_id}/payments/{payment_id}/prepare-ledger-payment", status_code=201)
def prepare_partial_supplier_payment_ledger(
    company_id: str,
    invoice_id: str,
    installment_id: str,
    payment_id: str,
    payload: InstallmentLedgerPosting,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Prepare an immutable, independently referenced journal for one partial payment."""
    _member(db, company_id, user, MANAGER_ROLES)
    invoice_probe = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == invoice_id,
    ))
    if invoice_probe is None:
        raise HTTPException(404, "Invoice not found")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice_id,
        JournalEntry.status == "posted",
    ).with_for_update())
    if invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal before preparing its payment journal")
    # Use the same lock order as payment recording and invoice reversal.
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == invoice_id,
    ).with_for_update())
    if invoice is None or invoice.status != "approved":
        raise HTTPException(409, "Only approved supplier invoices can have payment journals")
    installment = db.scalar(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
        AccountsInstallment.id == installment_id,
    ).with_for_update())
    if installment is None:
        raise HTTPException(404, "Installment not found")
    payment = db.scalar(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.invoice_id == invoice.id,
        AccountsInstallmentPayment.installment_id == installment.id,
        AccountsInstallmentPayment.id == payment_id,
    ).with_for_update())
    if payment is None:
        raise HTTPException(404, "Supplier payment not found")
    if payment.status == "reversed":
        raise HTTPException(409, "This supplier payment was reversed; record a new payment for any correction")
    if payment.currency != invoice.currency:
        raise HTTPException(409, "The supplier payment currency no longer matches its invoice")

    invoice_reversal = db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == invoice_journal.id,
        JournalEntry.status.in_(("draft", "posted")),
    ))
    if invoice_reversal:
        raise HTTPException(409, "The supplier invoice journal has been reversed")

    existing_entries = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_payment",
        JournalEntry.reference_id == payment.id,
    ).order_by(JournalEntry.created_at, JournalEntry.id)).all()
    active_existing = []
    for existing in existing_entries:
        reversal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == existing.id,
        ))
        if reversal is not None:
            if reversal.status != "posted":
                raise HTTPException(409, "Complete posting the existing payment reversal before preparing a replacement")
            continue
        active_existing.append(existing)
    if len(active_existing) > 1:
        raise HTTPException(409, "Multiple active journals reference this supplier payment; reconcile its audit trail")
    if active_existing:
        existing = active_existing[0]
        retry_rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
        expected_request_hash = sha256(
            f"payment:{payment.id}:{payload.period_id}:{payload.payable_account_id}:{payload.cash_account_id}:{retry_rate}:{Decimal(str(payment.amount)).quantize(Decimal('0.0001'))}".encode()
        ).hexdigest()
        if (payment.journal_entry_id != existing.id or existing.idempotency_key != f"ap-payment:{payment.id}"
                or existing.request_hash != expected_request_hash or existing.period_id != payload.period_id
                or existing.currency != payment.currency or existing.entry_date != payment.payment_date
                or existing.exchange_rate is None or payment.exchange_rate is None
                or Decimal(str(existing.exchange_rate)) != retry_rate
                or Decimal(str(existing.exchange_rate)) != Decimal(str(payment.exchange_rate))
                or existing.base_currency != invoice_journal.base_currency
                or payment.carrying_base_amount is None or payment.cash_account_id != payload.cash_account_id
                or (payload.bank_account_id and payment.bank_account_id != payload.bank_account_id)):
            raise HTTPException(409, "The existing supplier payment journal does not match its immutable payment record")
        expected_status = "posted" if existing.status == "posted" else "draft_journal" if existing.status == "draft" else None
        if expected_status is None or payment.status != expected_status:
            raise HTTPException(409, "The supplier payment and existing journal have inconsistent lifecycle states")
        existing_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id, JournalLine.entry_id == existing.id,
        )).all()
        normal_lines = [line for line in existing_lines if not line.is_base_only_valuation]
        base_only_lines = [line for line in existing_lines if line.is_base_only_valuation]
        account_ids = [line.account_id for line in normal_lines + base_only_lines]
        existing_accounts = db.scalars(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.id.in_(account_ids),
        )).all()
        existing_account_map = {account.id: account for account in existing_accounts}
        amount = Decimal(str(payment.amount)).quantize(Decimal("0.0001"))
        carrying = Decimal(str(payment.carrying_base_amount)).quantize(Decimal("0.0001"))
        cash_base = (amount * Decimal(str(existing.exchange_rate))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        ap_lines = [line for line in normal_lines if existing_account_map.get(line.account_id) is not None and existing_account_map[line.account_id].system_key == "accounts_payable"]
        cash_lines = [line for line in normal_lines if line.account_id == payment.cash_account_id]
        delta = cash_base - carrying
        ap_account = existing_account_map.get(ap_lines[0].account_id) if len(ap_lines) == 1 else None
        fx_key = "fx_loss" if delta > 0 else "fx_gain"
        fx_account = existing_account_map.get(base_only_lines[0].account_id) if len(base_only_lines) == 1 else None
        if (len(normal_lines) != 2 or len(ap_lines) != 1 or len(cash_lines) != 1
                or ap_account is None or ap_account.id != payload.payable_account_id
                or ap_account.account_type != "liability" or ap_account.normal_balance != "credit"
                or cash_lines[0].account_id != payload.cash_account_id
                or Decimal(str(ap_lines[0].debit)) != amount or Decimal(str(ap_lines[0].credit)) != 0
                or Decimal(str(ap_lines[0].base_debit)) != carrying
                or Decimal(str(cash_lines[0].credit)) != amount or Decimal(str(cash_lines[0].debit)) != 0
                or Decimal(str(cash_lines[0].base_credit)) != cash_base
                or (delta == 0 and base_only_lines)
                or (delta != 0 and (
                    len(base_only_lines) != 1 or fx_account is None or fx_account.system_key != fx_key
                    or Decimal(str(base_only_lines[0].debit)) != 0 or Decimal(str(base_only_lines[0].credit)) != 0
                    or (delta > 0 and (fx_account.account_type != "expense" or fx_account.normal_balance != "debit"))
                    or (delta < 0 and (fx_account.account_type != "revenue" or fx_account.normal_balance != "credit"))
                ))
                or (delta > 0 and (Decimal(str(base_only_lines[0].base_debit)) != delta or Decimal(str(base_only_lines[0].base_credit)) != 0))
                or (delta < 0 and (Decimal(str(base_only_lines[0].base_credit)) != abs(delta) or Decimal(str(base_only_lines[0].base_debit)) != 0))):
            raise HTTPException(409, "The existing supplier payment journal lines do not match the recorded amount and FX allocation")
        cash_account = existing_account_map.get(payment.cash_account_id)
        bank_account = db.scalar(select(BankAccount).where(BankAccount.id == payment.bank_account_id, BankAccount.company_id == company_id)) if payment.bank_account_id else None
        if (cash_account is None or cash_account.system_key not in ("cash", "bank")
                or cash_account.account_type != "asset" or cash_account.normal_balance != "debit"
                or (cash_account.system_key == "bank" and (bank_account is None or bank_account.company_id != company_id or bank_account.ledger_account_id != cash_account.id or bank_account.currency != payment.currency or bank_account.status != "active"))
                or (cash_account.system_key == "cash" and payment.bank_account_id is not None)):
            raise HTTPException(409, "The existing supplier payment journal has an invalid cash or bank subledger link")
        return {"id": existing.id, "entry_number": existing.entry_number,
                "status": existing.status, "message": "A matching ledger journal already exists for this supplier payment"}
    if payment.journal_entry_id is not None:
        raise HTTPException(409, "The supplier payment has a journal link that cannot be found")
    if payment.status != "recorded_external":
        raise HTTPException(409, "Only externally recorded payments without a journal can be prepared")

    company = db.get(Company, company_id)
    if company is None or not re.fullmatch(r"[A-Z]{3}", str(company.currency or "").strip().upper()):
        raise HTTPException(409, "Set a valid three-letter company base currency before preparing supplier payments")
    base_currency = str(company.currency).strip().upper()
    currency = str(invoice.currency).strip().upper()
    rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
    if currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must be 1 when payment currency equals company base currency")
    invoice_rate = Decimal(str(invoice_journal.exchange_rate)).quantize(Decimal("0.00000001"))

    account_ids = [payload.payable_account_id, payload.cash_account_id]
    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id.in_(account_ids),
        LedgerAccount.is_active.is_(True),
    )).all()
    account_map = {account.id: account for account in accounts}
    if len(account_map) != 2:
        raise HTTPException(422, "One or more selected payment accounts are inactive or outside this company")
    payable = account_map[payload.payable_account_id]
    cash = account_map[payload.cash_account_id]
    if (payable.system_key != "accounts_payable" or payable.account_type != "liability"
            or payable.normal_balance != "credit"):
        raise HTTPException(422, "Select the configured Accounts Payable control account")
    if (cash.system_key not in ("cash", "bank") or cash.account_type != "asset"
            or cash.normal_balance != "debit"):
        raise HTTPException(422, "Select a configured cash or bank asset account")
    selected_bank_account = None
    if cash.system_key == "bank":
        bank_accounts = db.scalars(select(BankAccount).where(
            BankAccount.company_id == company_id,
            BankAccount.ledger_account_id == cash.id,
            BankAccount.status == "active",
        ).order_by(BankAccount.id)).all()
        eligible_bank_accounts = [
            account for account in bank_accounts
            if str(account.currency).strip().upper() == currency
        ]
        if not eligible_bank_accounts:
            raise HTTPException(422, "The selected bank GL account has no active bank account in the supplier payment currency")
        if payload.bank_account_id:
            selected_bank_account = next(
                (account for account in eligible_bank_accounts if account.id == payload.bank_account_id),
                None,
            )
            if selected_bank_account is None:
                raise HTTPException(422, "Select an active bank subledger account linked to the chosen bank GL account and payment currency")
        elif len(eligible_bank_accounts) == 1:
            selected_bank_account = eligible_bank_accounts[0]
        else:
            raise HTTPException(409, "More than one bank subledger account matches this GL account and currency; select the exact bank account")
    elif payload.bank_account_id:
        raise HTTPException(422, "A bank subledger account can only be selected with a bank GL account")

    paid_date = payment.payment_date
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= paid_date <= period.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the payment date")

    amount = Decimal(str(payment.amount)).quantize(Decimal("0.0001"))
    base_amount = _ap_base_currency_amount(amount, rate)
    if base_amount <= 0:
        raise HTTPException(422, "Payment is too small to represent in company base currency")
    payable_base = _installment_payment_carrying_base_amount(
        db, invoice, installment, payment, invoice_rate,
    )
    if payable_base <= 0:
        raise HTTPException(422, "Supplier payable carrying value is too small to represent in company base currency")
    entry_id = str(uuid4())
    entry_number = f"JE-{paid_date:%Y%m%d}-{entry_id[:8].upper()}"
    request_hash = sha256(
        f"payment:{payment.id}:{period.id}:{payload.payable_account_id}:{payload.cash_account_id}:{rate}:{amount}".encode()
    ).hexdigest()
    journal = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=entry_number, entry_date=paid_date,
        description=f"Supplier payment {invoice.invoice_number} · {payment.external_payment_reference}",
        currency=currency, base_currency=base_currency, exchange_rate=rate,
        status="draft", reference_type="supplier_payment", reference_id=payment.id,
        idempotency_key=f"ap-payment:{payment.id}", request_hash=request_hash,
        created_by=user.id,
    )
    db.add(journal)
    fx_delta = (base_amount - payable_base).quantize(Decimal("0.0001"))
    db.add_all([
        JournalLine(
            company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=payload.payable_account_id,
            description=f"Settle supplier payable {invoice.invoice_number}",
            debit=amount, credit=Decimal("0"), base_debit=payable_base, base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=payload.cash_account_id,
            description=f"Payment reference {payment.external_payment_reference}",
            debit=Decimal("0"), credit=amount, base_debit=Decimal("0"), base_credit=base_amount,
        ),
    ])
    if fx_delta > 0:
        fx_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "fx_loss",
            LedgerAccount.is_active.is_(True), LedgerAccount.account_type == "expense",
            LedgerAccount.normal_balance == "debit",
        ))
        if fx_account is None:
            raise HTTPException(409, "Configure an active FX loss expense account before settling at a different exchange rate")
        db.add(JournalLine(company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=fx_account.id,
            description=f"Realized FX loss on supplier payment {invoice.invoice_number}",
            debit=0, credit=0, base_debit=fx_delta, base_credit=0, is_base_only_valuation=True))
    elif fx_delta < 0:
        fx_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "fx_gain",
            LedgerAccount.is_active.is_(True), LedgerAccount.account_type == "revenue",
            LedgerAccount.normal_balance == "credit",
        ))
        if fx_account is None:
            raise HTTPException(409, "Configure an active FX gain revenue account before settling at a different exchange rate")
        db.add(JournalLine(company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=fx_account.id,
            description=f"Realized FX gain on supplier payment {invoice.invoice_number}",
            debit=0, credit=0, base_debit=0, base_credit=abs(fx_delta), is_base_only_valuation=True))

    payment.journal_entry_id = entry_id
    payment.exchange_rate = rate
    payment.cash_account_id = cash.id
    payment.bank_account_id = selected_bank_account.id if selected_bank_account is not None else None
    payment.carrying_base_amount = payable_base
    payment.status = "draft_journal"
    try:
        db.commit()
        db.refresh(journal)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The payment journal may have been created by a concurrent request; refresh and retry so its source and lines can be reconciled")
    return {"id": journal.id, "entry_number": journal.entry_number,
            "status": journal.status,
            "message": "Partial supplier payment journal draft created; review and post it from General Ledger"}


@router.get("/{invoice_id}/file")
def download_invoice(company_id: str, invoice_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _member(db, company_id, user)
    row = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ))
    if row is None:
        raise HTTPException(404, "Invoice not found")
    return StreamingResponse(BytesIO(row.file_data), media_type=row.content_type,
        headers={"Content-Disposition": _attachment_content_disposition(row.original_filename)})


def _po_eligible_amounts(db: Session, row: AccountsInvoice) -> dict:
    """PO-eligible ceiling for cumulative supplier billing.

    The PO header total already reflects line/header discounts, tax
    and every approved amendment (amendments recompute it), so it is
    the eligible amount. Partial invoices accumulate against it.
    """
    if row.purchase_order_id:
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == row.purchase_order_id,
            PurchaseOrder.company_id == row.company_id))
        po_filter = AccountsInvoice.purchase_order_id == row.purchase_order_id
    elif row.manual_purchase_order_id:
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == row.manual_purchase_order_id,
            ManualPurchaseOrder.company_id == row.company_id))
        po_filter = (
            AccountsInvoice.manual_purchase_order_id
            == row.manual_purchase_order_id)
    else:
        return {"eligible_amount": None, "cumulative_amount": None,
                "excess_amount": Decimal("0")}
    cumulative = Decimal(str(db.scalar(
        select(func.coalesce(func.sum(AccountsInvoice.total_amount), 0))
        .where(AccountsInvoice.company_id == row.company_id, po_filter,
               AccountsInvoice.status.notin_(("rejected", "reversed"))))
        or 0)).quantize(Decimal("0.0001"))
    eligible = (Decimal(str(po.total_amount)).quantize(Decimal("0.0001"))
                if po is not None else None)
    excess = (max(Decimal("0"), cumulative - eligible)
              if eligible is not None else Decimal("0"))
    return {"eligible_amount": eligible, "cumulative_amount": cumulative,
            "excess_amount": excess}


def _review(company_id: str, invoice_id: str, payload: InvoiceReview, db: Session, user: User, decision: str):
    member = _member(db, company_id, user, APPROVER_ROLES)
    row = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id, AccountsInvoice.company_id == company_id
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Invoice not found")
    if row.status != "pending_review":
        raise HTTPException(409, "Only pending invoices can be reviewed")
    _enforce_maker_checker(
        db, company_id, user,
        (row.uploaded_by, row.submitted_for_approval_by),
        APPROVER_ROLES, "approve or reject")
    if decision == "approved":
        _refresh_match(db, row)
        amounts = _po_eligible_amounts(db, row)
        over_eligible = (
            amounts["excess_amount"] > 0
            or row.match_status == "awaiting_receipt")
        if row.match_status not in ("matched", "po_only", "price_variance") \
                or amounts["excess_amount"] > 0:
            # Above the PO-eligible amount (or ahead of receipts) the
            # invoice can only be approved as a recorded exception by
            # finance_manager / general_manager. Other match failures
            # (currency, arithmetic, wrong PO) are never exceptionable.
            if not payload.over_po_exception:
                if amounts["excess_amount"] > 0:
                    raise HTTPException(
                        409,
                        "Cumulative supplier invoices "
                        f"({amounts['cumulative_amount']}) exceed the "
                        f"PO-eligible amount ({amounts['eligible_amount']}); "
                        "a finance_manager or general_manager may approve "
                        "with over_po_exception and a recorded reason")
                raise HTTPException(409, "Resolve purchase order matching exceptions and wait for GRN before approval")
            if member.role not in OVER_PO_EXCEPTION_ROLES:
                raise HTTPException(
                    403, "Only finance_manager or general_manager may "
                         "approve an over-PO exception")
            if not (payload.exception_reason
                    and payload.exception_reason.strip()):
                raise HTTPException(
                    422, "An exception reason is required to approve "
                         "above the PO-eligible amount")
            if not over_eligible or row.match_status not in (
                    "exception", "awaiting_receipt"):
                raise HTTPException(
                    409, "This matching failure cannot be approved as "
                         "an over-PO exception")
            row.over_po_exception_approved_by = user.id
            row.over_po_exception_approved_at = datetime.now(timezone.utc)
            row.over_po_exception_reason = payload.exception_reason.strip()
            row.over_po_eligible_amount = amounts["eligible_amount"]
            row.over_po_cumulative_amount = amounts["cumulative_amount"]
    if decision == "approved" and row.match_status in ("po_only", "price_variance") and not (payload.note and payload.note.strip()):
        if row.match_status == "price_variance":
            raise HTTPException(422, "A manager review note is required to approve an invoice with a purchase-price variance")
        raise HTTPException(422, "A manager review note is required when approving an invoice without GRN matching")
    row.status = decision
    row.reviewed_by = user.id
    row.reviewed_at = datetime.now(timezone.utc)
    row.review_note = payload.note.strip() if payload.note else None
    from app.enterprise_foundation import notify_user
    notify_user(
        db, company_id=company_id,
        user_id=row.submitted_for_approval_by or row.uploaded_by,
        type=f"ap_invoice_{decision}",
        title=f"Supplier invoice {row.invoice_number} {decision}",
        entity_type="accounts_invoice", entity_id=row.id,
        dedupe_key=f"ap-{decision}:{row.id}", exclude_user_id=user.id)
    db.commit()
    db.refresh(row)
    return _out(row, db)


@router.post("/{invoice_id}/submit-for-approval")
def submit_invoice_for_approval(company_id: str, invoice_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """registered -> pending_approval (legacy status stays
    pending_review; approval_state exposes the staging)."""
    _member(db, company_id, user, CLERK_ROLES)
    row = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Invoice not found")
    if row.status != "pending_review":
        raise HTTPException(
            409, "Only a registered (pending review) invoice can be "
                 "submitted for approval")
    if row.submitted_for_approval_at is None:
        row.submitted_for_approval_by = user.id
        row.submitted_for_approval_at = datetime.now(timezone.utc)
        _refresh_match(db, row)
        from app.enterprise_foundation import notify_roles
        notify_roles(
            db, company_id=company_id, roles=APPROVER_ROLES,
            type="ap_invoice_approval",
            title=f"Supplier invoice {row.invoice_number} needs approval",
            entity_type="accounts_invoice", entity_id=row.id,
            dedupe_key=f"ap-submit:{row.id}", exclude_user_id=user.id)
        db.commit()
        db.refresh(row)
    return _out(row, db)


@router.post("/{invoice_id}/approve")
def approve_invoice(company_id: str, invoice_id: str, payload: InvoiceReview, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _review(company_id, invoice_id, payload, db, user, "approved")


@router.post("/{invoice_id}/reject")
def reject_invoice(company_id: str, invoice_id: str, payload: InvoiceReview, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _review(company_id, invoice_id, payload, db, user, "rejected")


@router.post("/{invoice_id}/prepare-ledger-posting", status_code=201)
def prepare_invoice_ledger_posting(
    company_id: str,
    invoice_id: str,
    payload: InvoiceLedgerPosting,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Prepare an auditable draft journal for an approved supplier invoice.

    A manager allocates invoice net value to expense/asset accounts. Tax and
    payable control accounts are explicit. Posting remains a separate action.
    """
    _member(db, company_id, user, MANAGER_ROLES)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.id == invoice_id,
        AccountsInvoice.company_id == company_id,
    ).with_for_update())
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    if invoice.status != "approved":
        raise HTTPException(409, "Only approved supplier invoices can be prepared for ledger posting")

    # Serialize GRNI quantity consumption for all invoices linked to the same PO.
    if invoice.purchase_order_id:
        locked_po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == invoice.purchase_order_id,
            PurchaseOrder.company_id == company_id,
        ).with_for_update())
    else:
        locked_po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == invoice.manual_purchase_order_id,
            ManualPurchaseOrder.company_id == company_id,
        ).with_for_update())
    if locked_po is None:
        raise HTTPException(409, "The linked purchase order is no longer available in this company")

    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice.id,
    ))
    if existing:
        return {"id": existing.id, "entry_number": existing.entry_number,
                "status": existing.status, "message": "A ledger journal already exists for this invoice"}

    company = db.get(Company, company_id)
    if company is None or not re.fullmatch(r"[A-Z]{3}", str(company.currency or "").strip().upper()):
        raise HTTPException(409, "Set a valid three-letter company base currency before preparing the supplier payment journal")
    base_currency = str(company.currency).strip().upper()
    currency = str(invoice.currency).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(409, "Supplier invoice currency is invalid")
    rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
    if currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must be 1 when invoice currency equals company base currency")

    entry_date = invoice.invoice_date.date() if isinstance(invoice.invoice_date, datetime) else invoice.invoice_date
    entry_date = entry_date or date.today()
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= entry_date <= period.end_date):
        raise HTTPException(409, "Create or select an open fiscal period containing the invoice date")

    invoice_lines = db.scalars(select(AccountsInvoiceLine).where(
        AccountsInvoiceLine.company_id == company_id,
        AccountsInvoiceLine.invoice_id == invoice.id,
    ).order_by(AccountsInvoiceLine.id)).all()
    invoice_lines_by_id = {line.id: line for line in invoice_lines}

    inventory_line_costs = {}
    if not invoice_lines:
        if invoice.purchase_order_id:
            receipt_count = db.scalar(select(func.count(InventoryReceiptLine.id)).join(
                InventoryReceipt, InventoryReceipt.id == InventoryReceiptLine.receipt_id
            ).where(
                InventoryReceipt.company_id == company_id,
                InventoryReceipt.purchase_order_id == invoice.purchase_order_id,
                InventoryReceipt.status == "posted",
            )) or 0
        else:
            receipt_count = db.scalar(select(func.count(ManualInventoryReceiptLine.id)).join(
                ManualInventoryReceipt, ManualInventoryReceipt.id == ManualInventoryReceiptLine.receipt_id
            ).where(
                ManualInventoryReceipt.company_id == company_id,
                ManualInventoryReceipt.purchase_order_id == invoice.manual_purchase_order_id,
                ManualInventoryReceipt.status == "posted",
            )) or 0
        if receipt_count:
            raise HTTPException(
                409,
                "This invoice has received inventory but no line details. Add invoice lines so NOVA can clear GRNI without double-counting inventory.",
            )

    for invoice_line in invoice_lines:
        po_line_id = invoice_line.purchase_order_item_id or invoice_line.manual_purchase_order_item_id
        if not po_line_id:
            continue
        receipt_cost = _inventory_receipt_cost_for_po_line(
            db, company_id, po_line_id, manual=bool(invoice.manual_purchase_order_id)
        )
        if receipt_cost is None:
            continue

        prior_settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
            InventoryInvoiceCostSettlement.company_id == company_id,
            InventoryInvoiceCostSettlement.po_line_id == po_line_id,
            InventoryInvoiceCostSettlement.is_reversed.is_(False),
        ).order_by(InventoryInvoiceCostSettlement.created_at, InventoryInvoiceCostSettlement.id)).all()
        allocated_by_receipt = {}
        for prior in prior_settlements:
            if not prior.receipt_cost_allocations:
                raise HTTPException(
                    409,
                    "A previous invoice cleared this PO line without receipt-level allocation details. Reconcile that legacy GRNI settlement before preparing another invoice.",
                )
            for allocation in prior.receipt_cost_allocations:
                receipt_id = allocation["cost_transaction_id"]
                entry = allocated_by_receipt.setdefault(
                    receipt_id, {"quantity": Decimal("0"), "amount": Decimal("0")}
                )
                entry["quantity"] += Decimal(str(allocation["quantity"]))
                entry["amount"] += Decimal(str(allocation["amount_base"]))

        line_quantity = Decimal(str(invoice_line.quantity))
        remaining_to_allocate = line_quantity
        receipt_allocations = []
        grni_base = Decimal("0")
        available_quantity = Decimal("0")
        for receipt_tx in receipt_cost["transactions"]:
            prior = allocated_by_receipt.get(
                receipt_tx["id"], {"quantity": Decimal("0"), "amount": Decimal("0")}
            )
            remaining_qty = receipt_tx["quantity"] - prior["quantity"]
            remaining_cost = receipt_tx["total_cost"] - prior["amount"]
            if remaining_qty < 0 or remaining_cost < 0:
                raise HTTPException(409, "Previously settled GRNI quantity or value exceeds its original receipt cost")
            available_quantity += remaining_qty
            if remaining_to_allocate <= 0 or remaining_qty <= 0:
                continue
            take = min(remaining_to_allocate, remaining_qty)
            amount = (
                remaining_cost
                if take == remaining_qty
                else (remaining_cost * take / remaining_qty).quantize(Decimal("0.0001"))
            )
            receipt_allocations.append({
                "cost_transaction_id": receipt_tx["id"],
                "quantity": str(take),
                "amount_base": str(amount),
            })
            grni_base += amount
            remaining_to_allocate -= take
        if remaining_to_allocate > 0:
            raise HTTPException(
                409,
                f"Received inventory for invoice line '{invoice_line.description}' has already been fully or partly cleared by another supplier invoice.",
            )
        invoice_base = (Decimal(str(invoice_line.line_subtotal)) * rate).quantize(Decimal("0.0001"))
        inventory_line_costs[invoice_line.id] = {
            **receipt_cost,
            "po_line_id": po_line_id,
            "quantity": line_quantity,
            "receipt_cost_allocations": receipt_allocations,
            "grni_base": grni_base.quantize(Decimal("0.0001")),
            "invoice_base": invoice_base,
            "variance_base": invoice_base - grni_base.quantize(Decimal("0.0001")),
        }

    allocation_total = sum((item.amount for item in payload.allocations), Decimal("0"))
    invoice_subtotal = Decimal(str(invoice.subtotal)).quantize(Decimal("0.0001"))
    invoice_tax = Decimal(str(invoice.tax_amount)).quantize(Decimal("0.0001"))
    invoice_total = Decimal(str(invoice.total_amount)).quantize(Decimal("0.0001"))
    if allocation_total != invoice_subtotal:
        raise HTTPException(422, "Debit allocations must add up exactly to the invoice subtotal")
    withholding_total = sum(
        (Decimal(str(line.withholding_amount or 0)) for line in invoice_lines), Decimal("0")
    ).quantize(Decimal("0.0001"))
    reverse_charge_total = sum(
        (Decimal(str(line.tax_amount or 0)) for line in invoice_lines if line.tax_treatment == "reverse_charge"), Decimal("0")
    ).quantize(Decimal("0.0001"))
    # Withholding reduces cash payable; reverse-charge VAT is self-assessed
    # and does not change what the supplier is owed.
    if invoice_subtotal + invoice_tax - withholding_total != invoice_total:
        raise HTTPException(422, "Invoice total must exclude withholding from supplier payable while retaining reverse-charge tax outside the supplier payable")

    coded_tax_lines = [line for line in invoice_lines if line.tax_code_id]
    if coded_tax_lines and len(coded_tax_lines) != len(invoice_lines):
        raise HTTPException(409, "Invoice contains mixed manual and configured tax lines")
    if coded_tax_lines and payload.tax_account_id:
        raise HTTPException(422, "Tax-coded invoices use their snapshotted input-tax accounts; do not select a manual tax account")
    recoverable_tax_total = sum((Decimal(str(line.recoverable_tax_amount)) for line in coded_tax_lines), Decimal("0"))
    nonrecoverable_tax_total = sum((Decimal(str(line.nonrecoverable_tax_amount)) for line in coded_tax_lines), Decimal("0"))
    snapshot_withholding_total = sum(
        (Decimal(str(line.withholding_amount or 0)) for line in coded_tax_lines), Decimal("0")
    )
    supplier_tax_snapshot_total = sum(
        (
            Decimal(str(line.recoverable_tax_amount))
            + Decimal(str(line.nonrecoverable_tax_amount))
            for line in coded_tax_lines
            if line.tax_treatment not in {"withholding", "reverse_charge"}
        ),
        Decimal("0"),
    )
    if coded_tax_lines and supplier_tax_snapshot_total != invoice_tax:
        raise HTTPException(409, "Supplier-tax snapshots do not reconcile to the supplier invoice tax header")
    if not coded_tax_lines and invoice_tax > 0 and not payload.tax_account_id:
        raise HTTPException(422, "Select the input-tax recoverable account")
    if not coded_tax_lines and invoice_tax == 0 and payload.tax_account_id:
        raise HTTPException(422, "A tax account is not needed when the invoice has no tax")
    tax_snapshot_account_ids = {
        line.tax_account_id_snapshot for line in coded_tax_lines
        if Decimal(str(line.recoverable_tax_amount)) > 0 and line.tax_account_id_snapshot
    }
    withholding_account_ids = {
        line.withholding_payable_account_id_snapshot for line in coded_tax_lines
        if Decimal(str(line.withholding_amount or 0)) > 0 and line.withholding_payable_account_id_snapshot
    }
    output_tax_account_ids = {
        line.output_tax_account_id_snapshot for line in coded_tax_lines
        if line.tax_treatment == "reverse_charge" and Decimal(str(line.tax_amount or 0)) > 0
        and line.output_tax_account_id_snapshot
    }
    if coded_tax_lines and recoverable_tax_total > 0:
        if any(Decimal(str(line.recoverable_tax_amount)) > 0 and not line.tax_account_id_snapshot for line in coded_tax_lines):
            raise HTTPException(409, "A recoverable tax line is missing its snapshotted input-tax account")
    account_ids = {payload.payable_account_id}
    if payload.tax_account_id:
        account_ids.add(payload.tax_account_id)
    account_ids.update(tax_snapshot_account_ids)
    account_ids.update(withholding_account_ids)
    account_ids.update(output_tax_account_ids)
    account_ids.update(item.account_id for item in payload.allocations)
    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id.in_(account_ids),
        LedgerAccount.is_active.is_(True),
    )).all()
    account_map = {item.id: item for item in accounts}
    if len(account_map) != len(account_ids):
        raise HTTPException(422, "One or more selected ledger accounts are inactive or outside this company")
    payable = account_map[payload.payable_account_id]
    if payable.system_key != "accounts_payable" or payable.account_type != "liability":
        raise HTTPException(422, "Select the configured Accounts Payable control account")
    if coded_tax_lines:
        for account_id in tax_snapshot_account_ids:
            if account_map[account_id].account_type != "asset":
                raise HTTPException(422, "Snapshotted recoverable input-tax accounts must be assets")
        if withholding_total > 0 and any(
            Decimal(str(line.withholding_amount or 0)) > 0
            and not line.withholding_payable_account_id_snapshot
            for line in coded_tax_lines
        ):
            raise HTTPException(409, "A withholding tax line is missing its snapshotted liability account")
        for account_id in withholding_account_ids:
            if account_map[account_id].account_type != "liability":
                raise HTTPException(422, "Snapshotted withholding accounts must be liabilities")
        if any(
            line.tax_treatment == "reverse_charge" and Decimal(str(line.tax_amount or 0)) > 0
            and not line.output_tax_account_id_snapshot
            for line in coded_tax_lines
        ):
            raise HTTPException(409, "A reverse-charge line is missing its snapshotted output-tax liability account")
        for account_id in output_tax_account_ids:
            if account_map[account_id].account_type != "liability":
                raise HTTPException(422, "Snapshotted reverse-charge output-tax accounts must be liabilities")
    elif invoice_tax > 0:
        tax_account = account_map[payload.tax_account_id]
        if tax_account.system_key != "vat_input" or tax_account.account_type != "asset":
            raise HTTPException(422, "Select the configured Input VAT recoverable account")

    prepared_allocations = []
    if invoice_lines:
        allocated_by_line = {}
        for item in payload.allocations:
            if not item.invoice_line_id:
                raise HTTPException(422, "Each allocation must identify an invoice line")
            allocated_by_line[item.invoice_line_id] = allocated_by_line.get(item.invoice_line_id, Decimal("0")) + item.amount
            account = account_map[item.account_id]
            if account.account_type not in ("asset", "expense"):
                raise HTTPException(422, "Invoice cost allocations must use asset or expense accounts")
            prepared_allocations.append((item.account_id, item.amount, item.invoice_line_id))
        expected_ids = {line.id for line in invoice_lines if Decimal(str(line.line_subtotal)) > 0}
        if set(allocated_by_line) != expected_ids:
            raise HTTPException(422, "Every invoice line must be allocated exactly once or split across allocations")
        for line in invoice_lines:
            if allocated_by_line[line.id] != Decimal(str(line.line_subtotal)):
                raise HTTPException(422, f"Allocations do not match invoice line {line.description}")
        nonrecoverable_shares = {}
        for line in coded_tax_lines:
            nonrecoverable = Decimal(str(line.nonrecoverable_tax_amount))
            if nonrecoverable <= 0:
                continue
            indices = [i for i, allocation in enumerate(prepared_allocations) if allocation[2] == line.id]
            if not indices:
                raise HTTPException(422, f"Nonrecoverable tax for {line.description} has no cost allocation")
            remaining = nonrecoverable
            total_allocated = allocated_by_line[line.id]
            for position, index in enumerate(indices):
                allocation_amount = prepared_allocations[index][1]
                share = remaining if position == len(indices) - 1 else (nonrecoverable * allocation_amount / total_allocated).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                nonrecoverable_shares[index] = share
                remaining -= share
        prepared_allocations = [
            (account_id, amount, line_id, nonrecoverable_shares.get(i, Decimal("0")))
            for i, (account_id, amount, line_id) in enumerate(prepared_allocations)
        ]
    else:
        if any(item.invoice_line_id for item in payload.allocations):
            raise HTTPException(422, "This invoice has no recorded invoice lines; use general allocations")
        for item in payload.allocations:
            account = account_map[item.account_id]
            if account.account_type not in ("asset", "expense"):
                raise HTTPException(422, "Invoice cost allocations must use asset or expense accounts")
            prepared_allocations.append((item.account_id, item.amount, None, Decimal("0")))

    entry_id = str(uuid4())
    entry_number = f"JE-{entry_date:%Y%m%d}-{entry_id[:8].upper()}"
    request_data = {
        "invoice_id": invoice.id, "period_id": period.id,
        "payable_account_id": payload.payable_account_id,
        "tax_account_id": payload.tax_account_id,
        "exchange_rate": str(rate),
        "allocations": sorted([(a, str(v), line_id, str(nonrec)) for a, v, line_id, nonrec in prepared_allocations]),
        "tax_snapshots": sorted([(line.id, line.tax_code_id, line.tax_rule_version_id, str(line.tax_amount), str(line.recoverable_tax_amount), str(line.nonrecoverable_tax_amount), line.tax_account_id_snapshot, str(line.withholding_amount or 0), line.withholding_payable_account_id_snapshot, line.output_tax_account_id_snapshot) for line in invoice_lines]),
    }
    request_hash = sha256(json.dumps(request_data, sort_keys=True).encode()).hexdigest()
    journal = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=entry_number, entry_date=entry_date,
        description=f"Supplier invoice {invoice.invoice_number}",
        currency=currency, base_currency=base_currency, exchange_rate=rate,
        status="draft", reference_type="supplier_invoice", reference_id=invoice.id,
        idempotency_key=f"ap-invoice:{invoice.id}", request_hash=request_hash,
        created_by=user.id,
    )
    db.add(journal)
    db.flush()
    grni_account = _ensure_inventory_account(db, company_id, "accruals") if inventory_line_costs else None
    variance_account = _ensure_inventory_account(db, company_id, "purchase_price_variance") if inventory_line_costs else None
    debit_lines = []
    inventory_tax_lines = [
        (line_id, settlement, invoice_lines_by_id[line_id])
        for line_id, settlement in inventory_line_costs.items()
        if Decimal(str(invoice_lines_by_id[line_id].nonrecoverable_tax_amount or 0)) > 0
    ]
    if inventory_tax_lines:
        inventory_account = _ensure_inventory_account(db, company_id, "inventory")
        for line_id, settlement, invoice_line in inventory_tax_lines:
            nonrecoverable = Decimal(str(invoice_line.nonrecoverable_tax_amount)).quantize(Decimal("0.0001"))
            nonrecoverable_base = (nonrecoverable * rate).quantize(Decimal("0.0001"))
            if nonrecoverable_base <= 0:
                raise HTTPException(422, "Nonrecoverable inventory tax is too small to capitalize in company base currency")
            capitalization = capitalize_nonrecoverable_tax(
                db, company_id=company_id, item_id=settlement["item_id"],
                invoice_id=invoice.id, invoice_line_id=line_id,
                receipt_allocations=settlement["receipt_cost_allocations"],
                amount_base=nonrecoverable_base, journal_entry_id=entry_id,
                user_id=user.id,
            )
            if isinstance(capitalization, dict) and capitalization.get("mode") == "historical_replay":
                debit_lines.extend(_historical_wac_tax_journal_lines(
                    db, company_id, line_id, capitalization["preview"],
                    nonrecoverable, rate,
                ))
            else:
                debit_lines.append({
                    "account_id": inventory_account.id,
                    "description": f"Capitalize nonrecoverable tax into inventory · {line_id}",
                    "debit": nonrecoverable,
                    "base_debit": nonrecoverable_base,
                })
    processed_inventory_lines = set()
    for account_id, amount, line_id, nonrecoverable_share in prepared_allocations:
        if line_id in inventory_line_costs:
            if line_id in processed_inventory_lines:
                continue
            processed_inventory_lines.add(line_id)
            settlement = inventory_line_costs[line_id]
            grni_base = settlement["grni_base"]
            invoice_line_amount = Decimal(str(invoice_lines_by_id[line_id].line_subtotal)).quantize(Decimal("0.0001"))
            variance_base = settlement["variance_base"]
            grni_transaction = (grni_base / rate).quantize(Decimal("0.0001"))
            if variance_base == 0:
                # Preserve exact invoice-currency balance when only base-currency
                # rounding leaves no accounting variance.
                grni_transaction = invoice_line_amount
            if grni_base > 0 and grni_transaction <= 0:
                raise HTTPException(422, "GRNI amount is below the invoice-currency precision")
            if grni_base > 0:
                debit_lines.append({
                    "account_id": grni_account.id,
                    "description": f"Clear GRNI for invoice line {line_id}",
                    "debit": grni_transaction,
                    "base_debit": grni_base,
                })
            variance_transaction = (invoice_line_amount - grni_transaction).quantize(Decimal("0.0001"))
            if variance_base != 0:
                if variance_transaction == 0 or (variance_transaction > 0) != (variance_base > 0):
                    raise HTTPException(422, "Inventory price variance cannot be represented safely at the selected currency precision")
                debit_lines.append({
                    "account_id": variance_account.id,
                    "description": f"Inventory purchase price variance for invoice line {line_id}",
                    "debit": variance_transaction if variance_transaction > 0 else Decimal("0"),
                    "credit": -variance_transaction if variance_transaction < 0 else Decimal("0"),
                    "base_debit": variance_base if variance_base > 0 else Decimal("0"),
                    "base_credit": -variance_base if variance_base < 0 else Decimal("0"),
                })
            continue
        debit = amount.quantize(Decimal("0.0001"))
        base_debit = (debit * rate).quantize(Decimal("0.0001"))
        if base_debit <= 0:
            raise HTTPException(422, "Invoice allocation is too small to represent in company base currency")
        debit_lines.append({
            "account_id": account_id,
            "description": f"Invoice cost allocation {line_id or ''}".strip(),
            "debit": debit,
            "base_debit": base_debit,
        })
        if nonrecoverable_share > 0:
            base_nonrecoverable = (nonrecoverable_share * rate).quantize(Decimal("0.0001"))
            if base_nonrecoverable <= 0:
                raise HTTPException(422, "Nonrecoverable tax allocation is too small to represent in company base currency")
            debit_lines.append({
                "account_id": account_id,
                "description": f"Nonrecoverable input tax allocation {line_id or ''}".strip(),
                "debit": nonrecoverable_share,
                "base_debit": base_nonrecoverable,
            })
    tax_amount = Decimal(str(invoice.tax_amount)).quantize(Decimal("0.0001"))
    if coded_tax_lines:
        grouped_recoverable = {}
        for line in coded_tax_lines:
            recoverable = Decimal(str(line.recoverable_tax_amount)).quantize(Decimal("0.0001"))
            if recoverable <= 0:
                continue
            account_id = line.tax_account_id_snapshot
            grouped_recoverable[account_id] = grouped_recoverable.get(account_id, Decimal("0")) + recoverable
        for account_id, recoverable in grouped_recoverable.items():
            base_tax = (recoverable * rate).quantize(Decimal("0.0001"))
            if base_tax <= 0:
                raise HTTPException(422, "Recoverable input tax is too small to represent in company base currency")
            debit_lines.append({"account_id": account_id, "description": "Recoverable input tax", "debit": recoverable, "base_debit": base_tax})
    elif tax_amount > 0:
        base_tax = (tax_amount * rate).quantize(Decimal("0.0001"))
        if base_tax <= 0:
            raise HTTPException(422, "Input tax is too small to represent in company base currency")
        debit_lines.append({"account_id": payload.tax_account_id, "description": "Recoverable input tax", "debit": tax_amount, "base_debit": base_tax})

    if withholding_total > 0:
        grouped_withholding = {}
        for line in coded_tax_lines:
            withholding = Decimal(str(line.withholding_amount or 0)).quantize(Decimal("0.0001"))
            if withholding <= 0:
                continue
            account_id = line.withholding_payable_account_id_snapshot
            grouped_withholding[account_id] = grouped_withholding.get(account_id, Decimal("0")) + withholding
        for account_id, withholding in grouped_withholding.items():
            base_withholding = (withholding * rate).quantize(Decimal("0.0001"))
            if base_withholding <= 0:
                raise HTTPException(422, "Withholding tax is too small to represent in company base currency")
            debit_lines.append({
                "account_id": account_id,
                "description": "Supplier withholding tax payable",
                "debit": Decimal("0"), "credit": withholding,
                "base_debit": Decimal("0"), "base_credit": base_withholding,
            })

    if reverse_charge_total > 0:
        grouped_reverse_charge = {}
        for line in coded_tax_lines:
            if line.tax_treatment != "reverse_charge":
                continue
            amount = Decimal(str(line.tax_amount or 0)).quantize(Decimal("0.0001"))
            if amount <= 0:
                continue
            account_id = line.output_tax_account_id_snapshot
            grouped_reverse_charge[account_id] = grouped_reverse_charge.get(account_id, Decimal("0")) + amount
        for account_id, amount in grouped_reverse_charge.items():
            base_amount = (amount * rate).quantize(Decimal("0.0001"))
            if base_amount <= 0:
                raise HTTPException(422, "Reverse-charge output tax is too small to represent in company base currency")
            debit_lines.append({
                "account_id": account_id,
                "description": "Reverse-charge output tax payable",
                "debit": Decimal("0"), "credit": amount,
                "base_debit": Decimal("0"), "base_credit": base_amount,
            })

    # Invoice total is already net of withholding and reverse-charge tax.
    # Withholding and reverse-charge output tax are credited separately below.
    net_payable = _invoice_net_payable_amount(db, invoice)
    if net_payable <= 0:
        raise HTTPException(422, "Supplier net payable must be positive")
    # Keep invoice cost/tax allocations immutable; absorb only permitted FX
    # rounding in the AP control-account base amount.
    payable_base_credit = _balance_ap_invoice_base_totals(debit_lines, net_payable, rate)
    for line in debit_lines:
        db.add(JournalLine(
            company_id=company_id, entry_id=entry_id, project_id=invoice.project_id, account_id=line["account_id"],
            description=line["description"],
            debit=line["debit"], credit=line.get("credit", Decimal("0")),
            base_debit=line["base_debit"], base_credit=line.get("base_credit", Decimal("0")),
        ))
    db.add(JournalLine(
        company_id=company_id, entry_id=entry_id, account_id=payload.payable_account_id,
        description=f"Supplier payable {invoice.invoice_number}",
        debit=Decimal("0"), credit=net_payable,
        base_debit=Decimal("0"), base_credit=payable_base_credit,
    ))
    for invoice_line_id, settlement in inventory_line_costs.items():
        source_invoice_line = invoice_lines_by_id.get(invoice_line_id)
        source_fields = _inventory_settlement_source_fields(
            invoice, source_invoice_line, settlement,
        )
        db.add(InventoryInvoiceCostSettlement(
            company_id=company_id,
            invoice_id=invoice.id,
            invoice_line_id=invoice_line_id,
            po_line_id=settlement["po_line_id"],
            **source_fields,
            item_id=settlement["item_id"],
            quantity=settlement["quantity"],
            currency=currency,
            exchange_rate=rate,
            receipt_cost_allocations=settlement["receipt_cost_allocations"],
            grni_amount_base=settlement["grni_base"],
            invoice_amount_base=settlement["invoice_base"],
            price_variance_base=settlement["variance_base"],
            journal_entry_id=entry_id,
            created_by=user.id,
        ))
    try:
        db.commit()
        db.refresh(journal)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id == invoice.id,
        ))
        if existing:
            return {"id": existing.id, "entry_number": existing.entry_number,
                    "status": existing.status, "message": "A ledger journal already exists for this invoice"}
        raise HTTPException(409, "Ledger journal could not be created for this invoice")
    return {"id": journal.id, "entry_number": journal.entry_number,
            "status": journal.status,
            "inventory_grni_lines_settled": len(inventory_line_costs),
            "inventory_price_variance_base": str(sum(
                (value["variance_base"] for value in inventory_line_costs.values()), Decimal("0")
            )),
            "message": (
                "Draft journal created; received inventory GRNI was cleared and any purchase-price variance was recorded. Review and post it from General Ledger."
                if inventory_line_costs else
                "Draft journal created; review and post it from General Ledger."
            )}


# CHEQUE REQUEST WORKFLOW
CHEQUE_CREATE_ROLES = ("company_admin", "procurement_manager", "procurement_user")
CHEQUE_READ_ROLES = ("company_admin", "company_full_viewer", "procurement_manager", "procurement_user", "accounts_manager", "accounts_clerk")
CHEQUE_APPROVE_ROLES = ("company_admin", "procurement_manager")
CHEQUE_EXECUTE_ROLES = ("company_admin", "accounts_manager", "accounts_clerk")


class ChequeRequestCreate(BaseModel):
    invoice_id: str = Field(min_length=1, max_length=36)
    installment_id: str | None = Field(default=None, max_length=36)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    reason: str = Field(min_length=5, max_length=2000)


class ChequeRequestReview(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ChequeRequestExecution(BaseModel):
    cheque_number: str = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=2000)


def _cheque_member(db: Session, company_id: str, user: User, roles):
    member = require_company_access(db, company_id, user, write=False)
    if member.role not in roles:
        raise HTTPException(403, "You do not have permission to perform this cheque request action")
    return member



def _cheque_attachment_out(db: Session, company_id: str, request_id: str):
    attachment = db.scalar(select(ChequeRequestAttachment).where(
        ChequeRequestAttachment.company_id == company_id,
        ChequeRequestAttachment.cheque_request_id == request_id,
    ))
    if attachment is None:
        return None
    return {"filename": attachment.original_filename, "content_type": attachment.content_type, "file_size": attachment.file_size}


def _cheque_out(db: Session, row: ChequeRequest):
    return {
        "id": row.id,
        "company_id": row.company_id,
        "request_number": row.request_number,
        "invoice_id": row.invoice_id,
        "installment_id": row.installment_id,
        "invoice_number": row.invoice_number_snapshot,
        "purchase_order_number": row.purchase_order_number_snapshot,
        "supplier_name": row.supplier_name_snapshot,
        "amount": row.amount,
        "currency": row.currency,
        "reason": row.reason,
        "status": row.status,
        "created_by": row.created_by,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": row.reviewed_at,
        "review_note": row.review_note,
        "executed_by": row.executed_by,
        "executed_at": row.executed_at,
        "cheque_number": row.cheque_number,
        "execution_note": row.execution_note,
        "attachment": _cheque_attachment_out(db, row.company_id, row.id),
        "created_at": row.created_at,
    }




@router.post("/cheque-requests/{request_id}/attachment", status_code=201)
async def upload_cheque_request_attachment(company_id: str, request_id: str, file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_CREATE_ROLES)
    # Serialize attachment upload with procurement review so a file cannot be
    # attached after the request has already been approved or rejected.
    row = db.scalar(select(ChequeRequest).where(
        ChequeRequest.id == request_id,
        ChequeRequest.company_id == company_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Cheque request not found")
    if row.created_by != user.id or row.status != "pending_procurement_approval":
        raise HTTPException(403, "Only the request creator can attach a file before review")
    if db.scalar(select(ChequeRequestAttachment).where(
        ChequeRequestAttachment.company_id == company_id,
        ChequeRequestAttachment.cheque_request_id == row.id,
    )) is not None:
        raise HTTPException(409, "A file is already attached to this cheque request")
    filename = _safe_attachment_filename(file.filename)
    content_type = (file.content_type or "").lower()
    if content_type not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        raise HTTPException(415, "Upload a PDF, JPG, PNG or WEBP file")
    payload = await file.read(MAX_FILE_SIZE + 1)
    if not payload or len(payload) > MAX_FILE_SIZE:
        raise HTTPException(413, "File must be between 1 byte and 10 MB")
    valid = ((content_type == "application/pdf" and payload.startswith(b"%PDF-")) or (content_type == "image/jpeg" and payload.startswith(bytes([255,216,255]))) or (content_type == "image/png" and payload.startswith(bytes([137,80,78,71,13,10,26,10]))) or (content_type == "image/webp" and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"))
    if not valid:
        raise HTTPException(415, "File content does not match its declared format")
    attachment = ChequeRequestAttachment(id=str(uuid4()), company_id=company_id, cheque_request_id=row.id, original_filename=filename, content_type=content_type, file_size=len(payload), file_data=payload, uploaded_by=user.id)
    db.add(attachment)
    db.commit()
    return {"filename": filename, "content_type": content_type, "file_size": len(payload)}


@router.get("/cheque-requests/{request_id}/attachment")
def download_cheque_request_attachment(company_id: str, request_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_READ_ROLES)
    row = db.scalar(select(ChequeRequest).where(ChequeRequest.id == request_id, ChequeRequest.company_id == company_id))
    if row is None:
        raise HTTPException(404, "Cheque request not found")
    attachment = db.scalar(select(ChequeRequestAttachment).where(
        ChequeRequestAttachment.company_id == company_id,
        ChequeRequestAttachment.cheque_request_id == row.id,
    ))
    if attachment is None:
        raise HTTPException(404, "No file is attached to this cheque request")
    return StreamingResponse(BytesIO(attachment.file_data), media_type=attachment.content_type, headers={"Content-Disposition": _attachment_content_disposition(attachment.original_filename)})


@router.get("/cheque-requests/eligible-invoices")
def list_cheque_eligible_invoices(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_CREATE_ROLES)
    invoices = db.scalars(
        select(AccountsInvoice)
        .where(AccountsInvoice.company_id == company_id, AccountsInvoice.status == "approved")
        .order_by(AccountsInvoice.created_at.desc())
    ).all()
    result = []
    for invoice in invoices:
        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.id == invoice.supplier_id,
            ProcurementSupplier.company_id == company_id,
        ))
        po_number = None
        if invoice.purchase_order_id:
            po = db.scalar(select(PurchaseOrder).where(
                PurchaseOrder.id == invoice.purchase_order_id,
                PurchaseOrder.company_id == company_id,
            ))
            po_number = po.po_number if po else None
        elif invoice.manual_purchase_order_id:
            po = db.scalar(select(ManualPurchaseOrder).where(
                ManualPurchaseOrder.id == invoice.manual_purchase_order_id,
                ManualPurchaseOrder.company_id == company_id,
            ))
            po_number = po.po_number if po else None
        installments = db.scalars(
            select(AccountsInstallment)
            .where(AccountsInstallment.invoice_id == invoice.id, AccountsInstallment.status == "planned")
            .order_by(AccountsInstallment.due_date)
        ).all()
        result.append({
            "id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "supplier_id": invoice.supplier_id,
            "supplier_name": supplier.name if supplier else "—",
            "purchase_order_number": po_number,
            "total_amount": invoice.total_amount,
            "currency": invoice.currency,
            "installments": [{
                "id": item.id,
                "amount": item.amount,
                "due_date": item.due_date,
                "status": item.status,
            } for item in installments],
        })
    return result


@router.get("/cheque-requests")
def list_cheque_requests(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_READ_ROLES)
    rows = db.scalars(
        select(ChequeRequest)
        .where(ChequeRequest.company_id == company_id)
        .order_by(ChequeRequest.created_at.desc())
    ).all()
    return [_cheque_out(db, row) for row in rows]


@router.post("/cheque-requests", status_code=201)
def create_cheque_request(company_id: str, payload: ChequeRequestCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_CREATE_ROLES)
    invoice = db.scalar(
        select(AccountsInvoice).where(
            AccountsInvoice.id == payload.invoice_id,
            AccountsInvoice.company_id == company_id,
        ).with_for_update()
    )
    if invoice is None:
        raise HTTPException(404, "Invoice not found in this company")
    if invoice.status != "approved":
        raise HTTPException(409, "A cheque request can only be created for an approved supplier invoice")

    if not payload.installment_id:
        raise HTTPException(
            422,
            "Select an invoice installment before requesting a cheque so the issued cheque can be reconciled to an AP payment",
        )
    installment = db.scalar(
        select(AccountsInstallment).where(
            AccountsInstallment.id == payload.installment_id,
            AccountsInstallment.invoice_id == invoice.id,
        )
    )
    if installment is None:
        raise HTTPException(404, "Invoice installment not found")
    if installment.status != "planned":
        raise HTTPException(409, "Only planned invoice installments can be requested by cheque")
    active_installment_payment = db.scalar(
        select(AccountsInstallmentPayment.id).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == invoice.id,
            AccountsInstallmentPayment.installment_id == installment.id,
            AccountsInstallmentPayment.status != "reversed",
        ).limit(1)
    )
    if active_installment_payment:
        raise HTTPException(409, "An active supplier payment already exists for this installment; reconcile or reverse it before requesting a cheque")
    if _advance_applied_total(db, company_id, installment_id=installment.id) > 0:
        raise HTTPException(409, "A supplier advance was applied to this installment; pay the remaining balance by partial payment instead of a full-installment cheque")
    if payload.amount != Decimal(str(installment.amount)):
        raise HTTPException(422, "Cheque request amount must equal the installment amount; partial installment payments are not supported")
    duplicate = db.scalar(
        select(ChequeRequest).where(
            ChequeRequest.company_id == company_id,
            ChequeRequest.installment_id == installment.id,
            ChequeRequest.status != "rejected",
        )
    )
    if duplicate:
        raise HTTPException(409, "An active cheque request already exists for this installment")

    # Enforce the invoice-wide ceiling across installment-linked requests.
    # The invoice row lock serializes concurrent requests.
    active_statuses = ("pending_procurement_approval", "approved", "executed")
    existing = db.scalars(
        select(ChequeRequest).where(
            ChequeRequest.company_id == company_id,
            ChequeRequest.invoice_id == invoice.id,
            ChequeRequest.status.in_(active_statuses),
        )
    ).all()
    already_requested = sum((Decimal(str(item.amount)) for item in existing), Decimal("0"))
    net_payable = _invoice_net_payable_amount(db, invoice)
    if already_requested + payload.amount > net_payable:
        raise HTTPException(422, "Cheque requests cannot exceed the supplier net payable after withholding")

    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.id == invoice.supplier_id,
        ProcurementSupplier.company_id == company_id,
    ))
    if supplier is None:
        raise HTTPException(404, "Invoice supplier not found")
    po_number = None
    if invoice.purchase_order_id:
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == invoice.purchase_order_id,
            PurchaseOrder.company_id == company_id,
        ))
        po_number = po.po_number if po else None
    elif invoice.manual_purchase_order_id:
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == invoice.manual_purchase_order_id,
            ManualPurchaseOrder.company_id == company_id,
        ))
        po_number = po.po_number if po else None

    row = ChequeRequest(
        id=str(uuid4()),
        company_id=company_id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        request_number=f"CHQ-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}",
        supplier_name_snapshot=supplier.name,
        invoice_number_snapshot=invoice.invoice_number,
        purchase_order_number_snapshot=po_number,
        amount=payload.amount,
        currency=invoice.currency,
        reason=payload.reason.strip(),
        status="pending_procurement_approval",
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _cheque_out(db, row)


def _review_cheque_request(company_id: str, request_id: str, payload: ChequeRequestReview, db: Session, user: User, decision: str):
    _cheque_member(db, company_id, user, CHEQUE_APPROVE_ROLES)
    row = db.scalar(
        select(ChequeRequest).where(
            ChequeRequest.id == request_id,
            ChequeRequest.company_id == company_id,
        ).with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Cheque request not found")
    if row.status != "pending_procurement_approval":
        raise HTTPException(409, "Only cheque requests awaiting procurement approval can be reviewed")
    if row.created_by == user.id:
        raise HTTPException(403, "The request creator cannot approve or reject their own cheque request")
    if decision == "rejected" and not (payload.note and payload.note.strip()):
        raise HTTPException(422, "A reason is required when rejecting a cheque request")
    row.status = decision
    row.reviewed_by = user.id
    row.reviewed_at = datetime.now(timezone.utc)
    row.review_note = payload.note.strip() if payload.note else None
    from app.enterprise_foundation import notify_user
    notify_user(
        db, company_id=company_id,
        user_id=row.submitted_for_approval_by or row.uploaded_by,
        type=f"ap_invoice_{decision}",
        title=f"Supplier invoice {row.invoice_number} {decision}",
        entity_type="accounts_invoice", entity_id=row.id,
        dedupe_key=f"ap-{decision}:{row.id}", exclude_user_id=user.id)
    db.commit()
    db.refresh(row)
    return _cheque_out(db, row)


@router.post("/cheque-requests/{request_id}/approve")
def approve_cheque_request(company_id: str, request_id: str, payload: ChequeRequestReview, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _review_cheque_request(company_id, request_id, payload, db, user, "approved")


@router.post("/cheque-requests/{request_id}/reject")
def reject_cheque_request(company_id: str, request_id: str, payload: ChequeRequestReview, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _review_cheque_request(company_id, request_id, payload, db, user, "rejected")


@router.post("/cheque-requests/{request_id}/execute")
def execute_cheque_request(company_id: str, request_id: str, payload: ChequeRequestExecution, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _cheque_member(db, company_id, user, CHEQUE_EXECUTE_ROLES)
    row = db.scalar(
        select(ChequeRequest).where(
            ChequeRequest.id == request_id,
            ChequeRequest.company_id == company_id,
        ).with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Cheque request not found")
    if row.status not in ("approved", "executed"):
        raise HTTPException(409, "Only procurement-approved cheque requests can be executed by accounts")
    if row.status == "approved":
        _enforce_maker_checker(db, company_id, user, (row.created_by, row.reviewed_by),
                               CHEQUE_EXECUTE_ROLES, "execute")
    cheque_number = payload.cheque_number.strip()
    # Deterministic settlement reference: one cheque request can only ever
    # produce one payment record, so retries cannot double-settle.
    settlement_reference = f"CHEQUE-{row.request_number}-{cheque_number}"[:150]
    if row.status == "executed":
        if (row.cheque_number or "") != cheque_number:
            raise HTTPException(409, "This cheque request was already executed with a different cheque number")
        existing_settlement = db.scalar(select(AccountsInstallmentPayment.id).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == row.invoice_id,
            AccountsInstallmentPayment.external_payment_reference == settlement_reference,
        ).limit(1))
        if existing_settlement:
            return _cheque_out(db, row)
        # A cheque executed before settlement recording existed has no
        # payment record yet; fall through and settle it now, after the
        # same revalidation an approved cheque goes through.

    # A cheque must never be issued against an AP liability that has not been
    # posted, or that is being/has been reversed since the request was created.
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == row.invoice_id,
    ).with_for_update())
    if invoice is None or invoice.status != "approved":
        raise HTTPException(409, "The source supplier invoice is no longer approved")
    if row.currency != invoice.currency or Decimal(str(row.amount)) > _invoice_net_payable_amount(db, invoice):
        raise HTTPException(409, "The cheque request no longer agrees with the supplier invoice currency or net payable")

    invoice_journals = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice.id,
        JournalEntry.status == "posted",
    ).order_by(JournalEntry.created_at.desc(), JournalEntry.id.desc()).with_for_update()).all()
    active_invoice_journal = None
    for invoice_journal in invoice_journals:
        invoice_reversal = db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == invoice_journal.id,
            JournalEntry.status.in_(("draft", "posted")),
        ).limit(1))
        if invoice_reversal is None:
            active_invoice_journal = invoice_journal
            break
    if active_invoice_journal is None:
        raise HTTPException(409, "Post the supplier invoice journal and resolve any reversal before executing this cheque")

    # Older rows may predate the mandatory installment link. Never execute
    # one of those legacy requests without a traceable AP payment target.
    if not row.installment_id:
        raise HTTPException(409, "This legacy cheque request has no linked installment; create a corrected request before issuing a cheque")

    # Revalidate the linked installment at execution time, not only when the
    # request was created: the installment may have been paid in the meantime.
    if row.installment_id:
        installment = db.scalar(select(AccountsInstallment).where(
            AccountsInstallment.id == row.installment_id,
            AccountsInstallment.invoice_id == row.invoice_id,
        ).with_for_update())
        if installment is None or installment.status != "planned":
            raise HTTPException(409, "The linked installment is no longer planned; reconcile its payment before executing this cheque")
        active_installment_payment = db.scalar(
            select(AccountsInstallmentPayment.id).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.invoice_id == invoice.id,
                AccountsInstallmentPayment.installment_id == installment.id,
                AccountsInstallmentPayment.status != "reversed",
            ).limit(1)
        )
        if active_installment_payment:
            raise HTTPException(409, "An active supplier payment exists for this installment; reconcile or reverse it before executing this cheque")
        if Decimal(str(row.amount)) != Decimal(str(installment.amount)):
            raise HTTPException(409, "The cheque request no longer matches the full linked installment amount")
        existing_payments = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_payment",
            JournalEntry.reference_id == installment.id,
        ).order_by(JournalEntry.created_at, JournalEntry.id)).all()
        for payment_entry in existing_payments:
            payment_reversal = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == payment_entry.id,
            ))
            if payment_reversal is not None:
                if payment_reversal.status != "posted":
                    raise HTTPException(409, "Complete posting the existing payment reversal before executing a replacement cheque")
                # A posted reversal fully reopens the installment for a replacement payment.
                continue
            raise HTTPException(409, "An unreversed supplier payment journal already exists for this installment")
    # Settle the installment in the same transaction as the status flip:
    # record the cheque as an external supplier payment (full installment
    # amount; partial cheques are rejected at creation) and stamp the
    # installment exactly as the legacy record-payment path does. Without
    # this the installment stayed "planned" and could be paid again.
    now = datetime.now(timezone.utc)
    executed_at = row.executed_at or now
    memo = f"Cheque {cheque_number} · {row.request_number}"
    if payload.note and payload.note.strip():
        memo = f"{memo} · {payload.note.strip()}"
    db.add(AccountsInstallmentPayment(
        id=str(uuid4()),
        company_id=company_id,
        invoice_id=invoice.id,
        installment_id=installment.id,
        amount=Decimal(str(row.amount)).quantize(Decimal("0.0001")),
        currency=str(invoice.currency).strip().upper(),
        payment_date=executed_at.date(),
        external_payment_reference=settlement_reference,
        memo=memo,
        status="recorded_external",
        recorded_by=user.id,
    ))
    installment.status = "payment_pending_ledger"
    installment.external_payment_reference = settlement_reference
    installment.paid_at = executed_at
    installment.recorded_by = user.id
    row.status = "executed"
    row.cheque_number = cheque_number
    if payload.note and payload.note.strip():
        row.execution_note = payload.note.strip()
    elif row.execution_note is None:
        row.execution_note = None
    row.executed_by = row.executed_by or user.id
    row.executed_at = executed_at
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _is_cheque_number_unique_violation(exc):
            raise HTTPException(409, "This cheque number has already been used by another request in this company")
        settled = db.scalar(select(AccountsInstallmentPayment.id).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == row.invoice_id,
            AccountsInstallmentPayment.external_payment_reference == settlement_reference,
        ).limit(1))
        refreshed = db.scalar(select(ChequeRequest).where(
            ChequeRequest.id == request_id,
            ChequeRequest.company_id == company_id,
        ))
        if settled and refreshed is not None and refreshed.status == "executed" and refreshed.cheque_number == cheque_number:
            return _cheque_out(db, refreshed)
        raise HTTPException(409, "The cheque could not be executed; refresh and reconcile the installment")
    db.refresh(row)
    return _cheque_out(db, row)
