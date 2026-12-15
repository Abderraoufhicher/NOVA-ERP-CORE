"""Project Management Batch 3: cost tracking, budgets, materials,
expenses/labour.

Additive, on head pm20261215b: five new tenant tables (cost
estimates, budget revisions + lines, project expenses, labour
entries) with composite FKs + fail-closed RLS (diagnostics
190 -> 195), and project allocation columns on inventory_movements
(project/phase/unit_cost/total_value/counts_toward_actual).
Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables/columns and destroys budget/expense/
labour data; export first.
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


revision = "pm20261215c"
down_revision = "pm20261215b"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "project_cost_estimates",
    "project_budget_revisions",
    "project_budget_revision_lines",
    "project_expenses",
    "project_labor_entries",
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)
_CAT = "'material','labor','subcontract','equipment','other'"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _fk(name, table, column, ondelete="RESTRICT"):
    return sa.ForeignKeyConstraint(
        ["company_id", column], [f"{table}.company_id", f"{table}.id"],
        name=name, ondelete=ondelete)


def _id_col():
    return sa.Column("id", sa.String(36), primary_key=True, nullable=False)


def _company_col():
    return sa.Column(
        "company_id", sa.String(36),
        sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)


def _money(name, nullable=False, default=None):
    return sa.Column(name, sa.Numeric(18, 4), nullable=nullable,
                     server_default=default)


def _ts(name, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _user(name, nullable=False):
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id"),
                     nullable=nullable)


def _create_tables(bind):
    tables = _tables(bind)
    if "project_cost_estimates" not in tables:
        op.create_table(
            "project_cost_estimates", _id_col(), _company_col(),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("category", sa.String(20), nullable=False),
            _money("amount", default="0"),
            sa.Column("notes", sa.Text()),
            _user("updated_by"), _ts("created_at"), _ts("updated_at"),
            sa.CheckConstraint(f"category IN ({_CAT})",
                               name="ck_project_estimate_category"),
            sa.CheckConstraint("amount >= 0",
                               name="ck_project_estimate_amount"),
            _fk("fk_project_estimate_company_project", "projects",
                "project_id", "CASCADE"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_project_estimate_company_id"),
            sa.UniqueConstraint("company_id", "project_id", "category",
                                name="uq_project_estimate_category"),
        )
    if "project_budget_revisions" not in tables:
        op.create_table(
            "project_budget_revisions", _id_col(), _company_col(),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("revision_number", sa.Integer(), nullable=False),
            sa.Column("revision_type", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), server_default="draft",
                      nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            _money("total_before"), _money("total_after"),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("effective_date", sa.Date()),
            _user("requested_by"), _ts("submitted_at", True),
            _user("decided_by", True), _ts("decided_at", True),
            sa.Column("decision_note", sa.Text()),
            _ts("created_at"), _ts("updated_at"),
            sa.CheckConstraint(
                "status IN ('draft','pending','approved','rejected',"
                "'superseded')",
                name="ck_project_budget_revision_status"),
            sa.CheckConstraint(
                "revision_type IN ('initial','increase','decrease',"
                "'reallocation')",
                name="ck_project_budget_revision_type"),
            sa.CheckConstraint(
                "total_before >= 0 AND total_after >= 0",
                name="ck_project_budget_revision_totals"),
            _fk("fk_project_budget_revision_company_project",
                "projects", "project_id", "CASCADE"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_budget_revision_company_id"),
            sa.UniqueConstraint(
                "company_id", "project_id", "revision_number",
                name="uq_project_budget_revision_number"),
        )
    if "project_budget_revision_lines" not in tables:
        op.create_table(
            "project_budget_revision_lines", _id_col(), _company_col(),
            sa.Column("revision_id", sa.String(36), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("category", sa.String(20), nullable=False),
            sa.Column("phase_id", sa.String(36)),
            _money("amount"), sa.Column("notes", sa.Text()),
            _ts("created_at"),
            sa.CheckConstraint(f"category IN ({_CAT})",
                               name="ck_project_budget_line_category"),
            sa.CheckConstraint("amount >= 0",
                               name="ck_project_budget_line_amount"),
            _fk("fk_project_budget_line_company_revision",
                "project_budget_revisions", "revision_id", "CASCADE"),
            _fk("fk_project_budget_line_company_project", "projects",
                "project_id", "CASCADE"),
            _fk("fk_project_budget_line_company_phase",
                "project_phases", "phase_id"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_project_budget_line_company_id"),
        )
    if "project_expenses" not in tables:
        op.create_table(
            "project_expenses", _id_col(), _company_col(),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("phase_id", sa.String(36)),
            sa.Column("expense_number", sa.String(60), nullable=False),
            sa.Column("category", sa.String(20), nullable=False),
            sa.Column("subcategory", sa.String(100)),
            sa.Column("department", sa.String(120)),
            sa.Column("expense_date", sa.Date(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            _money("amount"), _money("tax_amount", default="0"),
            _money("total_amount"),
            sa.Column("employee_membership_id", sa.String(36)),
            sa.Column("supplier_id", sa.String(36)),
            sa.Column("document_id", sa.String(36)),
            sa.Column("document_reference", sa.String(120)),
            sa.Column("ap_invoice_id", sa.String(36)),
            sa.Column("status", sa.String(20), server_default="draft",
                      nullable=False),
            sa.Column("expense_account_id", sa.String(36)),
            sa.Column("journal_entry_id", sa.String(36), unique=True),
            _money("paid_amount", default="0"),
            sa.Column("over_budget_override_reason", sa.Text()),
            _user("created_by"), _user("submitted_by", True),
            _user("approved_by", True), _ts("approved_at", True),
            sa.Column("void_reason", sa.Text()),
            _ts("created_at"), _ts("updated_at"),
            sa.CheckConstraint(f"category IN ({_CAT})",
                               name="ck_project_expense_category"),
            sa.CheckConstraint(
                "status IN ('draft','submitted','approved','rejected',"
                "'pending_post','posted','void')",
                name="ck_project_expense_status"),
            sa.CheckConstraint(
                "amount > 0 AND tax_amount >= 0 "
                "AND total_amount = amount + tax_amount "
                "AND paid_amount >= 0 AND paid_amount <= total_amount",
                name="ck_project_expense_amounts"),
            sa.CheckConstraint(
                "employee_membership_id IS NULL OR supplier_id IS NULL",
                name="ck_project_expense_payee"),
            _fk("fk_project_expense_company_project", "projects",
                "project_id"),
            _fk("fk_project_expense_company_phase", "project_phases",
                "phase_id"),
            _fk("fk_project_expense_company_member",
                "company_memberships", "employee_membership_id"),
            _fk("fk_project_expense_company_supplier",
                "procurement_suppliers", "supplier_id"),
            _fk("fk_project_expense_company_document",
                "project_documents", "document_id"),
            _fk("fk_project_expense_company_ap_invoice",
                "accounts_invoices", "ap_invoice_id"),
            _fk("fk_project_expense_company_account", "ledger_accounts",
                "expense_account_id"),
            _fk("fk_project_expense_company_journal",
                "ledger_journal_entries", "journal_entry_id"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_project_expense_company_id"),
            sa.UniqueConstraint(
                "company_id", "expense_number",
                name="uq_project_expense_company_number"),
        )
    if "project_labor_entries" not in tables:
        op.create_table(
            "project_labor_entries", _id_col(), _company_col(),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("phase_id", sa.String(36)),
            sa.Column("membership_id", sa.String(36), nullable=False),
            sa.Column("department", sa.String(120)),
            sa.Column("work_date", sa.Date(), nullable=False),
            sa.Column("hours", sa.Numeric(9, 4), nullable=False),
            _money("hourly_rate"), _money("amount"),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("payroll_run_id", sa.String(36)),
            sa.Column("status", sa.String(20), server_default="draft",
                      nullable=False),
            _money("paid_amount", default="0"),
            sa.Column("over_budget_override_reason", sa.Text()),
            _user("created_by"), _user("approved_by", True),
            _ts("approved_at", True),
            sa.Column("void_reason", sa.Text()),
            _ts("created_at"), _ts("updated_at"),
            sa.CheckConstraint(
                "status IN ('draft','submitted','approved','rejected',"
                "'void')", name="ck_project_labor_status"),
            sa.CheckConstraint(
                "hours > 0 AND hours <= 744 AND hourly_rate >= 0 "
                "AND amount >= 0 AND paid_amount >= 0 "
                "AND paid_amount <= amount",
                name="ck_project_labor_amounts"),
            _fk("fk_project_labor_company_project", "projects",
                "project_id"),
            _fk("fk_project_labor_company_phase", "project_phases",
                "phase_id"),
            _fk("fk_project_labor_company_member",
                "company_memberships", "membership_id"),
            _fk("fk_project_labor_company_payroll", "payroll_runs",
                "payroll_run_id"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_project_labor_company_id"),
        )
    for table in NEW_TABLES:
        existing = {ix["name"] for ix in
                    sa.inspect(bind).get_indexes(table)}
        for column in sa.inspect(bind).get_columns(table):
            if column["name"].endswith("_id") or column["name"] in (
                    "status", "category", "expense_date", "work_date"):
                index = _index_name(table, column["name"])
                if index not in existing:
                    op.create_index(index, table, [column["name"]])


MOVEMENT_COLUMNS = (
    ("project_id", sa.String(36)),
    ("phase_id", sa.String(36)),
    ("unit_cost", sa.Numeric(18, 4)),
    ("total_value", sa.Numeric(18, 4)),
)


def _movement_columns(bind):
    if "inventory_movements" not in _tables(bind):
        return
    existing = _columns(bind, "inventory_movements")
    for name, type_ in MOVEMENT_COLUMNS:
        if name not in existing:
            op.add_column("inventory_movements",
                          sa.Column(name, type_))
    if "counts_toward_actual" not in existing:
        op.add_column("inventory_movements", sa.Column(
            "counts_toward_actual", sa.Boolean(),
            server_default="false", nullable=False))
    constraints = {c["name"] for c in sa.inspect(bind).get_foreign_keys(
        "inventory_movements")}
    if bind.dialect.name == "postgresql":
        if "fk_inventory_movement_company_project" not in constraints:
            op.create_foreign_key(
                "fk_inventory_movement_company_project",
                "inventory_movements", "projects",
                ["company_id", "project_id"], ["company_id", "id"],
                ondelete="RESTRICT")
        if "fk_inventory_movement_company_phase" not in constraints:
            op.create_foreign_key(
                "fk_inventory_movement_company_phase",
                "inventory_movements", "project_phases",
                ["company_id", "phase_id"], ["company_id", "id"],
                ondelete="RESTRICT")
    indexes = {ix["name"] for ix in sa.inspect(bind).get_indexes(
        "inventory_movements")}
    for column in ("project_id", "phase_id"):
        index = f"ix_inventory_movements_{column}"
        if index not in indexes:
            op.create_index(index, "inventory_movements", [column])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})")


def _manual_receipt_project_fk(bind):
    """Install the project link only after the projects table exists.

    The legacy manual-receipt migration runs before Project Management and
    creates these tables from ORM metadata. Keeping this FK out of that
    early metadata prevents a fresh-database ordering failure.
    """
    if "manual_inventory_receipts" not in _tables(bind) or "projects" not in _tables(bind):
        return
    constraints = {
        item["name"] for item in
        sa.inspect(bind).get_foreign_keys("manual_inventory_receipts")
    }
    name = "fk_manual_inventory_receipt_company_project"
    if name in constraints:
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("manual_inventory_receipts") as batch:
            batch.create_foreign_key(
                name, "projects", ["company_id", "project_id"],
                ["company_id", "id"], ondelete="RESTRICT")
    else:
        op.create_foreign_key(
            name, "manual_inventory_receipts", "projects",
            ["company_id", "project_id"], ["company_id", "id"],
            ondelete="RESTRICT")


def _drop_manual_receipt_project_fk(bind):
    if "manual_inventory_receipts" not in _tables(bind):
        return
    name = "fk_manual_inventory_receipt_company_project"
    constraints = {
        item["name"] for item in
        sa.inspect(bind).get_foreign_keys("manual_inventory_receipts")
    }
    if name not in constraints:
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("manual_inventory_receipts") as batch:
            batch.drop_constraint(name, type_="foreignkey")
    else:
        op.drop_constraint(name, "manual_inventory_receipts", type_="foreignkey")


def upgrade():
    bind = op.get_bind()
    _create_tables(bind)
    _manual_receipt_project_fk(bind)
    _movement_columns(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    _drop_manual_receipt_project_fk(bind)
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    if "inventory_movements" in _tables(bind):
        existing = _columns(bind, "inventory_movements")
        drop = [name for name, _t in reversed(MOVEMENT_COLUMNS)
                if name in existing]
        if "counts_toward_actual" in existing:
            drop.append("counts_toward_actual")
        if bind.dialect.name == "postgresql":
            for name in ("fk_inventory_movement_company_project",
                         "fk_inventory_movement_company_phase"):
                op.execute(
                    f'ALTER TABLE "inventory_movements" '
                    f'DROP CONSTRAINT IF EXISTS "{name}"')
            for name in drop:
                op.drop_column("inventory_movements", name)
        elif drop:
            for ix in sa.inspect(bind).get_indexes("inventory_movements"):
                if ix["column_names"] and all(
                        col in drop for col in ix["column_names"]):
                    op.drop_index(ix["name"],
                                  table_name="inventory_movements")
            with op.batch_alter_table("inventory_movements") as batch:
                for name in drop:
                    batch.drop_column(name)
