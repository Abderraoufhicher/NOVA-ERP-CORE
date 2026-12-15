"""Track supplier bank verification status and reviewer evidence.

Revision ID: sup20261215c
Revises: sup20261215b
"""
from alembic import op
import sqlalchemy as sa

revision = "sup20261215c"
down_revision = "sup20261215b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "procurement_suppliers",
        sa.Column("bank_reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "procurement_suppliers",
        sa.Column("bank_reviewed_by", sa.Integer(), nullable=True),
    )
    op.add_column(
        "procurement_suppliers",
        sa.Column("bank_verification_note", sa.String(length=500), nullable=True),
    )
    op.create_foreign_key(
        "fk_procurement_suppliers_bank_reviewed_by_users",
        "procurement_suppliers",
        "users",
        ["bank_reviewed_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint(
        "fk_procurement_suppliers_bank_reviewed_by_users",
        "procurement_suppliers",
        type_="foreignkey",
    )
    op.drop_column("procurement_suppliers", "bank_verification_note")
    op.drop_column("procurement_suppliers", "bank_reviewed_by")
    op.drop_column("procurement_suppliers", "bank_reviewed_at")
