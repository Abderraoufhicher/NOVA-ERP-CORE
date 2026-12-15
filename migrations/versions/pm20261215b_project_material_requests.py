"""Project Management Batch 2: material requests + traceability.

Additive, on head pm20261215a:

1. ``purchase_requests`` gains the project-material fields
   (source_type, phase, engineer, justification, delivery location,
   preferred supplier, currency, estimated total, approval
   round/level, submit/final-approval/transfer stamps). A project
   material request is the same row Procurement later works on;
   final approval stamps ``transferred_at`` -- no copy is created.
2. ``purchase_request_items`` gains ``company_id`` (backfilled from
   the parent request, then NOT NULL), phase/catalog/preferred-
   supplier links and estimated totals, and joins the fail-closed
   RLS inventory.
3. Four new tenant tables (approval policies, approval steps,
   request history, attachments) with composite FKs + RLS.
   Diagnostics inventory grows 185 -> 190 tenant tables.
4. Project provenance columns where missing, backfilled only from
   structured links (never free text, never overwriting a set
   value): RFQ project/phase, RFQ-item phase, award project,
   award-PO source request, both receipt tables' project, AP
   invoice-line project (single-project allocation).

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables/columns and destroys material-
request approval data; export first.
"""

from alembic import op
import sqlalchemy as sa

def _index_name(table, column):
    """PostgreSQL identifiers cap at 63 chars; long table+column
    pairs (e.g. manual PO source request) get a hash suffix."""
    name = f"ix_{table}_{column}"
    if len(name) <= 63:
        return name
    from hashlib import sha1
    return name[:54] + "_" + sha1(name.encode()).hexdigest()[:8]



revision = "pm20261215b"
down_revision = "pm20261215a"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "project_material_approval_policies",
    "project_material_approval_steps",
    "project_material_request_history",
    "project_material_request_attachments",
)
RLS_TABLES = NEW_TABLES + ("purchase_request_items",)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)

# table -> [(column, type, nullable, server_default, fk_target)]
ADDED_COLUMNS = {
    "purchase_requests": [
        ("source_type", sa.String(30), False, "procurement", None),
        ("project_phase_id", sa.String(36), True, None, None),
        ("engineer_membership_id", sa.String(36), True, None, None),
        ("engineer_user_id", sa.Integer(), True, None, "users.id"),
        ("justification", sa.Text(), True, None, None),
        ("delivery_location", sa.Text(), True, None, None),
        ("preferred_supplier_id", sa.String(36), True, None, None),
        ("currency", sa.String(3), True, None, None),
        ("estimated_total", sa.Numeric(18, 4), True, None, None),
        ("approval_policy_id", sa.String(36), True, None, None),
        ("approval_round", sa.Integer(), False, "0", None),
        ("current_approval_level", sa.Integer(), False, "0", None),
        ("submitted_by", sa.Integer(), True, None, "users.id"),
        ("submitted_at", sa.DateTime(timezone=True), True, None, None),
        ("final_approved_by", sa.Integer(), True, None, "users.id"),
        ("final_approved_at", sa.DateTime(timezone=True), True, None,
         None),
        ("transferred_at", sa.DateTime(timezone=True), True, None, None),
        ("updated_at", sa.DateTime(timezone=True), True, None, None),
    ],
    "purchase_request_items": [
        ("company_id", sa.String(36), True, None, "companies.id"),
        ("project_phase_id", sa.String(36), True, None, None),
        ("catalog_item_id", sa.String(36), True, None, None),
        ("item_code", sa.String(80), True, None, None),
        ("preferred_supplier_id", sa.String(36), True, None, None),
        ("estimated_total", sa.Numeric(18, 4), True, None, None),
    ],
    "procurement_rfqs": [
        ("project_id", sa.String(36), True, None, None),
        ("project_phase_id", sa.String(36), True, None, None),
    ],
    "procurement_rfq_items": [
        ("project_phase_id", sa.String(36), True, None,
         "project_phases.id"),
    ],
    "procurement_award_decisions": [
        ("project_id", sa.String(36), True, None, None),
    ],
    "procurement_purchase_orders": [
        ("purchase_request_id", sa.String(36), True, None, None),
    ],
    "procurement_manual_purchase_orders": [
        ("source_purchase_request_id", sa.String(36), True, None, None),
    ],
    "inventory_receipts": [
        ("project_id", sa.String(36), True, None, None),
    ],
    "manual_inventory_receipts": [
        ("project_id", sa.String(36), True, None, None),
    ],
    "accounts_invoice_lines": [
        ("project_id", sa.String(36), True, None, None),
    ],
}

