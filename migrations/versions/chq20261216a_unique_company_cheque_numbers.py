"""Normalize issued cheque numbers and enforce company-scoped uniqueness.

Revision ID: chq20261214a
Revises: nvs20261214c
"""
from alembic import op
import sqlalchemy as sa

revision = "chq20261216a"
down_revision = "proc20261216d"
branch_labels = None
depends_on = None

CONSTRAINT = "uq_cheque_request_company_cheque_number"


def _table_exists(bind):
    return sa.inspect(bind).has_table("accounts_cheque_requests")


def _unique_names(bind):
    return {
        item["name"]
        for item in sa.inspect(bind).get_unique_constraints("accounts_cheque_requests")
    }


def upgrade():
    bind = op.get_bind()
    if not _table_exists(bind):
        raise RuntimeError(
            "accounts_cheque_requests must exist before enforcing cheque-number uniqueness"
        )

    # Canonicalize historical values before adding the constraint. Blank legacy
    # values become NULL; no cheque request rows are deleted.
    op.execute(sa.text(
        "UPDATE accounts_cheque_requests "
        "SET cheque_number = NULLIF(upper(trim(cheque_number)), '') "
        "WHERE cheque_number IS NOT NULL"
    ))

    duplicate = bind.execute(sa.text(
        "SELECT company_id, cheque_number, count(*) AS row_count "
        "FROM accounts_cheque_requests "
        "WHERE cheque_number IS NOT NULL "
        "GROUP BY company_id, cheque_number "
        "HAVING count(*) > 1 "
        "LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError(
            "Cannot enforce cheque-number uniqueness: duplicate normalized cheque "
            "numbers exist within a company. Resolve those records without deleting "
            "cheque history, then rerun this migration."
        )

    if CONSTRAINT not in _unique_names(bind):
        with op.batch_alter_table("accounts_cheque_requests") as batch_op:
            batch_op.create_unique_constraint(
                CONSTRAINT, ["company_id", "cheque_number"]
            )


def downgrade():
    bind = op.get_bind()
    if _table_exists(bind) and CONSTRAINT in _unique_names(bind):
        with op.batch_alter_table("accounts_cheque_requests") as batch_op:
            batch_op.drop_constraint(CONSTRAINT, type_="unique")
