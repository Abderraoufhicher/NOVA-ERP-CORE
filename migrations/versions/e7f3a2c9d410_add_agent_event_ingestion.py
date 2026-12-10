"""Create durable idempotent events from the NOVA procurement agents."""

from alembic import op
import sqlalchemy as sa

revision = "e7f3a2c9d410"
down_revision = "d7e9a1c4b630"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