# (table, name, local cols, remote table, remote cols, ondelete)
ADDED_FKS = [
    ("purchase_requests", "fk_purchase_request_company_phase",
     ["company_id", "project_phase_id"], "project_phases",
     ["company_id", "id"], "RESTRICT"),
    ("purchase_requests", "fk_purchase_request_company_engineer",
     ["company_id", "engineer_membership_id"], "company_memberships",
     ["company_id", "id"], "RESTRICT"),
    ("purchase_requests",
     "fk_purchase_request_company_preferred_supplier",
     ["company_id", "preferred_supplier_id"], "procurement_suppliers",
     ["company_id", "id"], "RESTRICT"),
    ("purchase_request_items", "fk_purchase_request_item_company_request",
     ["company_id", "purchase_request_id"], "purchase_requests",
     ["company_id", "id"], "CASCADE"),
    ("purchase_request_items", "fk_purchase_request_item_company_phase",
     ["company_id", "project_phase_id"], "project_phases",
     ["company_id", "id"], "RESTRICT"),
    ("purchase_request_items",
     "fk_purchase_request_item_company_preferred_supplier",
     ["company_id", "preferred_supplier_id"], "procurement_suppliers",
     ["company_id", "id"], "RESTRICT"),
    ("purchase_request_items", "fk_purchase_request_item_company_catalog",
     ["company_id", "catalog_item_id"], "material_catalog_items",
     ["company_id", "id"], "RESTRICT"),
    ("procurement_rfqs", "fk_procurement_rfq_company_project",
     ["company_id", "project_id"], "projects",
     ["company_id", "id"], "RESTRICT"),
    ("procurement_rfqs", "fk_procurement_rfq_company_phase",
     ["company_id", "project_phase_id"], "project_phases",
     ["company_id", "id"], "RESTRICT"),
    ("procurement_award_decisions", "fk_award_decision_company_project",
     ["company_id", "project_id"], "projects",
     ["company_id", "id"], "RESTRICT"),
    ("procurement_purchase_orders", "fk_po_company_purchase_request",
     ["company_id", "purchase_request_id"], "purchase_requests",
     ["company_id", "id"], "RESTRICT"),
    ("procurement_manual_purchase_orders",
     "fk_manual_po_company_source_request",
     ["company_id", "source_purchase_request_id"], "purchase_requests",
     ["company_id", "id"], "RESTRICT"),
    ("inventory_receipts", "fk_inventory_receipt_company_project",
     ["company_id", "project_id"], "projects",
     ["company_id", "id"], "RESTRICT"),
    ("manual_inventory_receipts",
     "fk_manual_inventory_receipt_company_project",
     ["company_id", "project_id"], "projects",
     ["company_id", "id"], "RESTRICT"),
    ("accounts_invoice_lines",
     "fk_accounts_invoice_line_company_invoice_project",
     ["company_id", "invoice_id", "project_id"], "accounts_invoices",
     ["company_id", "id", "project_id"], "RESTRICT"),
]

ADDED_UNIQUES = [
    ("purchase_request_items", "uq_purchase_request_item_company_id",
     ["company_id", "id"]),
    ("accounts_invoices", "uq_accounts_invoice_company_project_source",
     ["company_id", "id", "project_id"]),
]

