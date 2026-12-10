"""Support separate foreign-currency opening balance batches.

Existing batches remain in the company base currency at an exchange rate of 1.
"""
from alembic import op
import sqlalchemy as sa

revision = "ob20261210a"
down_revision = "fxr20261210c"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        batch_op.drop_constraint("uq_opening_batch_company_date", type_="unique")
        batch_op.add_column(
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1")
        )
        batch_op.create_unique_constraint(
            "uq_opening_batch_company_date_currency",
            ["company_id", "opening_date", "currency"],
        )


def downgrade():
    bind = op.get_bind()
    foreign_batches = bind.execute(sa.text(
        "SELECT count(*) FROM opening_balance_batches b "
        "JOIN companies c ON c.id = b.company_id "
        "WHERE b.currency <> c.currency OR b.exchange_rate <> 1"
    )).scalar_one()
    if foreign_batches:
        raise RuntimeError(
            "Cannot downgrade while foreign-currency opening batches exist; "
            "their translated base-currency values must be preserved."
        )
    duplicate = bind.execute(sa.text(
        "SELECT company_id, opening_date FROM opening_balance_batches "
        "GROUP BY company_id, opening_date HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError(
            "Cannot downgrade while multiple currency opening batches share a company/date."
        )
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        batch_op.drop_constraint("uq_opening_batch_company_date_currency", type_="unique")
        batch_op.drop_column("exchange_rate")
        batch_op.create_unique_constraint(
            "uq_opening_batch_company_date",
            ["company_id", "opening_date"],
        )
