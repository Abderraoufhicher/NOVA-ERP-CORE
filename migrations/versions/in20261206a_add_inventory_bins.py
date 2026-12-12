"""Create warehouse bins and backfill the legacy stock ledger safely.

This migration is deliberately compatible with deployments where SQLAlchemy
Base.metadata.create_all() may already have created the bin table or the new
columns before Alembic is invoked.
"""
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "in20261206a"
down_revision = "nvi20261206a"
branch_labels = None
depends_on = None


def _index_names(bind, table):
    return {entry["name"] for entry in sa.inspect(bind).get_indexes(table)}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "inventory_bins" not in tables:
        op.create_table(
            "inventory_bins",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id"), nullable=False),
            sa.Column("bin_code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("zone", sa.String(80)),
            sa.Column("aisle", sa.String(80)),
            sa.Column("rack", sa.String(80)),
            sa.Column("shelf", sa.String(80)),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("warehouse_id", "bin_code", name="uq_inventory_bin_warehouse_code"),
        )

    for table in ("inventory_balances", "inventory_movements"):
        columns = {column["name"] for column in sa.inspect(bind).get_columns(table)}
        if "bin_id" not in columns:
            op.add_column(table, sa.Column("bin_id", sa.String(36), nullable=True))

    warehouses = bind.execute(
        sa.text("SELECT id, company_id, created_by FROM inventory_warehouses ORDER BY id")
    ).mappings().all()

    for warehouse in warehouses:
        bins = bind.execute(
            sa.text(
                "SELECT id, bin_code, is_default, is_active "
                "FROM inventory_bins WHERE warehouse_id=:warehouse_id "
                "ORDER BY is_default DESC, is_active DESC, created_at ASC, id ASC"
            ),
            {"warehouse_id": warehouse["id"]},
        ).mappings().all()

        active_default = next(
            (entry for entry in bins if entry["is_default"] and entry["is_active"]),
            None,
        )
        chosen = active_default or next(
            (entry for entry in bins if entry["is_active"]),
            None,
        )

        if chosen is None:
            existing_codes = {entry["bin_code"] for entry in bins}
            code = "DEFAULT" if "DEFAULT" not in existing_codes else "DEFAULT-RECOVERY"
            chosen_id = str(uuid4())
            bind.execute(
                sa.text(
                    "INSERT INTO inventory_bins "
                    "(id, company_id, warehouse_id, bin_code, name, is_default, is_active, created_by, created_at) "
                    "VALUES (:id, :company_id, :warehouse_id, :bin_code, 'Default', :is_default, :is_active, :created_by, CURRENT_TIMESTAMP)"
                ),
                {
                    "id": chosen_id,
                    "company_id": warehouse["company_id"],
                    "warehouse_id": warehouse["id"],
                    "bin_code": code,
                    "is_default": True,
                    "is_active": True,
                    "created_by": warehouse["created_by"],
                },
            )
        else:
            chosen_id = chosen["id"]
            bind.execute(
                sa.text(
                    "UPDATE inventory_bins SET is_default = CASE WHEN id=:chosen_id THEN :yes ELSE :no END "
                    "WHERE warehouse_id=:warehouse_id"
                ),
                {
                    "chosen_id": chosen_id,
                    "yes": True,
                    "no": False,
                    "warehouse_id": warehouse["id"],
                },
            )

        for table in ("inventory_balances", "inventory_movements"):
            bind.execute(
                sa.text(
                    f"UPDATE {table} SET bin_id=:bin_id "
                    "WHERE warehouse_id=:warehouse_id AND bin_id IS NULL"
                ),
                {"bin_id": chosen_id, "warehouse_id": warehouse["id"]},
            )

    for table, name, columns in (
        ("inventory_bins", "ix_inventory_bins_company_id", ["company_id"]),
        ("inventory_bins", "ix_inventory_bins_warehouse_id", ["warehouse_id"]),
        ("inventory_balances", "ix_inventory_balances_bin_id", ["bin_id"]),
        ("inventory_movements", "ix_inventory_movements_bin_id", ["bin_id"]),
    ):
        if name not in _index_names(bind, table):
            op.create_index(name, table, columns)


def downgrade():
    bind = op.get_bind()
    for table, name in (
        ("inventory_movements", "ix_inventory_movements_bin_id"),
        ("inventory_balances", "ix_inventory_balances_bin_id"),
        ("inventory_bins", "ix_inventory_bins_warehouse_id"),
        ("inventory_bins", "ix_inventory_bins_company_id"),
    ):
        if name in _index_names(bind, table):
            op.drop_index(name, table_name=table)

    for table in ("inventory_movements", "inventory_balances"):
        inspector = sa.inspect(bind)
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "bin_id" not in columns:
            continue
        foreign_keys = inspector.get_foreign_keys(table)
        unique_constraints = inspector.get_unique_constraints(table)
        with op.batch_alter_table(table) as batch_op:
            for foreign_key in foreign_keys:
                if "bin_id" in (foreign_key.get("constrained_columns") or ()) and foreign_key.get("name"):
                    batch_op.drop_constraint(foreign_key["name"], type_="foreignkey")
            for unique in unique_constraints:
                if "bin_id" in (unique.get("column_names") or ()) and unique.get("name"):
                    batch_op.drop_constraint(unique["name"], type_="unique")
            batch_op.drop_column("bin_id")

    if "inventory_bins" in sa.inspect(bind).get_table_names():
        op.drop_table("inventory_bins")
