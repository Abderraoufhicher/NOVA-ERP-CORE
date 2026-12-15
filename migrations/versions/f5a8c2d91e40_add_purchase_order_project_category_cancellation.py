
"""Add project, cost center, item category and cancellation metadata to POs."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.db import Base
from app.procurement import manual_purchase_orders as manual_po_models  # noqa: F401


revision: str = "f5a8c2d91e40"
down_revision: Union[str, Sequence[str], None] = "e42a7b9c1d30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


MANUAL_PO_TABLES = [
    "procurement_manual_purchase_orders",
    "procurement_manual_purchase_order_items",
    "procurement_manual_purchase_order_audits",
]

ORDER_COLUMNS = {
    "project_name": sa.String(length=250),
    "cost_center": sa.String(length=120),
    "cancellation_reason": sa.Text(),
    "cancelled_by": sa.Integer(),
    "cancelled_at": sa.DateTime(timezone=True),
}

ITEM_COLUMNS = {
    "category": sa.String(length=120),
}

CANCELLED_BY_FK = {
    "procurement_purchase_orders":
        "fk_procurement_purchase_orders_cancelled_by_users",
    "procurement_manual_purchase_orders":
        "fk_procurement_manual_purchase_orders_cancelled_by_users",
}


def _get_columns(inspector, table_name):
    return {
        column["name"]
        for column in inspector.get_columns(table_name)
    }


def _has_cancelled_by_fk(inspector, table_name):
    for fk in inspector.get_foreign_keys(table_name):
        if (
            fk.get("constrained_columns") == ["cancelled_by"]
            and fk.get("referred_table") == "users"
        ):
            return True
    return False


def _ensure_columns(table_name, required_columns):
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if table_name not in inspector.get_table_names():
        raise RuntimeError(
            f"Migration stopped: required table '{table_name}' is missing."
        )

    existing = _get_columns(inspector, table_name)

    missing = {
        name: column_type
        for name, column_type in required_columns.items()
        if name not in existing
    }

    needs_fk = (
        "cancelled_by" in required_columns
        and not _has_cancelled_by_fk(inspector, table_name)
    )

    if not missing and not needs_fk:
        return

    with op.batch_alter_table(table_name) as batch_op:
        for name, column_type in missing.items():
            batch_op.add_column(
                sa.Column(name, column_type, nullable=True)
            )

        if needs_fk:
            batch_op.create_foreign_key(
                CANCELLED_BY_FK[table_name],
                "users",
                ["cancelled_by"],
                ["id"],
            )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    required_tables = {
        "users",
        "companies",
        "procurement_suppliers",
        "procurement_purchase_orders",
        "procurement_purchase_order_items",
    }

    existing_tables = set(inspector.get_table_names())
    missing_tables = required_tables - existing_tables

    if missing_tables:
        raise RuntimeError(
            "Migration stopped. Required tables are missing: "
            + ", ".join(sorted(missing_tables))
        )

    # The manual PO model now carries a composite (company_id, supplier_id)
    # foreign key. The supplier table predates this migration, so install its
    # composite target key before create_all() attempts to create manual POs.
    supplier_uniques = {
        tuple(item.get("column_names") or ())
        for item in sa.inspect(bind).get_unique_constraints("procurement_suppliers")
    }
    if ("company_id", "id") not in supplier_uniques:
        with op.batch_alter_table("procurement_suppliers") as batch_op:
            batch_op.create_unique_constraint(
                "uq_supplier_company_id",
                ["company_id", "id"],
            )

    # Same for the manual PO model's composite
    # (company_id, source_purchase_request_id) FK (Project
    # Management Batch 2): purchase_requests predates this
    # migration but its composite target key is only installed by
    # proc20261212o, which checks for existence first.
    if "purchase_requests" in existing_tables:
        request_uniques = {
            tuple(item.get("column_names") or ())
            for item in sa.inspect(bind).get_unique_constraints(
                "purchase_requests")
        }
        if ("company_id", "id") not in request_uniques:
            with op.batch_alter_table("purchase_requests") as batch_op:
                batch_op.create_unique_constraint(
                    "uq_purchase_request_company_id",
                    ["company_id", "id"],
                )

    # Create manual PO tables if they do not exist.
    # Existing tables and their data are preserved.
    manual_tables = [
        Base.metadata.tables[name]
        for name in MANUAL_PO_TABLES
    ]

    # The manual PO item model already declares its composite catalog FK,
    # but material_catalog_items is created by a later Alembic revision.
    # Defer only FKs whose target tables do not exist yet; the catalog-link
    # migration installs and validates the deferred relationship later.
    selected_names = {table.name for table in manual_tables}
    existing_names = set(inspector.get_table_names())
    deferred_constraints = []
    for table in manual_tables:
        for constraint in list(table.foreign_key_constraints):
            missing_targets = {
                element.column.table.name
                for element in constraint.elements
                if element.column.table.name not in existing_names
                and element.column.table.name not in selected_names
            }
            if missing_targets:
                table.constraints.remove(constraint)
                deferred_constraints.append((table, constraint))

    try:
        Base.metadata.create_all(
            bind=bind,
            tables=manual_tables,
            checkfirst=True,
        )
    finally:
        for table, constraint in deferred_constraints:
            table.append_constraint(constraint)

    # Add project and cancellation fields to both PO types.
    _ensure_columns(
        "procurement_purchase_orders",
        ORDER_COLUMNS,
    )

    _ensure_columns(
        "procurement_manual_purchase_orders",
        ORDER_COLUMNS,
    )

    # Add material category to each PO item.
    _ensure_columns(
        "procurement_purchase_order_items",
        ITEM_COLUMNS,
    )

    _ensure_columns(
        "procurement_manual_purchase_order_items",
        ITEM_COLUMNS,
    )


def downgrade() -> None:
    bind = op.get_bind()

    # Only reverse changes on the original RFQ/award purchase orders.
    # Manual PO tables are retained with their complete schema to avoid
    # breaking application code or losing manual PO data.

    table_columns = {
        "procurement_purchase_order_items": ["category"],
        "procurement_purchase_orders": [
            "project_name",
            "cost_center",
            "cancellation_reason",
            "cancelled_at",
            "cancelled_by",
        ],
    }

    for table_name, columns_to_remove in table_columns.items():
        inspector = sa.inspect(bind)

        if table_name not in inspector.get_table_names():
            continue

        existing = _get_columns(inspector, table_name)

        removable = [
            name for name in columns_to_remove
            if name in existing
        ]

        if not removable:
            continue

        fk_name = CANCELLED_BY_FK.get(table_name)

        if fk_name:
            foreign_keys = inspector.get_foreign_keys(table_name)

            if any(fk.get("name") == fk_name for fk in foreign_keys):
                with op.batch_alter_table(table_name) as batch_op:
                    batch_op.drop_constraint(
                        fk_name,
                        type_="foreignkey",
                    )

        inspector = sa.inspect(bind)
        existing = _get_columns(inspector, table_name)

        remaining_fks = inspector.get_foreign_keys(table_name)

        has_other_cancelled_by_fk = any(
            fk.get("constrained_columns") == ["cancelled_by"]
            and fk.get("referred_table") == "users"
            for fk in remaining_fks
        )

        removable = [
            name for name in removable
            if name in existing
            and not (
                name == "cancelled_by"
                and has_other_cancelled_by_fk
            )
        ]

        if removable:
            with op.batch_alter_table(table_name) as batch_op:
                for name in removable:
                    batch_op.drop_column(name)
