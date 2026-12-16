"""Link manual purchase orders to company-scoped projects.

Revision ID: prj20261216d
Revises: prj20261216c
"""
from alembic import op
import sqlalchemy as sa

revision = "prj20261216d"
down_revision = "prj20261216c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "procurement_manual_purchase_orders",
        sa.Column("project_id", sa.String(36), nullable=True),
    )
    op.create_index(
        "ix_procurement_manual_purchase_orders_project_id",
        "procurement_manual_purchase_orders",
        ["project_id"],
    )
    op.create_foreign_key(
        "fk_manual_po_company_project",
        "procurement_manual_purchase_orders",
        "procurement_projects",
        ["company_id", "project_id"],
        ["company_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_manual_po_company_project",
        "procurement_manual_purchase_orders",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_procurement_manual_purchase_orders_project_id",
        table_name="procurement_manual_purchase_orders",
    )
    op.drop_column("procurement_manual_purchase_orders", "project_id")
