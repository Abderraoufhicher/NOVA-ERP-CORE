"""Enterprise batch 4: projects + cost control.

Additive only, on head ent20261213c:

1. New tenant tables ``cost_centers``, ``projects`` (unique
   project_code per company) and ``project_cost_centers`` (link),
   each with the fail-closed tenant_isolation RLS policy.
2. Nullable ``project_id`` with a composite tenant foreign key on
   purchase_requests, both purchase-order tables, accounts_invoices,
   sales_orders and ledger_journal_lines. No backfill: free-text
   project_name/project_reference/cost_center values are kept and
   never guessed into structured links.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the link columns and the new tables (export project
history first; that history is destroyed).
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213d"
down_revision = "ent20261213c"
branch_labels = None
depends_on = None

NEW_TABLES = ("cost_centers", "projects", "project_cost_centers")
# table -> composite FK constraint name for its project_id column
LINK_COLUMNS = {
    "purchase_requests": "fk_purchase_request_company_project",
    "procurement_purchase_orders": "fk_po_company_project",
    "procurement_manual_purchase_orders": "fk_manual_po_company_project",
    "accounts_invoices": "fk_ap_invoice_company_project",
    "sales_orders": "fk_sales_order_company_project",
    "ledger_journal_lines": "fk_ledger_line_company_project",
}
_FAIL_CLOSED = (
    "(\"company_id\"::text = nullif(current_setting('app.company_id', true), '')) "
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "cost_centers" not in tables:
        op.create_table(
            "cost_centers",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("is_active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("created_by", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("company_id", "code",
                                name="uq_cost_center_company_code"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_cost_center_company_id"),
        )
    _ensure_index(bind, "cost_centers",
                  "ix_cost_centers_company_id", ["company_id"])
    if "projects" not in tables:
        op.create_table(
            "projects",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("project_code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("manager_user_id", sa.Integer(),
                      sa.ForeignKey("users.id")),
            sa.Column("customer_id", sa.String(36)),
            sa.Column("status", sa.String(20), nullable=False,
                      server_default="planned"),
            sa.Column("start_date", sa.Date()),
            sa.Column("end_date", sa.Date()),
            sa.Column("contract_value", sa.Numeric(18, 4), nullable=False,
                      server_default="0"),
            sa.Column("approved_budget", sa.Numeric(18, 4), nullable=False,
                      server_default="0"),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("completion_percent", sa.Numeric(9, 4),
                      nullable=False, server_default="0"),
            sa.Column("tender_reference", sa.String(120)),
            sa.Column("created_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.CheckConstraint(
                "status IN ('tender','planned','active','on_hold',"
                "'completed','cancelled')", name="ck_project_status"),
            sa.CheckConstraint(
                "contract_value >= 0 AND approved_budget >= 0",
                name="ck_project_amounts"),
            sa.CheckConstraint(
                "completion_percent >= 0 AND completion_percent <= 100",
                name="ck_project_completion"),
            sa.CheckConstraint(
                "end_date IS NULL OR start_date IS NULL "
                "OR end_date >= start_date", name="ck_project_dates"),
            sa.ForeignKeyConstraint(
                ["company_id", "customer_id"],
                ["ar_customers.company_id", "ar_customers.id"],
                name="fk_project_company_customer", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "project_code",
                                name="uq_project_company_code"),
            sa.UniqueConstraint("company_id", "id",
                                name="uq_project_company_id"),
        )
    _ensure_index(bind, "projects", "ix_projects_company_id", ["company_id"])
    _ensure_index(bind, "projects",
                  "ix_projects_manager_user_id", ["manager_user_id"])
    _ensure_index(bind, "projects",
                  "ix_projects_customer_id", ["customer_id"])
    _ensure_index(bind, "projects", "ix_projects_status", ["status"])
    if "project_cost_centers" not in tables:
        op.create_table(
            "project_cost_centers",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("project_id", sa.String(36), nullable=False),
            sa.Column("cost_center_id", sa.String(36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.ForeignKeyConstraint(
                ["company_id", "project_id"],
                ["projects.company_id", "projects.id"],
                name="fk_project_cost_center_company_project",
                ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["company_id", "cost_center_id"],
                ["cost_centers.company_id", "cost_centers.id"],
                name="fk_project_cost_center_company_cost_center",
                ondelete="RESTRICT"),
            sa.UniqueConstraint(
                "company_id", "project_id", "cost_center_id",
                name="uq_project_cost_center_pair"),
            sa.UniqueConstraint(
                "company_id", "id",
                name="uq_project_cost_center_company_id"),
        )
    _ensure_index(bind, "project_cost_centers",
                  "ix_project_cost_centers_company_id", ["company_id"])
    _ensure_index(bind, "project_cost_centers",
                  "ix_project_cost_centers_project_id", ["project_id"])
    _ensure_index(bind, "project_cost_centers",
                  "ix_project_cost_centers_cost_center_id",
                  ["cost_center_id"])


def _add_link_columns(bind):
    for table, fk_name in LINK_COLUMNS.items():
        if table not in _tables(bind):
            raise RuntimeError(
                f"Enterprise batch 4 migration stopped; missing {table}")
        if "project_id" not in _columns(bind, table):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table(table) as batch:
                    batch.add_column(sa.Column("project_id", sa.String(36)))
                    batch.create_foreign_key(
                        fk_name, "projects",
                        ["company_id", "project_id"],
                        ["company_id", "id"], ondelete="RESTRICT")
            else:
                op.add_column(table, sa.Column("project_id", sa.String(36)))
                op.create_foreign_key(
                    fk_name, table, "projects",
                    ["company_id", "project_id"], ["company_id", "id"],
                    ondelete="RESTRICT")
        else:
            existing_fks = {
                fk["name"]
                for fk in sa.inspect(bind).get_foreign_keys(table)
            }
            if fk_name not in existing_fks:
                with op.batch_alter_table(table) as batch:
                    batch.create_foreign_key(
                        fk_name, "projects",
                        ["company_id", "project_id"],
                        ["company_id", "id"], ondelete="RESTRICT")
        _ensure_index(bind, table, f"ix_{table}_project_id", ["project_id"])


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
    _create_new_tables(bind)
    _add_link_columns(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table, fk_name in LINK_COLUMNS.items():
        if table in _tables(bind) and "project_id" in _columns(bind, table):
            index_name = f"ix_{table}_project_id"
            if index_name in {
                ix["name"] for ix in sa.inspect(bind).get_indexes(table)
            }:
                op.drop_index(index_name, table_name=table)
            with op.batch_alter_table(table) as batch:
                batch.drop_constraint(fk_name, type_="foreignkey")
                batch.drop_column("project_id")
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
