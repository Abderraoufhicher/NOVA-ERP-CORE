"""Add annual leave balance to company employee profiles."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "hr20261205a"
down_revision: Union[str, Sequence[str], None] = "c6f4a2d8e190"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_employee_profiles"
    if table_name not in inspector.get_table_names():
        # The application startup create_all() will create this new table
        # with the current model definition when it does not exist yet.
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "annual_leave_balance" not in columns:
        op.add_column(
            table_name,
            sa.Column(
                "annual_leave_balance",
                sa.Float(),
                nullable=False,
                server_default=sa.text("0"),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_employee_profiles"
    if table_name in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "annual_leave_balance" in columns:
            op.drop_column(table_name, "annual_leave_balance")
