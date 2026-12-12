"""Add receipt storage for manual purchase orders.

Recovery fix (pre-production closure follow-up): this revision originally
created its tables from the *current* ORM metadata
(``Base.metadata.create_all``).  Today's manual-receipt models carry
composite tenant foreign keys whose target unique keys do not exist yet at
this point in history (e.g. ``inventory_warehouses (company_id, id)``,
installed by ``proc20261212g``; ``procurement_manual_purchase_order_items
.company_id``, added by ``nv20261206a``), so ``alembic upgrade head`` on an
empty database died here with ``InvalidForeignKey: there is no unique
constraint matching given keys for referenced table "inventory_warehouses"``
once the earlier ``e42a7b9c1d30`` failure was fixed.

The DDL below is frozen to the schema as of this revision, mirroring
``inventory_receipts``/``inventory_receipt_lines`` at ``e42a7b9c1d30``:
lines have no ``company_id`` yet (``proc20261212g`` adds/backfills it) and
no ``purchase_order_id`` yet (``proc20261212m`` adds/backfills it), and all
foreign keys are single-column until the ``proc20261212*`` tenant-link
migrations replace them with composite ones.

Editing an already-applied revision is safe for existing databases: Alembic
never re-runs it, and the inspector guards preserve the original checkfirst
behaviour.
"""

import sqlalchemy as sa
from alembic import op

revision = "9b6d2f4a1c80"
down_revision = "c4e7a1b9d230"
branch_labels = None
depends_on = None


def _create_receipts():
    op.create_table(
        "manual_inventory_receipts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column(
            "warehouse_id", sa.String(36),
            sa.ForeignKey("inventory_warehouses.id"), nullable=False,
        ),
        sa.Column(
            "purchase_order_id", sa.String(36),
            sa.ForeignKey("procurement_manual_purchase_orders.id"), nullable=False,
        ),
        sa.Column("receipt_number", sa.String(80), nullable=False),
        sa.Column("supplier_delivery_note", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("received_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "company_id", "receipt_number",
            name="uq_manual_inventory_receipt_company_number",
        ),
    )
    op.create_index(
        "ix_manual_inventory_receipts_company_id",
        "manual_inventory_receipts", ["company_id"],
    )
    op.create_index(
        "ix_manual_inventory_receipts_warehouse_id",
        "manual_inventory_receipts", ["warehouse_id"],
    )
    op.create_index(
        "ix_manual_inventory_receipts_purchase_order_id",
        "manual_inventory_receipts", ["purchase_order_id"],
    )


def _create_receipt_lines():
    op.create_table(
        "manual_inventory_receipt_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "receipt_id", sa.String(36),
            sa.ForeignKey("manual_inventory_receipts.id"), nullable=False,
        ),
        sa.Column(
            "purchase_order_item_id", sa.String(36),
            sa.ForeignKey("procurement_manual_purchase_order_items.id"),
            nullable=False,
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
        "ix_manual_inventory_receipt_lines_receipt_id",
        "manual_inventory_receipt_lines", ["receipt_id"],
    )
    op.create_index(
        "ix_manual_inventory_receipt_lines_purchase_order_item_id",
        "manual_inventory_receipt_lines", ["purchase_order_item_id"],
    )
    op.create_index(
        "ix_manual_inventory_receipt_lines_item_id",
        "manual_inventory_receipt_lines", ["item_id"],
    )


_CREATORS = (
    ("manual_inventory_receipts", _create_receipts),
    ("manual_inventory_receipt_lines", _create_receipt_lines),
)


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, create in _CREATORS:
        if name not in existing:
            create()


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, _create in reversed(_CREATORS):
        if name in existing:
            op.drop_table(name)
