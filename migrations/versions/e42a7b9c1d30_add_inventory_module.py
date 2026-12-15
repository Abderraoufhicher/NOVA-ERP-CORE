
"""Add NOVA inventory module safely."""

from alembic import op
from sqlalchemy import inspect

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
    selected_names = {table.name for table in tables}
    existing_names = set(inspect(bind).get_table_names())

    # Some inventory relationships are introduced by later migrations:
    # inventory_bins is created by in20261206a and the shared material catalog
    # is created by c6f4a2d8e190. Defer only those foreign keys until their
    # target tables exist; the later migrations add and validate them.
    deferred_constraints = []
    for table in tables:
        for constraint in list(table.foreign_key_constraints):
            missing_targets = set()
            for element in constraint.elements:
                target_table = element.column.table.name
                target_column = element.column.name
                if target_table not in existing_names and target_table not in selected_names:
                    missing_targets.add(target_table)
                    continue
                if target_table in existing_names and target_table not in selected_names:
                    target_columns = {
                        column["name"] for column in inspect(bind).get_columns(target_table)
                    }
                    if target_column not in target_columns:
                        missing_targets.add(f"{target_table}.{target_column}")
            if missing_targets:
                table.constraints.remove(constraint)
                deferred_constraints.append((table, constraint))

    try:
        # checkfirst=True avoids recreating tables already created by an
        # earlier application bootstrap or deployment.
        Base.metadata.create_all(
            bind=bind,
            tables=tables,
            checkfirst=True,
        )
    finally:
        # Restore the in-memory ORM metadata after DDL generation. Later
        # Alembic revisions install the deferred database constraints.
        for table, constraint in deferred_constraints:
            table.append_constraint(constraint)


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
