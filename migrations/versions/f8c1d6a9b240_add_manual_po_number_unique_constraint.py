
"""Add company-scoped unique constraint to manual purchase order numbers."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f8c1d6a9b240"
down_revision: Union[str, Sequence[str], None] = "a7c9e2b4d610"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLE_NAME = "procurement_manual_purchase_orders"
CONSTRAINT_NAME = "uq_manual_po_company_number"
UNIQUE_COLUMNS = ["company_id", "po_number"]


def _get_unique_constraints(bind):
    inspector = sa.inspect(bind)

    if TABLE_NAME not in inspector.get_table_names():
        raise RuntimeError(
            "Migration stopped: manual purchase orders table is missing."
        )

    return inspector.get_unique_constraints(TABLE_NAME)


def _find_duplicates(bind):
    statement = sa.text(
        f"""
        SELECT
            company_id,
            po_number,
            COUNT(*) AS duplicate_count
        FROM {TABLE_NAME}
        GROUP BY company_id, po_number
        HAVING COUNT(*) > 1
        ORDER BY company_id, po_number
        LIMIT 20
        """
    )

    return bind.execute(statement).mappings().all()


def upgrade() -> None:
    bind = op.get_bind()
    constraints = _get_unique_constraints(bind)

    # Do not create a duplicate constraint if an equivalent one exists.
    for constraint in constraints:
        if constraint.get("column_names") == UNIQUE_COLUMNS:
            return

    # Never modify or delete existing purchase orders automatically.
    duplicates = _find_duplicates(bind)

    if duplicates:
        details = "; ".join(
            (
                f"company_id={row['company_id']}, "
                f"po_number={row['po_number']}, "
                f"count={row['duplicate_count']}"
            )
            for row in duplicates
        )

        raise RuntimeError(
            "Migration stopped: duplicate manual purchase order "
            "numbers were found. Resolve these records manually "
            "before retrying. Duplicates: "
            + details
        )

    # Batch mode is portable across PostgreSQL and SQLite (used by CI migration tests).
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        batch_op.create_unique_constraint(
            CONSTRAINT_NAME,
            UNIQUE_COLUMNS,
        )


def downgrade() -> None:
    bind = op.get_bind()
    constraints = _get_unique_constraints(bind)

    constraint_exists = any(
        constraint.get("name") == CONSTRAINT_NAME
        for constraint in constraints
    )

    if constraint_exists:
        with op.batch_alter_table(TABLE_NAME) as batch_op:
            batch_op.drop_constraint(
                CONSTRAINT_NAME,
                type_="unique",
            )
