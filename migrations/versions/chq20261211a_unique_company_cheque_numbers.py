"""Prevent duplicate company-scoped cheque numbers on issued cheques."""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "chq20261211a"
down_revision: Union[str, Sequence[str], None] = "app20261210a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts_cheque_requests") as batch_op:
        batch_op.create_unique_constraint(
            "uq_cheque_request_company_cheque_number",
            ["company_id", "cheque_number"],
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts_cheque_requests") as batch_op:
        batch_op.drop_constraint(
            "uq_cheque_request_company_cheque_number",
            type_="unique",
        )
