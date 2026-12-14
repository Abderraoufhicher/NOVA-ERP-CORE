"""Merge unified NOVA schema and security remediation migration heads.

Revision ID: mrg20261214a
Revises: auth20261214b, proc20261212v
"""
revision = "mrg20261214a"
down_revision = ("auth20261214b", "proc20261212v")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
