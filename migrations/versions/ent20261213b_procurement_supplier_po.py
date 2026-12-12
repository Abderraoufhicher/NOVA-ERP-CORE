"""Enterprise batch 2: supplier profile, documents/evaluations, PO fields.

Additive only, on head ent20261213a:

1. procurement_suppliers profile extension: classification
   (supplier/subcontractor/service_provider), contact person, tax
   registration, payment-term link (composite FK, same company) +
   free text, restricted bank details, status + approval status.
   Existing rows default to classification=supplier, status=active,
   approval_status=approved (their pre-existing effective state).
2. New tenant tables supplier_documents (documents + audit reports,
   report number unique per company+supplier),
   supplier_evaluation_criteria and supplier_evaluations, each with
   the fail-closed tenant_isolation RLS policy on PostgreSQL.
3. Both purchase-order tables gain header fields (supplier contact
   snapshot, project reference, warehouse, notes, stamp/signature
   refs, document discount type/percent, reapproval flag, amendment
   count, close state) and line fields (item code, line discount
   fixed/percent, tax rate/amount, cancelled quantity).

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables/columns (export evaluations and
supplier documents first; that history is destroyed).
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213b"
down_revision = "ent20261213a"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "supplier_documents",
    "supplier_evaluation_criteria",
    "supplier_evaluations",
)
_FAIL_CLOSED = (
    "(\"company_id\"::text = nullif(current_setting('app.company_id', true), '')) "
    "OR (current_setting('app.platform_access', true) = 'on')"
)

SUPPLIER_COLUMNS = [
    sa.Column("classification", sa.String(30), nullable=False,
              server_default="supplier"),
    sa.Column("contact_person", sa.String(150)),
    sa.Column("tax_registration_number", sa.String(100)),
    sa.Column("payment_term_id", sa.String(36)),
    sa.Column("payment_terms_text", sa.Text()),
    sa.Column("bank_name", sa.String(200)),
    sa.Column("bank_account_name", sa.String(200)),
    sa.Column("bank_account_number", sa.String(80)),
    sa.Column("bank_iban", sa.String(80)),
    sa.Column("bank_swift", sa.String(30)),
    sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    sa.Column("approval_status", sa.String(20), nullable=False,
              server_default="approved"),
]

PO_HEADER_COLUMNS = [
    sa.Column("supplier_contact_name_snapshot", sa.String(150)),
    sa.Column("supplier_whatsapp_snapshot", sa.String(40)),
    sa.Column("project_reference", sa.String(120)),
    sa.Column("warehouse_id", sa.String(36)),
    sa.Column("notes", sa.Text()),
    sa.Column("stamp_ref", sa.String(500)),
    sa.Column("signature_ref", sa.String(500)),
    sa.Column("discount_type", sa.String(10), nullable=False,
              server_default="fixed"),
    sa.Column("discount_percent", sa.Numeric(9, 4)),
    sa.Column("requires_reapproval", sa.Boolean(), nullable=False,
              server_default=sa.false()),
    sa.Column("amendment_count", sa.Integer(), nullable=False,
              server_default="0"),
    sa.Column("last_amended_by", sa.Integer(),
              sa.ForeignKey("users.id", name="fk_po_last_amended_by")),
    sa.Column("is_closed", sa.Boolean(), nullable=False,
              server_default=sa.false()),
    sa.Column("closed_by", sa.Integer(),
              sa.ForeignKey("users.id", name="fk_po_closed_by")),
    sa.Column("closed_at", sa.DateTime(timezone=True)),
]

PO_LINE_COLUMNS = [
    sa.Column("item_code", sa.String(80)),
    sa.Column("discount_type", sa.String(10), nullable=False,
              server_default="fixed"),
    sa.Column("discount_percent", sa.Numeric(9, 4)),
    sa.Column("discount_amount", sa.Numeric(18, 4), nullable=False,
              server_default="0"),
    sa.Column("tax_rate_percent", sa.Numeric(9, 4)),
    sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False,
              server_default="0"),
    sa.Column("cancelled_quantity", sa.Numeric(18, 4), nullable=False,
              server_default="0"),
]

PO_TABLES = (
    "procurement_purchase_orders",
    "procurement_manual_purchase_orders",
)
PO_ITEM_TABLES = (
    "procurement_purchase_order_items",
    "procurement_manual_purchase_order_items",
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _add_columns(bind, table, columns):
    if table not in _tables(bind):
        raise RuntimeError(f"Enterprise batch 2 migration stopped; missing {table}")
    existing = _columns(bind, table)
    for column in columns:
        if column.name not in existing:
            if column.foreign_keys and bind.dialect.name == "sqlite":
                # SQLite cannot ALTER-add an FK column in place.
                with op.batch_alter_table(table) as batch:
                    batch.add_column(column)
            else:
                op.add_column(table, column)


def _ensure_check(bind, table, name, expression):
    existing = {
        constraint["name"]
        for constraint in sa.inspect(bind).get_check_constraints(table)
    }
    if name not in existing:
        with op.batch_alter_table(table) as batch:
            batch.create_check_constraint(name, expression)


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "supplier_documents" not in tables:
        op.create_table(
            "supplier_documents",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("supplier_id", sa.String(36), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False,
                      server_default="document"),
            sa.Column("document_type", sa.String(80)),
            sa.Column("title", sa.String(250), nullable=False),
            sa.Column("report_number", sa.String(80)),
            sa.Column("audit_date", sa.Date()),
            sa.Column("file_ref", sa.String(1000)),
            sa.Column("file_name", sa.String(255)),
            sa.Column("findings", sa.Text()),
            sa.Column("status", sa.String(20), nullable=False,
                      server_default="draft"),
            sa.Column("review_notes", sa.Text()),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("reviewed_at", sa.DateTime(timezone=True)),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_supplier_document_company_id"),
            sa.UniqueConstraint(
                "company_id", "supplier_id", "report_number",
                name="uq_supplier_document_company_supplier_report",
            ),
            sa.CheckConstraint(
                "kind IN ('document', 'audit_report')",
                name="ck_supplier_document_kind",
            ),
            sa.CheckConstraint(
                "status IN ('draft', 'submitted', 'approved', 'rejected')",
                name="ck_supplier_document_status",
            ),
            sa.ForeignKeyConstraint(
                ["company_id", "supplier_id"],
                ["procurement_suppliers.company_id",
                 "procurement_suppliers.id"],
                name="fk_supplier_document_company_supplier",
                ondelete="RESTRICT",
            ),
        )
    _ensure_index(bind, "supplier_documents",
                  "ix_supplier_documents_company_id", ["company_id"])
    _ensure_index(bind, "supplier_documents",
                  "ix_supplier_documents_supplier_id", ["supplier_id"])

    if "supplier_evaluation_criteria" not in tables:
        op.create_table(
            "supplier_evaluation_criteria",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("key", sa.String(60), nullable=False),
            sa.Column("name", sa.String(150), nullable=False),
            sa.Column("weight", sa.Numeric(9, 4), nullable=False),
            sa.Column("source", sa.String(20), nullable=False,
                      server_default="manual"),
            sa.Column("is_active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "company_id", "key",
                name="uq_supplier_eval_criterion_company_key",
            ),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_supplier_eval_criterion_company_id",
            ),
            sa.CheckConstraint("weight > 0",
                               name="ck_supplier_eval_criterion_weight"),
            sa.CheckConstraint(
                "source IN ('manual', 'delivery')",
                name="ck_supplier_eval_criterion_source",
            ),
        )
    _ensure_index(bind, "supplier_evaluation_criteria",
                  "ix_supplier_evaluation_criteria_company_id", ["company_id"])

    if "supplier_evaluations" not in tables:
        op.create_table(
            "supplier_evaluations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("supplier_id", sa.String(36), nullable=False),
            sa.Column("period_start", sa.Date()),
            sa.Column("period_end", sa.Date()),
            sa.Column("status", sa.String(30), nullable=False),
            sa.Column("overall_score", sa.Numeric(9, 4)),
            sa.Column("criteria_snapshot", sa.JSON(), nullable=False),
            sa.Column("manual_scores", sa.JSON(), nullable=False),
            sa.Column("computed_metrics", sa.JSON(), nullable=False),
            sa.Column("missing_criteria", sa.JSON(), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("evaluated_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_supplier_evaluation_company_id"),
            sa.CheckConstraint(
                "status IN ('scored', 'insufficient_data')",
                name="ck_supplier_evaluation_status",
            ),
            sa.ForeignKeyConstraint(
                ["company_id", "supplier_id"],
                ["procurement_suppliers.company_id",
                 "procurement_suppliers.id"],
                name="fk_supplier_evaluation_company_supplier",
                ondelete="RESTRICT",
            ),
        )
    _ensure_index(bind, "supplier_evaluations",
                  "ix_supplier_evaluations_company_id", ["company_id"])
    _ensure_index(bind, "supplier_evaluations",
                  "ix_supplier_evaluations_supplier_id", ["supplier_id"])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    _add_columns(bind, "procurement_suppliers", SUPPLIER_COLUMNS)
    _ensure_check(
        bind, "procurement_suppliers", "ck_supplier_classification",
        "classification IN ('supplier', 'subcontractor', 'service_provider')",
    )
    _ensure_check(
        bind, "procurement_suppliers", "ck_supplier_status",
        "status IN ('active', 'inactive', 'suspended')",
    )
    _ensure_check(
        bind, "procurement_suppliers", "ck_supplier_approval_status",
        "approval_status IN ('pending', 'approved', 'rejected')",
    )
    fk_names = {
        fk["name"]
        for fk in sa.inspect(bind).get_foreign_keys("procurement_suppliers")
    }
    if "fk_supplier_company_payment_term" not in fk_names:
        with op.batch_alter_table("procurement_suppliers") as batch:
            batch.create_foreign_key(
                "fk_supplier_company_payment_term",
                "company_payment_terms",
                ["company_id", "payment_term_id"],
                ["company_id", "id"],
                ondelete="RESTRICT",
            )
    for table in PO_TABLES:
        _add_columns(bind, table, PO_HEADER_COLUMNS)
    for table in PO_ITEM_TABLES:
        _add_columns(bind, table, PO_LINE_COLUMNS)
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    fk_names = {
        fk["name"]
        for fk in sa.inspect(bind).get_foreign_keys("procurement_suppliers")
    }
    if "fk_supplier_company_payment_term" in fk_names:
        with op.batch_alter_table("procurement_suppliers") as batch:
            batch.drop_constraint(
                "fk_supplier_company_payment_term", type_="foreignkey"
            )
    for name in (
        "ck_supplier_classification", "ck_supplier_status",
        "ck_supplier_approval_status",
    ):
        existing = {
            constraint["name"]
            for constraint in sa.inspect(bind).get_check_constraints(
                "procurement_suppliers"
            )
        }
        if name in existing:
            with op.batch_alter_table("procurement_suppliers") as batch:
                batch.drop_constraint(name, type_="check")
    for table, columns in (
        ("procurement_suppliers", SUPPLIER_COLUMNS),
        *((table, PO_HEADER_COLUMNS) for table in PO_TABLES),
        *((table, PO_LINE_COLUMNS) for table in PO_ITEM_TABLES),
    ):
        if table in _tables(bind):
            existing = _columns(bind, table)
            to_drop = [
                column.name for column in reversed(columns)
                if column.name in existing
            ]
            if to_drop:
                # Batch mode: SQLite cannot drop FK columns in place.
                with op.batch_alter_table(table) as batch:
                    for name in to_drop:
                        batch.drop_column(name)
