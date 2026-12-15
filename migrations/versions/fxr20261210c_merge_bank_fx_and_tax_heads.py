"""Merge the bank FX revaluation and tax-return migration heads.

This is a graph-only Alembic merge. Both parent branches have already applied
their own schema changes; no database objects are created or modified here.
"""
revision = "fxr20261210c"
down_revision = ("fxr20261209b", "trb20261207b")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
