"""Add company-isolated Copilot knowledge and chat history."""
from alembic import op
import sqlalchemy as sa

revision = "cp20261205a"
down_revision = "nd20261205a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_copilot_knowledge",
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("schema_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("catalog", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "company_copilot_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_copilot_messages_company_id", "company_copilot_messages", ["company_id"])
    op.create_index("ix_copilot_company_user_conversation", "company_copilot_messages", ["company_id", "user_id", "conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_copilot_company_user_conversation", table_name="company_copilot_messages")
    op.drop_index("ix_company_copilot_messages_company_id", table_name="company_copilot_messages")
    op.drop_table("company_copilot_messages")
    op.drop_table("company_copilot_knowledge")
