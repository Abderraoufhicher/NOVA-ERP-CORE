"""Computed purchase-order lifecycle status (enterprise batch 2).

The stored ``status`` column keeps its historical values
(draft/issued/received/cancelled) so existing receipt/AP flows are
unchanged. ``computed_status`` is derived from stored status plus
posted receipt quantities, cancelled-remaining quantities and AP
invoice line quantities:

    cancelled / closed / draft / open / partially_received /
    received / partially_invoiced / invoiced

Both PO tables (award-generated and manual) share this logic; the
caller passes ``kind`` ("rfq" or "manual").
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine
from app.procurement.inventory_models import (
    InventoryReceipt,
    InventoryReceiptLine,
    ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)

_NON_COUNTING_INVOICE_STATUSES = ("rejected", "cancelled", "void")


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def line_quantities(db: Session, company_id: str, order_id: str, kind: str):
    """Return {po_item_id: {"received": Decimal, "invoiced": Decimal}}."""
    if kind == "manual":
        receipt_model, line_model = ManualInventoryReceipt, ManualInventoryReceiptLine
        invoice_po_column = AccountsInvoiceLine.manual_purchase_order_id
        invoice_item_column = AccountsInvoiceLine.manual_purchase_order_item_id
    else:
        receipt_model, line_model = InventoryReceipt, InventoryReceiptLine
        invoice_po_column = AccountsInvoiceLine.purchase_order_id
        invoice_item_column = AccountsInvoiceLine.purchase_order_item_id

    quantities: dict[str, dict[str, Decimal]] = {}

    received_rows = db.execute(
        select(
            line_model.purchase_order_item_id,
            func.coalesce(func.sum(line_model.quantity), 0),
        )
        .join(receipt_model, receipt_model.id == line_model.receipt_id)
        .where(
            receipt_model.company_id == company_id,
            receipt_model.purchase_order_id == order_id,
            receipt_model.status == "posted",
            line_model.company_id == company_id,
        )
        .group_by(line_model.purchase_order_item_id)
    ).all()
    for item_id, qty in received_rows:
        quantities.setdefault(item_id, {"received": Decimal("0"), "invoiced": Decimal("0")})
        quantities[item_id]["received"] = _dec(qty)

    invoiced_rows = db.execute(
        select(
            invoice_item_column,
            func.coalesce(func.sum(AccountsInvoiceLine.quantity), 0),
        )
        .join(AccountsInvoice, AccountsInvoice.id == AccountsInvoiceLine.invoice_id)
        .where(
            AccountsInvoice.company_id == company_id,
            AccountsInvoiceLine.company_id == company_id,
            invoice_po_column == order_id,
            AccountsInvoice.status.not_in(_NON_COUNTING_INVOICE_STATUSES),
        )
        .group_by(invoice_item_column)
    ).all()
    for item_id, qty in invoiced_rows:
        if item_id is None:
            continue
        quantities.setdefault(item_id, {"received": Decimal("0"), "invoiced": Decimal("0")})
        quantities[item_id]["invoiced"] = _dec(qty)

    return quantities


def computed_status(order, items, quantities) -> str:
    if order.status == "cancelled":
        return "cancelled"
    if getattr(order, "is_closed", False):
        return "closed"
    if order.status == "draft":
        return "draft"
    if not items:
        return "open"

    any_received = any_invoiced = False
    fully_received = fully_invoiced = True
    for item in items:
        qty = quantities.get(item.id, {})
        received = _dec(qty.get("received"))
        invoiced = _dec(qty.get("invoiced"))
        net_ordered = _dec(item.quantity) - _dec(
            getattr(item, "cancelled_quantity", 0)
        )
        if received > 0:
            any_received = True
        if invoiced > 0:
            any_invoiced = True
        if net_ordered > 0 and received < net_ordered:
            fully_received = False
        if net_ordered > 0 and invoiced < net_ordered:
            fully_invoiced = False

    if any_invoiced and fully_invoiced:
        return "invoiced"
    if any_invoiced:
        return "partially_invoiced"
    if fully_received and any_received:
        return "received"
    if any_received:
        return "partially_received"
    # Stored terminal receiving state with no net quantity left
    # (e.g. everything cancelled-remaining after a partial receipt).
    if order.status == "received":
        return "received"
    return "open"


def enrich_lines(items, quantities):
    """Per-line received/cancelled/remaining/invoiced quantities."""
    enriched = {}
    for item in items:
        qty = quantities.get(item.id, {})
        received = _dec(qty.get("received"))
        invoiced = _dec(qty.get("invoiced"))
        cancelled = _dec(getattr(item, "cancelled_quantity", 0))
        ordered = _dec(item.quantity)
        remaining = ordered - received - cancelled
        if remaining < 0:
            remaining = Decimal("0")
        enriched[item.id] = {
            "ordered_quantity": ordered,
            "received_quantity": received,
            "cancelled_quantity": cancelled,
            "remaining_quantity": remaining,
            "invoiced_quantity": invoiced,
        }
    return enriched
