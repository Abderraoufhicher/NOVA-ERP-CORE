
"""Add NOVA inventory module safely."""

from alembic import op

from app.db import Base
from app.procurement import inventory_models  # noqa: F401


revision = "e42a7b9c1d30"
down_revision = "d91e6a2b4f80"
branch_labels = None
depends_on = None


INVENTORY_TABLES = [
    "inventory_warehouses",
    "inventory_items",
    "inventory_balances",
    "inventory_receipts",
    "inventory_receipt_lines",
    "inventory_movements",
]


def upgrade():
    bind = op.get_bind()

    tables = [
        Base.metadata.tables[name]
        for name in INVENTORY_TABLES
    ]

    # checkfirst=True avoids recreating tables already created
    # by the application's startup metadata.create_all().
    Base.metadata.create_all(
        bind=bind,
        tables=tables,
        checkfirst=True,
    )


def downgrade():
    bind = op.get_bind()

    tables = [
        Base.metadata.tables[name]
        for name in reversed(INVENTORY_TABLES)
    ]

    Base.metadata.drop_all(
        bind=bind,
        tables=tables,
        checkfirst=True,
    )
