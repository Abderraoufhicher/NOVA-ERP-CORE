"""Enterprise batch 3: sales quotations/orders/deliveries/returns.

Additive only, on head ent20261213b. Eleven new tenant tables:
sales_quotations(+lines), sales_orders(+lines), sales_deliveries
(+lines), sales_returns(+lines), sales_invoice_links(+line links,
binding orders to existing AR invoices -- no parallel invoice
master), and sales_replenishments (order line -> purchase request).
Every table carries company_id, composite tenant foreign keys, and
the fail-closed tenant_isolation RLS policy on PostgreSQL.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export sales history first; that
history is destroyed). AR invoices/receipts/credit notes and
inventory movements created through sales are untouched.
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213c"
down_revision = "ent20261213b"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "sales_quotations",
    "sales_quotation_lines",
    "sales_orders",
    "sales_order_lines",
    "sales_deliveries",
    "sales_delivery_lines",
    "sales_returns",
    "sales_return_lines",
    "sales_invoice_links",
    "sales_invoice_line_links",
    "sales_replenishments",
)
_FAIL_CLOSED = (
    "(\"company_id\"::text = nullif(current_setting('app.company_id', true), '')) "
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "sales_quotations" not in tables:
        op.create_table(
            "sales_quotations",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("customer_id", sa.String(36), nullable=False),
            sa.Column("quotation_number", sa.String(60), nullable=False),
            sa.Column("quotation_date", sa.Date(), nullable=False),
            sa.Column("valid_until", sa.Date()),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
            sa.Column("discount_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('subtotal >= 0 AND discount_total >= 0 AND tax_total >= 0 AND total_amount >= 0', name="ck_sales_quotation_amounts"),
            sa.CheckConstraint("status IN ('draft','sent','accepted','rejected','expired')", name="ck_sales_quotation_status"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_sales_quotation_company_customer", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_quotation_company_id"),
            sa.UniqueConstraint("company_id", "quotation_number", name="uq_sales_quotation_company_number"),
        )
    _ensure_index(bind, "sales_quotations", "ix_sales_quotations_company_id", ["company_id"])
    _ensure_index(bind, "sales_quotations", "ix_sales_quotations_customer_id", ["customer_id"])
    _ensure_index(bind, "sales_quotations", "ix_sales_quotations_status", ["status"])
    if "sales_quotation_lines" not in tables:
        op.create_table(
            "sales_quotation_lines",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("quotation_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("tax_code_id", sa.String(36)),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
            sa.Column("discount_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_rate_percent", sa.Numeric(9, 4), nullable=False),
            sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.CheckConstraint('quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 AND tax_amount >= 0 AND line_total >= 0', name="ck_sales_quotation_line_values"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_sales_quotation_line_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "quotation_id"], ["sales_quotations.company_id", "sales_quotations.id"], name="fk_sales_quotation_line_company_quotation", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_sales_quotation_line_company_tax_code", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_quotation_line_company_id"),
        )
    _ensure_index(bind, "sales_quotation_lines", "ix_sales_quotation_lines_company_id", ["company_id"])
    _ensure_index(bind, "sales_quotation_lines", "ix_sales_quotation_lines_quotation_id", ["quotation_id"])
    _ensure_index(bind, "sales_quotation_lines", "ix_sales_quotation_lines_item_id", ["item_id"])
    _ensure_index(bind, "sales_quotation_lines", "ix_sales_quotation_lines_tax_code_id", ["tax_code_id"])
    if "sales_orders" not in tables:
        op.create_table(
            "sales_orders",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("customer_id", sa.String(36), nullable=False),
            sa.Column("quotation_id", sa.String(36)),
            sa.Column("warehouse_id", sa.String(36)),
            sa.Column("order_number", sa.String(60), nullable=False),
            sa.Column("order_date", sa.Date(), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False),
            sa.Column("status", sa.String(25), nullable=False),
            sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
            sa.Column("discount_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("approved_at", sa.DateTime(timezone=True)),
            sa.Column("confirmed_at", sa.DateTime(timezone=True)),
            sa.Column("cancelled_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("cancelled_at", sa.DateTime(timezone=True)),
            sa.Column("cancel_reason", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('subtotal >= 0 AND discount_total >= 0 AND tax_total >= 0 AND total_amount >= 0', name="ck_sales_order_amounts"),
            sa.CheckConstraint('exchange_rate > 0', name="ck_sales_order_exchange_rate"),
            sa.CheckConstraint("status IN ('draft','pending_approval','approved','rejected','confirmed','partially_delivered','delivered','cancelled')", name="ck_sales_order_status"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_sales_order_company_customer", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "quotation_id"], ["sales_quotations.company_id", "sales_quotations.id"], name="fk_sales_order_company_quotation", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_sales_order_company_warehouse", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_order_company_id"),
            sa.UniqueConstraint("company_id", "order_number", name="uq_sales_order_company_number"),
            sa.UniqueConstraint("company_id", "quotation_id", name="uq_sales_order_company_quotation"),
        )
    _ensure_index(bind, "sales_orders", "ix_sales_orders_company_id", ["company_id"])
    _ensure_index(bind, "sales_orders", "ix_sales_orders_customer_id", ["customer_id"])
    _ensure_index(bind, "sales_orders", "ix_sales_orders_quotation_id", ["quotation_id"])
    _ensure_index(bind, "sales_orders", "ix_sales_orders_warehouse_id", ["warehouse_id"])
    _ensure_index(bind, "sales_orders", "ix_sales_orders_status", ["status"])
    if "sales_order_lines" not in tables:
        op.create_table(
            "sales_order_lines",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("tax_code_id", sa.String(36)),
            sa.Column("bin_id", sa.String(36)),
            sa.Column("reserved_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("delivered_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("invoiced_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("returned_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("reservation_movement_ids", sa.JSON(), nullable=False),
            sa.Column("tracking_allocations", sa.JSON(), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
            sa.Column("discount_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_rate_percent", sa.Numeric(9, 4), nullable=False),
            sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.CheckConstraint('quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 AND tax_amount >= 0 AND line_total >= 0 AND reserved_quantity >= 0 AND delivered_quantity >= 0 AND invoiced_quantity >= 0 AND returned_quantity >= 0 AND delivered_quantity <= quantity AND returned_quantity <= delivered_quantity', name="ck_sales_order_line_values"),
            sa.ForeignKeyConstraint(["company_id", "bin_id"], ["inventory_bins.company_id", "inventory_bins.id"], name="fk_sales_order_line_company_bin", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_sales_order_line_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_sales_order_line_company_order", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_sales_order_line_company_tax_code", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_order_line_company_id"),
        )
    _ensure_index(bind, "sales_order_lines", "ix_sales_order_lines_company_id", ["company_id"])
    _ensure_index(bind, "sales_order_lines", "ix_sales_order_lines_order_id", ["order_id"])
    _ensure_index(bind, "sales_order_lines", "ix_sales_order_lines_item_id", ["item_id"])
    _ensure_index(bind, "sales_order_lines", "ix_sales_order_lines_tax_code_id", ["tax_code_id"])
    _ensure_index(bind, "sales_order_lines", "ix_sales_order_lines_bin_id", ["bin_id"])
    if "sales_deliveries" not in tables:
        op.create_table(
            "sales_deliveries",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=False),
            sa.Column("delivery_number", sa.String(60), nullable=False),
            sa.Column("delivery_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('posted')", name="ck_sales_delivery_status"),
            sa.ForeignKeyConstraint(["company_id", "order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_sales_delivery_company_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_sales_delivery_company_warehouse", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_delivery_company_id"),
            sa.UniqueConstraint("company_id", "delivery_number", name="uq_sales_delivery_company_number"),
        )
    _ensure_index(bind, "sales_deliveries", "ix_sales_deliveries_company_id", ["company_id"])
    _ensure_index(bind, "sales_deliveries", "ix_sales_deliveries_order_id", ["order_id"])
    _ensure_index(bind, "sales_deliveries", "ix_sales_deliveries_warehouse_id", ["warehouse_id"])
    if "sales_delivery_lines" not in tables:
        op.create_table(
            "sales_delivery_lines",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("delivery_id", sa.String(36), nullable=False),
            sa.Column("order_line_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("movement_ids", sa.JSON(), nullable=False),
            sa.CheckConstraint('quantity > 0', name="ck_sales_delivery_line_quantity"),
            sa.ForeignKeyConstraint(["company_id", "delivery_id"], ["sales_deliveries.company_id", "sales_deliveries.id"], name="fk_sales_delivery_line_company_delivery", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_sales_delivery_line_company_order_line", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_delivery_line_company_id"),
        )
    _ensure_index(bind, "sales_delivery_lines", "ix_sales_delivery_lines_company_id", ["company_id"])
    _ensure_index(bind, "sales_delivery_lines", "ix_sales_delivery_lines_delivery_id", ["delivery_id"])
    _ensure_index(bind, "sales_delivery_lines", "ix_sales_delivery_lines_order_line_id", ["order_line_id"])
    if "sales_returns" not in tables:
        op.create_table(
            "sales_returns",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=False),
            sa.Column("return_number", sa.String(60), nullable=False),
            sa.Column("return_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(25), nullable=False),
            sa.Column("reason", sa.Text()),
            sa.Column("credit_note_id", sa.String(36)),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('posted','credit_note_created')", name="ck_sales_return_status"),
            sa.ForeignKeyConstraint(["company_id", "credit_note_id"], ["ar_credit_notes.company_id", "ar_credit_notes.id"], name="fk_sales_return_company_credit_note", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_sales_return_company_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_sales_return_company_warehouse", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_return_company_id"),
            sa.UniqueConstraint("company_id", "return_number", name="uq_sales_return_company_number"),
        )
    _ensure_index(bind, "sales_returns", "ix_sales_returns_company_id", ["company_id"])
    _ensure_index(bind, "sales_returns", "ix_sales_returns_order_id", ["order_id"])
    _ensure_index(bind, "sales_returns", "ix_sales_returns_warehouse_id", ["warehouse_id"])
    _ensure_index(bind, "sales_returns", "ix_sales_returns_credit_note_id", ["credit_note_id"])
    if "sales_return_lines" not in tables:
        op.create_table(
            "sales_return_lines",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("return_id", sa.String(36), nullable=False),
            sa.Column("order_line_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("movement_ids", sa.JSON(), nullable=False),
            sa.CheckConstraint('quantity > 0', name="ck_sales_return_line_quantity"),
            sa.ForeignKeyConstraint(["company_id", "order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_sales_return_line_company_order_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "return_id"], ["sales_returns.company_id", "sales_returns.id"], name="fk_sales_return_line_company_return", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_return_line_company_id"),
        )
    _ensure_index(bind, "sales_return_lines", "ix_sales_return_lines_company_id", ["company_id"])
    _ensure_index(bind, "sales_return_lines", "ix_sales_return_lines_return_id", ["return_id"])
    _ensure_index(bind, "sales_return_lines", "ix_sales_return_lines_order_line_id", ["order_line_id"])
    if "sales_invoice_links" not in tables:
        op.create_table(
            "sales_invoice_links",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.String(36), nullable=False),
            sa.Column("ar_invoice_id", sa.String(36), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "ar_invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_sales_invoice_link_company_ar_invoice", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_sales_invoice_link_company_order", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "ar_invoice_id", name="uq_sales_invoice_link_company_ar_invoice"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_invoice_link_company_id"),
        )
    _ensure_index(bind, "sales_invoice_links", "ix_sales_invoice_links_company_id", ["company_id"])
    _ensure_index(bind, "sales_invoice_links", "ix_sales_invoice_links_order_id", ["order_id"])
    _ensure_index(bind, "sales_invoice_links", "ix_sales_invoice_links_ar_invoice_id", ["ar_invoice_id"])
    if "sales_invoice_line_links" not in tables:
        op.create_table(
            "sales_invoice_line_links",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("sales_invoice_link_id", sa.String(36), nullable=False),
            sa.Column("order_line_id", sa.String(36), nullable=False),
            sa.Column("ar_invoice_line_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.CheckConstraint('quantity > 0', name="ck_sales_inv_line_link_quantity"),
            sa.ForeignKeyConstraint(["company_id", "ar_invoice_line_id"], ["ar_invoice_lines.company_id", "ar_invoice_lines.id"], name="fk_sales_inv_line_link_company_ar_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "sales_invoice_link_id"], ["sales_invoice_links.company_id", "sales_invoice_links.id"], name="fk_sales_inv_line_link_company_link", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_sales_inv_line_link_company_order_line", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_invoice_line_link_company_id"),
        )
    _ensure_index(bind, "sales_invoice_line_links", "ix_sales_invoice_line_links_company_id", ["company_id"])
    _ensure_index(bind, "sales_invoice_line_links", "ix_sales_invoice_line_links_sales_invoice_link_id", ["sales_invoice_link_id"])
    _ensure_index(bind, "sales_invoice_line_links", "ix_sales_invoice_line_links_order_line_id", ["order_line_id"])
    _ensure_index(bind, "sales_invoice_line_links", "ix_sales_invoice_line_links_ar_invoice_line_id", ["ar_invoice_line_id"])
    if "sales_replenishments" not in tables:
        op.create_table(
            "sales_replenishments",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("order_id", sa.String(36), nullable=False),
            sa.Column("order_line_id", sa.String(36), nullable=False),
            sa.Column("purchase_request_id", sa.String(36), nullable=False),
            sa.Column("shortage_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('shortage_quantity > 0', name="ck_sales_replenishment_shortage"),
            sa.ForeignKeyConstraint(["company_id", "order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_sales_replenishment_company_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_sales_replenishment_company_order_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "purchase_request_id"], ["purchase_requests.company_id", "purchase_requests.id"], name="fk_sales_replenishment_company_pr", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_sales_replenishment_company_id"),
        )
    _ensure_index(bind, "sales_replenishments", "ix_sales_replenishments_company_id", ["company_id"])
    _ensure_index(bind, "sales_replenishments", "ix_sales_replenishments_order_id", ["order_id"])
    _ensure_index(bind, "sales_replenishments", "ix_sales_replenishments_order_line_id", ["order_line_id"])
    _ensure_index(bind, "sales_replenishments", "ix_sales_replenishments_purchase_request_id", ["purchase_request_id"])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
