"""Enforce unique company system-account mappings and normal-side consistency."""
from alembic import op
import sqlalchemy as sa

revision = "gl20261206b"
down_revision = "gl20261206a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "ledger_accounts" not in inspector.get_table_names():
        return

    duplicate = bind.execute(sa.text("""
        SELECT company_id, system_key
        FROM ledger_accounts
        WHERE system_key IS NOT NULL
        GROUP BY company_id, system_key
        HAVING count(*) > 1
        LIMIT 1
    """)).first()
    if duplicate:
        raise RuntimeError(
            "Duplicate company ledger system_key values exist; reconcile them before applying this migration."
        )

    uniques = inspector.get_unique_constraints("ledger_accounts")
    has_system_key_unique = any(
        tuple(item.get("column_names") or ()) == ("company_id", "system_key")
        for item in uniques
    )

    checks = {item.get("name") for item in inspector.get_check_constraints("ledger_accounts")}
    if "ck_ledger_account_normal_side" not in checks:
        invalid = bind.execute(sa.text("""
            SELECT id FROM ledger_accounts
            WHERE NOT (
                (account_type IN ('asset','expense') AND normal_balance='debit')
                OR
                (account_type IN ('liability','equity','revenue') AND normal_balance='credit')
            )
            LIMIT 1
        """)).first()
        if invalid:
            raise RuntimeError(
                "Ledger accounts with an invalid normal balance exist; correct them before applying this migration."
            )
    needs_normal_side_check = "ck_ledger_account_normal_side" not in checks
    if not has_system_key_unique or needs_normal_side_check:
        with op.batch_alter_table("ledger_accounts") as batch_op:
            if not has_system_key_unique:
                batch_op.create_unique_constraint(
                    "uq_ledger_account_company_system_key",
                    ["company_id", "system_key"],
                )
            if needs_normal_side_check:
                batch_op.create_check_constraint(
                    "ck_ledger_account_normal_side",
                    "((account_type IN ('asset','expense') AND normal_balance='debit') OR "
                    "(account_type IN ('liability','equity','revenue') AND normal_balance='credit'))",
                )


def downgrade():
    bind = op.get_bind()
    if "ledger_accounts" not in sa.inspect(bind).get_table_names():
        return
    inspector = sa.inspect(bind)
    checks = {item.get("name") for item in inspector.get_check_constraints("ledger_accounts")}
    uniques = inspector.get_unique_constraints("ledger_accounts")
    has_system_key_unique = any(
        tuple(item.get("column_names") or ()) == ("company_id", "system_key")
        for item in uniques
    )
    if "ck_ledger_account_normal_side" in checks or has_system_key_unique:
        with op.batch_alter_table("ledger_accounts") as batch_op:
            if "ck_ledger_account_normal_side" in checks:
                batch_op.drop_constraint("ck_ledger_account_normal_side", type_="check")
            if has_system_key_unique:
                batch_op.drop_constraint("uq_ledger_account_company_system_key", type_="unique")
