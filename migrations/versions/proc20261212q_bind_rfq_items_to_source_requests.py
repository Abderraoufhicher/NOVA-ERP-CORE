"""Bind each RFQ source item to the purchase request that owns its RFQ."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212q"
down_revision = "proc20261212p"
branch_labels = None
depends_on = None

SOURCE_FK = "fk_rfq_item_source_item_matches_request"
RFQ_FK = "fk_rfq_item_source_request_matches_rfq"
SOURCE_CHECK = "ck_rfq_item_source_request_required"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def _has_check(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_check_constraints(table))


def _has_index(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_indexes(table))


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {"purchase_requests", "purchase_request_items", "procurement_rfqs", "procurement_rfq_items"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "RFQ source-item migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    if "source_purchase_request_id" not in _columns(bind, "procurement_rfq_items"):
        op.add_column(
            "procurement_rfq_items",
            sa.Column("source_purchase_request_id", sa.String(length=36), nullable=True),
        )

    inconsistent = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM procurement_rfq_items ri
        LEFT JOIN procurement_rfqs r ON r.id = ri.rfq_id
        LEFT JOIN purchase_request_items pri ON pri.id = ri.source_purchase_request_item_id
        WHERE r.id IS NULL
           OR (
                ri.source_purchase_request_item_id IS NOT NULL
                AND (pri.id IS NULL OR pri.purchase_request_id <> r.purchase_request_id)
           )
    """)).scalar_one() or 0)
    if inconsistent:
        raise RuntimeError(
            "RFQ source-item migration blocked: "
            f"{inconsistent} RFQ item(s) reference a source item outside the RFQ's purchase request. "
            "Review and repair these records before retrying; no data was backfilled."
        )

    bind.execute(sa.text("""
        UPDATE procurement_rfq_items ri
        SET source_purchase_request_id = r.purchase_request_id
        FROM procurement_rfqs r
        WHERE r.id = ri.rfq_id
          AND ri.source_purchase_request_id IS NULL
    """))

    for table, name, columns in (
        ("purchase_request_items", "uq_purchase_request_item_id_request", ["id", "purchase_request_id"]),
        ("procurement_rfqs", "uq_procurement_rfq_id_purchase_request", ["id", "purchase_request_id"]),
    ):
        if not _has_unique(bind, table, name):
            op.create_unique_constraint(name, table, columns)

    if not _has_check(bind, "procurement_rfq_items", SOURCE_CHECK):
        op.create_check_constraint(
            SOURCE_CHECK,
            "procurement_rfq_items",
            "source_purchase_request_item_id IS NULL OR source_purchase_request_id IS NOT NULL",
        )

    if not _has_fk(bind, "procurement_rfq_items", RFQ_FK):
        op.create_foreign_key(
            RFQ_FK,
            "procurement_rfq_items",
            "procurement_rfqs",
            ["rfq_id", "source_purchase_request_id"],
            ["id", "purchase_request_id"],
            ondelete="RESTRICT",
        )

    if not _has_fk(bind, "procurement_rfq_items", SOURCE_FK):
        op.create_foreign_key(
            SOURCE_FK,
            "procurement_rfq_items",
            "purchase_request_items",
            ["source_purchase_request_item_id", "source_purchase_request_id"],
            ["id", "purchase_request_id"],
            ondelete="RESTRICT",
        )


    if not _has_index(bind, "procurement_rfq_items", "ix_procurement_rfq_items_source_purchase_request_id"):
        op.create_index(
            "ix_procurement_rfq_items_source_purchase_request_id",
            "procurement_rfq_items",
            ["source_purchase_request_id"],
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_rfq_items" in tables:
        if _has_index(bind, "procurement_rfq_items", "ix_procurement_rfq_items_source_purchase_request_id"):
            op.drop_index(
                "ix_procurement_rfq_items_source_purchase_request_id",
                table_name="procurement_rfq_items",
            )
        if _has_fk(bind, "procurement_rfq_items", SOURCE_FK):
            op.drop_constraint(SOURCE_FK, "procurement_rfq_items", type_="foreignkey")
        if _has_fk(bind, "procurement_rfq_items", RFQ_FK):
            op.drop_constraint(RFQ_FK, "procurement_rfq_items", type_="foreignkey")
        if _has_check(bind, "procurement_rfq_items", SOURCE_CHECK):
            op.drop_constraint(SOURCE_CHECK, "procurement_rfq_items", type_="check")
        if "source_purchase_request_id" in _columns(bind, "procurement_rfq_items"):
            op.drop_column("procurement_rfq_items", "source_purchase_request_id")

    for table, name in (
        ("procurement_rfqs", "uq_procurement_rfq_id_purchase_request"),
        ("purchase_request_items", "uq_purchase_request_item_id_request"),
    ):
        if table in tables and _has_unique(bind, table, name):
            op.drop_constraint(name, table, type_="unique")