ADDED_CHECKS = [
    ("purchase_requests", "ck_purchase_request_source_type",
     "source_type IN ('procurement','project_material',"
     "'sales_replenishment','mrp','manual')"),
    ("purchase_requests", "ck_purchase_request_project_material_project",
     "source_type <> 'project_material' OR project_id IS NOT NULL"),
    ("purchase_requests", "ck_purchase_request_estimated_total",
     "estimated_total IS NULL OR estimated_total >= 0"),
    ("purchase_requests", "ck_purchase_request_approval_round",
     "approval_round >= 0 AND current_approval_level >= 0"),
    ("purchase_request_items", "ck_purchase_request_item_amounts",
     "quantity > 0 AND (estimated_unit_price IS NULL "
     "OR estimated_unit_price >= 0) AND (estimated_total IS NULL "
     "OR estimated_total >= 0)"),
]


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _constraint_names(bind, table):
    insp = sa.inspect(bind)
    names = {c["name"] for c in insp.get_unique_constraints(table)}
    names |= {c["name"] for c in insp.get_foreign_keys(table)
              if c.get("name")}
    names |= {c["name"] for c in insp.get_check_constraints(table)}
    names |= {ix["name"] for ix in insp.get_indexes(table)}
    return names


def _add_columns(bind):
    tables = _tables(bind)
    for table, specs in ADDED_COLUMNS.items():
        if table not in tables:
            continue
        existing = _columns(bind, table)
        missing = [spec for spec in specs if spec[0] not in existing]
        if missing and bind.dialect.name == "sqlite":
            # SQLite cannot ALTER ADD a column with an FK; batch
            # mode recreates the table.
            with op.batch_alter_table(table) as batch:
                for name, type_, nullable, default, fk in missing:
                    # Named FK so batch recreate can carry it.
                    args = [name, type_]
                    if fk:
                        args.append(sa.ForeignKey(
                            fk, name=f"fk_{table}_{name}"))
                    batch.add_column(sa.Column(
                        *args, nullable=nullable,
                        server_default=default))
        else:
            for name, type_, nullable, default, fk in missing:
                args = [name, type_]
                if fk:
                    args.append(sa.ForeignKey(fk))
                op.add_column(table, sa.Column(
                    *args, nullable=nullable,
                    server_default=default))
        for name, _t, _n, _d, _f in specs:
            index = _index_name(table, name)
            if name.endswith("_id") and index not in \
                    _constraint_names(bind, table):
                op.create_index(index, table, [name])


def _add_constraints(bind):
    tables = _tables(bind)
    for table, name, cols in ADDED_UNIQUES:
        if table in tables and name not in _constraint_names(bind, table):
            if bind.dialect.name == "postgresql":
                op.create_unique_constraint(name, table, cols)
            else:
                with op.batch_alter_table(table) as batch:
                    batch.create_unique_constraint(name, cols)
    for table, name, cols, ref_table, ref_cols, ondelete in ADDED_FKS:
        if table not in tables or ref_table not in tables:
            continue
        if name in _constraint_names(bind, table):
            continue
        if bind.dialect.name == "postgresql":
            op.create_foreign_key(
                name, table, ref_table, cols, ref_cols,
                ondelete=ondelete)
        else:
            with op.batch_alter_table(table) as batch:
                batch.create_foreign_key(
                    name, ref_table, cols, ref_cols, ondelete=ondelete)
    for table, name, check in ADDED_CHECKS:
        if table not in tables or name in _constraint_names(bind, table):
            continue
        if bind.dialect.name == "postgresql":
            op.create_check_constraint(name, table, check)
        else:
            with op.batch_alter_table(table) as batch:
                batch.create_check_constraint(name, check)


