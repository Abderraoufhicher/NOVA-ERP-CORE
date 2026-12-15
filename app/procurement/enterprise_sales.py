"""Enterprise batch 3: sales quotations/orders/deliveries/returns.

Builds on existing masters only -- no parallel concepts:
* Customers, sales invoices, receipts and credit notes are the AR
  subledger (``app.procurement.ar`` / ``ar_models``). A sales invoice
  here is a *link* to an AR invoice created through AR's own creation
  path; issuing/posting stays AR + GL (no duplicate posting).
* Stock reservation/issue/return are inventory movements
  (``stock_reservation`` / ``stock_reservation_release`` / ``issue`` /
  ``stock_return``) with the existing tracking + WAC costing helpers,
  so availability, lot/serial state and valuation stay consistent.
* Shortages on order confirmation create a submitted purchase
  request (approval mandatory in procurement); never an auto PO.
* Every mutation writes ``log_audit``; approval-needed and shortage
  events ``notify`` the responsible roles.

Permissions go through the central matrix (module ``sales``):
sales_manager/sales_user write, sales_manager/company_admin/
general_manager approve, finance roles read + invoice issue/post via
AR, procurement read-only status, auditor/board read-only, HR none.
"""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    JSON, Numeric, String, Text, UniqueConstraint, func, select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.enterprise_foundation import AuditEvent, log_audit, notify
from app.models import User
from app.permissions import require_module_access
from app.procurement import ar as ar_module
from app.procurement.ar_models import (
    ARCreditNote, ARCustomer, ARInvoice, ARInvoiceLine, ARPayment,
    ARPaymentAllocation,
)
from app.procurement.inventory import get_warehouse
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin
from app.procurement.inventory_costing import issue_cost, return_cost
from app.procurement.inventory_models import (
    InventoryBalance, InventoryItem, InventoryLot, InventoryLotBalance,
    InventoryMovement, InventoryMovementTracking, InventorySerial,
)
from app.procurement.inventory_operations import get_reserved_quantity
from app.procurement.inventory_tracking import (
    TrackingLotAllocationInput, apply_reservation_release_tracking,
    apply_reservation_tracking, apply_return_tracking,
)
from app.procurement.project_models import validate_project_id
from app.procurement.quality_models import get_held_quantity
from app.procurement.models import (
    Company, CompanyMembership, PurchaseRequest, PurchaseRequestItem,
)
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/sales", tags=["Sales"]
)

Q4 = Decimal("0.0001")
APPROVER_ROLES = ("sales_manager", "company_admin", "general_manager")
FINANCE_ROLES = ("company_admin", "finance_manager", "accounts_manager")
QUOTE_STATUSES = ("draft", "sent", "accepted", "rejected", "expired")
ORDER_STATUSES = (
    "draft", "pending_approval", "approved", "rejected", "confirmed",
    "partially_delivered", "delivered", "cancelled",
)


def _now():
    return datetime.now(timezone.utc)


def _id():
    return str(uuid4())


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _q4(value: Decimal) -> Decimal:
    return value.quantize(Q4, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- models
class _SalesLineMixin:
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    tax_rate_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), nullable=False, default=0)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)


class SalesQuotation(Base):
    __tablename__ = "sales_quotations"
    __table_args__ = (
        UniqueConstraint("company_id", "quotation_number",
                         name="uq_sales_quotation_company_number"),
        UniqueConstraint("company_id", "id", name="uq_sales_quotation_company_id"),
        ForeignKeyConstraint(
            ["company_id", "customer_id"],
            ["ar_customers.company_id", "ar_customers.id"],
            name="fk_sales_quotation_company_customer", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('draft','sent','accepted','rejected','expired')",
            name="ck_sales_quotation_status"),
        CheckConstraint(
            "subtotal >= 0 AND discount_total >= 0 AND tax_total >= 0 "
            "AND total_amount >= 0", name="ck_sales_quotation_amounts"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quotation_number: Mapped[str] = mapped_column(String(60), nullable=False)
    quotation_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", index=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SalesQuotationLine(_SalesLineMixin, Base):
    __tablename__ = "sales_quotation_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_quotation_line_company_id"),
        ForeignKeyConstraint(
            ["company_id", "quotation_id"],
            ["sales_quotations.company_id", "sales_quotations.id"],
            name="fk_sales_quotation_line_company_quotation", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_sales_quotation_line_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "tax_code_id"],
            ["company_tax_codes.company_id", "company_tax_codes.id"],
            name="fk_sales_quotation_line_company_tax_code", ondelete="RESTRICT"),
        CheckConstraint(
            "quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0",
            name="ck_sales_quotation_line_values"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    quotation_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    tax_code_id: Mapped[str | None] = mapped_column(String(36), index=True)


class SalesOrder(Base):
    __tablename__ = "sales_orders"
    __table_args__ = (
        UniqueConstraint("company_id", "order_number",
                         name="uq_sales_order_company_number"),
        UniqueConstraint("company_id", "id", name="uq_sales_order_company_id"),
        UniqueConstraint("company_id", "quotation_id",
                         name="uq_sales_order_company_quotation"),
        ForeignKeyConstraint(
            ["company_id", "customer_id"],
            ["ar_customers.company_id", "ar_customers.id"],
            name="fk_sales_order_company_customer", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "quotation_id"],
            ["sales_quotations.company_id", "sales_quotations.id"],
            name="fk_sales_order_company_quotation", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_sales_order_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_sales_order_company_project", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('draft','pending_approval','approved','rejected',"
            "'confirmed','partially_delivered','delivered','cancelled')",
            name="ck_sales_order_status"),
        CheckConstraint(
            "subtotal >= 0 AND discount_total >= 0 AND tax_total >= 0 "
            "AND total_amount >= 0", name="ck_sales_order_amounts"),
        CheckConstraint("exchange_rate > 0", name="ck_sales_order_exchange_rate"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quotation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Enterprise batch 4: project link for revenue/profitability.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    order_number: Mapped[str] = mapped_column(String(60), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Manufacturing M3: customer-required delivery date driving
    # production demand / delay derivation (nullable for legacy rows).
    requested_delivery_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(25), nullable=False, default="draft", index=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SalesOrderLine(_SalesLineMixin, Base):
    __tablename__ = "sales_order_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_order_line_company_id"),
        ForeignKeyConstraint(
            ["company_id", "order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_sales_order_line_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_sales_order_line_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "tax_code_id"],
            ["company_tax_codes.company_id", "company_tax_codes.id"],
            name="fk_sales_order_line_company_tax_code", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "bin_id"],
            ["inventory_bins.company_id", "inventory_bins.id"],
            name="fk_sales_order_line_company_bin", ondelete="RESTRICT"),
        CheckConstraint(
            "quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0 AND reserved_quantity >= 0 "
            "AND delivered_quantity >= 0 AND invoiced_quantity >= 0 "
            "AND returned_quantity >= 0 AND delivered_quantity <= quantity "
            "AND returned_quantity <= delivered_quantity",
            name="ck_sales_order_line_values"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    tax_code_id: Mapped[str | None] = mapped_column(String(36), index=True)
    bin_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reserved_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    delivered_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    invoiced_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    returned_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0)
    reservation_movement_ids: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list)
    tracking_allocations: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict)


