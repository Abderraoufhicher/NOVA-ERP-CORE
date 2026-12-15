"""Add moving weighted-average inventory valuation subledger."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206a"
down_revision = ("gl20261206b", "it20261206b", "nvi20261206a")
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "inventory_valuation_balances" not in tables:
        op.create_table(
            "inventory_valuation_balances",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id"), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("total_cost", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("average_unit_cost", sa.Numeric(20, 8), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "warehouse_id", "item_id", name="uq_inventory_valuation_company_warehouse_item"),
            sa.CheckConstraint("quantity >= 0", name="ck_inventory_valuation_quantity_nonnegative"),
            sa.CheckConstraint("total_cost >= 0", name="ck_inventory_valuation_total_cost_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_inventory_valuation_company_item", ondelete="RESTRICT"),
        )
        op.create_index("ix_inventory_valuation_balances_company_id", "inventory_valuation_balances", ["company_id"])
        op.create_index("ix_inventory_valuation_balances_warehouse_id", "inventory_valuation_balances", ["warehouse_id"])
        op.create_index("ix_inventory_valuation_balances_item_id", "inventory_valuation_balances", ["item_id"])
    if "inventory_cost_transactions" not in tables:
        op.create_table(
            "inventory_cost_transactions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id"), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("movement_id", sa.String(36), sa.ForeignKey("inventory_movements.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reference_movement_id", sa.String(36), sa.ForeignKey("inventory_movements.id", ondelete="RESTRICT")),
            sa.Column("movement_type", sa.String(30), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit_cost", sa.Numeric(20, 8), nullable=False),
            sa.Column("total_cost", sa.Numeric(20, 4), nullable=False),
            sa.Column("quantity_before", sa.Numeric(18, 4), nullable=False),
            sa.Column("quantity_after", sa.Numeric(18, 4), nullable=False),
            sa.Column("value_before", sa.Numeric(20, 4), nullable=False),
            sa.Column("value_after", sa.Numeric(20, 4), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "movement_id", name="uq_inventory_cost_company_movement"),
            sa.CheckConstraint("quantity > 0", name="ck_inventory_cost_quantity_positive"),
            sa.CheckConstraint("unit_cost >= 0 AND total_cost >= 0", name="ck_inventory_cost_values_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_inventory_cost_company_item", ondelete="RESTRICT"),
        )
        op.create_index("ix_inventory_cost_transactions_company_id", "inventory_cost_transactions", ["company_id"])
        op.create_index("ix_inventory_cost_transactions_warehouse_id", "inventory_cost_transactions", ["warehouse_id"])
        op.create_index("ix_inventory_cost_transactions_item_id", "inventory_cost_transactions", ["item_id"])
        op.create_index("ix_inventory_cost_transactions_reference_movement_id", "inventory_cost_transactions", ["reference_movement_id"])
        op.create_index("ix_inventory_cost_transactions_created_at", "inventory_cost_transactions", ["created_at"])
        op.create_index("ix_inventory_cost_company_item_created", "inventory_cost_transactions", ["company_id", "item_id", "created_at"])


def downgrade():
    op.drop_index("ix_inventory_cost_company_item_created", table_name="inventory_cost_transactions")
    op.drop_table("inventory_cost_transactions")
    op.drop_table("inventory_valuation_balances")