def _backfill(bind):
    tables = _tables(bind)
    statements = []
    if "purchase_request_items" in tables:
        statements += [
            "UPDATE purchase_request_items SET company_id = "
            "(SELECT company_id FROM purchase_requests "
            "WHERE purchase_requests.id = "
            "purchase_request_items.purchase_request_id) "
            "WHERE company_id IS NULL",
            "UPDATE purchase_request_items SET estimated_total = "
            "quantity * estimated_unit_price "
            "WHERE estimated_total IS NULL "
            "AND estimated_unit_price IS NOT NULL",
        ]
    if "purchase_requests" in tables:
        statements += [
            "UPDATE purchase_requests SET updated_at = created_at "
            "WHERE updated_at IS NULL",
            "UPDATE purchase_requests SET estimated_total = "
            "(SELECT SUM(estimated_total) FROM purchase_request_items "
            "WHERE purchase_request_items.purchase_request_id = "
            "purchase_requests.id) WHERE estimated_total IS NULL",
        ]
    if "procurement_rfqs" in tables:
        statements += [
            "UPDATE procurement_rfqs SET project_id = "
            "(SELECT project_id FROM purchase_requests "
            "WHERE purchase_requests.id = "
            "procurement_rfqs.purchase_request_id) "
            "WHERE project_id IS NULL",
            "UPDATE procurement_rfqs SET project_phase_id = "
            "(SELECT project_phase_id FROM purchase_requests "
            "WHERE purchase_requests.id = "
            "procurement_rfqs.purchase_request_id) "
            "WHERE project_phase_id IS NULL",
        ]
    if "procurement_rfq_items" in tables:
        statements.append(
            "UPDATE procurement_rfq_items SET project_phase_id = "
            "(SELECT project_phase_id FROM purchase_request_items "
            "WHERE purchase_request_items.id = "
            "procurement_rfq_items.source_purchase_request_item_id) "
            "WHERE project_phase_id IS NULL "
            "AND source_purchase_request_item_id IS NOT NULL")
    if "procurement_award_decisions" in tables:
        statements.append(
            "UPDATE procurement_award_decisions SET project_id = "
            "(SELECT project_id FROM procurement_rfqs "
            "WHERE procurement_rfqs.id = "
            "procurement_award_decisions.rfq_id) "
            "WHERE project_id IS NULL")
    if "procurement_purchase_orders" in tables:
        statements += [
            "UPDATE procurement_purchase_orders "
            "SET purchase_request_id = "
            "(SELECT purchase_request_id FROM procurement_rfqs "
            "WHERE procurement_rfqs.id = "
            "procurement_purchase_orders.rfq_id) "
            "WHERE purchase_request_id IS NULL",
            "UPDATE procurement_purchase_orders SET project_id = "
            "(SELECT project_id FROM procurement_rfqs "
            "WHERE procurement_rfqs.id = "
            "procurement_purchase_orders.rfq_id) "
            "WHERE project_id IS NULL",
        ]
    if "inventory_receipts" in tables:
        statements.append(
            "UPDATE inventory_receipts SET project_id = "
            "(SELECT project_id FROM procurement_purchase_orders "
            "WHERE procurement_purchase_orders.id = "
            "inventory_receipts.purchase_order_id) "
            "WHERE project_id IS NULL")
    if "manual_inventory_receipts" in tables:
        statements.append(
            "UPDATE manual_inventory_receipts SET project_id = "
            "(SELECT project_id FROM "
            "procurement_manual_purchase_orders "
            "WHERE procurement_manual_purchase_orders.id = "
            "manual_inventory_receipts.purchase_order_id) "
            "WHERE project_id IS NULL")
    if "accounts_invoice_lines" in tables:
        statements.append(
            "UPDATE accounts_invoice_lines SET project_id = "
            "(SELECT project_id FROM accounts_invoices "
            "WHERE accounts_invoices.id = "
            "accounts_invoice_lines.invoice_id) "
            "WHERE project_id IS NULL")
    for statement in statements:
        op.execute(statement)
    if "purchase_request_items" in tables:
        # Orphan items (parent request gone) cannot be tenant-scoped;
        # fail loudly rather than deleting or guessing a company.
        orphans = bind.execute(sa.text(
            "SELECT COUNT(*) FROM purchase_request_items "
            "WHERE company_id IS NULL")).scalar()
        if orphans:
            raise RuntimeError(
                f"{orphans} purchase_request_items rows have no "
                "parent purchase request; resolve them before "
                "upgrading to pm20261215b")
        if bind.dialect.name == "postgresql":
            op.alter_column("purchase_request_items", "company_id",
                            nullable=False)
        else:
            with op.batch_alter_table(
                    "purchase_request_items") as batch:
                batch.alter_column(
                    "company_id", existing_type=sa.String(36),
                    nullable=False)


