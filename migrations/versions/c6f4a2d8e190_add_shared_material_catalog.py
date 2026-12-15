"""Create shared material catalog and link manual PO lines to catalog items."""

from alembic import op
import sqlalchemy as sa

revision = "c6f4a2d8e190"
down_revision = "e7f3a2c9d410"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "material_catalog_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_no", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("material_category", sa.String(120)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "item_no", name="uq_material_item_company_number"),
    )
    op.create_index("ix_material_catalog_items_company_id", "material_catalog_items", ["company_id"])
    op.create_table(
        "material_catalog_categories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "name", name="uq_material_category_company_name"),
    )
    op.create_index("ix_material_catalog_categories_company_id", "material_catalog_categories", ["company_id"])
    op.create_table(
        "material_catalog_units",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "name", name="uq_material_unit_company_name"),
    )
    op.create_index("ix_material_catalog_units_company_id", "material_catalog_units", ["company_id"])
    op.create_table(
        "company_payment_terms",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("code", sa.String(40)),
        sa.Column("description", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "id", name="uq_payment_term_company_id"),
    )
    op.create_index("ix_company_payment_terms_company_id", "company_payment_terms", ["company_id"])
    op.create_table(
        "user_ui_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("language", sa.String(5)),
        sa.Column("theme", sa.String(10)),
        sa.Column("palette", sa.JSON()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # The earlier manual-PO table migration uses current SQLAlchemy metadata,
    # so fresh databases may already contain these columns. Existing production
    # databases may not. Add only what is missing.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    po_table = "procurement_manual_purchase_order_items"
    columns = {column["name"] for column in inspector.get_columns(po_table)}
    if "catalog_item_id" not in columns:
        op.add_column(po_table, sa.Column("catalog_item_id", sa.String(36), nullable=True))
    if "item_no" not in columns:
        op.add_column(po_table, sa.Column("item_no", sa.String(80), nullable=True))
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes(po_table)}
    if "ix_manual_po_item_catalog_item_id" not in indexes:
        op.create_index("ix_manual_po_item_catalog_item_id", po_table, ["catalog_item_id"])


def downgrade():
    bind = op.get_bind()
    po_table = "procurement_manual_purchase_order_items"
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns(po_table)}
    indexes = {index["name"] for index in inspector.get_indexes(po_table)}
    if "ix_manual_po_item_catalog_item_id" in indexes:
        op.drop_index("ix_manual_po_item_catalog_item_id", table_name=po_table)
    if "item_no" in columns:
        op.drop_column(po_table, "item_no")
    if "catalog_item_id" in columns:
        op.drop_column(po_table, "catalog_item_id")
    op.drop_table("user_ui_preferences")
    op.drop_index("ix_company_payment_terms_company_id", table_name="company_payment_terms")
    op.drop_table("company_payment_terms")
    op.drop_index("ix_material_catalog_units_company_id", table_name="material_catalog_units")
    op.drop_table("material_catalog_units")
    op.drop_index("ix_material_catalog_categories_company_id", table_name="material_catalog_categories")
    op.drop_table("material_catalog_categories")
    op.drop_index("ix_material_catalog_items_company_id", table_name="material_catalog_items")
    op.drop_table("material_catalog_items")
