"""Enforce exact RFQ identity across quotations and quotation items."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212c"
down_revision = "proc20261212b"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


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


def _has_index(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_indexes(table)
    )


def _ensure_unique(bind, table, columns, name):
    if not _has_unique(bind, table, columns):
        op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, local_columns, remote_table, remote_columns):
    if not _has_fk(bind, table, name):
        op.create_foreign_key(
            name,
            table,
            remote_table,
            list(local_columns),
            list(remote_columns),
            ondelete="RESTRICT",
        )


def _ensure_index(bind, table, name, columns):
    if not _has_index(bind, table, name):
        op.create_index(name, table, list(columns))


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "procurement_quotations",
        "procurement_quotation_items",
        "procurement_rfq_items",
        "procurement_rfq_suppliers",
        "procurement_rfqs",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Quotation RFQ-integrity migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    if "rfq_id" not in _columns(bind, "procurement_quotations"):
        op.add_column(
            "procurement_quotations",
            sa.Column("rfq_id", sa.String(length=36), nullable=True),
        )
    if "rfq_id" not in _columns(bind, "procurement_quotation_items"):
        op.add_column(
            "procurement_quotation_items",
            sa.Column("rfq_id", sa.String(length=36), nullable=True),
        )

    invalid_quotations = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_quotations q
            LEFT JOIN procurement_rfq_suppliers i
              ON i.id = q.rfq_supplier_id
            WHERE i.id IS NULL
               OR (q.rfq_id IS NOT NULL AND q.rfq_id <> i.rfq_id)
        """)).scalar_one() or 0
    )
    invalid_items = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_quotation_items qi
            LEFT JOIN procurement_quotations q
              ON q.id = qi.quotation_id
            LEFT JOIN procurement_rfq_suppliers i
              ON i.id = q.rfq_supplier_id
            LEFT JOIN procurement_rfq_items ri
              ON ri.id = qi.rfq_item_id
            WHERE q.id IS NULL OR i.id IS NULL OR ri.id IS NULL
               OR i.rfq_id <> ri.rfq_id
               OR (qi.rfq_id IS NOT NULL AND qi.rfq_id <> i.rfq_id)
        """)).scalar_one() or 0
    )
    violations = {
        "quotation_without_matching_invitation_rfq": invalid_quotations,
        "quotation_item_outside_quotation_rfq": invalid_items,
    }
    violations = {key: value for key, value in violations.items() if value}
    if violations:
        raise RuntimeError(
            "Quotation RFQ-integrity migration blocked by inconsistent legacy "
            f"references; review and repair these rows before retrying: {violations}"
        )

    bind.execute(sa.text("""
        UPDATE procurement_quotations AS q
        SET rfq_id = i.rfq_id
        FROM procurement_rfq_suppliers AS i
        WHERE i.id = q.rfq_supplier_id
          AND q.rfq_id IS DISTINCT FROM i.rfq_id
    """))
    bind.execute(sa.text("""
        UPDATE procurement_quotation_items AS qi
        SET rfq_id = q.rfq_id
        FROM procurement_quotations AS q
        WHERE q.id = qi.quotation_id
          AND qi.rfq_id IS DISTINCT FROM q.rfq_id
    """))

    _ensure_unique(
        bind,
        "procurement_rfq_items",
        ("id", "rfq_id"),
        "uq_procurement_rfq_item_id_rfq",
    )
    _ensure_unique(
        bind,
        "procurement_quotations",
        ("id", "rfq_id"),
        "uq_procurement_quotation_id_rfq",
    )
    _ensure_unique(
        bind,
        "procurement_quotation_items",
        ("rfq_id", "id"),
        "uq_procurement_quotation_item_rfq_id",
    )

    _ensure_unique(
        bind,
        "procurement_quotations",
        ("rfq_id", "id"),
        "uq_procurement_quotation_rfq_id",
    )

    op.alter_column(
        "procurement_quotations",
        "rfq_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
    op.alter_column(
        "procurement_quotation_items",
        "rfq_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    _ensure_index(
        bind,
        "procurement_quotations",
        "ix_procurement_quotations_rfq_id",
        ("rfq_id",),
    )
    _ensure_index(
        bind,
        "procurement_quotation_items",
        "ix_procurement_quotation_items_rfq_id",
        ("rfq_id",),
    )

    _ensure_fk(
        bind,
        "procurement_quotations",
        "fk_procurement_quotation_rfq",
        ("rfq_id",),
        "procurement_rfqs",
        ("id",),
    )
    _ensure_fk(
        bind,
        "procurement_quotations",
        "fk_procurement_quotation_matching_invitation_rfq",
        ("rfq_id", "rfq_supplier_id"),
        "procurement_rfq_suppliers",
        ("rfq_id", "id"),
    )
    _ensure_fk(
        bind,
        "procurement_quotation_items",
        "fk_procurement_quotation_item_rfq",
        ("rfq_id",),
        "procurement_rfqs",
        ("id",),
    )
    _ensure_fk(
        bind,
        "procurement_quotation_items",
        "fk_procurement_quotation_item_matching_quotation_rfq",
        ("quotation_id", "rfq_id"),
        "procurement_quotations",
        ("id", "rfq_id"),
    )
    _ensure_fk(
        bind,
        "procurement_quotation_items",
        "fk_procurement_quotation_item_matching_rfq_item",
        ("rfq_item_id", "rfq_id"),
        "procurement_rfq_items",
        ("id", "rfq_id"),
    )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_quotations" not in tables or "procurement_quotation_items" not in tables:
        return

    for table, name in (
        ("procurement_quotation_items", "fk_procurement_quotation_item_matching_rfq_item"),
        ("procurement_quotation_items", "fk_procurement_quotation_item_matching_quotation_rfq"),
        ("procurement_quotation_items", "fk_procurement_quotation_item_rfq"),
        ("procurement_quotations", "fk_procurement_quotation_matching_invitation_rfq"),
        ("procurement_quotations", "fk_procurement_quotation_rfq"),
    ):
        if _has_fk(bind, table, name):
            op.drop_constraint(name, table, type_="foreignkey")

    for table, name in (
        ("procurement_quotation_items", "ix_procurement_quotation_items_rfq_id"),
        ("procurement_quotations", "ix_procurement_quotations_rfq_id"),
    ):
        if _has_index(bind, table, name):
            op.drop_index(name, table_name=table)

    for table, columns, name in (
        ("procurement_quotations", ("id", "rfq_id"), "uq_procurement_quotation_id_rfq"),
        ("procurement_quotation_items", ("rfq_id", "id"), "uq_procurement_quotation_item_rfq_id"),
        ("procurement_quotations", ("rfq_id", "id"), "uq_procurement_quotation_rfq_id"),
        ("procurement_rfq_items", ("id", "rfq_id"), "uq_procurement_rfq_item_id_rfq"),
    ):
        if table in tables and _has_unique(bind, table, columns):
            op.drop_constraint(name, table, type_="unique")

    if "rfq_id" in _columns(bind, "procurement_quotation_items"):
        op.drop_column("procurement_quotation_items", "rfq_id")
    if "rfq_id" in _columns(bind, "procurement_quotations"):
        op.drop_column("procurement_quotations", "rfq_id")
