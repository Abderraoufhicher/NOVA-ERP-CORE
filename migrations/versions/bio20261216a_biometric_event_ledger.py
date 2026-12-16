"""Add a tenant-scoped idempotency ledger for biometric attendance events."""

from alembic import op
import sqlalchemy as sa


revision = "bio20261216a"
down_revision = "chq20261216a"
branch_labels = None
depends_on = None

TABLE = "company_biometric_events"
POLICY = "tenant_isolation"


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("company_id", sa.String(length=36),
                      sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("attendance_module_id", sa.String(length=36), nullable=False),
            sa.Column("device_token_id", sa.String(length=36), nullable=False),
            sa.Column("device_id", sa.String(length=120), nullable=False),
            sa.Column("event_id", sa.String(length=160), nullable=False),
            sa.Column("employee_code", sa.String(length=40), nullable=False),
            sa.Column("event_type", sa.String(length=16), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("attendance_record_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "company_id", "attendance_module_id", "device_id", "event_id",
                name="uq_biometric_event_company_module_device_event",
            ),
        )
    indexes = {item.get("name") for item in sa.inspect(bind).get_indexes(TABLE)}
    for name, column in (
        ("ix_company_biometric_events_company_id", "company_id"),
        ("ix_company_biometric_events_attendance_module_id", "attendance_module_id"),
        ("ix_company_biometric_events_device_token_id", "device_token_id"),
    ):
        if name not in indexes:
            op.create_index(name, TABLE, [column], unique=False)

    if bind.dialect.name == "postgresql":
        row = bind.execute(sa.text(
            "SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass(:table_name)"
        ), {"table_name": TABLE}).scalar_one_or_none()
        if not row:
            op.execute(f'ALTER TABLE "{TABLE}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{TABLE}" FORCE ROW LEVEL SECURITY')
        policies = {
            item.get("name")
            for item in sa.inspect(bind).get_check_constraints(TABLE)
        }
        # PostgreSQL policy inspection is separate from check-constraint inspection.
        policy_exists = bind.execute(sa.text(
            "SELECT 1 FROM pg_policies WHERE schemaname = current_schema() "
            "AND tablename = :table_name AND policyname = :policy_name"
        ), {"table_name": TABLE, "policy_name": POLICY}).first()
        if not policy_exists:
            predicate = (
                "current_setting('app.company_id', true) IS NULL "
                "OR current_setting('app.company_id', true) = '' "
                "OR company_id::text = current_setting('app.company_id', true)"
            )
            op.execute(
                f'CREATE POLICY "{POLICY}" ON "{TABLE}" '
                f"USING ({predicate}) WITH CHECK ({predicate})"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE):
        return
    if bind.dialect.name == "postgresql":
        exists = bind.execute(sa.text(
            "SELECT 1 FROM pg_policies WHERE schemaname = current_schema() "
            "AND tablename = :table_name AND policyname = :policy_name"
        ), {"table_name": TABLE, "policy_name": POLICY}).first()
        if exists:
            op.execute(f'DROP POLICY "{POLICY}" ON "{TABLE}"')
        op.execute(f'ALTER TABLE "{TABLE}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{TABLE}" DISABLE ROW LEVEL SECURITY')
    for name in (
        "ix_company_biometric_events_device_token_id",
        "ix_company_biometric_events_attendance_module_id",
        "ix_company_biometric_events_company_id",
    ):
        indexes = {item.get("name") for item in sa.inspect(bind).get_indexes(TABLE)}
        if name in indexes:
            op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
