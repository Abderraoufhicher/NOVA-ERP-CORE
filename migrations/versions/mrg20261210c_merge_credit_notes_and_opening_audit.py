"""Merge sales credit-note and opening-balance audit migration heads.

Both branches contain independent schema changes and are joined here so
Alembic has one unambiguous head for subsequent application upgrades.
"""
revision = "mrg20261210c"
down_revision = ("arcn20261210b", "obv20261210b")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
