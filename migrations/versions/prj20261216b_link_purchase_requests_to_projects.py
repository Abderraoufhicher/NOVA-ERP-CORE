"""Link purchase requests to company-scoped projects.

Revision ID: prj20261216b
Revises: prj20261216a
"""
from alembic import op
import sqlalchemy as sa

revision = "prj20261216b"
down_revision = "prj20261216a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "purchase_requests",
        sa.Column("project_id", sa.String(36), nullable=True),
    )
    op.create_index(
        "ix_purchase_requests_project_id",
        "purchase_requests",
        ["project_id"],
    )
    op.create_foreign_key(
        "fk_purchase_request_company_project",
        "purchase_requests",
        "procurement_projects",
        ["company_id", "project_id"],
        ["company_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_purchase_request_company_project",
        "purchase_requests",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_purchase_requests_project_id",
        table_name="purchase_requests",
    )
    op.drop_column("purchase_requests", "project_id")
