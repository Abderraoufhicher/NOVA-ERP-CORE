"""Persist supplier legal, tax, banking-reference and certification profile fields.

Revision ID: sup20261215a
Revises: chq20261214a
"""
from alembic import op
import sqlalchemy as sa

revision = "sup20261215a"
down_revision = "chq20261214a"
branch_labels = None
depends_on = None

COLUMNS = (
    ("legal_name", sa.String(length=250), True, None),
    ("tax_registration_number", sa.String(length=100), True, None),
    ("default_currency", sa.String(length=3), True, None),
    ("payment_terms_days", sa.Integer(), True, None),
    ("bank_name", sa.String(length=150), True, None),
    ("bank_account_holder", sa.String(length=200), True, None),
    ("bank_iban_last4", sa.String(length=4), True, None),
    ("bank_swift_bic", sa.String(length=11), True, None),
    ("bank_verification_status", sa.String(length=20), False, "unverified"),
    ("certification_reference", sa.String(length=150), True, None),
    ("certification_expiry_date", sa.DateTime(timezone=True), True, None),
)


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        raise RuntimeError("Supplier profile migration stopped: procurement_suppliers table is missing.")
    existing = {column["name"] for column in sa.inspect(bind).get_columns("procurement_suppliers")}
    for name, column_type, nullable, default in COLUMNS:
        if name in existing:
            continue
        kwargs = {"nullable": nullable}
        if default is not None:
            kwargs["server_default"] = sa.text("'unverified'")
        op.add_column("procurement_suppliers", sa.Column(name, column_type, **kwargs))


def downgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("procurement_suppliers"):
        return
    existing = {column["name"] for column in sa.inspect(bind).get_columns("procurement_suppliers")}
    for name, *_ in reversed(COLUMNS):
        if name in existing:
            op.drop_column("procurement_suppliers", name)
