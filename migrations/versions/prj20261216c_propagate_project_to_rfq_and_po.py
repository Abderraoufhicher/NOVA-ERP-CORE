"""Propagate project identity through RFQs and purchase orders.

Revision ID: prj20261216c
Revises: prj20261216b
"""
from alembic import op
import sqlalchemy as sa

revision = "prj20261216c"
down_revision = "prj20261216b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("procurement_rfqs", sa.Column("project_id", sa.String(36), nullable=True))
    op.create_index("ix_procurement_rfqs_project_id", "procurement_rfqs", ["project_id"])
    op.create_foreign_key(
        "fk_procurement_rfq_company_project",
        "procurement_rfqs",
        "procurement_projects",
        ["company_id", "project_id"],
        ["company_id", "id"],
        ondelete="RESTRICT",
    )
    op.add_column("procurement_purchase_orders", sa.Column("project_id", sa.String(36), nullable=True))
    op.create_index("ix_procurement_purchase_orders_project_id", "procurement_purchase_orders", ["project_id"])
    op.create_foreign_key(
        "fk_po_company_project",
        "procurement_purchase_orders",
        "procurement_projects",
        ["company_id", "project_id"],
        ["company_id", "id"],
        ondelete="RESTRICT",
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("UPDATE procurement_rfqs AS r SET project_id = p.project_id FROM purchase_requests AS p WHERE p.id = r.purchase_request_id AND p.company_id = r.company_id AND r.project_id IS NULL")
        op.execute("UPDATE procurement_purchase_orders AS po SET project_id = r.project_id FROM procurement_rfqs AS r WHERE r.id = po.rfq_id AND r.company_id = po.company_id AND po.project_id IS NULL")


def downgrade() -> None:
    op.drop_constraint("fk_po_company_project", "procurement_purchase_orders", type_="foreignkey")
    op.drop_index("ix_procurement_purchase_orders_project_id", table_name="procurement_purchase_orders")
    op.drop_column("procurement_purchase_orders", "project_id")
    op.drop_constraint("fk_procurement_rfq_company_project", "procurement_rfqs", type_="foreignkey")
    op.drop_index("ix_procurement_rfqs_project_id", table_name="procurement_rfqs")
    op.drop_column("procurement_rfqs", "project_id")
