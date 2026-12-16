"""Link completed equipment maintenance costs to project expenses.

Revision ID: fam20261216b
Revises: fau20261216a
"""
from alembic import op
import sqlalchemy as sa

revision = "fam20261216b"
down_revision = "fau20261216a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "fixed_asset_maintenance" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("fixed_asset_maintenance")}
    if "project_expense_id" not in columns:
        op.add_column(
            "fixed_asset_maintenance",
            sa.Column("project_expense_id", sa.String(36), nullable=True))
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("fixed_asset_maintenance")}
    if "ix_fixed_asset_maintenance_project_expense_id" not in indexes:
        op.create_index(
            "ix_fixed_asset_maintenance_project_expense_id",
            "fixed_asset_maintenance", ["project_expense_id"])
    uniques = {c.get("name") for c in sa.inspect(bind).get_unique_constraints("fixed_asset_maintenance")}
    if "uq_fixed_asset_maintenance_project_expense" not in uniques:
        op.create_unique_constraint(
            "uq_fixed_asset_maintenance_project_expense",
            "fixed_asset_maintenance", ["company_id", "project_expense_id"])
    fks = {f.get("name") for f in sa.inspect(bind).get_foreign_keys("fixed_asset_maintenance")}
    if "fk_fixed_asset_maintenance_company_expense" not in fks:
        op.create_foreign_key(
            "fk_fixed_asset_maintenance_company_expense",
            "fixed_asset_maintenance", "project_expenses",
            ["company_id", "project_expense_id"],
            ["company_id", "id"], ondelete="RESTRICT")


def downgrade():
    bind = op.get_bind()
    if "fixed_asset_maintenance" not in sa.inspect(bind).get_table_names():
        return
    fks = {f.get("name") for f in sa.inspect(bind).get_foreign_keys("fixed_asset_maintenance")}
    if "fk_fixed_asset_maintenance_company_expense" in fks:
        op.drop_constraint(
            "fk_fixed_asset_maintenance_company_expense",
            "fixed_asset_maintenance", type_="foreignkey")
    uniques = {c.get("name") for c in sa.inspect(bind).get_unique_constraints("fixed_asset_maintenance")}
    if "uq_fixed_asset_maintenance_project_expense" in uniques:
        op.drop_constraint(
            "uq_fixed_asset_maintenance_project_expense",
            "fixed_asset_maintenance", type_="unique")
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("fixed_asset_maintenance")}
    if "ix_fixed_asset_maintenance_project_expense_id" in indexes:
        op.drop_index(
            "ix_fixed_asset_maintenance_project_expense_id",
            table_name="fixed_asset_maintenance")
    columns = {c["name"] for c in sa.inspect(bind).get_columns("fixed_asset_maintenance")}
    if "project_expense_id" in columns:
        op.drop_column("fixed_asset_maintenance", "project_expense_id")
