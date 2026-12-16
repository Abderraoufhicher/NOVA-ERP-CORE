"""Track supplier bank detail editor for maker-checker enforcement.

Revision ID: bmk20261215a
Revises: pam20261215a
"""
from alembic import op
import sqlalchemy as sa

revision = "bmk20261215a"
down_revision = "pam20261215a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        raise RuntimeError("Supplier bank maker-checker migration stopped: procurement_suppliers is missing")
    existing = {column["name"] for column in sa.inspect(bind).get_columns("procurement_suppliers")}
    if "bank_details_updated_by" not in existing:
        op.add_column(
            "procurement_suppliers",
            sa.Column(
                "bank_details_updated_by",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
    if "bank_details_updated_at" not in existing:
        op.add_column(
            "procurement_suppliers",
            sa.Column("bank_details_updated_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        return
    existing = {column["name"] for column in sa.inspect(bind).get_columns("procurement_suppliers")}
    if "bank_details_updated_at" in existing:
        op.drop_column("procurement_suppliers", "bank_details_updated_at")
    if "bank_details_updated_by" in existing:
        op.drop_column("procurement_suppliers", "bank_details_updated_by")
