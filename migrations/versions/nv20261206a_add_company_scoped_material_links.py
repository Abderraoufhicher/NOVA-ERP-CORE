"""Add durable company-scoped links between material catalog, inventory and manual PO lines."""

from alembic import op
import sqlalchemy as sa

revision = "nv20261206a"
down_revision = "nd20261205a"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _unique_exists(bind, table, columns):
    wanted = list(columns)
    return any(
        constraint.get("column_names") == wanted
        for constraint in sa.inspect(bind).get_unique_constraints(table)
    )


def _ensure_unique(bind, table, columns, name):
    if _unique_exists(bind, table, columns):
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.create_unique_constraint(name, columns)
    else:
        op.create_unique_constraint(name, table, columns)


def _fk_exists(bind, table, name):
    return any(
        constraint.get("name") == name
        for constraint in sa.inspect(bind).get_foreign_keys(table)
    )


def _ensure_fk(bind, table, name, local_cols, remote_table, remote_cols, ondelete=None):
    if _fk_exists(bind, table, name):
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.create_foreign_key(
                name, remote_table, local_cols, remote_cols, ondelete=ondelete
            )
    else:
        op.create_foreign_key(
            name, table, remote_table, local_cols, remote_cols, ondelete=ondelete
        )


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    required = {
        "material_catalog_items",
        "inventory_items",
        "procurement_manual_purchase_orders",
        "procurement_manual_purchase_order_items",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Cannot add material links; required tables are missing: "
            + ", ".join(sorted(missing))
        )

    # Composite references prevent a row in one company from pointing to
    # another company's material or purchase order.
    _ensure_unique(
        bind, "material_catalog_items", ["company_id", "id"],
        "uq_material_item_company_id",
    )
    _ensure_unique(
        bind, "procurement_manual_purchase_orders", ["company_id", "id"],
        "uq_manual_po_company_id",
    )

    # Durable, one-to-one inventory item -> material catalog mapping.
    if "material_catalog_item_id" not in _columns(bind, "inventory_items"):
        op.add_column(
            "inventory_items",
            sa.Column("material_catalog_item_id", sa.String(36), nullable=True),
        )

    bind.execute(sa.text("""
        UPDATE inventory_items AS inv
        SET material_catalog_item_id = (
            SELECT cat.id
            FROM material_catalog_items AS cat
            WHERE cat.company_id = inv.company_id
              AND lower(trim(cat.item_no)) = lower(trim(inv.sku))
        )
        WHERE inv.material_catalog_item_id IS NULL
          AND (
            SELECT count(*)
            FROM material_catalog_items AS cat
            WHERE cat.company_id = inv.company_id
              AND lower(trim(cat.item_no)) = lower(trim(inv.sku))
          ) = 1
          AND (
            SELECT count(*)
            FROM inventory_items AS other
            WHERE other.company_id = inv.company_id
              AND lower(trim(other.sku)) = lower(trim(inv.sku))
          ) = 1
    """))

    _ensure_unique(
        bind, "inventory_items",
        ["company_id", "material_catalog_item_id"],
        "uq_inventory_item_company_catalog_material",
    )
    _ensure_fk(
        bind, "inventory_items",
        "fk_inventory_item_company_catalog_material",
        ["company_id", "material_catalog_item_id"],
        "material_catalog_items", ["company_id", "id"], "RESTRICT",
    )

    # Persist the owning company on manual PO lines so the catalog and parent
    # PO are both protected by composite foreign keys.
    if "company_id" not in _columns(bind, "procurement_manual_purchase_order_items"):
        op.add_column(
            "procurement_manual_purchase_order_items",
            sa.Column("company_id", sa.String(36), nullable=True),
        )

    bind.execute(sa.text("""
        UPDATE procurement_manual_purchase_order_items AS line
        SET company_id = po.company_id
        FROM procurement_manual_purchase_orders AS po
        WHERE line.purchase_order_id = po.id
          AND line.company_id IS NULL
    """))

    unresolved = bind.execute(sa.text("""
        SELECT count(*)
        FROM procurement_manual_purchase_order_items
        WHERE company_id IS NULL
    """)).scalar_one()
    if unresolved:
        raise RuntimeError(
            f"Migration stopped: {unresolved} manual PO lines have no owning company"
        )

    mismatched = bind.execute(sa.text("""
        SELECT count(*)
        FROM procurement_manual_purchase_order_items AS line
        JOIN material_catalog_items AS cat
          ON cat.id = line.catalog_item_id
        WHERE line.catalog_item_id IS NOT NULL
          AND line.company_id <> cat.company_id
    """)).scalar_one()
    if mismatched:
        raise RuntimeError(
            "Migration stopped: manual PO lines contain cross-company catalog references"
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(
            "procurement_manual_purchase_order_items", recreate="always"
        ) as batch:
            batch.alter_column(
                "company_id", existing_type=sa.String(36), nullable=False
            )
    else:
        op.alter_column(
            "procurement_manual_purchase_order_items",
            "company_id",
            existing_type=sa.String(36),
            nullable=False,
        )

    _ensure_fk(
        bind, "procurement_manual_purchase_order_items",
        "fk_manual_po_item_company_order",
        ["company_id", "purchase_order_id"],
        "procurement_manual_purchase_orders", ["company_id", "id"], "CASCADE",
    )
    _ensure_fk(
        bind, "procurement_manual_purchase_order_items",
        "fk_manual_po_item_company_catalog_material",
        ["company_id", "catalog_item_id"],
        "material_catalog_items", ["company_id", "id"], "RESTRICT",
    )


def _index_exists(bind, table, name):
    return any(
        index.get("name") == name
        for index in sa.inspect(bind).get_indexes(table)
    )


def _drop_unique(bind, table, name):
    if not any(
        constraint.get("name") == name
        for constraint in sa.inspect(bind).get_unique_constraints(table)
    ):
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.drop_constraint(name, type_="unique")
    else:
        op.drop_constraint(name, table, type_="unique")


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "inventory_items" in tables:
        index_name = "ix_inventory_items_material_catalog_item_id"
        if _index_exists(bind, "inventory_items", index_name):
            op.drop_index(index_name, table_name="inventory_items")
        if _fk_exists(bind, "inventory_items", "fk_inventory_item_company_catalog_material"):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("inventory_items", recreate="always") as batch:
                    batch.drop_constraint(
                        "fk_inventory_item_company_catalog_material", type_="foreignkey"
                    )
                    if _unique_exists(bind, "inventory_items", ["company_id", "material_catalog_item_id"]):
                        batch.drop_constraint(
                            "uq_inventory_item_company_catalog_material", type_="unique"
                        )
                    if "material_catalog_item_id" in _columns(bind, "inventory_items"):
                        batch.drop_column("material_catalog_item_id")
            else:
                op.drop_constraint(
                    "fk_inventory_item_company_catalog_material",
                    "inventory_items", type_="foreignkey",
                )
                if _unique_exists(bind, "inventory_items", ["company_id", "material_catalog_item_id"]):
                    op.drop_constraint(
                        "uq_inventory_item_company_catalog_material",
                        "inventory_items", type_="unique",
                    )
                if "material_catalog_item_id" in _columns(bind, "inventory_items"):
                    op.drop_column("inventory_items", "material_catalog_item_id")

    if "procurement_manual_purchase_order_items" in tables:
        index_name = "ix_procurement_manual_purchase_order_items_company_id"
        if _index_exists(bind, "procurement_manual_purchase_order_items", index_name):
            op.drop_index(index_name, table_name="procurement_manual_purchase_order_items")
        fk_names = (
            "fk_manual_po_item_company_catalog_material",
            "fk_manual_po_item_company_order",
        )
        existing_fks = {
            fk.get("name")
            for fk in sa.inspect(bind).get_foreign_keys(
                "procurement_manual_purchase_order_items"
            )
        }
        if any(name in existing_fks for name in fk_names):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table(
                    "procurement_manual_purchase_order_items", recreate="always"
                ) as batch:
                    for name in fk_names:
                        if name in existing_fks:
                            batch.drop_constraint(name, type_="foreignkey")
                    if "company_id" in _columns(bind, "procurement_manual_purchase_order_items"):
                        batch.drop_column("company_id")
            else:
                for name in fk_names:
                    if name in existing_fks:
                        op.drop_constraint(
                            name, "procurement_manual_purchase_order_items",
                            type_="foreignkey",
                        )
                if "company_id" in _columns(bind, "procurement_manual_purchase_order_items"):
                    op.drop_column(
                        "procurement_manual_purchase_order_items", "company_id"
                    )

    _drop_unique(
        bind, "procurement_manual_purchase_orders", "uq_manual_po_company_id"
    )
    _drop_unique(bind, "material_catalog_items", "uq_material_item_company_id")
