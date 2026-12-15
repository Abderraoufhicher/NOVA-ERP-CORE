"""Add receipt storage for manual purchase orders."""

from alembic import op
import sqlalchemy as sa

from app.db import Base
from app.procurement import inventory_models  # noqa: F401
from app.procurement import manual_purchase_orders  # noqa: F401


revision = "9b6d2f4a1c80"
down_revision = "c4e7a1b9d230"
branch_labels = None
depends_on = None


TABLES = [
    "manual_inventory_receipts",
    "manual_inventory_receipt_lines",
]


def upgrade():
    bind = op.get_bind()
    existing = {
        tuple(item.get("column_names") or ())
        for item in __import__("sqlalchemy").inspect(bind).get_unique_constraints("inventory_warehouses")
    }
    if ("company_id", "id") not in existing:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("inventory_warehouses") as batch:
                batch.create_unique_constraint("uq_inventory_warehouse_company_id", ["company_id", "id"])
        else:
            op.create_unique_constraint("uq_inventory_warehouse_company_id", "inventory_warehouses", ["company_id", "id"])

    item_unique = {
        tuple(item.get("column_names") or ())
        for item in sa.inspect(bind).get_unique_constraints("inventory_items")
    }
    if ("company_id", "id") not in item_unique:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("inventory_items") as batch:
                batch.create_unique_constraint("uq_inventory_item_company_id", ["company_id", "id"])
        else:
            op.create_unique_constraint("uq_inventory_item_company_id", "inventory_items", ["company_id", "id"])
    # Ensure the composite tenant key exists on older inventory schemas
    # before receipt lines add their (company_id, item_id) foreign key.
    if "inventory_items" in __import__("sqlalchemy").inspect(bind).get_table_names():
        item_uniques = {
            tuple(item.get("column_names") or ())
            for item in __import__("sqlalchemy").inspect(bind).get_unique_constraints("inventory_items")
        }
        if ("company_id", "id") not in item_uniques:
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("inventory_items") as batch:
                    batch.create_unique_constraint("uq_inventory_item_company_id", ["company_id", "id"])
            else:
                op.create_unique_constraint("uq_inventory_item_company_id", "inventory_items", ["company_id", "id"])

    # The projects table is introduced by the later Project Management
    # migration. Create the legacy receipt tables without this one deferred
    # composite FK; pm20261215b installs it after projects exists.
    import sqlalchemy as sa
    receipt_table = Base.metadata.tables["manual_inventory_receipts"]
    for constraint in list(receipt_table.constraints):
        if isinstance(constraint, sa.ForeignKeyConstraint) and any(
            element.column.table.name == "projects"
            for element in constraint.elements
        ):
            receipt_table.constraints.remove(constraint)

    Base.metadata.create_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in TABLES],
        checkfirst=True,
    )


def downgrade():
    bind = op.get_bind()
    Base.metadata.drop_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in reversed(TABLES)],
        checkfirst=True,
    )
