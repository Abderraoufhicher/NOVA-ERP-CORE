"""Add supplier bank verification review audit fields.

Revision ID: bvr20261215a
Revises: qsp20261215a
"""
from alembic import op
import sqlalchemy as sa

revision = "bvr20261215a"
down_revision = "qsp20261215a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        raise RuntimeError(
            "Supplier bank review migration stopped: procurement_suppliers table is missing."
        )
    existing = {
        column["name"]
        for column in sa.inspect(bind).get_columns("procurement_suppliers")
    }
    columns = (
        (
            "bank_reviewed_at",
            sa.DateTime(timezone=True),
            True,
            None,
        ),
        (
            "bank_reviewed_by",
            sa.Integer(),
            True,
            None,
        ),
        (
            "bank_verification_note",
            sa.String(length=500),
            True,
            None,
        ),
    )
    for name, column_type, nullable, _default in columns:
        if name in existing:
            continue
        kwargs = {"nullable": nullable}
        if name == "bank_reviewed_by":
            kwargs["foreign_key"] = None
            op.add_column(
                "procurement_suppliers",
                sa.Column(
                    name,
                    column_type,
                    sa.ForeignKey("users.id"),
                    nullable=nullable,
                ),
            )
        else:
            op.add_column(
                "procurement_suppliers",
                sa.Column(name, column_type, **kwargs),
            )


def downgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        return
    existing = {
        column["name"]
        for column in sa.inspect(bind).get_columns("procurement_suppliers")
    }
    for name in (
        "bank_verification_note",
        "bank_reviewed_by",
        "bank_reviewed_at",
    ):
        if name in existing:
            op.drop_column("procurement_suppliers", name)
