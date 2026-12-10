"""Audit controlled voids of opening balance batches."""
from alembic import op
import sqlalchemy as sa

revision = "obv20261210b"
down_revision = "fxv20261210a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        batch_op.drop_constraint("uq_opening_batch_company_date_currency", type_="unique")
        batch_op.add_column(sa.Column("voided_by", sa.Integer(), sa.ForeignKey("users.id", name="fk_opening_balance_batches_voided_by_users"), nullable=True))
        batch_op.add_column(sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("void_reason", sa.Text(), nullable=True))
    op.create_index(
        "uq_opening_batch_company_date_currency_active",
        "opening_balance_batches",
        ["company_id", "opening_date", "currency"],
        unique=True,
        postgresql_where=sa.text("status <> 'void'"),
        sqlite_where=sa.text("status <> 'void'"),
    )


def downgrade():
    bind = op.get_bind()
    duplicate = bind.execute(sa.text(
        "SELECT company_id, opening_date, currency FROM opening_balance_batches "
        "GROUP BY company_id, opening_date, currency HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError("Cannot restore the unconditional opening-batch unique constraint while voided replacement batches share a date and currency.")
    op.drop_index("uq_opening_batch_company_date_currency_active", table_name="opening_balance_batches")
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        batch_op.drop_column("void_reason")
        batch_op.drop_column("voided_at")
        batch_op.drop_column("voided_by")
        batch_op.create_unique_constraint(
            "uq_opening_batch_company_date_currency",
            ["company_id", "opening_date", "currency"],
        )
