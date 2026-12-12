"""Bind RFQs to purchase requests owned by the same company."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212o"
down_revision = "proc20261212n"
branch_labels = None
depends_on = None

UNIQUE_NAME = "uq_purchase_request_company_id"
FK_NAME = "fk_procurement_rfq_company_purchase_request"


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
    required = {"purchase_requests", "procurement_rfqs"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "RFQ purchase-request tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    invalid = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM procurement_rfqs r
        LEFT JOIN purchase_requests p ON p.id = r.purchase_request_id
        WHERE p.id IS NULL OR p.company_id <> r.company_id
    """)).scalar_one() or 0)
    if invalid:
        raise RuntimeError(
            "RFQ purchase-request tenant migration blocked: "
            f"{invalid} RFQ(s) reference a missing or foreign-company purchase request. "
            "Review and repair these records before retrying; no rows were changed."
        )

    if not _has_unique(bind, "purchase_requests", UNIQUE_NAME):
        op.create_unique_constraint(
            UNIQUE_NAME, "purchase_requests", ["company_id", "id"]
        )

    if not _has_fk(bind, "procurement_rfqs", FK_NAME):
        op.create_foreign_key(
            FK_NAME,
            "procurement_rfqs",
            "purchase_requests",
            ["company_id", "purchase_request_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_rfqs" in tables and _has_fk(bind, "procurement_rfqs", FK_NAME):
        op.drop_constraint(FK_NAME, "procurement_rfqs", type_="foreignkey")
    if "purchase_requests" in tables and _has_unique(bind, "purchase_requests", UNIQUE_NAME):
        op.drop_constraint(UNIQUE_NAME, "purchase_requests", type_="unique")
