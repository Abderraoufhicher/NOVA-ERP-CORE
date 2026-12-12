"""Bind supplier-category assignments to a single company."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212f"
down_revision = "proc20261212e"
branch_labels = None
depends_on = None


def _has_unique(bind, table, columns):
    return any(
        tuple(item.get("column_names") or ()) == tuple(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    required = {"supplier_category_links", "supplier_categories", "procurement_suppliers"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Supplier-category tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    # Fail closed before assigning a tenant to legacy links. Never silently
    # move a supplier/category relationship between companies.
    existing_company_check = (
        "OR (link.company_id IS NOT NULL AND link.company_id <> supplier.company_id)"
        if "company_id" in _columns(bind, "supplier_category_links")
        else ""
    )
    mismatches = int(bind.execute(sa.text(f"""
        SELECT COUNT(*)
        FROM supplier_category_links link
        LEFT JOIN procurement_suppliers supplier
          ON supplier.id = link.supplier_id
        LEFT JOIN supplier_categories category
          ON category.id = link.category_id
        WHERE supplier.id IS NULL
           OR category.id IS NULL
           OR supplier.company_id <> category.company_id
           {existing_company_check}
    """)).scalar_one() or 0)
    if mismatches:
        raise RuntimeError(
            "Supplier-category tenant migration blocked: "
            f"{mismatches} legacy links reference different companies or missing parents. "
            "Review and correct these records explicitly before retrying."
        )

    if "company_id" not in _columns(bind, "supplier_category_links"):
        op.add_column(
            "supplier_category_links",
            sa.Column("company_id", sa.String(length=36), nullable=True),
        )

    bind.execute(sa.text("""
        UPDATE supplier_category_links AS link
        SET company_id = supplier.company_id
        FROM procurement_suppliers AS supplier
        WHERE supplier.id = link.supplier_id
          AND link.company_id IS NULL
    """))

    if not _has_unique(bind, "supplier_categories", ("company_id", "id")):
        op.create_unique_constraint(
            "uq_supplier_category_company_id",
            "supplier_categories",
            ["company_id", "id"],
        )
    if not _has_unique(bind, "procurement_suppliers", ("company_id", "id")):
        op.create_unique_constraint(
            "uq_supplier_company_id",
            "procurement_suppliers",
            ["company_id", "id"],
        )

    # Replace legacy single-column foreign keys with tenant-aware composite FKs.
    for fk in inspector.get_foreign_keys("supplier_category_links"):
        constrained = tuple(fk.get("constrained_columns") or ())
        referred = fk.get("referred_table")
        if (
            fk.get("name")
            and ((constrained == ("supplier_id",) and referred == "procurement_suppliers")
                 or (constrained == ("category_id",) and referred == "supplier_categories"))
        ):
            op.drop_constraint(fk["name"], "supplier_category_links", type_="foreignkey")

    op.alter_column(
        "supplier_category_links",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    if not _has_fk(bind, "supplier_category_links", "fk_supplier_category_link_company_supplier"):
        op.create_foreign_key(
            "fk_supplier_category_link_company_supplier",
            "supplier_category_links",
            "procurement_suppliers",
            ["company_id", "supplier_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )
    if not _has_fk(bind, "supplier_category_links", "fk_supplier_category_link_company_category"):
        op.create_foreign_key(
            "fk_supplier_category_link_company_category",
            "supplier_category_links",
            "supplier_categories",
            ["company_id", "category_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )

    if not any(x.get("name") == "ix_supplier_category_links_company_id"
               for x in sa.inspect(bind).get_indexes("supplier_category_links")):
        op.create_index(
            "ix_supplier_category_links_company_id",
            "supplier_category_links",
            ["company_id"],
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "supplier_category_links" not in tables:
        return

    for name in (
        "fk_supplier_category_link_company_supplier",
        "fk_supplier_category_link_company_category",
    ):
        if _has_fk(bind, "supplier_category_links", name):
            op.drop_constraint(name, "supplier_category_links", type_="foreignkey")

    indexes = {x.get("name") for x in sa.inspect(bind).get_indexes("supplier_category_links")}
    if "ix_supplier_category_links_company_id" in indexes:
        op.drop_index("ix_supplier_category_links_company_id", table_name="supplier_category_links")

    if "company_id" in _columns(bind, "supplier_category_links"):
        op.drop_column("supplier_category_links", "company_id")

    # Restore the original parent foreign keys for a reversible schema downgrade.
    existing = sa.inspect(bind).get_foreign_keys("supplier_category_links")
    existing_columns = {tuple(x.get("constrained_columns") or ()) for x in existing}
    if ("supplier_id",) not in existing_columns:
        op.create_foreign_key(
            "fk_supplier_category_links_supplier_id_procurement_suppliers",
            "supplier_category_links",
            "procurement_suppliers",
            ["supplier_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    if ("category_id",) not in existing_columns:
        op.create_foreign_key(
            "fk_supplier_category_links_category_id_supplier_categories",
            "supplier_category_links",
            "supplier_categories",
            ["category_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    if "supplier_categories" in tables and _has_unique(bind, "supplier_categories", ("company_id", "id")):
        op.drop_constraint(
            "uq_supplier_category_company_id",
            "supplier_categories",
            type_="unique",
        )
