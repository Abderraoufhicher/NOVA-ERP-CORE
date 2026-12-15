"""Add receipt storage for manual purchase orders."""

from alembic import op

from app.db import Base
from app.procurement import inventory_models  # noqa: F401
from app.procurement import manual_purchase_orders  # noqa: F401


revision = "9b6d2f4a1c80"
down_revision = "c4e7a1b9d230"
branch_labels = None
depends_on = None


TABLES = [
    "manual_inventory_receipts",
    "manual_inventory_receipt_lines",
]


def upgrade():
    bind = op.get_bind()
    receipt_table = Base.metadata.tables["manual_inventory_receipts"]
    project_fk = next(
        (
            constraint
            for constraint in receipt_table.foreign_key_constraints
            if constraint.name == "fk_manual_inventory_receipt_company_project"
        ),
        None,
    )
    if project_fk is not None:
        receipt_table.constraints.remove(project_fk)
    try:
        Base.metadata.create_all(
            bind=bind,
            tables=[Base.metadata.tables[name] for name in TABLES],
            checkfirst=True,
        )
    finally:
        if project_fk is not None:
            receipt_table.append_constraint(project_fk)


def downgrade():
    bind = op.get_bind()
    Base.metadata.drop_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in reversed(TABLES)],
        checkfirst=True,
    )
