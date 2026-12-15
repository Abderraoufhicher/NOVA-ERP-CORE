"""Require bank statement match status and source reference to agree."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212n"
down_revision = "proc20261212m"
branch_labels = None
depends_on = None


CONSTRAINT = "ck_bank_line_match_state_consistent"


def upgrade():
    bind = op.get_bind()
    if CONSTRAINT in {item.get("name") for item in sa.inspect(bind).get_check_constraints("bank_statement_lines")}:
        return
    inconsistent = bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM bank_statement_lines
        WHERE (status = 'matched' AND matched_journal_line_id IS NULL)
           OR (status = 'unmatched' AND matched_journal_line_id IS NOT NULL)
    """)).scalar_one()
    if inconsistent:
        raise RuntimeError(
            f"Cannot enforce bank statement match-state consistency: found {inconsistent} inconsistent row(s). "
            "Repair the reconciliation records before retrying; no rows were changed."
        )
    op.create_check_constraint(
        CONSTRAINT,
        "bank_statement_lines",
        "((status = 'matched' AND matched_journal_line_id IS NOT NULL) "
        "OR (status = 'unmatched' AND matched_journal_line_id IS NULL))",
    )


def downgrade():
    bind = op.get_bind()
    if CONSTRAINT in {item.get("name") for item in sa.inspect(bind).get_check_constraints("bank_statement_lines")}:
        op.drop_constraint(CONSTRAINT, "bank_statement_lines", type_="check")
