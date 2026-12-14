"""Create application tables absent from the reconciled PostgreSQL schema.

This is a non-destructive forward repair: existing tables and rows are left
untouched; only tables absent from the live schema are created. All model
modules are imported explicitly so SQLAlchemy metadata includes the modules
mounted by the API as well as the historical core models.

Revision ID: nvs20261214a
Revises: aib20261211b
Create Date: 2026-12-14
"""
from alembic import op

from app.db import Base

# Register every model family before using metadata. Keep this import list
# aligned with migrations/env.py and app/main.py.
from app import models as legacy_models  # noqa: F401
from app import platform_admin_models  # noqa: F401
from app import user_preferences as user_preference_models  # noqa: F401
from app.procurement import models as procurement_models  # noqa: F401
from app.procurement import award_models  # noqa: F401
from app.procurement import purchase_orders as purchase_order_models  # noqa: F401
from app.procurement import inventory_models  # noqa: F401
from app.procurement import manual_purchase_orders as manual_purchase_order_models  # noqa: F401
from app.procurement import accounts_models  # noqa: F401
from app.procurement import general_ledger_models  # noqa: F401
from app.procurement import accounting_ai_audit as accounting_ai_audit_models  # noqa: F401
from app.procurement import tax_models  # noqa: F401
from app.procurement import ar_models  # noqa: F401
from app.procurement import bank_models  # noqa: F401
from app.procurement import payroll_models  # noqa: F401
from app.procurement import opening_balance_models  # noqa: F401
from app.procurement import developer_models  # noqa: F401
from app.procurement import infrastructure as infrastructure_models  # noqa: F401
from app.procurement import developer_extensions  # noqa: F401
from app.procurement import hr_workflow  # noqa: F401
from app.procurement import materials as material_catalog_models  # noqa: F401
from app.procurement import copilot_models  # noqa: F401

revision = "nvs20261214a"
down_revision = "aib20261211b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create only missing mapped tables; never rewrite existing data."""
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    """Intentionally retain created tables to avoid destructive data loss."""
    # This reconciliation may be applied to a database with live records.
    # Removing its tables on downgrade would destroy data, so it is irreversible.
    pass
