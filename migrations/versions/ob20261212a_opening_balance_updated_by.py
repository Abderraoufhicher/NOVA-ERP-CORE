"""Track last editor of opening-balance drafts for maker-checker.

Adds nullable updated_by / updated_at to opening_balance_batches.
Existing rows keep NULL, meaning the maker set is the creator only,
which is correct for batches created before editor tracking.
"""

from alembic import op
import sqlalchemy as sa


revision = "ob20261212a"
down_revision = "iso20261212a"
branch_labels = None
depends_on = None

TABLE = "opening_balance_batches"


def _columns(bind):
    if TABLE not in set(sa.inspect(bind).get_table_names()):
        return set()
    return {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade():
    bind = op.get_bind()
    columns = _columns(bind)
    if not columns:
        raise RuntimeError(
            "Opening balance editor migration stopped; missing table: " + TABLE
        )
    if "updated_by" not in columns:
        op.add_column(
            TABLE,
            sa.Column(
                "updated_by",
                sa.Integer(),
                sa.ForeignKey("users.id"),
                nullable=True,
            ),
        )
    if "updated_at" not in columns:
        op.add_column(
            TABLE,
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    columns = _columns(bind)
    if "updated_at" in columns:
        op.drop_column(TABLE, "updated_at")
    if "updated_by" in columns:
        op.drop_column(TABLE, "updated_by")
