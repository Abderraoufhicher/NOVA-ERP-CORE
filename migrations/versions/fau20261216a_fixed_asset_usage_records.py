"""Add tenant-scoped fixed asset fuel and engine-hour usage records.

Revision ID: fau20261216a
Revises: einv20261216d
"""
from alembic import op
import sqlalchemy as sa

revision = "fau20261216a"
down_revision = "einv20261216d"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "fixed_asset_usage_records" not in tables:
        op.create_table(
            "fixed_asset_usage_records",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("asset_id", sa.String(36), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("usage_date", sa.Date(), nullable=False),
            sa.Column("engine_hours_start", sa.Numeric(18, 4)),
            sa.Column("engine_hours_end", sa.Numeric(18, 4)),
            sa.Column("fuel_quantity", sa.Numeric(18, 4)),
            sa.Column("fuel_unit_price", sa.Numeric(18, 4)),
            sa.Column("fuel_total_cost", sa.Numeric(18, 4)),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("source", sa.String(12), server_default="manual",
                      nullable=False),
            sa.Column("provider_code", sa.String(80)),
            sa.Column("device_id", sa.String(120)),
            sa.Column("project_expense_id", sa.String(36)),
            sa.Column("notes", sa.Text()),
            sa.Column("recorded_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_fixed_asset_usage_company_id"),
            sa.UniqueConstraint("company_id", "project_expense_id",
                                name="uq_fixed_asset_usage_project_expense"),
            sa.ForeignKeyConstraint(
                ["company_id", "asset_id"],
                ["fixed_assets.company_id", "fixed_assets.id"],
                name="fk_fixed_asset_usage_company_asset",
                ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(
                ["company_id", "project_id"],
                ["projects.company_id", "projects.id"],
                name="fk_fixed_asset_usage_company_project",
                ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(
                ["company_id", "project_expense_id"],
                ["project_expenses.company_id", "project_expenses.id"],
                name="fk_fixed_asset_usage_company_expense",
                ondelete="RESTRICT"),
            sa.CheckConstraint(
                "source IN ('manual','device')",
                name="ck_fixed_asset_usage_source"),
            sa.CheckConstraint(
                "(engine_hours_start IS NULL AND engine_hours_end IS NULL) OR "
                "(engine_hours_start IS NOT NULL AND engine_hours_end IS NOT NULL "
                "AND engine_hours_start >= 0 "
                "AND engine_hours_end >= engine_hours_start)",
                name="ck_fixed_asset_usage_engine_hours"),
            sa.CheckConstraint(
                "fuel_quantity IS NULL OR fuel_quantity > 0",
                name="ck_fixed_asset_usage_fuel_quantity"),
            sa.CheckConstraint(
                "fuel_unit_price IS NULL OR fuel_unit_price >= 0",
                name="ck_fixed_asset_usage_fuel_unit_price"),
            sa.CheckConstraint(
                "fuel_total_cost IS NULL OR fuel_total_cost >= 0",
                name="ck_fixed_asset_usage_fuel_total_cost"),
            sa.CheckConstraint(
                "fuel_quantity IS NULL OR "
                "(fuel_unit_price IS NOT NULL AND fuel_total_cost IS NOT NULL)",
                name="ck_fixed_asset_usage_fuel_cost_complete"),
            sa.CheckConstraint(
                "(source = 'manual' AND provider_code IS NULL AND device_id IS NULL) OR "
                "(source = 'device' AND provider_code IS NOT NULL AND device_id IS NOT NULL)",
                name="ck_fixed_asset_usage_source_identity"),
            sa.CheckConstraint(
                "fuel_quantity IS NOT NULL OR "
                "(engine_hours_start IS NOT NULL AND engine_hours_end IS NOT NULL)",
                name="ck_fixed_asset_usage_has_measurement"),
            sa.CheckConstraint(
                "project_expense_id IS NULL OR project_id IS NOT NULL",
                name="ck_fixed_asset_usage_expense_requires_project"),
        )
    inspector = sa.inspect(bind)
    indexes = {
        (idx.get("name"), tuple(idx.get("column_names") or ()))
        for idx in inspector.get_indexes("fixed_asset_usage_records")
    }
    for name, columns in (
        ("ix_fixed_asset_usage_company_asset_date",
         ("company_id", "asset_id", "usage_date")),
        ("ix_fixed_asset_usage_company_project_date",
         ("company_id", "project_id", "usage_date")),
    ):
        if (name, columns) not in indexes:
            op.create_index(name, "fixed_asset_usage_records", list(columns))
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE fixed_asset_usage_records ENABLE ROW LEVEL SECURITY")
        op.execute(
            "ALTER TABLE fixed_asset_usage_records FORCE ROW LEVEL SECURITY")
        op.execute("""
            CREATE POLICY fixed_asset_usage_tenant_isolation
            ON fixed_asset_usage_records
            USING (
                company_id::text = nullif(current_setting('app.company_id', true), '')
                OR current_setting('app.platform_access', true) = 'on'
            )
            WITH CHECK (
                company_id::text = nullif(current_setting('app.company_id', true), '')
                OR current_setting('app.platform_access', true) = 'on'
            )
        """)


def downgrade():
    bind = op.get_bind()
    if "fixed_asset_usage_records" in sa.inspect(bind).get_table_names():
        if bind.dialect.name == "postgresql":
            op.execute(
                "DROP POLICY IF EXISTS fixed_asset_usage_tenant_isolation "
                "ON fixed_asset_usage_records")
        op.drop_table("fixed_asset_usage_records")
