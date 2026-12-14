"""Bind inventory valuation rows to company-owned warehouses and source records."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212h"
down_revision = "proc20261212g"
branch_labels = None
depends_on = None


def _has_unique(bind, table, columns):
    return any(
        tuple(item.get("column_names") or ()) == tuple(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def _ensure_unique(bind, table, columns, name):
    if not _has_unique(bind, table, columns):
        op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, referred_table, local_columns, remote_columns):
    if not _has_fk(bind, table, name):
        op.create_foreign_key(
            name, table, referred_table, list(local_columns), list(remote_columns),
            ondelete="RESTRICT",
        )


def _assert_clean(bind, label, sql):
    count = int(bind.execute(sa.text(sql)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"Inventory valuation tenant migration blocked: {count} {label} "
            "records have missing or cross-company references. Correct them "
            "explicitly before retrying."
        )


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {
        "inventory_valuation_balances", "inventory_cost_transactions",
        "inventory_warehouses", "inventory_items", "inventory_movements",
        "inventory_cost_adjustments", "inventory_wac_replay_adjustments",
        "ledger_journal_entries", "accounts_invoices", "accounts_invoice_lines",
        "inventory_invoice_cost_settlements",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Inventory valuation tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    _assert_clean(bind, "valuation balance",
        """
        SELECT COUNT(*)
        FROM inventory_valuation_balances balance
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = balance.warehouse_id
        LEFT JOIN inventory_items item ON item.id = balance.item_id
        WHERE warehouse.id IS NULL OR item.id IS NULL
           OR warehouse.company_id <> balance.company_id
           OR item.company_id <> balance.company_id
        """)
    _assert_clean(bind, "inventory cost adjustment",
        """
        SELECT COUNT(*)
        FROM inventory_cost_adjustments adjustment
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = adjustment.warehouse_id
        LEFT JOIN inventory_items item ON item.id = adjustment.item_id
        LEFT JOIN accounts_invoices invoice ON invoice.id = adjustment.invoice_id
        LEFT JOIN accounts_invoice_lines line ON line.id = adjustment.invoice_line_id
        LEFT JOIN ledger_journal_entries journal ON journal.id = adjustment.journal_entry_id
        WHERE warehouse.id IS NULL OR item.id IS NULL OR invoice.id IS NULL
           OR line.id IS NULL OR journal.id IS NULL
           OR warehouse.company_id <> adjustment.company_id
           OR item.company_id <> adjustment.company_id
           OR invoice.company_id <> adjustment.company_id
           OR line.company_id <> adjustment.company_id
           OR line.invoice_id <> adjustment.invoice_id
           OR journal.company_id <> adjustment.company_id
        """)
    _assert_clean(bind, "WAC replay adjustment",
        """
        SELECT COUNT(*)
        FROM inventory_wac_replay_adjustments replay
        LEFT JOIN inventory_items item ON item.id = replay.item_id
        LEFT JOIN accounts_invoices invoice ON invoice.id = replay.invoice_id
        LEFT JOIN accounts_invoice_lines line ON line.id = replay.invoice_line_id
        LEFT JOIN ledger_journal_entries journal ON journal.id = replay.journal_entry_id
        WHERE item.id IS NULL OR invoice.id IS NULL OR line.id IS NULL OR journal.id IS NULL
           OR item.company_id <> replay.company_id
           OR invoice.company_id <> replay.company_id
           OR line.company_id <> replay.company_id
           OR line.invoice_id <> replay.invoice_id
           OR journal.company_id <> replay.company_id
        """)
    _assert_clean(bind, "invoice cost settlement",
        """
        SELECT COUNT(*)
        FROM inventory_invoice_cost_settlements settlement
        LEFT JOIN accounts_invoices invoice ON invoice.id = settlement.invoice_id
        LEFT JOIN accounts_invoice_lines line ON line.id = settlement.invoice_line_id
        LEFT JOIN inventory_items item ON item.id = settlement.item_id
        LEFT JOIN ledger_journal_entries journal ON journal.id = settlement.journal_entry_id
        WHERE invoice.id IS NULL OR line.id IS NULL OR item.id IS NULL OR journal.id IS NULL
           OR invoice.company_id <> settlement.company_id
           OR line.company_id <> settlement.company_id
           OR line.invoice_id <> settlement.invoice_id
           OR item.company_id <> settlement.company_id
           OR journal.company_id <> settlement.company_id
        """)

    _assert_clean(bind, "cost transaction",
        """
        SELECT COUNT(*)
        FROM inventory_cost_transactions cost
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = cost.warehouse_id
        LEFT JOIN inventory_items item ON item.id = cost.item_id
        LEFT JOIN inventory_movements movement ON movement.id = cost.movement_id
        LEFT JOIN inventory_movements reference_movement
          ON reference_movement.id = cost.reference_movement_id
        LEFT JOIN ledger_journal_entries journal
          ON journal.id = cost.journal_entry_id
        WHERE warehouse.id IS NULL OR item.id IS NULL OR movement.id IS NULL
           OR warehouse.company_id <> cost.company_id
           OR item.company_id <> cost.company_id
           OR movement.company_id <> cost.company_id
           OR (cost.reference_movement_id IS NOT NULL AND
               (reference_movement.id IS NULL OR reference_movement.company_id <> cost.company_id))
           OR (cost.journal_entry_id IS NOT NULL AND
               (journal.id IS NULL OR journal.company_id <> cost.company_id))
        """)

    _ensure_unique(bind, "inventory_warehouses", ("company_id", "id"),
                   "uq_inventory_warehouse_company_id")
    _ensure_unique(bind, "inventory_items", ("company_id", "id"),
                   "uq_inventory_item_company_id")
    _ensure_unique(bind, "inventory_movements", ("company_id", "id"),
                   "uq_inventory_movement_company_id")
    _ensure_unique(bind, "ledger_journal_entries", ("company_id", "id"),
                   "uq_ledger_entry_company_id")
    _ensure_unique(bind, "accounts_invoice_lines", ("company_id", "invoice_id", "id"),
                   "uq_accounts_invoice_line_company_invoice_id")

    _ensure_fk(bind, "inventory_valuation_balances",
               "fk_inventory_valuation_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_transactions",
               "fk_inventory_cost_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_transactions",
               "fk_inventory_cost_company_movement",
               "inventory_movements", ("company_id", "movement_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_transactions",
               "fk_inventory_cost_company_reference_movement",
               "inventory_movements", ("company_id", "reference_movement_id"),
               ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_transactions",
               "fk_inventory_cost_company_journal_entry",
               "ledger_journal_entries", ("company_id", "journal_entry_id"),
               ("company_id", "id"))

    _ensure_fk(bind, "inventory_cost_adjustments",
               "fk_inventory_cost_adjustment_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_adjustments",
               "fk_inventory_cost_adjustment_company_invoice",
               "accounts_invoices", ("company_id", "invoice_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_cost_adjustments",
               "fk_inventory_cost_adjustment_company_invoice_line",
               "accounts_invoice_lines", ("company_id", "invoice_id", "invoice_line_id"),
               ("company_id", "invoice_id", "id"))
    _ensure_fk(bind, "inventory_cost_adjustments",
               "fk_inventory_cost_adjustment_company_journal",
               "ledger_journal_entries", ("company_id", "journal_entry_id"), ("company_id", "id"))

    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_invoice",
               "accounts_invoices", ("company_id", "invoice_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_invoice_line",
               "accounts_invoice_lines", ("company_id", "invoice_id", "invoice_line_id"),
               ("company_id", "invoice_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_item",
               "inventory_items", ("company_id", "item_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_invoice_cost_settlements",
               "fk_inventory_invoice_settlement_company_journal",
               "ledger_journal_entries", ("company_id", "journal_entry_id"), ("company_id", "id"))

    _ensure_fk(bind, "inventory_wac_replay_adjustments",
               "fk_inventory_wac_replay_company_invoice",
               "accounts_invoices", ("company_id", "invoice_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_wac_replay_adjustments",
               "fk_inventory_wac_replay_company_invoice_line",
               "accounts_invoice_lines", ("company_id", "invoice_id", "invoice_line_id"),
               ("company_id", "invoice_id", "id"))
    _ensure_fk(bind, "inventory_wac_replay_adjustments",
               "fk_inventory_wac_replay_company_journal",
               "ledger_journal_entries", ("company_id", "journal_entry_id"), ("company_id", "id"))


def downgrade():
    bind = op.get_bind()
    for table, names in {
        "inventory_valuation_balances": [
            "fk_inventory_valuation_company_warehouse",
        ],
        "inventory_cost_transactions": [
            "fk_inventory_cost_company_warehouse",
            "fk_inventory_cost_company_movement",
            "fk_inventory_cost_company_reference_movement",
            "fk_inventory_cost_company_journal_entry",
        ],
        "inventory_cost_adjustments": [
            "fk_inventory_cost_adjustment_company_warehouse",
            "fk_inventory_cost_adjustment_company_invoice",
            "fk_inventory_cost_adjustment_company_invoice_line",
            "fk_inventory_cost_adjustment_company_journal",
        ],
        "inventory_invoice_cost_settlements": [
            "fk_inventory_invoice_settlement_company_invoice",
            "fk_inventory_invoice_settlement_company_invoice_line",
            "fk_inventory_invoice_settlement_company_item",
            "fk_inventory_invoice_settlement_company_journal",
        ],
        "inventory_wac_replay_adjustments": [
            "fk_inventory_wac_replay_company_invoice",
            "fk_inventory_wac_replay_company_invoice_line",
            "fk_inventory_wac_replay_company_journal",
        ],
    }.items():
        existing = {item.get("name") for item in sa.inspect(bind).get_foreign_keys(table)}
        for name in names:
            if name in existing:
                op.drop_constraint(name, table, type_="foreignkey")
