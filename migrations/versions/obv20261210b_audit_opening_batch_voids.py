"""Audit controlled voids of opening balance batches."""
from alembic import op
import sqlalchemy as sa

revision = "obv20261210b"
down_revision = "fxv20261210a"
branch_labels = None
depends_on = None

# The original table contains legacy inline foreign keys without names.
# Batch mode needs deterministic names when it reflects/recreates SQLite tables.
BATCH_NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def upgrade():
    with op.batch_alter_table(
        "opening_balance_batches",
        naming_convention=BATCH_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("uq_opening_batch_company_date_currency", type_="unique")
        batch_op.add_column(
            sa.Column(
                "voided_by",
                sa.Integer(),
                sa.ForeignKey("users.id", name="fk_opening_balance_batches_voided_by_users"),
                nullable=True,
            )
        )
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
    with op.batch_alter_table(
        "opening_balance_batches",
        naming_convention=BATCH_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_column("void_reason")
        batch_op.drop_column("voided_at")
        batch_op.drop_column("voided_by")
        batch_op.create_unique_constraint(
            "uq_opening_batch_company_date_currency",
            ["company_id", "opening_date", "currency"],
        )
