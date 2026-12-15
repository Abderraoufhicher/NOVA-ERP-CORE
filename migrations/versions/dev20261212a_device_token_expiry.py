"""Expiry columns for biometric device tokens and infrastructure connectors.

Adds nullable expires_at to company_biometric_device_tokens and
company_infrastructure_connectors. No backfill required: application
code treats NULL as created_at + TTL (180 / 365 days), so legacy
tokens age out instead of living forever. This migration must land
with or before the code deploy that reads the new columns.
"""

from alembic import op
import sqlalchemy as sa


revision = "dev20261212a"
down_revision = "rls20261212a"
branch_labels = None
depends_on = None

TABLES = ("company_biometric_device_tokens", "company_infrastructure_connectors")


def _columns(bind, table):
    if table not in set(sa.inspect(bind).get_table_names()):
        return set()
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    for table in TABLES:
        columns = _columns(bind, table)
        if not columns:
            raise RuntimeError(
                "Device token expiry migration stopped; missing table: " + table
            )
        if "expires_at" not in columns:
            op.add_column(
                table,
                sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if "expires_at" in _columns(bind, table):
            op.drop_column(table, "expires_at")
