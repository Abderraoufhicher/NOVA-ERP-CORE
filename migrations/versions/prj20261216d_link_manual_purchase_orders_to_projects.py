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

TABLE = "procurement_manual_purchase_orders"
INDEX = "ix_procurement_manual_purchase_orders_project_id"
FOREIGN_KEY = "fk_manual_po_company_project"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if "project_id" not in columns:
        op.add_column(TABLE, sa.Column("project_id", sa.String(36), nullable=True))

    inspector = sa.inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, ["project_id"])

    inspector = sa.inspect(bind)
    foreign_keys = {fk.get("name") for fk in inspector.get_foreign_keys(TABLE)}
    if FOREIGN_KEY not in foreign_keys:
        op.create_foreign_key(
            FOREIGN_KEY,
            TABLE,
            "procurement_projects",
            ["company_id", "project_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    foreign_keys = {fk.get("name") for fk in inspector.get_foreign_keys(TABLE)}
    if FOREIGN_KEY in foreign_keys:
        op.drop_constraint(FOREIGN_KEY, TABLE, type_="foreignkey")

    inspector = sa.inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX in indexes:
        op.drop_index(INDEX, table_name=TABLE)

    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if "project_id" in columns:
        op.drop_column(TABLE, "project_id")
