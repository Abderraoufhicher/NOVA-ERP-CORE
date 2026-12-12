
"""Add audit history for employee award permissions."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d91e6a2b4f80"
down_revision: Union[str, Sequence[str], None] = "c8d4f21a9b70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLE_NAME = "membership_permission_audits"

INDEXES = {
    "ix_membership_permission_audits_company_id": ["company_id"],
    "ix_membership_permission_audits_membership_id": ["membership_id"],
    "ix_membership_permission_audits_created_at": ["created_at"],
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    tables = set(inspector.get_table_names())

    if TABLE_NAME not in tables:
        op.create_table(
            TABLE_NAME,
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("membership_id", sa.String(length=36), nullable=False),
            sa.Column("actor_id", sa.Integer(), nullable=False),
            sa.Column("target_user_id", sa.Integer(), nullable=False),
            sa.Column("action", sa.String(length=40), nullable=False),
            sa.Column("before_state", sa.JSON(), nullable=False),
            sa.Column("after_state", sa.JSON(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["company_id"],
                ["companies.id"],
            ),
            sa.ForeignKeyConstraint(
                ["membership_id"],
                ["company_memberships.id"],
            ),
            sa.ForeignKeyConstraint(
                ["actor_id"],
                ["users.id"],
            ),
            sa.ForeignKeyConstraint(
                ["target_user_id"],
                ["users.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
        )

    # Refresh the inspector after possible table creation.
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if TABLE_NAME not in tables:
        raise RuntimeError(
            "Migration stopped: audit table could not be created."
        )

    existing_indexes = {
        index["name"]
        for index in inspector.get_indexes(TABLE_NAME)
    }

    for index_name, columns in INDEXES.items():
        if index_name not in existing_indexes:
            op.create_index(
                index_name,
                TABLE_NAME,
                columns,
                unique=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if TABLE_NAME not in inspector.get_table_names():
        return

    existing_indexes = {
        index["name"]
        for index in inspector.get_indexes(TABLE_NAME)
    }

    for index_name in INDEXES:
        if index_name in existing_indexes:
            op.drop_index(
                index_name,
                table_name=TABLE_NAME,
            )

    op.drop_table(TABLE_NAME)
