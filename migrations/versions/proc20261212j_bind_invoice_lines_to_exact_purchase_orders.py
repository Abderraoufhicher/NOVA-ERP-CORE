"""Bind AP invoice lines and inventory cost settlements to exact PO line sources."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212j"
down_revision = "proc20261212i"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def _has_check(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_check_constraints(table))


def _assert_clean(bind, label, sql):
    count = int(bind.execute(sa.text(sql)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"PO source tenant migration blocked: {count} {label} record(s) "
            "have missing, cross-company, or contradictory order-line links. "
            "Correct them explicitly before retrying; no records were reassigned."
        )


def _ensure_unique(bind, table, columns, name):
    if not _has_unique(bind, table, name):
        op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, referred_table, local_columns, remote_columns):
    if not _has_fk(bind, table, name):
        op.create_foreign_key(
            name, table, referred_table, list(local_columns), list(remote_columns),
            ondelete="RESTRICT",
        )


def _ensure_check(bind, table, name, expression):
    if not _has_check(bind, table, name):
        op.create_check_constraint(name, table, expression)


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "accounts_invoices", "accounts_invoice_lines",
        "inventory_invoice_cost_settlements",
        "procurement_purchase_orders", "procurement_purchase_order_items",
        "procurement_manual_purchase_orders", "procurement_manual_purchase_order_items",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "PO source tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    # Fail closed for every invoice line, not only lines already referenced by
    # inventory settlement records. Invoice header and line must agree on PO type,
    # company, and exact PO line ownership.
    _assert_clean(bind, "accounts invoice line",
        """
        SELECT COUNT(*)
        FROM accounts_invoice_lines line
        LEFT JOIN accounts_invoices invoice
          ON invoice.id = line.invoice_id
        LEFT JOIN procurement_purchase_order_items po_line
          ON po_line.id = line.purchase_order_item_id
        LEFT JOIN procurement_manual_purchase_order_items manual_line
          ON manual_line.id = line.manual_purchase_order_item_id
        WHERE invoice.id IS NULL
           OR invoice.company_id <> line.company_id
           OR (
                invoice.purchase_order_id IS NOT NULL
                AND invoice.manual_purchase_order_id IS NULL
                AND (
                    line.purchase_order_item_id IS NULL
                    OR line.manual_purchase_order_item_id IS NOT NULL
                    OR po_line.id IS NULL
                    OR po_line.company_id <> invoice.company_id
                    OR po_line.purchase_order_id <> invoice.purchase_order_id
                )
           )
           OR (
                invoice.purchase_order_id IS NULL
                AND invoice.manual_purchase_order_id IS NOT NULL
                AND (
                    line.purchase_order_item_id IS NOT NULL
                    OR line.manual_purchase_order_item_id IS NULL
                    OR manual_line.id IS NULL
                    OR manual_line.company_id <> invoice.company_id
                    OR manual_line.purchase_order_id <> invoice.manual_purchase_order_id
                )
           )
           OR (
                invoice.purchase_order_id IS NOT NULL
                AND invoice.manual_purchase_order_id IS NOT NULL
           )
           OR (
                invoice.purchase_order_id IS NULL
                AND invoice.manual_purchase_order_id IS NULL
           )
        """)

    _assert_clean(bind, "inventory invoice cost settlement",
        """
        SELECT COUNT(*)
        FROM inventory_invoice_cost_settlements settlement
        LEFT JOIN accounts_invoices invoice
          ON invoice.id = settlement.invoice_id
        LEFT JOIN accounts_invoice_lines line
          ON line.id = settlement.invoice_line_id
         AND line.invoice_id = settlement.invoice_id
         AND line.company_id = settlement.company_id
        WHERE invoice.id IS NULL
           OR line.id IS NULL
           OR invoice.company_id <> settlement.company_id
           OR (
                invoice.purchase_order_id IS NOT NULL
                AND (
                    line.purchase_order_item_id IS NULL
                    OR settlement.po_line_id <> line.purchase_order_item_id
                )
           )
           OR (
                invoice.manual_purchase_order_id IS NOT NULL
                AND (
                    line.manual_purchase_order_item_id IS NULL
                    OR settlement.po_line_id <> line.manual_purchase_order_item_id
                )
           )
           OR (
                invoice.purchase_order_id IS NOT NULL
                AND invoice.manual_purchase_order_id IS NOT NULL
           )
           OR (
                invoice.purchase_order_id IS NULL
                AND invoice.manual_purchase_order_id IS NULL
           )
        """)

    # Add the order identity to invoice lines and settlement rows, then populate
    # it only from the already-validated owning invoice/line records.
    for table, column in (
        ("accounts_invoice_lines", "purchase_order_id"),
        ("accounts_invoice_lines", "manual_purchase_order_id"),
        ("inventory_invoice_cost_settlements", "purchase_order_id"),
        ("inventory_invoice_cost_settlements", "purchase_order_item_id"),
        ("inventory_invoice_cost_settlements", "manual_purchase_order_id"),
        ("inventory_invoice_cost_settlements", "manual_purchase_order_item_id"),
    ):
        if column not in _columns(bind, table):
            op.add_column(table, sa.Column(column, sa.String(length=36), nullable=True))

    bind.execute(sa.text("""
        UPDATE accounts_invoice_lines AS line
        SET purchase_order_id = invoice.purchase_order_id,
            manual_purchase_order_id = invoice.manual_purchase_order_id
        FROM accounts_invoices AS invoice
        WHERE invoice.id = line.invoice_id
    """))

    bind.execute(sa.text("""
        UPDATE inventory_invoice_cost_settlements AS settlement
        SET purchase_order_id = invoice.purchase_order_id,
            purchase_order_item_id = line.purchase_order_item_id,
            manual_purchase_order_id = invoice.manual_purchase_order_id,
            manual_purchase_order_item_id = line.manual_purchase_order_item_id
        FROM accounts_invoices AS invoice,
             accounts_invoice_lines AS line
        WHERE invoice.id = settlement.invoice_id
          AND line.id = settlement.invoice_line_id
          AND line.invoice_id = settlement.invoice_id
          AND line.company_id = settlement.company_id
    """))

    # Parent keys make the full company + order + line identity referenceable.
    _ensure_unique(bind, "accounts_invoices",
                   ("company_id", "id", "purchase_order_id"),
                   "uq_accounts_invoice_company_po_source")
    _ensure_unique(bind, "accounts_invoices",
                   ("company_id", "id", "manual_purchase_order_id"),
                   "uq_accounts_invoice_company_manual_po_source")
    _ensure_unique(bind, "procurement_purchase_order_items",
                   ("company_id", "purchase_order_id", "id"),
                   "uq_purchase_order_item_company_order_id")
    _ensure_unique(bind, "procurement_manual_purchase_order_items",
                   ("company_id", "purchase_order_id", "id"),
                   "uq_manual_po_item_company_order_id")

    # An invoice line's selected PO source must match both its invoice header and
    # the exact line belonging to that PO. Nullable opposite-side keys are ignored
    # by SQL composite FK semantics.
    _ensure_fk(bind, "accounts_invoice_lines",
               "fk_accounts_invoice_line_company_invoice_po",
               "accounts_invoices",
               ("company_id", "invoice_id", "purchase_order_id"),
               ("company_id", "id", "purchase_order_id"))
    _ensure_fk(bind, "accounts_invoice_lines",
               "fk_accounts_invoice_line_company_invoice_manual_po",
               "accounts_invoices",
               ("company_id", "invoice_id", "manual_purchase_order_id"),
               ("company_id", "id", "manual_purchase_order_id"))
    _ensure_fk(bind, "accounts_invoice_lines",
               "fk_accounts_invoice_line_company_po_line",
               "procurement_purchase_order_items",
               ("company_id", "purchase_order_id", "purchase_order_item_id"),
               ("company_id", "purchase_order_id", "id"))
    _ensure_fk(bind, "accounts_invoice_lines",
               "fk_accounts_invoice_line_company_manual_po_line",
               "procurement_manual_purchase_order_items",
               ("company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"),
               ("company_id", "purchase_order_id", "id"))
    _ensure_check(bind, "accounts_invoice_lines",
                  "ck_accounts_invoice_line_exactly_one_po_source",
                  "((purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL "
                  "AND manual_purchase_order_id IS NULL AND manual_purchase_order_item_id IS NULL) "
                  "OR (purchase_order_id IS NULL AND purchase_order_item_id IS NULL "
                  "AND manual_purchase_order_id IS NOT NULL AND manual_purchase_order_item_id IS NOT NULL))")

    # The settlement's legacy po_line_id is retained for compatibility but is
    # required to equal the explicitly typed, company-scoped PO line reference.
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_po",
               "procurement_purchase_orders",
               ("company_id", "purchase_order_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_po_line",
               "procurement_purchase_order_items",
               ("company_id", "purchase_order_id", "purchase_order_item_id"),
               ("company_id", "purchase_order_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_manual_po",
               "procurement_manual_purchase_orders",
               ("company_id", "manual_purchase_order_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_manual_po_line",
               "procurement_manual_purchase_order_items",
               ("company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"),
               ("company_id", "purchase_order_id", "id"))
    _ensure_check(bind, "inventory_invoice_cost_settlements",
                  "ck_inventory_invoice_settlement_exactly_one_po_source",
                  "((purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL "
                  "AND manual_purchase_order_id IS NULL AND manual_purchase_order_item_id IS NULL) "
                  "OR (purchase_order_id IS NULL AND purchase_order_item_id IS NULL "
                  "AND manual_purchase_order_id IS NOT NULL AND manual_purchase_order_item_id IS NOT NULL))")
    _ensure_check(bind, "inventory_invoice_cost_settlements",
                  "ck_inventory_invoice_settlement_legacy_line_matches_source",
                  "po_line_id = COALESCE(purchase_order_item_id, manual_purchase_order_item_id)")


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    for table, names in {
        "accounts_invoice_lines": [
            "fk_accounts_invoice_line_company_invoice_po",
            "fk_accounts_invoice_line_company_invoice_manual_po",
            "fk_accounts_invoice_line_company_po_line",
            "fk_accounts_invoice_line_company_manual_po_line",
        ],
        "inventory_invoice_cost_settlements": [
            "fk_inventory_invoice_settlement_company_po",
            "fk_inventory_invoice_settlement_company_po_line",
            "fk_inventory_invoice_settlement_company_manual_po",
            "fk_inventory_invoice_settlement_company_manual_po_line",
        ],
    }.items():
        if table not in tables:
            continue
        existing = {item.get("name") for item in sa.inspect(bind).get_foreign_keys(table)}
        for name in names:
            if name in existing:
                op.drop_constraint(name, table, type_="foreignkey")

    for table, names in {
        "accounts_invoice_lines": ["ck_accounts_invoice_line_exactly_one_po_source"],
        "inventory_invoice_cost_settlements": [
            "ck_inventory_invoice_settlement_exactly_one_po_source",
            "ck_inventory_invoice_settlement_legacy_line_matches_source",
        ],
    }.items():
        if table not in tables:
            continue
        existing = {item.get("name") for item in sa.inspect(bind).get_check_constraints(table)}
        for name in names:
            if name in existing:
                op.drop_constraint(name, table, type_="check")

    for table, columns, name in (
        ("accounts_invoices", ("company_id", "id", "purchase_order_id"), "uq_accounts_invoice_company_po_source"),
        ("accounts_invoices", ("company_id", "id", "manual_purchase_order_id"), "uq_accounts_invoice_company_manual_po_source"),
        ("procurement_purchase_order_items", ("company_id", "purchase_order_id", "id"), "uq_purchase_order_item_company_order_id"),
        ("procurement_manual_purchase_order_items", ("company_id", "purchase_order_id", "id"), "uq_manual_po_item_company_order_id"),
    ):
        if table in tables and _has_unique(bind, table, name):
            op.drop_constraint(name, table, type_="unique")

    for table, column in (
        ("accounts_invoice_lines", "purchase_order_id"),
        ("accounts_invoice_lines", "manual_purchase_order_id"),
        ("inventory_invoice_cost_settlements", "purchase_order_id"),
        ("inventory_invoice_cost_settlements", "purchase_order_item_id"),
        ("inventory_invoice_cost_settlements", "manual_purchase_order_id"),
        ("inventory_invoice_cost_settlements", "manual_purchase_order_item_id"),
    ):
        if table in tables and column in _columns(bind, table):
            op.drop_column(table, column)
