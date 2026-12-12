"""Create durable idempotent events from the NOVA procurement agents."""

from alembic import op
import sqlalchemy as sa

revision = "e7f3a2c9d410"
down_revision = "d7e9a1c4b630"
branch_labels = None
depends_on = None


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_agent_instruction_profiles():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "agent_instruction_profiles" not in existing:
        op.create_table(
            "agent_instruction_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("agent_key", sa.String(60), nullable=False),
            sa.Column("instructions", sa.Text(), nullable=False),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "agent_key", name="uq_agent_instruction_company_key"),
        )
        op.create_index("ix_agent_instruction_profiles_company_id", "agent_instruction_profiles", ["company_id"])


def upgrade() -> None:
    _recovery_create_agent_instruction_profiles()
    op.create_table(
        "agent_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "company_id",
            sa.String(length=36),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_key", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("request_id", sa.String(length=100), nullable=False),
        sa.Column("rfq_id", sa.String(length=36), nullable=True),
        sa.Column("source_agent", sa.String(length=60), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "company_id", "event_key", name="uq_agent_event_company_key"
        ),
    )
    op.create_index("ix_agent_events_company_id", "agent_events", ["company_id"])
    op.create_index("ix_agent_events_event_type", "agent_events", ["event_type"])
    op.create_index("ix_agent_events_request_id", "agent_events", ["request_id"])
    op.create_index("ix_agent_events_rfq_id", "agent_events", ["rfq_id"])
    op.create_index("ix_agent_events_created_at", "agent_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_agent_events_created_at", table_name="agent_events")
    op.drop_index("ix_agent_events_rfq_id", table_name="agent_events")
    op.drop_index("ix_agent_events_request_id", table_name="agent_events")
    op.drop_index("ix_agent_events_event_type", table_name="agent_events")
    op.drop_index("ix_agent_events_company_id", table_name="agent_events")
    op.drop_table("agent_events")
