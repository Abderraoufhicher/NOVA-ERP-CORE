"""Add adjustment and void actor audit fields to tax returns."""
from alembic import op
import sqlalchemy as sa

revision = "trb20261207b"
down_revision = "tr20261207a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("company_tax_returns") as batch:
        batch.add_column(sa.Column("adjusted_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("adjusted_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("voided_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key("fk_tax_return_adjusted_by_user", "users", ["adjusted_by"], ["id"])
        batch.create_foreign_key("fk_tax_return_voided_by_user", "users", ["voided_by"], ["id"])


def downgrade():
    with op.batch_alter_table("company_tax_returns") as batch:
        batch.drop_constraint("fk_tax_return_voided_by_user", type_="foreignkey")
        batch.drop_constraint("fk_tax_return_adjusted_by_user", type_="foreignkey")
        batch.drop_column("voided_at")
        batch.drop_column("voided_by")
        batch.drop_column("adjusted_at")
        batch.drop_column("adjusted_by")