class SalesDelivery(Base):
    __tablename__ = "sales_deliveries"
    __table_args__ = (
        UniqueConstraint("company_id", "delivery_number",
                         name="uq_sales_delivery_company_number"),
        UniqueConstraint("company_id", "id", name="uq_sales_delivery_company_id"),
        ForeignKeyConstraint(
            ["company_id", "order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_sales_delivery_company_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_sales_delivery_company_warehouse", ondelete="RESTRICT"),
        CheckConstraint("status IN ('posted')", name="ck_sales_delivery_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    delivery_number: Mapped[str] = mapped_column(String(60), nullable=False)
    delivery_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="posted")
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class SalesDeliveryLine(Base):
    __tablename__ = "sales_delivery_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_delivery_line_company_id"),
        ForeignKeyConstraint(
            ["company_id", "delivery_id"],
            ["sales_deliveries.company_id", "sales_deliveries.id"],
            name="fk_sales_delivery_line_company_delivery", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_sales_delivery_line_company_order_line", ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="ck_sales_delivery_line_quantity"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    delivery_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    movement_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class SalesReturn(Base):
    __tablename__ = "sales_returns"
    __table_args__ = (
        UniqueConstraint("company_id", "return_number",
                         name="uq_sales_return_company_number"),
        UniqueConstraint("company_id", "id", name="uq_sales_return_company_id"),
        ForeignKeyConstraint(
            ["company_id", "order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_sales_return_company_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_sales_return_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "credit_note_id"],
            ["ar_credit_notes.company_id", "ar_credit_notes.id"],
            name="fk_sales_return_company_credit_note", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('posted','credit_note_created')",
            name="ck_sales_return_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    return_number: Mapped[str] = mapped_column(String(60), nullable=False)
    return_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(25), nullable=False, default="posted")
    reason: Mapped[str | None] = mapped_column(Text)
    credit_note_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class SalesReturnLine(Base):
    __tablename__ = "sales_return_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_return_line_company_id"),
        ForeignKeyConstraint(
            ["company_id", "return_id"],
            ["sales_returns.company_id", "sales_returns.id"],
            name="fk_sales_return_line_company_return", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_sales_return_line_company_order_line", ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="ck_sales_return_line_quantity"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    return_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    movement_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class SalesInvoiceLink(Base):
    """Link from a sales order to its AR invoice (the invoice itself
    lives in AR; this row only binds the two documents)."""
    __tablename__ = "sales_invoice_links"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_invoice_link_company_id"),
        UniqueConstraint("company_id", "ar_invoice_id",
                         name="uq_sales_invoice_link_company_ar_invoice"),
        ForeignKeyConstraint(
            ["company_id", "order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_sales_invoice_link_company_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "ar_invoice_id"],
            ["ar_invoices.company_id", "ar_invoices.id"],
            name="fk_sales_invoice_link_company_ar_invoice", ondelete="RESTRICT"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ar_invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class SalesInvoiceLineLink(Base):
    __tablename__ = "sales_invoice_line_links"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_sales_invoice_line_link_company_id"),
        ForeignKeyConstraint(
            ["company_id", "sales_invoice_link_id"],
            ["sales_invoice_links.company_id", "sales_invoice_links.id"],
            name="fk_sales_inv_line_link_company_link", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_sales_inv_line_link_company_order_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "ar_invoice_line_id"],
            ["ar_invoice_lines.company_id", "ar_invoice_lines.id"],
            name="fk_sales_inv_line_link_company_ar_line", ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="ck_sales_inv_line_link_quantity"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    sales_invoice_link_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    order_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ar_invoice_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)


class SalesReplenishment(Base):
    """Shortage proposal: sales order line -> purchase request.

    The purchase request is submitted for procurement approval; it is
    never converted to a purchase order automatically."""
    __tablename__ = "sales_replenishments"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_sales_replenishment_company_id"),
        ForeignKeyConstraint(
            ["company_id", "order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_sales_replenishment_company_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_sales_replenishment_company_order_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_sales_replenishment_company_pr", ondelete="RESTRICT"),
        CheckConstraint("shortage_quantity > 0",
                        name="ck_sales_replenishment_shortage"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_request_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    shortage_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


SALES_TABLES = (
    "sales_quotations", "sales_quotation_lines", "sales_orders",
    "sales_order_lines", "sales_deliveries", "sales_delivery_lines",
    "sales_returns", "sales_return_lines", "sales_invoice_links",
    "sales_invoice_line_links", "sales_replenishments",
)


# ---------------------------------------------------------------- helpers
def _access(db, company_id, user, action):
    return require_module_access(db, company_id, user, "sales", action)


def _finance_access(db, company_id, user):
    membership = _access(db, company_id, user, "read")
    if membership.role not in FINANCE_ROLES:
        raise HTTPException(
            403, "Only finance roles may post sales invoices, receipts "
                 "or credit notes")
    return membership


def _audit(db, company_id, membership, user, action, record_type, record_id,
           before=None, after=None, reason=None):
    log_audit(
        db, company_id=company_id, module="sales", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id,
        before_state=before, after_state=after, reason=reason,
    )


def _notify_roles(db, company_id, roles, *, type, title, body, entity_id,
                  dedupe_prefix):
    members = db.scalars(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.is_active.is_(True),
        CompanyMembership.role.in_(roles),
    )).all()
    for member in members:
        notify(
            db, company_id=company_id, user_id=member.user_id, type=type,
            title=title, body=body, entity_type="sales_order",
            entity_id=entity_id,
            dedupe_key=f"{dedupe_prefix}:{entity_id}:{member.user_id}",
        )


def _customer(db, company_id, customer_id):
    row = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == customer_id))
    if row is None or row.status != "active":
        raise HTTPException(404, "Active customer not found in this company")
    return row


def _item(db, company_id, item_id):
    row = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id, InventoryItem.id == item_id,
        InventoryItem.is_active.is_(True)))
    if row is None:
        raise HTTPException(404, "Active inventory item not found in this company")
    return row


def _currency(db, company_id, value):
    if value:
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise HTTPException(422, "Currency must be a three-letter ISO code")
        return code
    company = db.get(Company, company_id)
    return (company.currency or "AED").upper() if company else "AED"


class SalesLineInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    item_id: str
    description: str | None = Field(default=None, max_length=2000)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str | None = Field(default=None, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    discount_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    tax_rate_percent: Decimal = Field(
        default=Decimal("0"), ge=0, le=100, max_digits=9, decimal_places=4)
    tax_code_id: str | None = None
    bin_id: str | None = None
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)


def _price_lines(db, company_id, inputs):
    """Validate items and compute line/document totals (server-side)."""
    prepared, subtotal, discount, tax, total = [], Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    for line in inputs:
        item = _item(db, company_id, line.item_id)
        gross = _q4(_d(line.quantity) * _d(line.unit_price))
        disc = _q4(_d(line.discount_amount))
        if disc > gross:
            raise HTTPException(422, "Line discount cannot exceed the line amount")
        taxable = gross - disc
        line_tax = _q4(taxable * _d(line.tax_rate_percent) / Decimal(100))
        line_total = taxable + line_tax
        prepared.append({
            "item": item, "input": line, "gross": gross, "discount": disc,
            "tax": line_tax, "total": line_total,
            "description": (line.description or item.name).strip(),
            "unit": (line.unit or item.unit).strip(),
        })
        subtotal += gross; discount += disc; tax += line_tax; total += line_total
    return prepared, subtotal, discount, tax, total


def _line_out(line):
    out = {
        "id": line.id, "item_id": line.item_id,
        "description": line.description, "quantity": str(line.quantity),
        "unit": line.unit, "unit_price": str(line.unit_price),
        "discount_amount": str(line.discount_amount),
        "tax_rate_percent": str(line.tax_rate_percent),
        "tax_amount": str(line.tax_amount),
        "tax_code_id": line.tax_code_id,
        "line_total": str(line.line_total),
    }
    if isinstance(line, SalesOrderLine):
        out.update({
            "bin_id": line.bin_id,
            "reserved_quantity": str(line.reserved_quantity),
            "delivered_quantity": str(line.delivered_quantity),
            "invoiced_quantity": str(line.invoiced_quantity),
            "returned_quantity": str(line.returned_quantity),
            "reservation_movement_ids": list(line.reservation_movement_ids or []),
        })
    return out


def _quotation_out(db, row):
    lines = db.scalars(select(SalesQuotationLine).where(
        SalesQuotationLine.company_id == row.company_id,
        SalesQuotationLine.quotation_id == row.id,
    ).order_by(SalesQuotationLine.id)).all()
    return {
        "id": row.id, "quotation_number": row.quotation_number,
        "customer_id": row.customer_id, "quotation_date": row.quotation_date,
        "valid_until": row.valid_until, "currency": row.currency,
        "status": row.status, "subtotal": str(row.subtotal),
        "discount_total": str(row.discount_total),
        "tax_total": str(row.tax_total), "total_amount": str(row.total_amount),
        "notes": row.notes, "created_by": row.created_by,
        "created_at": row.created_at, "lines": [_line_out(x) for x in lines],
    }


def _order_out(db, row):
    lines = db.scalars(select(SalesOrderLine).where(
        SalesOrderLine.company_id == row.company_id,
        SalesOrderLine.order_id == row.id,
    ).order_by(SalesOrderLine.id)).all()
    invoiced_qty = sum((_d(x.invoiced_quantity) for x in lines), Decimal(0))
    delivered_qty = sum((_d(x.delivered_quantity) - _d(x.returned_quantity)
                         for x in lines), Decimal(0))
    if invoiced_qty <= 0:
        invoice_status = "not_invoiced"
    elif delivered_qty > 0 and invoiced_qty >= delivered_qty:
        invoice_status = "invoiced"
    else:
        invoice_status = "partially_invoiced"
    links = db.scalars(select(SalesInvoiceLink).where(
        SalesInvoiceLink.company_id == row.company_id,
        SalesInvoiceLink.order_id == row.id,
    )).all()
    invoices = []
    for link in links:
        invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == row.company_id,
            ARInvoice.id == link.ar_invoice_id))
        if invoice is not None:
            invoices.append(ar_module._invoice_out(db, invoice))
    replenishments = db.scalars(select(SalesReplenishment).where(
        SalesReplenishment.company_id == row.company_id,
        SalesReplenishment.order_id == row.id,
    )).all()
    # Manufacturing M3 derived fulfillment (quantities/dates only,
    # no cost fields). Lazy import: automation imports sales models.
    from app.procurement.manufacturing_automation import sales_fulfillment
    fulfillment = sales_fulfillment(db, row.company_id, row)
    return {
        "id": row.id, "order_number": row.order_number,
        "customer_id": row.customer_id, "quotation_id": row.quotation_id,
        "project_id": row.project_id,
        "warehouse_id": row.warehouse_id, "order_date": row.order_date,
        "requested_delivery_date": row.requested_delivery_date,
        "currency": row.currency, "exchange_rate": str(row.exchange_rate),
        "status": row.status, "invoice_status": invoice_status,
        "subtotal": str(row.subtotal),
        "discount_total": str(row.discount_total),
        "tax_total": str(row.tax_total), "total_amount": str(row.total_amount),
        "notes": row.notes, "created_by": row.created_by,
        "fulfillment": fulfillment,
        "approved_by": row.approved_by, "approved_at": row.approved_at,
        "confirmed_at": row.confirmed_at, "created_at": row.created_at,
        "lines": [_line_out(x) for x in lines],
        "invoices": invoices,
        "replenishments": [{
            "id": x.id, "order_line_id": x.order_line_id,
            "purchase_request_id": x.purchase_request_id,
            "shortage_quantity": str(x.shortage_quantity),
        } for x in replenishments],
    }