def _tenant_fk(name, table, column, ondelete="CASCADE"):
    return sa.ForeignKeyConstraint(
        ["company_id", column], [f"{table}.company_id", f"{table}.id"],
        name=name, ondelete=ondelete)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "project_material_approval_policies" not in tables:
        op.create_table(
            "project_material_approval_policies",
            sa.Column("id", sa.String(36), primary_key=True,
                      nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("project_id", sa.String(36)),
            sa.Column("department", sa.String(120)),
            sa.Column("currency", sa.String(3)),
            sa.Column("min_amount", sa.Numeric(18, 4),
                      server_default="0", nullable=False),
            sa.Column("max_amount", sa.Numeric(18, 4)),
            sa.Column("levels", sa.JSON(), nullable=False),
            sa.Column("allow_over_budget", sa.Boolean(),
                      server_default="false", nullable=False),
            sa.Column("priority", sa.Integer(), server_default="0",
                      nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default="true",
                      nullable=False),
            sa.Column("created_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("updated_by", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.CheckConstraint(
                "min_amount >= 0 AND (max_amount IS NULL "
                "OR max_amount > min_amount)",
                name="ck_project_material_policy_amounts"),
            _tenant_fk("fk_project_material_policy_company_project",
                       "projects", "project_id", ondelete="RESTRICT"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_material_policy_company_id"),
            sa.UniqueConstraint(
                "company_id", "name",
                name="uq_project_material_policy_company_name"),
        )
    if "project_material_approval_steps" not in tables:
        op.create_table(
            "project_material_approval_steps",
            sa.Column("id", sa.String(36), primary_key=True,
                      nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("purchase_request_id", sa.String(36),
                      nullable=False),
            sa.Column("policy_id", sa.String(36)),
            sa.Column("round", sa.Integer(), nullable=False),
            sa.Column("level", sa.Integer(), nullable=False),
            sa.Column("label", sa.String(200), nullable=False),
            sa.Column("approver_role", sa.String(40)),
            sa.Column("approver_membership_id", sa.String(36)),
            sa.Column("approver_user_id", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("status", sa.String(30),
                      server_default="pending", nullable=False),
            sa.Column("decided_by", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("decided_by_role", sa.String(40)),
            sa.Column("decided_at", sa.DateTime(timezone=True)),
            sa.Column("comment", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.CheckConstraint(
                "status IN ('pending','approved','rejected',"
                "'revision_requested','skipped','cancelled')",
                name="ck_project_material_step_status"),
            sa.CheckConstraint(
                "level >= 1 AND round >= 1",
                name="ck_project_material_step_level"),
            _tenant_fk("fk_project_material_step_company_request",
                       "purchase_requests", "purchase_request_id"),
            _tenant_fk("fk_project_material_step_company_policy",
                       "project_material_approval_policies",
                       "policy_id", ondelete="RESTRICT"),
            _tenant_fk("fk_project_material_step_company_membership",
                       "company_memberships", "approver_membership_id",
                       ondelete="RESTRICT"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_material_step_company_id"),
            sa.UniqueConstraint(
                "company_id", "purchase_request_id", "round", "level",
                name="uq_project_material_step_round_level"),
        )
    if "project_material_request_history" not in tables:
        op.create_table(
            "project_material_request_history",
            sa.Column("id", sa.String(36), primary_key=True,
                      nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("purchase_request_id", sa.String(36),
                      nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("from_status", sa.String(30)),
            sa.Column("to_status", sa.String(30)),
            sa.Column("approval_round", sa.Integer(),
                      server_default="0", nullable=False),
            sa.Column("approval_level", sa.Integer()),
            sa.Column("summary", sa.String(500), nullable=False),
            sa.Column("reason", sa.Text()),
            sa.Column("details", sa.JSON()),
            sa.Column("actor_user_id", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("actor_role", sa.String(40)),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            _tenant_fk("fk_project_material_history_company_request",
                       "purchase_requests", "purchase_request_id"),
            _tenant_fk("fk_project_material_history_company_project",
                       "projects", "project_id"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_material_history_company_id"),
        )
    if "project_material_request_attachments" not in tables:
        op.create_table(
            "project_material_request_attachments",
            sa.Column("id", sa.String(36), primary_key=True,
                      nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("purchase_request_id", sa.String(36),
                      nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("title", sa.String(250)),
            sa.Column("original_filename", sa.String(250),
                      nullable=False),
            sa.Column("content_type", sa.String(120), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.CheckConstraint(
                "file_size > 0",
                name="ck_project_material_attachment_size"),
            _tenant_fk("fk_project_material_attachment_company_request",
                       "purchase_requests", "purchase_request_id"),
            _tenant_fk("fk_project_material_attachment_company_project",
                       "projects", "project_id"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_material_attachment_company_id"),
        )
    for table in NEW_TABLES:
        for column in sa.inspect(bind).get_columns(table):
            if column["name"].endswith("_id") or \
                    column["name"] in ("status", "is_active",
                                       "department", "created_at"):
                index = _index_name(table, column["name"])
                if index not in _constraint_names(bind, table):
                    op.create_index(index, table, [column["name"]])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in RLS_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    _add_columns(bind)
    _backfill(bind)
    _add_constraints(bind)
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            'DROP POLICY IF EXISTS "tenant_isolation" '
            'ON "purchase_request_items"')
        op.execute(
            'ALTER TABLE "purchase_request_items" '
            'DISABLE ROW LEVEL SECURITY')
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    tables = _tables(bind)
    # Drop added constraints, then columns (batch on SQLite).
    for table, name, *_rest in ADDED_FKS:
        if table in tables and name in _constraint_names(bind, table):
            if bind.dialect.name == "postgresql":
                op.drop_constraint(name, table, type_="foreignkey")
            else:
                with op.batch_alter_table(table) as batch:
                    batch.drop_constraint(name, type_="foreignkey")
    for table, name, _check in ADDED_CHECKS:
        if table in tables and name in _constraint_names(bind, table):
            if bind.dialect.name == "postgresql":
                op.drop_constraint(name, table, type_="check")
            else:
                with op.batch_alter_table(table) as batch:
                    batch.drop_constraint(name, type_="check")
    for table, name, _cols in ADDED_UNIQUES:
        if table in tables and name in _constraint_names(bind, table):
            if bind.dialect.name == "postgresql":
                op.drop_constraint(name, table, type_="unique")
            else:
                with op.batch_alter_table(table) as batch:
                    batch.drop_constraint(name, type_="unique")
    for table, specs in ADDED_COLUMNS.items():
        if table not in tables:
            continue
        # Indexes on dropped columns must go first (SQLite batch
        # recreate would otherwise try to rebuild them).
        for ix in sa.inspect(bind).get_indexes(table):
            if ix["column_names"] and all(
                    col in {name for name, *_ in specs}
                    for col in ix["column_names"]):
                op.drop_index(ix["name"], table_name=table)
        existing = _columns(bind, table)
        drop = [name for name, *_ in reversed(specs)
                if name in existing]
        if not drop:
            continue
        if bind.dialect.name == "postgresql":
            for name in drop:
                op.drop_column(table, name)
        else:
            with op.batch_alter_table(table) as batch:
                for name in drop:
                    batch.drop_column(name)
