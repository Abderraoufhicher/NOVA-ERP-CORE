"""Enforce company-scoped uniqueness for issued cheque numbers.

Revision ID: chq20261214d
Revises: nvs20261214c
"""
from alembic import op
import sqlalchemy as sa


revision = "chq20261214d"
down_revision = "nvs20261214c"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "uq_cheque_request_company_cheque_number"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("accounts_cheque_requests"):
        raise RuntimeError(
            "accounts_cheque_requests is missing; apply the runtime schema migrations before cheque uniqueness."
        )

    existing = {
        item.get("name")
        for item in inspector.get_unique_constraints("accounts_cheque_requests")
    }
    if CONSTRAINT_NAME in existing:
        return

    duplicate = bind.execute(sa.text("""
        SELECT company_id, upper(trim(cheque_number)) AS normalized_number, count(*) AS row_count
        FROM accounts_cheque_requests
        WHERE cheque_number IS NOT NULL AND trim(cheque_number) <> ''
        GROUP BY company_id, upper(trim(cheque_number))
        HAVING count(*) > 1
        LIMIT 1
    """)).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce company-scoped cheque number uniqueness: duplicate normalized cheque numbers exist. "
            "Resolve duplicate historical cheque records before retrying this migration."
        )

    with op.batch_alter_table("accounts_cheque_requests") as batch:
        batch.create_unique_constraint(
            CONSTRAINT_NAME,
            ["company_id", "cheque_number"],
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("accounts_cheque_requests"):
        return
    existing = {
        item.get("name")
        for item in inspector.get_unique_constraints("accounts_cheque_requests")
    }
    if CONSTRAINT_NAME in existing:
        with op.batch_alter_table("accounts_cheque_requests") as batch:
            batch.drop_constraint(CONSTRAINT_NAME, type_="unique")