def _get_quotation(db, company_id, quotation_id, lock=False):
    stmt = select(SalesQuotation).where(
        SalesQuotation.company_id == company_id,
        SalesQuotation.id == quotation_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Sales quotation not found")
    if (row.status in ("draft", "sent") and row.valid_until
            and row.valid_until < date.today()):
        row.status = "expired"
        db.flush()
    return row


def _get_order(db, company_id, order_id, lock=False):
    stmt = select(SalesOrder).where(
        SalesOrder.company_id == company_id, SalesOrder.id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Sales order not found")
    return row


def _order_lines(db, company_id, order_id, lock=False):
    stmt = select(SalesOrderLine).where(
        SalesOrderLine.company_id == company_id,
        SalesOrderLine.order_id == order_id,
    ).order_by(SalesOrderLine.id)
    if lock:
        stmt = stmt.with_for_update()
    return list(db.scalars(stmt).all())


def _commit(db, conflict):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


# ------------------------------------------------------------- quotations
class QuotationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    customer_id: str
    quotation_number: str = Field(min_length=1, max_length=60)
    quotation_date: date | None = None
    valid_until: date | None = None
    currency: str | None = None
    notes: str | None = Field(default=None, max_length=4000)
    lines: list[SalesLineInput] = Field(min_length=1, max_length=200)


@router.get("/quotations")
def list_quotations(company_id: str, status: str | None = None,
                    customer_id: str | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(SalesQuotation).where(SalesQuotation.company_id == company_id)
    if status in QUOTE_STATUSES:
        stmt = stmt.where(SalesQuotation.status == status)
    if customer_id:
        stmt = stmt.where(SalesQuotation.customer_id == customer_id)
    rows = db.scalars(stmt.order_by(
        SalesQuotation.quotation_date.desc(),
        SalesQuotation.created_at.desc()).limit(500)).all()
    for row in rows:
        _get_quotation(db, company_id, row.id)
    db.commit()
    return [_quotation_out(db, row) for row in rows]


@router.post("/quotations", status_code=201)
def create_quotation(company_id: str, payload: QuotationCreate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    _customer(db, company_id, payload.customer_id)
    prepared, subtotal, discount, tax, total = _price_lines(
        db, company_id, payload.lines)
    row = SalesQuotation(
        company_id=company_id, customer_id=payload.customer_id,
        quotation_number=payload.quotation_number.strip(),
        quotation_date=payload.quotation_date or date.today(),
        valid_until=payload.valid_until,
        currency=_currency(db, company_id, payload.currency),
        status="draft", subtotal=subtotal, discount_total=discount,
        tax_total=tax, total_amount=total, notes=payload.notes,
        created_by=user.id)
    if row.valid_until and row.valid_until < row.quotation_date:
        raise HTTPException(422, "Validity date cannot precede quotation date")
    db.add(row)
    db.flush()
    for entry in prepared:
        line = entry["input"]
        db.add(SalesQuotationLine(
            company_id=company_id, quotation_id=row.id, item_id=line.item_id,
            tax_code_id=line.tax_code_id, description=entry["description"],
            quantity=line.quantity, unit=entry["unit"],
            unit_price=line.unit_price, discount_amount=entry["discount"],
            tax_rate_percent=line.tax_rate_percent, tax_amount=entry["tax"],
            line_total=entry["total"]))
    _audit(db, company_id, membership, user, "quotation_created",
           "sales_quotation", row.id,
           after={"number": row.quotation_number, "total": str(total)})
    _commit(db, "Quotation number already exists in this company")
    db.refresh(row)
    return _quotation_out(db, row)


@router.get("/quotations/{quotation_id}")
def get_quotation(company_id: str, quotation_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    row = _get_quotation(db, company_id, quotation_id)
    db.commit()
    return _quotation_out(db, row)


def _quotation_transition(company_id, quotation_id, user, db, allowed, target,
                          action):
    membership = _access(db, company_id, user, "update")
    row = _get_quotation(db, company_id, quotation_id, lock=True)
    if row.status not in allowed:
        raise HTTPException(
            409, f"Quotation in status '{row.status}' cannot become '{target}'")
    before = {"status": row.status}
    row.status = target
    _audit(db, company_id, membership, user, action, "sales_quotation",
           row.id, before=before, after={"status": target})
    db.commit()
    db.refresh(row)
    return _quotation_out(db, row)


@router.post("/quotations/{quotation_id}/send")
def send_quotation(company_id: str, quotation_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    return _quotation_transition(company_id, quotation_id, user, db,
                                 ("draft",), "sent", "quotation_sent")


@router.post("/quotations/{quotation_id}/accept")
def accept_quotation(company_id: str, quotation_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    return _quotation_transition(company_id, quotation_id, user, db,
                                 ("sent",), "accepted", "quotation_accepted")


@router.post("/quotations/{quotation_id}/reject")
def reject_quotation(company_id: str, quotation_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    return _quotation_transition(company_id, quotation_id, user, db,
                                 ("draft", "sent"), "rejected",
                                 "quotation_rejected")


class ConvertQuotation(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    order_number: str = Field(min_length=1, max_length=60)
    project_id: str | None = Field(default=None, max_length=36)
    warehouse_id: str | None = None
    order_date: date | None = None
    requested_delivery_date: date | None = None
    exchange_rate: Decimal = Field(
        default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)


@router.post("/quotations/{quotation_id}/convert-to-order", status_code=201)
def convert_quotation(company_id: str, quotation_id: str,
                      payload: ConvertQuotation,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    quote = _get_quotation(db, company_id, quotation_id, lock=True)
    if quote.status != "accepted":
        raise HTTPException(409, "Only an accepted quotation can become an order")
    if db.scalar(select(SalesOrder.id).where(
            SalesOrder.company_id == company_id,
            SalesOrder.quotation_id == quote.id)):
        raise HTTPException(409, "Quotation was already converted to an order")
    if payload.warehouse_id:
        get_warehouse(db, company_id, payload.warehouse_id)
    validate_project_id(db, company_id, payload.project_id)
    order = SalesOrder(
        project_id=payload.project_id,
        company_id=company_id, customer_id=quote.customer_id,
        quotation_id=quote.id, warehouse_id=payload.warehouse_id,
        order_number=payload.order_number.strip(),
        order_date=payload.order_date or date.today(),
        requested_delivery_date=payload.requested_delivery_date,
        currency=quote.currency, exchange_rate=payload.exchange_rate,
        status="draft", subtotal=quote.subtotal,
        discount_total=quote.discount_total, tax_total=quote.tax_total,
        total_amount=quote.total_amount, notes=quote.notes,
        created_by=user.id)
    db.add(order)
    db.flush()
    for line in db.scalars(select(SalesQuotationLine).where(
            SalesQuotationLine.company_id == company_id,
            SalesQuotationLine.quotation_id == quote.id)).all():
        db.add(SalesOrderLine(
            company_id=company_id, order_id=order.id, item_id=line.item_id,
            tax_code_id=line.tax_code_id, description=line.description,
            quantity=line.quantity, unit=line.unit,
            unit_price=line.unit_price, discount_amount=line.discount_amount,
            tax_rate_percent=line.tax_rate_percent, tax_amount=line.tax_amount,
            line_total=line.line_total,
            reservation_movement_ids=[], tracking_allocations={}))
    _audit(db, company_id, membership, user, "quotation_converted",
           "sales_order", order.id,
           after={"quotation_id": quote.id, "number": order.order_number})
    _commit(db, "Order number already exists or quotation already converted")
    db.refresh(order)
    return _order_out(db, order)


# ----------------------------------------------------------------- orders
class OrderCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    customer_id: str
    order_number: str = Field(min_length=1, max_length=60)
    project_id: str | None = Field(default=None, max_length=36)
    order_date: date | None = None
    requested_delivery_date: date | None = None
    warehouse_id: str | None = None
    currency: str | None = None
    exchange_rate: Decimal = Field(
        default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    notes: str | None = Field(default=None, max_length=4000)
    lines: list[SalesLineInput] = Field(min_length=1, max_length=200)


@router.get("/orders")
def list_orders(company_id: str, status: str | None = None,
                customer_id: str | None = None,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if status in ORDER_STATUSES:
        stmt = stmt.where(SalesOrder.status == status)
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    rows = db.scalars(stmt.order_by(
        SalesOrder.order_date.desc(), SalesOrder.created_at.desc()
    ).limit(500)).all()
    return [_order_out(db, row) for row in rows]


@router.post("/orders", status_code=201)
def create_order(company_id: str, payload: OrderCreate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    _customer(db, company_id, payload.customer_id)
    validate_project_id(db, company_id, payload.project_id)
    if payload.warehouse_id:
        get_warehouse(db, company_id, payload.warehouse_id)
    prepared, subtotal, discount, tax, total = _price_lines(
        db, company_id, payload.lines)
    row = SalesOrder(
        company_id=company_id, customer_id=payload.customer_id,
        project_id=payload.project_id,
        warehouse_id=payload.warehouse_id,
        order_number=payload.order_number.strip(),
        order_date=payload.order_date or date.today(),
        requested_delivery_date=payload.requested_delivery_date,
        currency=_currency(db, company_id, payload.currency),
        exchange_rate=payload.exchange_rate, status="draft",
        subtotal=subtotal, discount_total=discount, tax_total=tax,
        total_amount=total, notes=payload.notes, created_by=user.id)
    db.add(row)
    db.flush()
    for entry in prepared:
        line = entry["input"]
        db.add(SalesOrderLine(
            company_id=company_id, order_id=row.id, item_id=line.item_id,
            tax_code_id=line.tax_code_id, bin_id=line.bin_id,
            description=entry["description"], quantity=line.quantity,
            unit=entry["unit"], unit_price=line.unit_price,
            discount_amount=entry["discount"],
            tax_rate_percent=line.tax_rate_percent, tax_amount=entry["tax"],
            line_total=entry["total"], reservation_movement_ids=[],
            tracking_allocations={
                "lot_allocations": [
                    {"lot_id": x.lot_id, "quantity": str(x.quantity)}
                    for x in line.lot_allocations],
                "serial_ids": list(line.serial_ids),
            }))
    _audit(db, company_id, membership, user, "order_created", "sales_order",
           row.id, after={"number": row.order_number, "total": str(total)})
    _commit(db, "Order number already exists in this company")
    db.refresh(row)
    return _order_out(db, row)


@router.get("/orders/{order_id}")
def get_order(company_id: str, order_id: str,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _order_out(db, _get_order(db, company_id, order_id))


@router.post("/orders/{order_id}/submit")
def submit_order(company_id: str, order_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only a draft order can be submitted")
    row.status = "pending_approval"
    _audit(db, company_id, membership, user, "order_submitted", "sales_order",
           row.id, after={"status": row.status})
    _notify_roles(
        db, company_id, APPROVER_ROLES, type="sales_order_approval_needed",
        title=f"Sales order {row.order_number} needs approval",
        body="A sales order is waiting for approval.",
        entity_id=row.id, dedupe_prefix="sales-order-approval")
    db.commit()
    db.refresh(row)
    return _order_out(db, row)


@router.post("/orders/{order_id}/approve")
def approve_order(company_id: str, order_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in APPROVER_ROLES:
        raise HTTPException(
            403, "Only a sales manager, general manager or company admin "
                 "may approve sales orders")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status != "pending_approval":
        raise HTTPException(409, "Only a submitted order can be approved")
    row.status = "approved"
    row.approved_by = user.id
    row.approved_at = _now()
    _audit(db, company_id, membership, user, "order_approved", "sales_order",
           row.id, after={"status": row.status})
    if row.created_by != user.id:
        notify(db, company_id=company_id, user_id=row.created_by,
               type="sales_order_approved",
               title=f"Sales order {row.order_number} approved",
               entity_type="sales_order", entity_id=row.id,
               dedupe_key=f"sales-order-approved:{row.id}:{row.created_by}")
    # Manufacturing M3: automation trigger (no-op unless the company
    # enabled it with an approved/both trigger policy).
    from app.procurement.manufacturing_automation import (
        maybe_process_on_status)
    maybe_process_on_status(db, company_id, membership, user, row,
                            "approved")
    db.commit()
    db.refresh(row)
    return _order_out(db, row)


class ReasonPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str | None = Field(default=None, max_length=2000)


@router.post("/orders/{order_id}/reject")
def reject_order(company_id: str, order_id: str, payload: ReasonPayload,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in APPROVER_ROLES:
        raise HTTPException(403, "Only sales approvers may reject sales orders")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status != "pending_approval":
        raise HTTPException(409, "Only a submitted order can be rejected")
    row.status = "rejected"
    _audit(db, company_id, membership, user, "order_rejected", "sales_order",
           row.id, after={"status": row.status}, reason=payload.reason)
    db.commit()
    db.refresh(row)
    return _order_out(db, row)


# ------------------------------------------------------- stock operations
def _balance(db, company_id, warehouse_id, item_id, bin_id, lock=True):
    stmt = select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse_id,
        InventoryBalance.item_id == item_id,
        InventoryBalance.bin_id == bin_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _reservation_remaining(db, company_id, reservation_id):
    reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.id == reservation_id,
        InventoryMovement.movement_type == "stock_reservation"))
    if reservation is None:
        return None, Decimal(0)
    released = db.scalar(select(func.coalesce(func.sum(
        InventoryMovement.quantity), 0)).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation_id))
    return reservation, _d(reservation.quantity) - _d(released)


def _tracking_remaining(db, company_id, reservation_id):
    """Remaining lot/serial allocations of one reservation."""
    original = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == reservation_id)).all()
    release_ids = select(InventoryMovement.id).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation_id)
    released = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id.in_(release_ids))).all()
    lots, serials = {}, []
    for row in original:
        if row.lot_id:
            lots[row.lot_id] = lots.get(row.lot_id, Decimal(0)) + _d(row.quantity)
        if row.serial_id:
            serials.append(row.serial_id)
    for row in released:
        if row.lot_id:
            lots[row.lot_id] = lots.get(row.lot_id, Decimal(0)) - _d(row.quantity)
        if row.serial_id and row.serial_id in serials:
            serials.remove(row.serial_id)
    return {k: v for k, v in lots.items() if v > 0}, serials


class ConfirmLineAllocations(BaseModel):
    order_line_id: str
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)


class ConfirmOrder(BaseModel):
    warehouse_id: str | None = None
    allocations: list[ConfirmLineAllocations] = Field(default_factory=list)


@router.post("/orders/{order_id}/confirm")
def confirm_order(company_id: str, order_id: str, payload: ConfirmOrder,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Reserve available stock; shortage -> submitted purchase request.

    Concurrency: the order row, its lines and every touched stock
    balance are row-locked (balances in item/bin order) before the
    available quantity is read, so two concurrent confirmations
    cannot reserve the same units twice on PostgreSQL.
    """
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status not in ("approved", "confirmed", "partially_delivered"):
        raise HTTPException(
            409, "Only an approved order can be confirmed for stock reservation")
    warehouse_id = payload.warehouse_id or row.warehouse_id
    if not warehouse_id:
        raise HTTPException(422, "A warehouse is required to confirm the order")
    warehouse = get_warehouse(db, company_id, warehouse_id, lock=True)
    row.warehouse_id = warehouse.id
    lines = _order_lines(db, company_id, row.id, lock=True)
    allocations = {x.order_line_id: x for x in payload.allocations}
    shortages = []
    # Lock balances in a stable order first.
    resolved = []
    for line in sorted(lines, key=lambda x: (x.item_id, x.bin_id or "")):
        item = _item(db, company_id, line.item_id)
        bin_record = (get_inventory_bin(db, company_id, warehouse.id, line.bin_id,
                                        lock=True)
                      if line.bin_id else
                      get_default_bin(db, company_id, warehouse.id, lock=True))
        line.bin_id = bin_record.id
        balance = _balance(db, company_id, warehouse.id, item.id, bin_record.id)
        resolved.append((line, item, bin_record, balance))
    for line, item, bin_record, balance in resolved:
        needed = _d(line.quantity) - _d(line.reserved_quantity)
        if needed <= 0:
            continue
        on_hand = _d(balance.quantity) if balance else Decimal(0)
        reserved_total = get_reserved_quantity(
            db, company_id, warehouse.id, item.id, bin_record.id)
        # Quarantined (quality-held) quantity is never available
        # for sales reservation (batch 6).
        held_total = get_held_quantity(
            db, company_id, warehouse.id, item.id, bin_record.id)
        available = max(on_hand - reserved_total - held_total, Decimal(0))
        # Manufacturing M3: finished goods claimed by other sales
        # demands (approved-trigger automation) are not available to
        # reserve here, so concurrent orders cannot over-allocate.
        from app.procurement.manufacturing_automation_models import (
            ManufacturingDemandAllocation,
            ManufacturingProductionDemand)
        other_claims = Decimal(0)
        for alloc, other_line in db.execute(
                select(ManufacturingDemandAllocation, SalesOrderLine)
                .join(ManufacturingProductionDemand,
                      ManufacturingDemandAllocation.demand_id
                      == ManufacturingProductionDemand.id)
                .join(SalesOrderLine,
                      ManufacturingProductionDemand.sales_order_line_id
                      == SalesOrderLine.id)
                .where(
                    ManufacturingDemandAllocation.company_id == company_id,
                    ManufacturingDemandAllocation.allocation_type
                    == "stock",
                    ManufacturingDemandAllocation.status == "active",
                    ManufacturingProductionDemand.item_id == item.id,
                    ManufacturingProductionDemand.sales_order_line_id
                    != line.id,
                    ManufacturingProductionDemand.status.in_(
                        ("open", "blocked")))).all():
            if alloc.warehouse_id and alloc.warehouse_id != warehouse.id:
                continue
            other_reserved = max(
                _d(other_line.reserved_quantity)
                - _d(other_line.delivered_quantity), Decimal(0))
            other_claims += max(_d(alloc.quantity) - other_reserved,
                                Decimal(0))
        available = max(available - other_claims, Decimal(0))
        tracking = allocations.get(line.id)
        lot_allocations = (
            tracking.lot_allocations if tracking else
            [SimpleNamespace(lot_id=x["lot_id"], quantity=_d(x["quantity"]))
             for x in (line.tracking_allocations or {}).get("lot_allocations", [])])
        serial_ids = (
            tracking.serial_ids if tracking else
            list((line.tracking_allocations or {}).get("serial_ids", [])))
        if item.tracking_mode == "none":
            reserve_qty = min(needed, available)
        else:
            # Tracked stock reserves all-or-nothing: partial lot/serial
            # selection is an explicit warehouse decision, not guessed.
            reserve_qty = needed if available >= needed else Decimal(0)
            if reserve_qty > 0:
                allocated = (
                    sum((_d(x.quantity) for x in lot_allocations), Decimal(0))
                    if item.tracking_mode == "lot"
                    else Decimal(len(serial_ids)))
                # Allocations may cover the whole line while part is
                # already reserved from an earlier confirmation.
                if allocated not in (reserve_qty, _d(line.quantity)):
                    raise HTTPException(
                        422, "Lot/serial allocations must cover the quantity "
                             "being reserved for tracked items")
                if allocated == _d(line.quantity) and reserve_qty < allocated:
                    # Keep only the not-yet-reserved tail.
                    if item.tracking_mode == "serial":
                        serial_ids = serial_ids[-int(reserve_qty):]
                    else:
                        raise HTTPException(
                            422, "Supply lot allocations for the remaining "
                                 "quantity being reserved")
        if reserve_qty > 0:
            movement = InventoryMovement(
                id=_id(), company_id=company_id, warehouse_id=warehouse.id,
                item_id=item.id, bin_id=bin_record.id,
                movement_type="stock_reservation", quantity=reserve_qty,
                reference_type="stock_reservation", reference_id=None,
                notes=f"Sales order {row.order_number} line {line.id}",
                created_by=user.id)
            movement.reference_id = movement.id
            db.add(movement)
            db.flush()
            apply_reservation_tracking(
                db=db, company_id=company_id, item=item,
                warehouse_id=warehouse.id, bin_id=bin_record.id,
                quantity=reserve_qty, movement=movement,
                lot_allocations=lot_allocations, serial_ids=serial_ids)
            line.reserved_quantity = _d(line.reserved_quantity) + reserve_qty
            line.reservation_movement_ids = list(
                line.reservation_movement_ids or []) + [movement.id]
        shortage = needed - reserve_qty
        if shortage > 0:
            shortages.append((line, item, shortage))
    created_requests = []
    for line, item, shortage in shortages:
        # Manufacturing M3: when automation is enabled for a
        # make/make-or-buy item, production covers the shortage;
        # do not also raise a replenishment purchase request.
        from app.procurement.manufacturing_automation import get_config
        from app.procurement.manufacturing_models import (
            ManufacturingProductConfig)
        _auto_config = get_config(db, company_id)
        if _auto_config is not None and _auto_config.enabled:
            _pc = db.scalar(select(ManufacturingProductConfig).where(
                ManufacturingProductConfig.company_id == company_id,
                ManufacturingProductConfig.item_id == item.id))
            if _pc is not None and _pc.procurement_type in (
                    "make", "make_or_buy"):
                continue
        # One open proposal per line: re-confirming must not spam
        # procurement with duplicate requests for the same shortage.
        existing = db.scalar(select(SalesReplenishment).where(
            SalesReplenishment.company_id == company_id,
            SalesReplenishment.order_line_id == line.id,
        ).order_by(SalesReplenishment.created_at.desc()))
        if existing is not None:
            pr = db.scalar(select(PurchaseRequest).where(
                PurchaseRequest.company_id == company_id,
                PurchaseRequest.id == existing.purchase_request_id))
            if pr is not None and pr.status in ("draft", "submitted", "approved"):
                continue
        request_number = (
            f"PR-SO-{row.order_number}-{line.id[:8].upper()}-"
            f"{uuid4().hex[:6].upper()}")
        pr = PurchaseRequest(
            company_id=company_id, request_number=request_number[:60],
            project_id=row.project_id,
            requested_by=user.id, department="Sales",
            description=(
                f"Replenishment for sales order {row.order_number}: "
                f"insufficient stock of {item.name}. Procurement approval "
                "is required; no purchase order is created automatically."),
            priority="high", status="submitted")
        db.add(pr)
        db.flush()
        db.add(PurchaseRequestItem(
            company_id=company_id,
            purchase_request_id=pr.id,
            item_description=f"{item.sku} - {item.name}",
            specification=item.specification, category=item.category,
            quantity=shortage, unit=item.unit,
            currency=row.currency,
            notes=f"Sales order {row.order_number} shortage"))
        db.add(SalesReplenishment(
            company_id=company_id, order_id=row.id, order_line_id=line.id,
            purchase_request_id=pr.id, shortage_quantity=shortage,
            created_by=user.id))
        created_requests.append(pr.request_number)
    if row.status == "approved":
        row.status = "confirmed"
        row.confirmed_at = _now()
    _audit(db, company_id, membership, user, "order_confirmed", "sales_order",
           row.id, after={
               "status": row.status,
               "shortages": [{"order_line_id": x[0].id,
                              "quantity": str(x[2])} for x in shortages],
               "purchase_requests": created_requests})
    if created_requests:
        _notify_roles(
            db, company_id,
            ("procurement_manager", "company_admin"),
            type="sales_replenishment_needed",
            title=f"Stock shortage for sales order {row.order_number}",
            body="A purchase request was submitted for approval: "
                 + ", ".join(created_requests),
            entity_id=row.id, dedupe_prefix="sales-shortage")
    # Manufacturing M3: automation trigger on confirmation
    # (manufactured shortages above skip the replenishment purchase
    # request when automation is enabled; automation never creates
    # a purchase order).
    from app.procurement.manufacturing_automation import (
        maybe_process_on_status)
    maybe_process_on_status(db, company_id, membership, user, row,
                            "confirmed")
    db.commit()
    db.refresh(row)
    out = _order_out(db, row)
    out["shortages"] = [{
        "order_line_id": line.id, "item_id": item.id,
        "shortage_quantity": str(shortage),
    } for line, item, shortage in shortages]
    out["purchase_requests_created"] = created_requests
    return out


@router.post("/orders/{order_id}/cancel")
def cancel_order(company_id: str, order_id: str, payload: ReasonPayload,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status in ("delivered", "cancelled"):
        raise HTTPException(409, f"A {row.status} order cannot be cancelled")
    lines = _order_lines(db, company_id, row.id, lock=True)
    if any(_d(x.delivered_quantity) > 0 for x in lines):
        raise HTTPException(
            409, "An order with deliveries cannot be cancelled; "
                 "use a sales return instead")
    for line in lines:
        item = _item(db, company_id, line.item_id)
        for reservation_id in list(line.reservation_movement_ids or []):
            reservation, remaining = _reservation_remaining(
                db, company_id, reservation_id)
            if reservation is None or remaining <= 0:
                continue
            release = InventoryMovement(
                id=_id(), company_id=company_id,
                warehouse_id=reservation.warehouse_id, item_id=item.id,
                bin_id=reservation.bin_id,
                movement_type="stock_reservation_release", quantity=remaining,
                reference_type="stock_reservation",
                reference_id=reservation.id,
                notes=f"Sales order {row.order_number} cancelled",
                created_by=user.id)
            db.add(release)
            db.flush()
            apply_reservation_release_tracking(
                db=db, company_id=company_id, item=item,
                reservation=reservation, release_movement=release)
        line.reserved_quantity = Decimal(0)
    before = {"status": row.status}
    row.status = "cancelled"
    row.cancelled_by = user.id
    row.cancelled_at = _now()
    row.cancel_reason = payload.reason
    _audit(db, company_id, membership, user, "order_cancelled", "sales_order",
           row.id, before=before, after={"status": "cancelled"},
           reason=payload.reason)
    # Manufacturing M3: stop unstarted production only; protect
    # consumed/completed work with a surplus-review flag.
    from app.procurement.manufacturing_automation import (
        handle_sales_order_cancel)
    handle_sales_order_cancel(db, company_id, membership, user, row)
    db.commit()
    db.refresh(row)
    return _order_out(db, row)


class OrderLineQuantityUpdate(BaseModel):
    order_line_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class OrderUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    notes: str | None = Field(default=None, max_length=4000)
    requested_delivery_date: date | None = None
    lines: list[OrderLineQuantityUpdate] = Field(default_factory=list)


@router.patch("/orders/{order_id}")
def update_order(company_id: str, order_id: str, payload: OrderUpdate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Modify an order (line quantities / required date / notes).

    Quantities may not drop below delivered quantity; excess
    reservations are released when a confirmed line shrinks.
    Manufacturing automation then recalculates demand, adjusting
    unstarted production and requiring planner approval when
    released/started production is affected (M3).
    """
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status in ("delivered", "cancelled"):
        raise HTTPException(
            409, f"A {row.status} order cannot be modified")
    lines = {x.id: x for x in _order_lines(db, company_id, row.id,
                                            lock=True)}
    changes = []
    for entry in payload.lines:
        line = lines.get(entry.order_line_id)
        if line is None:
            raise HTTPException(
                422, "Order line does not belong to this order")
        new_qty = _d(entry.quantity)
        if new_qty < _d(line.delivered_quantity):
            raise HTTPException(
                409, "Quantity cannot drop below the delivered quantity")
        if new_qty == _d(line.quantity):
            continue
        changes.append({"order_line_id": line.id,
                        "old_quantity": str(line.quantity),
                        "new_quantity": str(new_qty)})
        # Release reservations above the new undelivered quantity.
        excess_reserved = (_d(line.reserved_quantity)
                           - _d(line.delivered_quantity)
                           - max(new_qty - _d(line.delivered_quantity),
                                 Decimal(0)))
        if excess_reserved > 0:
            item = _item(db, company_id, line.item_id)
            for reservation_id in list(
                    line.reservation_movement_ids or []):
                if excess_reserved <= 0:
                    break
                reservation, remaining = _reservation_remaining(
                    db, company_id, reservation_id)
                if reservation is None or remaining <= 0:
                    continue
                chunk = min(remaining, excess_reserved)
                release = InventoryMovement(
                    id=_id(), company_id=company_id,
                    warehouse_id=reservation.warehouse_id,
                    item_id=item.id, bin_id=reservation.bin_id,
                    movement_type="stock_reservation_release",
                    quantity=chunk, reference_type="stock_reservation",
                    reference_id=reservation.id,
                    notes=f"Sales order {row.order_number} modified",
                    created_by=user.id)
                db.add(release)
                db.flush()
                apply_reservation_release_tracking(
                    db=db, company_id=company_id, item=item,
                    reservation=reservation, release_movement=release)
                excess_reserved -= chunk
            line.reserved_quantity = max(
                _d(line.reserved_quantity)
                - (max(_d(line.reserved_quantity)
                       - _d(line.delivered_quantity)
                       - max(new_qty - _d(line.delivered_quantity),
                             Decimal(0)), Decimal(0))),
                _d(line.delivered_quantity))
        line.quantity = new_qty
        gross = _q4(new_qty * _d(line.unit_price))
        if _d(line.discount_amount) > gross:
            line.discount_amount = gross
        taxable = gross - _d(line.discount_amount)
        line.tax_amount = _q4(
            taxable * _d(line.tax_rate_percent) / Decimal(100))
        line.line_total = taxable + _d(line.tax_amount)
    if payload.notes is not None:
        row.notes = payload.notes
    if payload.requested_delivery_date is not None:
        row.requested_delivery_date = payload.requested_delivery_date
    all_lines = list(lines.values())
    row.subtotal = sum((_q4(_d(x.quantity) * _d(x.unit_price))
                        for x in all_lines), Decimal(0))
    row.discount_total = sum((_d(x.discount_amount) for x in all_lines),
                             Decimal(0))
    row.tax_total = sum((_d(x.tax_amount) for x in all_lines), Decimal(0))
    row.total_amount = sum((_d(x.line_total) for x in all_lines),
                           Decimal(0))
    db.flush()
    _audit(db, company_id, membership, user, "order_modified",
           "sales_order", row.id,
           after={"changes": changes,
                  "requested_delivery_date":
                      str(row.requested_delivery_date or "")})
    from app.procurement.manufacturing_automation import (
        handle_sales_order_change)
    automation = handle_sales_order_change(
        db, company_id, membership, user, row)
    db.commit()
    db.refresh(row)
    out = _order_out(db, row)
    out["automation"] = automation
    return out


class DeliveryLineInput(BaseModel):
    order_line_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class DeliveryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    delivery_number: str = Field(min_length=1, max_length=60)
    delivery_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    lines: list[DeliveryLineInput] = Field(min_length=1, max_length=200)


@router.post("/orders/{order_id}/deliveries", status_code=201)
def create_delivery(company_id: str, order_id: str, payload: DeliveryCreate,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Partial delivery: issue reserved stock through inventory.

    Each chunk creates the existing ``issue`` movement (+ WAC cost /
    GL draft via ``issue_cost``) and releases the same quantity from
    the reservation, mirroring reservation fulfillment, so on-hand
    and reserved both drop exactly once.
    """
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status not in ("confirmed", "partially_delivered"):
        raise HTTPException(409, "Only a confirmed order can be delivered")
    if not row.warehouse_id:
        raise HTTPException(409, "Order has no warehouse")
    warehouse = get_warehouse(db, company_id, row.warehouse_id, lock=True)
    lines = {x.id: x for x in _order_lines(db, company_id, row.id, lock=True)}
    if len({x.order_line_id for x in payload.lines}) != len(payload.lines):
        raise HTTPException(422, "Each order line may appear once per delivery")
    delivery = SalesDelivery(
        company_id=company_id, order_id=row.id, warehouse_id=warehouse.id,
        delivery_number=payload.delivery_number.strip(),
        delivery_date=payload.delivery_date or date.today(),
        status="posted", notes=payload.notes, created_by=user.id)
    db.add(delivery)
    db.flush()
    out_lines = []
    for entry in payload.lines:
        line = lines.get(entry.order_line_id)
        if line is None:
            raise HTTPException(422, "Delivery line does not belong to this order")
        quantity = _d(entry.quantity)
        undelivered = _d(line.quantity) - _d(line.delivered_quantity)
        reserved_remaining = _d(line.reserved_quantity) - _d(line.delivered_quantity)
        if quantity > undelivered:
            raise HTTPException(409, "Delivery quantity exceeds the undelivered quantity")
        if quantity > reserved_remaining:
            raise HTTPException(
                409, "Delivery quantity exceeds reserved stock; confirm the "
                     "order again after replenishment")
        item = _item(db, company_id, line.item_id)
        remaining_to_issue = quantity
        movement_ids = []
        for reservation_id in list(line.reservation_movement_ids or []):
            if remaining_to_issue <= 0:
                break
            reservation, remaining = _reservation_remaining(
                db, company_id, reservation_id)
            if reservation is None or remaining <= 0:
                continue
            chunk = min(remaining, remaining_to_issue)
            balance = _balance(db, company_id, warehouse.id, item.id,
                               reservation.bin_id)
            if balance is None or _d(balance.quantity) < chunk:
                raise HTTPException(
                    409, "On-hand stock is lower than the reserved quantity; "
                         "reconcile stock before delivery")
            # A reservation made before a quality hold must not let
            # quarantined units ship: deliverable stock at this bin
            # is on-hand minus active quality holds (batch 6).
            held_qty = get_held_quantity(
                db, company_id, warehouse.id, item.id, reservation.bin_id)
            if chunk > _d(balance.quantity) - held_qty:
                raise HTTPException(
                    409, "Delivery is blocked by an active quality "
                         "quarantine hold on this stock; a quality "
                         "manager disposition is required")
            lots, serials = _tracking_remaining(db, company_id, reservation.id)
            allocations = []
            if item.tracking_mode == "lot":
                left = chunk
                for lot_id, lot_qty in lots.items():
                    if left <= 0:
                        break
                    take = min(lot_qty, left)
                    lot = db.scalar(select(InventoryLot).where(
                        InventoryLot.company_id == company_id,
                        InventoryLot.id == lot_id,
                        InventoryLot.item_id == item.id).with_for_update())
                    if lot is None:
                        raise HTTPException(409, "A reserved lot is no longer valid")
                    if lot.expiry_date and lot.expiry_date.date() < date.today():
                        raise HTTPException(
                            409, f"Expired lot '{lot.lot_number}' cannot be delivered")
                    lot_balance = db.scalar(select(InventoryLotBalance).where(
                        InventoryLotBalance.company_id == company_id,
                        InventoryLotBalance.warehouse_id == warehouse.id,
                        InventoryLotBalance.item_id == item.id,
                        InventoryLotBalance.bin_id == reservation.bin_id,
                        InventoryLotBalance.lot_id == lot_id).with_for_update())
                    if lot_balance is None or _d(lot_balance.quantity) < take:
                        raise HTTPException(409, "Reserved lot balance is insufficient")
                    lot_balance.quantity = _d(lot_balance.quantity) - take
                    allocations.append((lot_id, None, take))
                    left -= take
                if left > 0:
                    raise HTTPException(409, "Reserved lot allocations do not cover the delivery")
            elif item.tracking_mode == "serial":
                if chunk != chunk.to_integral_value() or len(serials) < int(chunk):
                    raise HTTPException(409, "Reserved serials do not cover the delivery")
                chosen = serials[:int(chunk)]
                records = db.scalars(select(InventorySerial).where(
                    InventorySerial.company_id == company_id,
                    InventorySerial.item_id == item.id,
                    InventorySerial.id.in_(chosen)).with_for_update()).all()
                if len(records) != len(chosen) or any(
                        x.status != "reserved" for x in records):
                    raise HTTPException(409, "A reserved serial is no longer reserved")
                allocations = [(None, x.id, Decimal(1)) for x in records]
                serial_records = records
            issue = InventoryMovement(
                id=_id(), company_id=company_id, warehouse_id=warehouse.id,
                item_id=item.id, bin_id=reservation.bin_id,
                movement_type="issue", quantity=chunk,
                reference_type="stock_issue", reference_id=None,
                notes=f"Sales delivery {delivery.delivery_number} "
                      f"order {row.order_number}",
                created_by=user.id)
            issue.reference_id = issue.id
            release = InventoryMovement(
                id=_id(), company_id=company_id, warehouse_id=warehouse.id,
                item_id=item.id, bin_id=reservation.bin_id,
                movement_type="stock_reservation_release", quantity=chunk,
                reference_type="stock_reservation",
                reference_id=reservation.id,
                notes=f"Delivered by sales delivery {delivery.delivery_number}",
                created_by=user.id)
            db.add_all([issue, release])
            db.flush()
            balance.quantity = _d(balance.quantity) - chunk
            for lot_id, serial_id, amount in allocations:
                db.add(InventoryMovementTracking(
                    company_id=company_id, movement_id=release.id,
                    lot_id=lot_id, serial_id=serial_id, quantity=amount))
                db.add(InventoryMovementTracking(
                    company_id=company_id, movement_id=issue.id,
                    lot_id=lot_id, serial_id=serial_id, quantity=amount))
            if item.tracking_mode == "serial":
                for serial in serial_records:
                    serial.status = "issued"
                    serial.current_warehouse_id = None
                    serial.current_bin_id = None
                    serial.last_movement_id = issue.id
            db.flush()  # costing reconciles against physical balance
            issue_cost(db, company_id=company_id, warehouse_id=warehouse.id,
                       item_id=item.id, movement=issue, quantity=chunk,
                       user_id=user.id)
            movement_ids.append(issue.id)
            remaining_to_issue -= chunk
        if remaining_to_issue > 0:
            raise HTTPException(409, "Reservations do not cover the delivery quantity")
        line.delivered_quantity = _d(line.delivered_quantity) + quantity
        db.add(SalesDeliveryLine(
            company_id=company_id, delivery_id=delivery.id,
            order_line_id=line.id, quantity=quantity,
            movement_ids=movement_ids))
        out_lines.append({"order_line_id": line.id, "quantity": str(quantity),
                          "movement_ids": movement_ids})
    all_lines = list(lines.values())
    row.status = (
        "delivered" if all(_d(x.delivered_quantity) >= _d(x.quantity)
                           for x in all_lines)
        else "partially_delivered")
    _audit(db, company_id, membership, user, "delivery_posted", "sales_order",
           row.id, after={"delivery_id": delivery.id,
                          "delivery_number": delivery.delivery_number,
                          "status": row.status, "lines": out_lines})
    _commit(db, "Delivery number already exists in this company")
    return {
        "id": delivery.id, "delivery_number": delivery.delivery_number,
        "order_id": row.id, "warehouse_id": warehouse.id,
        "delivery_date": delivery.delivery_date, "status": delivery.status,
        "order_status": row.status, "lines": out_lines,
    }


@router.get("/orders/{order_id}/deliveries")
def list_deliveries(company_id: str, order_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    _get_order(db, company_id, order_id)
    rows = db.scalars(select(SalesDelivery).where(
        SalesDelivery.company_id == company_id,
        SalesDelivery.order_id == order_id,
    ).order_by(SalesDelivery.created_at)).all()
    result = []
    for delivery in rows:
        lines = db.scalars(select(SalesDeliveryLine).where(
            SalesDeliveryLine.company_id == company_id,
            SalesDeliveryLine.delivery_id == delivery.id)).all()
        result.append({
            "id": delivery.id, "delivery_number": delivery.delivery_number,
            "delivery_date": delivery.delivery_date, "status": delivery.status,
            "warehouse_id": delivery.warehouse_id,
            "lines": [{"order_line_id": x.order_line_id,
                       "quantity": str(x.quantity),
                       "movement_ids": list(x.movement_ids or [])}
                      for x in lines],
        })
    return result


# ------------------------------------------------------ invoices/payments
class InvoiceLineQuantity(BaseModel):
    order_line_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class SalesInvoiceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_number: str = Field(min_length=1, max_length=60)
    invoice_date: date | None = None
    due_date: date | None = None
    exchange_rate: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=8)
    notes: str | None = Field(default=None, max_length=4000)
    lines: list[InvoiceLineQuantity] = Field(min_length=1, max_length=200)


def _share(total: Decimal, quantity: Decimal, ordered: Decimal,
           already: Decimal, already_shared: Decimal) -> Decimal:
    """Proportional share with exact residual on the final quantity."""
    if already + quantity >= ordered:
        return total - already_shared
    return _q4(total * quantity / ordered)


@router.post("/orders/{order_id}/invoices", status_code=201)
def create_sales_invoice(company_id: str, order_id: str,
                         payload: SalesInvoiceCreate,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """Create a (partial) AR invoice for delivered, uninvoiced quantity.

    The invoice itself is created by AR's own creation path (tax
    snapshots, credit-limit-at-issue, GL draft on issue); sales only
    links it to the order and tracks invoiced quantity, in the same
    transaction. Sales roles may draft it; finance issues/posts.
    """
    membership = _access(db, company_id, user, "read")
    if membership.role not in (
            "sales_manager", "sales_user") + FINANCE_ROLES + ("general_manager",):
        raise HTTPException(403, "Your role may not create sales invoices")
    row = _get_order(db, company_id, order_id, lock=True)
    if row.status in ("draft", "pending_approval", "rejected", "cancelled"):
        raise HTTPException(409, "Only a confirmed order can be invoiced")
    lines = {x.id: x for x in _order_lines(db, company_id, row.id, lock=True)}
    if len({x.order_line_id for x in payload.lines}) != len(payload.lines):
        raise HTTPException(422, "Each order line may appear once per invoice")
    ar_lines, prepared = [], []
    for entry in payload.lines:
        line = lines.get(entry.order_line_id)
        if line is None:
            raise HTTPException(422, "Invoice line does not belong to this order")
        quantity = _d(entry.quantity)
        invoiceable = (_d(line.delivered_quantity) - _d(line.returned_quantity)
                       - _d(line.invoiced_quantity))
        if quantity > invoiceable:
            raise HTTPException(
                409, "Invoice quantity exceeds delivered, uninvoiced quantity")
        # Shares already invoiced, for exact residual allocation.
        prior_links = db.scalars(select(SalesInvoiceLineLink).where(
            SalesInvoiceLineLink.company_id == company_id,
            SalesInvoiceLineLink.order_line_id == line.id)).all()
        prior_ar_lines = {}
        if prior_links:
            for ar_line in db.scalars(select(ARInvoiceLine).where(
                    ARInvoiceLine.company_id == company_id,
                    ARInvoiceLine.id.in_(
                        [x.ar_invoice_line_id for x in prior_links]))).all():
                prior_ar_lines[ar_line.id] = ar_line
        prior_discount = sum(
            (_d(prior_ar_lines[x.ar_invoice_line_id].discount_amount)
             for x in prior_links if x.ar_invoice_line_id in prior_ar_lines),
            Decimal(0))
        prior_tax = sum(
            (_d(prior_ar_lines[x.ar_invoice_line_id].tax_amount)
             for x in prior_links if x.ar_invoice_line_id in prior_ar_lines),
            Decimal(0))
        ordered = _d(line.quantity)
        already = _d(line.invoiced_quantity)
        discount_share = _share(_d(line.discount_amount), quantity, ordered,
                                already, prior_discount)
        ar_line = ar_module.InvoiceLineInput(
            description=line.description, quantity=quantity, unit=line.unit,
            unit_price=_d(line.unit_price),
            discount_amount=discount_share,
            tax_code_id=line.tax_code_id,
            tax_amount=(Decimal(0) if line.tax_code_id else _share(
                _d(line.tax_amount), quantity, ordered, already, prior_tax)))
        ar_lines.append(ar_line)
        prepared.append((line, quantity))
    invoice_out = ar_module.create_invoice_record(
        company_id,
        ar_module.InvoiceCreate(
            customer_id=row.customer_id,
            invoice_number=payload.invoice_number.strip(),
            invoice_date=payload.invoice_date or date.today(),
            due_date=payload.due_date, currency=row.currency,
            exchange_rate=payload.exchange_rate or _d(row.exchange_rate),
            notes=payload.notes or f"Sales order {row.order_number}",
            lines=ar_lines),
        user, db, commit=False)
    link = SalesInvoiceLink(
        company_id=company_id, order_id=row.id,
        ar_invoice_id=invoice_out["id"], created_by=user.id)
    db.add(link)
    db.flush()
    # Match AR lines back to order lines by content (AR returns its
    # lines sorted by id, not insertion order); identical lines are
    # interchangeable for quantity tracking.
    unmatched = list(invoice_out["lines"])
    matched = []
    for line, quantity in prepared:
        match = next(
            (x for x in unmatched
             if x["description"] == line.description
             and _d(x["quantity"]) == quantity
             and _d(x["unit_price"]) == _d(line.unit_price)), None)
        if match is None:
            raise HTTPException(409, "Created AR invoice lines do not "
                                     "reconcile to the sales order")
        unmatched.remove(match)
        matched.append(match)
    for (line, quantity), ar_line_out in zip(prepared, matched):
        db.add(SalesInvoiceLineLink(
            company_id=company_id, sales_invoice_link_id=link.id,
            order_line_id=line.id, ar_invoice_line_id=ar_line_out["id"],
            quantity=quantity))
        line.invoiced_quantity = _d(line.invoiced_quantity) + quantity
    _audit(db, company_id, membership, user, "sales_invoice_created",
           "sales_order", row.id,
           after={"ar_invoice_id": invoice_out["id"],
                  "invoice_number": payload.invoice_number})
    _commit(db, "Invoice number already exists in this company")
    return {"order_id": row.id, "invoice": invoice_out,
            "message": "Draft AR invoice created; finance must issue and "
                       "post it through Accounts Receivable / GL."}


@router.post("/orders/{order_id}/invoices/{ar_invoice_id}/issue")
def issue_sales_invoice(company_id: str, order_id: str, ar_invoice_id: str,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """Finance issue: delegates to AR issue (credit limit, SoD, GL draft)."""
    membership = _finance_access(db, company_id, user)
    row = _get_order(db, company_id, order_id)
    link = db.scalar(select(SalesInvoiceLink).where(
        SalesInvoiceLink.company_id == company_id,
        SalesInvoiceLink.order_id == row.id,
        SalesInvoiceLink.ar_invoice_id == ar_invoice_id))
    if link is None:
        raise HTTPException(404, "Invoice is not linked to this sales order")
    result = ar_module.issue_invoice(company_id, ar_invoice_id, user, db)
    _audit(db, company_id, membership, user, "sales_invoice_issued",
           "sales_order", row.id, after={"ar_invoice_id": ar_invoice_id})
    db.commit()
    return result


@router.get("/orders/{order_id}/payments")
def list_order_payments(company_id: str, order_id: str,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """Receipt allocations against this order's AR invoices."""
    _access(db, company_id, user, "read")
    row = _get_order(db, company_id, order_id)
    invoice_ids = list(db.scalars(select(SalesInvoiceLink.ar_invoice_id).where(
        SalesInvoiceLink.company_id == company_id,
        SalesInvoiceLink.order_id == row.id)).all())
    if not invoice_ids:
        return []
    allocations = db.scalars(select(ARPaymentAllocation).where(
        ARPaymentAllocation.company_id == company_id,
        ARPaymentAllocation.invoice_id.in_(invoice_ids))).all()
    result = []
    for allocation in allocations:
        payment = db.scalar(select(ARPayment).where(
            ARPayment.company_id == company_id,
            ARPayment.id == allocation.payment_id))
        if payment is None:
            continue
        result.append({
            "payment_id": payment.id,
            "payment_reference": payment.payment_reference,
            "payment_date": payment.payment_date,
            "currency": payment.currency, "amount": str(payment.amount),
            "allocated_amount": str(allocation.amount),
            "invoice_id": allocation.invoice_id, "status": payment.status,
            "journal_entry_id": payment.journal_entry_id,
        })
    return result


@router.post("/orders/{order_id}/payments", status_code=201)
def record_order_payment(company_id: str, order_id: str,
                         payload: ar_module.PaymentCreate,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """Customer payment allocation via the existing AR receipt flow."""
    membership = _finance_access(db, company_id, user)
    row = _get_order(db, company_id, order_id)
    if payload.customer_id != row.customer_id:
        raise HTTPException(422, "Payment customer does not match the order")
    invoice_ids = set(db.scalars(select(SalesInvoiceLink.ar_invoice_id).where(
        SalesInvoiceLink.company_id == company_id,
        SalesInvoiceLink.order_id == row.id)).all())
    if any(x.invoice_id not in invoice_ids for x in payload.allocations):
        raise HTTPException(
            422, "Allocations must reference invoices of this sales order")
    result = ar_module.record_payment(company_id, payload, user, db)
    _audit(db, company_id, membership, user, "sales_payment_recorded",
           "sales_order", row.id,
           after={"payment_id": result["id"],
                  "reference": payload.payment_reference})
    db.commit()
    return result


# ---------------------------------------------------------------- returns
class ReturnLineInput(BaseModel):
    order_line_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)


class ReturnCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    return_number: str = Field(min_length=1, max_length=60)
    return_date: date | None = None
    reason: str | None = Field(default=None, max_length=2000)
    lines: list[ReturnLineInput] = Field(min_length=1, max_length=200)


@router.post("/orders/{order_id}/returns", status_code=201)
def create_return(company_id: str, order_id: str, payload: ReturnCreate,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Sales return: restock through inventory ``stock_return`` movements.

    The financial side is a separate finance step: an AR credit note
    linked via ``POST /returns/{id}/credit-note`` once the original
    invoice is posted.
    """
    membership = _access(db, company_id, user, "update")
    row = _get_order(db, company_id, order_id, lock=True)
    result = post_sales_return(db, company_id, row, payload, user, membership)
    _commit(db, "Return number already exists in this company")
    return result


def post_sales_return(db, company_id, row, payload, user, membership):
    """Post a sales return in the caller's transaction (no commit).

    Shared by the sales endpoint above and Customer Service RMA
    execution (batch M4), which authorizes through its own workflow
    (CS manager authorization + inspection/verification) instead of
    the sales ``update`` action. Stock, tracking, costing and audit
    behaviour are identical either way.
    """
    if row.status not in ("partially_delivered", "delivered"):
        raise HTTPException(409, "Only a delivered order can have returns")
    warehouse = get_warehouse(db, company_id, row.warehouse_id, lock=True)
    lines = {x.id: x for x in _order_lines(db, company_id, row.id, lock=True)}
    if len({x.order_line_id for x in payload.lines}) != len(payload.lines):
        raise HTTPException(422, "Each order line may appear once per return")
    sales_return = SalesReturn(
        company_id=company_id, order_id=row.id, warehouse_id=warehouse.id,
        return_number=payload.return_number.strip(),
        return_date=payload.return_date or date.today(), status="posted",
        reason=payload.reason, created_by=user.id)
    db.add(sales_return)
    db.flush()
    out_lines = []
    for entry in payload.lines:
        line = lines.get(entry.order_line_id)
        if line is None:
            raise HTTPException(422, "Return line does not belong to this order")
        quantity = _d(entry.quantity)
        returnable = _d(line.delivered_quantity) - _d(line.returned_quantity)
        if quantity > returnable:
            raise HTTPException(409, "Return quantity exceeds delivered quantity")
        item = _item(db, company_id, line.item_id)
        # FIFO over this line's delivery issue movements.
        delivery_lines = db.scalars(select(SalesDeliveryLine).where(
            SalesDeliveryLine.company_id == company_id,
            SalesDeliveryLine.order_line_id == line.id,
        ).order_by(SalesDeliveryLine.id)).all()
        issue_ids = [mid for dl in delivery_lines
                     for mid in (dl.movement_ids or [])]
        remaining_to_return = quantity
        movement_ids = []
        lot_pool = {x.lot_id: _d(x.quantity) for x in entry.lot_allocations}
        serial_pool = list(entry.serial_ids)
        for issue_id in issue_ids:
            if remaining_to_return <= 0:
                break
            issue = db.scalar(select(InventoryMovement).where(
                InventoryMovement.company_id == company_id,
                InventoryMovement.id == issue_id,
                InventoryMovement.movement_type == "issue").with_for_update())
            if issue is None:
                continue
            returned_before = _d(db.scalar(select(func.coalesce(func.sum(
                InventoryMovement.quantity), 0)).where(
                InventoryMovement.company_id == company_id,
                InventoryMovement.movement_type == "stock_return",
                InventoryMovement.reference_type == "stock_issue",
                InventoryMovement.reference_id == issue.id)))
            chunk = min(_d(issue.quantity) - returned_before,
                        remaining_to_return)
            if chunk <= 0:
                continue
            bin_record = get_inventory_bin(
                db, company_id, warehouse.id, issue.bin_id, lock=True) \
                if issue.bin_id else get_default_bin(
                    db, company_id, warehouse.id, lock=True)
            balance = _balance(db, company_id, warehouse.id, item.id,
                               bin_record.id)
            if balance is None:
                balance = InventoryBalance(
                    company_id=company_id, warehouse_id=warehouse.id,
                    item_id=item.id, bin_id=bin_record.id, quantity=Decimal(0))
                db.add(balance)
                db.flush()
            balance.quantity = _d(balance.quantity) + chunk
            movement = InventoryMovement(
                id=_id(), company_id=company_id, warehouse_id=warehouse.id,
                item_id=item.id, bin_id=bin_record.id,
                movement_type="stock_return", quantity=chunk,
                reference_type="stock_issue", reference_id=issue.id,
                notes=f"Sales return {sales_return.return_number} "
                      f"order {row.order_number}",
                created_by=user.id)
            db.add(movement)
            db.flush()
            if item.tracking_mode == "lot":
                allocations = []
                if lot_pool:
                    left = chunk
                    for lot_id in list(lot_pool):
                        if left <= 0:
                            break
                        take = min(lot_pool[lot_id], left)
                        allocations.append(SimpleNamespace(
                            lot_id=lot_id, quantity=take))
                        lot_pool[lot_id] -= take
                        left -= take
                    if left > 0:
                        raise HTTPException(
                            422, "Lot allocations do not cover the return")
                else:
                    # Default: the lots this issue actually delivered,
                    # net of earlier returns against it.
                    issued_rows = db.scalars(
                        select(InventoryMovementTracking).where(
                            InventoryMovementTracking.company_id == company_id,
                            InventoryMovementTracking.movement_id == issue.id)
                    ).all()
                    returned_rows = db.scalars(
                        select(InventoryMovementTracking).join(
                            InventoryMovement,
                            (InventoryMovement.id
                             == InventoryMovementTracking.movement_id)
                            & (InventoryMovement.company_id
                               == InventoryMovementTracking.company_id),
                        ).where(
                            InventoryMovementTracking.company_id == company_id,
                            InventoryMovement.movement_type == "stock_return",
                            InventoryMovement.reference_id == issue.id)
                    ).all()
                    pool = {}
                    for tracked in issued_rows:
                        if tracked.lot_id:
                            pool[tracked.lot_id] = pool.get(
                                tracked.lot_id, Decimal(0)) + _d(tracked.quantity)
                    for tracked in returned_rows:
                        if tracked.lot_id:
                            pool[tracked.lot_id] = pool.get(
                                tracked.lot_id, Decimal(0)) - _d(tracked.quantity)
                    left = chunk
                    for lot_id, available in pool.items():
                        if left <= 0:
                            break
                        take = min(max(available, Decimal(0)), left)
                        if take > 0:
                            allocations.append(SimpleNamespace(
                                lot_id=lot_id, quantity=take))
                            left -= take
                    if left > 0:
                        raise HTTPException(
                            409, "Delivered lot allocations do not cover the return")
                apply_return_tracking(
                    db=db, company_id=company_id, item=item,
                    issue_movement_id=issue.id, warehouse_id=warehouse.id,
                    bin_id=bin_record.id, quantity=chunk, movement=movement,
                    lot_allocations=allocations, serial_ids=[])
            elif item.tracking_mode == "serial":
                if chunk != chunk.to_integral_value():
                    raise HTTPException(422, "Serial returns must be whole units")
                if serial_pool:
                    chosen, serial_pool = (serial_pool[:int(chunk)],
                                           serial_pool[int(chunk):])
                    if len(chosen) != int(chunk):
                        raise HTTPException(
                            422, "Serial selections do not cover the return")
                else:
                    issued_serials = [x.serial_id for x in db.scalars(
                        select(InventoryMovementTracking).where(
                            InventoryMovementTracking.company_id == company_id,
                            InventoryMovementTracking.movement_id == issue.id)
                    ).all() if x.serial_id]
                    returned_serials = {x.serial_id for x in db.scalars(
                        select(InventoryMovementTracking).join(
                            InventoryMovement,
                            (InventoryMovement.id
                             == InventoryMovementTracking.movement_id)
                            & (InventoryMovement.company_id
                               == InventoryMovementTracking.company_id),
                        ).where(
                            InventoryMovementTracking.company_id == company_id,
                            InventoryMovement.movement_type == "stock_return",
                            InventoryMovement.reference_id == issue.id)
                    ).all() if x.serial_id}
                    chosen = [s for s in issued_serials
                              if s not in returned_serials][:int(chunk)]
                    if len(chosen) != int(chunk):
                        raise HTTPException(
                            409, "Delivered serials do not cover the return")
                apply_return_tracking(
                    db=db, company_id=company_id, item=item,
                    issue_movement_id=issue.id, warehouse_id=warehouse.id,
                    bin_id=bin_record.id, quantity=chunk, movement=movement,
                    lot_allocations=[], serial_ids=chosen)
            else:
                apply_return_tracking(
                    db=db, company_id=company_id, item=item,
                    issue_movement_id=issue.id, warehouse_id=warehouse.id,
                    bin_id=bin_record.id, quantity=chunk, movement=movement,
                    lot_allocations=[], serial_ids=[])
            db.flush()  # costing reconciles against physical balance
            return_cost(db, company_id=company_id, warehouse_id=warehouse.id,
                        item_id=item.id, movement=movement,
                        issue_movement_id=issue.id, quantity=chunk,
                        user_id=user.id)
            movement_ids.append(movement.id)
            remaining_to_return -= chunk
        if remaining_to_return > 0:
            raise HTTPException(409, "Deliveries do not cover the return quantity")
        line.returned_quantity = _d(line.returned_quantity) + quantity
        db.add(SalesReturnLine(
            company_id=company_id, return_id=sales_return.id,
            order_line_id=line.id, quantity=quantity,
            movement_ids=movement_ids))
        out_lines.append({"order_line_id": line.id, "quantity": str(quantity),
                          "movement_ids": movement_ids})
    _audit(db, company_id, membership, user, "return_posted", "sales_order",
           row.id, after={"return_id": sales_return.id,
                          "return_number": sales_return.return_number,
                          "lines": out_lines}, reason=payload.reason)
    db.flush()
    return {
        "id": sales_return.id, "return_number": sales_return.return_number,
        "order_id": row.id, "status": sales_return.status,
        "return_date": sales_return.return_date, "lines": out_lines,
        "credit_note_id": None,
    }


class CreditNoteForReturn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_id: str
    credit_note_number: str = Field(min_length=1, max_length=60)
    credit_note_date: date | None = None
    reason_note: str | None = Field(default=None, max_length=4000)


@router.post("/returns/{return_id}/credit-note", status_code=201)
def credit_note_for_return(company_id: str, return_id: str,
                           payload: CreditNoteForReturn,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    """Finance: AR credit note for a posted sales return.

    Delegates to AR's credit-note creation (posted-invoice, quantity
    and balance guards, tax snapshot reversal); sales only maps the
    return lines onto the invoice lines and links the documents.
    """
    membership = _finance_access(db, company_id, user)
    sales_return = db.scalar(select(SalesReturn).where(
        SalesReturn.company_id == company_id,
        SalesReturn.id == return_id).with_for_update())
    if sales_return is None:
        raise HTTPException(404, "Sales return not found")
    result = create_credit_note_for_return(
        db, company_id, sales_return, payload, user, membership)
    db.commit()
    return result


def create_credit_note_for_return(db, company_id, sales_return, payload,
                                  user, membership):
    """AR credit note for a posted sales return (no final commit here;
    AR's own creation commits its draft, as before). Shared with the
    Customer Service refund flow (batch M4), where a finance user
    approves and executes this step. Caller commits the linkage.
    """
    if sales_return.credit_note_id:
        raise HTTPException(409, "Return already has a credit note")
    link = db.scalar(select(SalesInvoiceLink).where(
        SalesInvoiceLink.company_id == company_id,
        SalesInvoiceLink.order_id == sales_return.order_id,
        SalesInvoiceLink.ar_invoice_id == payload.invoice_id))
    if link is None:
        raise HTTPException(422, "Invoice is not linked to this return's order")
    return_lines = db.scalars(select(SalesReturnLine).where(
        SalesReturnLine.company_id == company_id,
        SalesReturnLine.return_id == sales_return.id)).all()
    credit_lines = []
    for return_line in return_lines:
        line_links = db.scalars(select(SalesInvoiceLineLink).where(
            SalesInvoiceLineLink.company_id == company_id,
            SalesInvoiceLineLink.sales_invoice_link_id == link.id,
            SalesInvoiceLineLink.order_line_id == return_line.order_line_id,
        )).all()
        remaining = _d(return_line.quantity)
        for line_link in line_links:
            if remaining <= 0:
                break
            take = min(_d(line_link.quantity), remaining)
            credit_lines.append(ar_module.CreditNoteLineInput(
                invoice_line_id=line_link.ar_invoice_line_id, quantity=take))
            remaining -= take
        if remaining > 0:
            raise HTTPException(
                409, "Returned quantity was not invoiced on this invoice; "
                     "credit it against the invoice that billed it")
    result = ar_module.create_credit_note(
        company_id,
        ar_module.CreditNoteCreate(
            invoice_id=payload.invoice_id,
            credit_note_number=payload.credit_note_number.strip(),
            credit_note_date=payload.credit_note_date or date.today(),
            reason="sales_return",
            reason_note=payload.reason_note
            or f"Sales return {sales_return.return_number}",
            lines=credit_lines),
        user, db)
    sales_return.credit_note_id = result["id"]
    sales_return.status = "credit_note_created"
    _audit(db, company_id, membership, user, "return_credit_note_created",
           "sales_order", sales_return.order_id,
           after={"return_id": sales_return.id,
                  "credit_note_id": result["id"]})
    db.flush()
    return {"return_id": sales_return.id, "credit_note": result,
            "message": "Draft AR credit note created; independent finance "
                       "approval and GL posting remain in AR/GL."}


@router.get("/orders/{order_id}/returns")
def list_returns(company_id: str, order_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    _get_order(db, company_id, order_id)
    rows = db.scalars(select(SalesReturn).where(
        SalesReturn.company_id == company_id,
        SalesReturn.order_id == order_id,
    ).order_by(SalesReturn.created_at)).all()
    result = []
    for sales_return in rows:
        lines = db.scalars(select(SalesReturnLine).where(
            SalesReturnLine.company_id == company_id,
            SalesReturnLine.return_id == sales_return.id)).all()
        result.append({
            "id": sales_return.id,
            "return_number": sales_return.return_number,
            "return_date": sales_return.return_date,
            "status": sales_return.status, "reason": sales_return.reason,
            "credit_note_id": sales_return.credit_note_id,
            "lines": [{"order_line_id": x.order_line_id,
                       "quantity": str(x.quantity),
                       "movement_ids": list(x.movement_ids or [])}
                      for x in lines],
        })
    return result


# ------------------------------------------------- history and reporting
@router.get("/orders/{order_id}/history")
def order_history(company_id: str, order_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Document history from the generic audit trail."""
    _access(db, company_id, user, "read")
    row = _get_order(db, company_id, order_id)
    record_ids = [row.id] + ([row.quotation_id] if row.quotation_id else [])
    events = db.scalars(select(AuditEvent).where(
        AuditEvent.company_id == company_id,
        AuditEvent.module == "sales",
        AuditEvent.record_id.in_(record_ids),
    ).order_by(AuditEvent.created_at, AuditEvent.id)).all()
    return [{
        "id": x.id, "action": x.action, "actor_user_id": x.actor_user_id,
        "actor_role": x.actor_role, "record_type": x.record_type,
        "record_id": x.record_id, "before_state": x.before_state,
        "after_state": x.after_state, "reason": x.reason,
        "created_at": x.created_at,
    } for x in events]


@router.get("/replenishments")
def list_replenishments(company_id: str,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(SalesReplenishment).where(
        SalesReplenishment.company_id == company_id,
    ).order_by(SalesReplenishment.created_at.desc()).limit(500)).all()
    result = []
    for row in rows:
        pr = db.scalar(select(PurchaseRequest).where(
            PurchaseRequest.company_id == company_id,
            PurchaseRequest.id == row.purchase_request_id))
        order = db.scalar(select(SalesOrder).where(
            SalesOrder.company_id == company_id,
            SalesOrder.id == row.order_id))
        result.append({
            "id": row.id, "order_id": row.order_id,
            "order_number": order.order_number if order else None,
            "order_line_id": row.order_line_id,
            "shortage_quantity": str(row.shortage_quantity),
            "purchase_request_id": row.purchase_request_id,
            "purchase_request_number": pr.request_number if pr else None,
            "purchase_request_status": pr.status if pr else None,
            "approval_required": True,
        })
    return result


def _customer_balance(db, company_id, customer_id):
    """Outstanding AR balance (posted invoices - receipts - credits)."""
    invoices = db.scalars(select(ARInvoice).where(
        ARInvoice.company_id == company_id,
        ARInvoice.customer_id == customer_id,
        ARInvoice.status.in_(("posted", "pending_post")))).all()
    by_currency = {}
    for invoice in invoices:
        paid = ar_module._posted_receipt_allocations(
            db, company_id, invoice.id)
        credited = _d(db.scalar(select(func.coalesce(func.sum(
            ARCreditNote.total_amount), 0)).where(
            ARCreditNote.company_id == company_id,
            ARCreditNote.invoice_id == invoice.id,
            ARCreditNote.status == "posted")))
        outstanding = max(Decimal(0), _d(invoice.total_amount) - paid - credited)
        bucket = by_currency.setdefault(invoice.currency, {
            "currency": invoice.currency, "invoiced": Decimal(0),
            "paid": Decimal(0), "credited": Decimal(0),
            "outstanding": Decimal(0)})
        bucket["invoiced"] += _d(invoice.total_amount)
        bucket["paid"] += paid
        bucket["credited"] += credited
        bucket["outstanding"] += outstanding
    return [{k: (str(v) if isinstance(v, Decimal) else v)
             for k, v in bucket.items()} for bucket in by_currency.values()]


@router.get("/reports/summary")
def sales_report(company_id: str,
                 from_date: date | None = None, to_date: date | None = None,
                 customer_id: str | None = None, status: str | None = None,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Sales by customer / period / status, balances from AR."""
    _access(db, company_id, user, "read")
    stmt = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if from_date:
        stmt = stmt.where(SalesOrder.order_date >= from_date)
    if to_date:
        stmt = stmt.where(SalesOrder.order_date <= to_date)
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    if status in ORDER_STATUSES:
        stmt = stmt.where(SalesOrder.status == status)
    orders = db.scalars(stmt.order_by(SalesOrder.order_date)).all()
    by_status, by_customer = {}, {}
    for order in orders:
        bucket = by_status.setdefault(order.status, {
            "status": order.status, "orders": 0, "total_amount": Decimal(0)})
        bucket["orders"] += 1
        bucket["total_amount"] += _d(order.total_amount)
        customer_bucket = by_customer.setdefault(order.customer_id, {
            "customer_id": order.customer_id, "orders": 0,
            "total_amount": Decimal(0)})
        customer_bucket["orders"] += 1
        customer_bucket["total_amount"] += _d(order.total_amount)
    customer_rows = []
    for customer_id_key, bucket in by_customer.items():
        customer = db.scalar(select(ARCustomer).where(
            ARCustomer.company_id == company_id,
            ARCustomer.id == customer_id_key))
        customer_rows.append({
            "customer_id": customer_id_key,
            "customer_code": customer.customer_code if customer else None,
            "customer_name": customer.name if customer else None,
            "orders": bucket["orders"],
            "total_amount": str(bucket["total_amount"]),
            "ar_balances": _customer_balance(db, company_id, customer_id_key),
        })
    quotations = db.scalars(select(SalesQuotation).where(
        SalesQuotation.company_id == company_id)).all()
    quote_by_status = {}
    for quote in quotations:
        quote_by_status[quote.status] = quote_by_status.get(quote.status, 0) + 1
    return {
        "from_date": from_date, "to_date": to_date,
        "orders": len(orders),
        "total_amount": str(sum((_d(x.total_amount) for x in orders),
                                Decimal(0))),
        "by_status": [{**b, "total_amount": str(b["total_amount"])}
                      for b in by_status.values()],
        "by_customer": customer_rows,
        "quotations_by_status": quote_by_status,
    }


# ------------------------------------------------------------- pickers
# Sales roles have no AR/inventory router access; these read-only
# pickers expose only what quotation/order creation needs.
@router.get("/customers")
def list_sales_customers(company_id: str,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(ARCustomer).where(
        ARCustomer.company_id == company_id,
        ARCustomer.status == "active",
    ).order_by(ARCustomer.name).limit(500)).all()
    return [{"id": x.id, "customer_code": x.customer_code, "name": x.name}
            for x in rows]


@router.get("/items")
def list_sales_items(company_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.is_active.is_(True),
    ).order_by(InventoryItem.name).limit(500)).all()
    return [{"id": x.id, "sku": x.sku, "name": x.name, "unit": x.unit}
            for x in rows]


@router.get("/warehouses")
def list_sales_warehouses(company_id: str,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    from app.procurement.inventory_models import InventoryWarehouse
    _access(db, company_id, user, "read")
    rows = db.scalars(select(InventoryWarehouse).where(
        InventoryWarehouse.company_id == company_id,
        InventoryWarehouse.is_active.is_(True),
    ).order_by(InventoryWarehouse.name).limit(200)).all()
    return [{"id": x.id, "warehouse_code": x.warehouse_code, "name": x.name}
            for x in rows]
