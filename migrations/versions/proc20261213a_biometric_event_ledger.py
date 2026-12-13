"""Add a durable idempotency ledger for biometric attendance events."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261213a"
down_revision = "proc20261212v"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "company_biometric_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attendance_module_id", sa.String(length=36),
                  sa.ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_token_id", sa.String(length=36),
                  sa.ForeignKey("company_biometric_device_tokens.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.String(length=160), nullable=False),
        sa.Column("employee_code", sa.String(length=40), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attendance_record_id", sa.String(length=36),
                  sa.ForeignKey("company_custom_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "company_id", "device_token_id", "event_id",
            name="uq_biometric_event_company_device_event",
        ),
    )
    op.create_index("ix_company_biometric_events_company_id", "company_biometric_events", ["company_id"])
    op.create_index("ix_company_biometric_events_attendance_module_id", "company_biometric_events", ["attendance_module_id"])
    op.create_index("ix_company_biometric_events_device_token_id", "company_biometric_events", ["device_token_id"])


def downgrade():
    op.drop_index("ix_company_biometric_events_device_token_id", table_name="company_biometric_events")
    op.drop_index("ix_company_biometric_events_attendance_module_id", table_name="company_biometric_events")
    op.drop_index("ix_company_biometric_events_company_id", table_name="company_biometric_events")
    op.drop_table("company_biometric_events")
