"""Audit controlled voids of prepared bank FX revaluations."""
from alembic import op
import sqlalchemy as sa

revision = "fxv20261210a"
down_revision = "ob20261210a"
branch_labels = None
depends_on = None


def upgrade():
    # Batch mode uses SQLite's copy-and-move strategy for adding the FK
    # constraint, while remaining compatible with PostgreSQL deployments.
    with op.batch_alter_table("bank_fx_revaluations") as batch_op:
        batch_op.add_column(
            sa.Column(
                "voided_by",
                sa.Integer(),
                sa.ForeignKey("users.id", name="fk_bank_fx_revaluations_voided_by_users"),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("void_reason", sa.String(500), nullable=True)
        )


def downgrade():
    with op.batch_alter_table("bank_fx_revaluations") as batch_op:
        batch_op.drop_column("void_reason")
        batch_op.drop_column("voided_at")
        batch_op.drop_column("voided_by")
