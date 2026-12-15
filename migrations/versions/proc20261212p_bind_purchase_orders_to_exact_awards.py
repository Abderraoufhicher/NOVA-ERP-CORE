"""Bind purchase orders to the exact approved award source chain."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212p"
down_revision = "proc20261212o"
branch_labels = None
depends_on = None

UNIQUE_NAME = "uq_award_decision_company_source_chain"
FK_NAME = "fk_po_company_award_source_chain"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {"procurement_award_decisions", "procurement_purchase_orders"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Purchase-order award-source migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    inconsistent = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM procurement_purchase_orders po
        LEFT JOIN procurement_award_decisions d
          ON d.company_id = po.company_id
         AND d.id = po.award_decision_id
        WHERE d.id IS NULL
           OR d.rfq_id <> po.rfq_id
           OR d.quotation_id <> po.quotation_id
           OR d.supplier_id <> po.supplier_id
    """)).scalar_one() or 0)
    if inconsistent:
        raise RuntimeError(
            "Purchase-order award-source migration blocked: "
            f"{inconsistent} purchase order(s) disagree with their award decision. "
            "Review and repair these records before retrying; no rows were changed."
        )

    if not _has_unique(bind, "procurement_award_decisions", UNIQUE_NAME):
        op.create_unique_constraint(
            UNIQUE_NAME,
            "procurement_award_decisions",
            ["company_id", "id", "rfq_id", "quotation_id", "supplier_id"],
        )

    if not _has_fk(bind, "procurement_purchase_orders", FK_NAME):
        op.create_foreign_key(
            FK_NAME,
            "procurement_purchase_orders",
            "procurement_award_decisions",
            ["company_id", "award_decision_id", "rfq_id", "quotation_id", "supplier_id"],
            ["company_id", "id", "rfq_id", "quotation_id", "supplier_id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_purchase_orders" in tables and _has_fk(bind, "procurement_purchase_orders", FK_NAME):
        op.drop_constraint(FK_NAME, "procurement_purchase_orders", type_="foreignkey")
    if "procurement_award_decisions" in tables and _has_unique(bind, "procurement_award_decisions", UNIQUE_NAME):
        op.drop_constraint(UNIQUE_NAME, "procurement_award_decisions", type_="unique")
