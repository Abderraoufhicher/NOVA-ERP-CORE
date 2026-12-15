"""Add NOVA inventory module safely.

Recovery fix (pre-production closure follow-up): this revision originally
created its tables from the *current* ORM metadata
(``Base.metadata.create_all``).  As the models evolved, that made the
revision non-reproducible: today's ``inventory_receipt_lines`` model carries
composite tenant foreign keys referencing columns that do not exist yet at
this point in history (e.g. ``procurement_purchase_order_items.company_id``,
added much later), so ``alembic upgrade head`` on an empty database died
here with ``UndefinedColumn: company_id``.

The DDL below is frozen to the schema as of this revision, reconstructed
from the later migrations that evolve these tables:

* ``inventory_receipt_lines`` has no ``company_id`` yet
  (``proc20261212g`` adds/backfills it) and no ``purchase_order_id`` yet
  (``proc20261212m`` adds/backfills it).
* No ``bin_id`` on balances/movements (``in20261206a``/``ib20261206b``),
  no ``tracking_mode`` on items (``it20261206a``), no
  ``material_catalog_item_id`` on items (``nv20261206a``), no
  ``source_receipt_line_id`` on movements (``iv20261206c``).
* Single-column foreign keys only; the composite tenant FKs and the
  ``(company_id, id)`` unique keys are installed by ``proc20261212g`` and
  successors, which drop these single-column FKs by inspection.

Editing an already-applied revision is safe for existing databases: Alembic
never re-runs it, and the inspector guards below preserve the original
checkfirst behaviour for deployments where an application bootstrap already
created some or all of these tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "e42a7b9c1d30"
down_revision = "d91e6a2b4f80"
branch_labels = None
depends_on = None


def _create_warehouses():
    op.create_table(
        "inventory_warehouses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("warehouse_code", sa.String(60), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "company_id", "warehouse_code",
            name="uq_inventory_warehouse_company_code",
        ),
    )
    op.create_index(
        "ix_inventory_warehouses_company_id", "inventory_warehouses", ["company_id"]
    )


def _create_items():
    op.create_table(
        "inventory_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("sku", sa.String(80), nullable=False),
        sa.Column("name", sa.String(250), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("specification", sa.Text(), nullable=True),
        sa.Column("category", sa.String(120), nullable=True),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("minimum_stock", sa.Numeric(18, 4), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "company_id", "sku", name="uq_inventory_item_company_sku"
        ),
        sa.CheckConstraint(
            "minimum_stock >= 0",
            name="ck_inventory_item_minimum_stock_nonnegative",
        ),
    )
    op.create_index("ix_inventory_items_company_id", "inventory_items", ["company_id"])


def _create_balances():
    op.create_table(
        "inventory_balances",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column(
            "warehouse_id", sa.String(36),
            sa.ForeignKey("inventory_warehouses.id"), nullable=False,
        ),
        sa.Column(
            "item_id", sa.String(36),
            sa.ForeignKey("inventory_items.id"), nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "warehouse_id", "item_id",
            name="uq_inventory_balance_warehouse_item",
        ),
        sa.CheckConstraint(
            "quantity >= 0", name="ck_inventory_balance_quantity_nonnegative"
        ),
    )
    op.create_index("ix_inventory_balances_company_id", "inventory_balances", ["company_id"])
    op.create_index("ix_inventory_balances_warehouse_id", "inventory_balances", ["warehouse_id"])
    op.create_index("ix_inventory_balances_item_id", "inventory_balances", ["item_id"])


def _create_receipts():
    op.create_table(
        "inventory_receipts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column(
            "warehouse_id", sa.String(36),
            sa.ForeignKey("inventory_warehouses.id"), nullable=False,
        ),
        sa.Column(
            "purchase_order_id", sa.String(36),
            sa.ForeignKey("procurement_purchase_orders.id"), nullable=False,
        ),
        sa.Column("receipt_number", sa.String(80), nullable=False),
        sa.Column("supplier_delivery_note", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("received_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "company_id", "receipt_number",
            name="uq_inventory_receipt_company_number",
        ),
    )
    op.create_index("ix_inventory_receipts_company_id", "inventory_receipts", ["company_id"])
    op.create_index("ix_inventory_receipts_warehouse_id", "inventory_receipts", ["warehouse_id"])
    op.create_index(
        "ix_inventory_receipts_purchase_order_id",
        "inventory_receipts", ["purchase_order_id"],
    )


def _create_receipt_lines():
    op.create_table(
        "inventory_receipt_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "receipt_id", sa.String(36),
            sa.ForeignKey("inventory_receipts.id"), nullable=False,
        ),
        sa.Column(
            "purchase_order_item_id", sa.String(36),
            sa.ForeignKey("procurement_purchase_order_items.id"), nullable=False,
        ),
        sa.Column(
            "item_id", sa.String(36),
            sa.ForeignKey("inventory_items.id"), nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_inventory_receipt_lines_receipt_id", "inventory_receipt_lines", ["receipt_id"]
    )
    op.create_index(
        "ix_inventory_receipt_lines_purchase_order_item_id",
        "inventory_receipt_lines", ["purchase_order_item_id"],
    )
    op.create_index(
        "ix_inventory_receipt_lines_item_id", "inventory_receipt_lines", ["item_id"]
    )


def _create_movements():
    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column(
            "warehouse_id", sa.String(36),
            sa.ForeignKey("inventory_warehouses.id"), nullable=False,
        ),
        sa.Column(
            "item_id", sa.String(36),
            sa.ForeignKey("inventory_items.id"), nullable=False,
        ),
        sa.Column(
            "receipt_line_id", sa.String(36),
            sa.ForeignKey("inventory_receipt_lines.id"), nullable=True,
        ),
        sa.Column("movement_type", sa.String(30), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("reference_type", sa.String(40), nullable=True),
        sa.Column("reference_id", sa.String(36), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "quantity > 0", name="ck_inventory_movement_quantity_positive"
        ),
    )
    op.create_index("ix_inventory_movements_company_id", "inventory_movements", ["company_id"])
    op.create_index("ix_inventory_movements_warehouse_id", "inventory_movements", ["warehouse_id"])
    op.create_index("ix_inventory_movements_item_id", "inventory_movements", ["item_id"])
    op.create_index(
        "ix_inventory_movements_receipt_line_id", "inventory_movements", ["receipt_line_id"]
    )
    op.create_index(
        "ix_inventory_movements_movement_type", "inventory_movements", ["movement_type"]
    )
    op.create_index(
        "ix_inventory_movements_reference_id", "inventory_movements", ["reference_id"]
    )
    op.create_index("ix_inventory_movements_created_at", "inventory_movements", ["created_at"])


# Creation order respects the single-column FK dependencies above.
_CREATORS = (
    ("inventory_warehouses", _create_warehouses),
    ("inventory_items", _create_items),
    ("inventory_balances", _create_balances),
    ("inventory_receipts", _create_receipts),
    ("inventory_receipt_lines", _create_receipt_lines),
    ("inventory_movements", _create_movements),
)


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, create in _CREATORS:
        # checkfirst equivalent: an earlier application bootstrap may
        # already have created the table; never recreate or alter it here.
        if name not in existing:
            create()


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, _create in reversed(_CREATORS):
        if name in existing:
            op.drop_table(name)
