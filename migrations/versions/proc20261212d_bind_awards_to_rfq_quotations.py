"""Ensure an award decision selects a quotation from its own RFQ."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212d"
down_revision = "proc20261212c"
branch_labels = None
depends_on = None


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {"procurement_award_decisions", "procurement_quotations"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Award quotation integrity migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    invalid = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_award_decisions d
            LEFT JOIN procurement_quotations q
              ON q.id = d.quotation_id
            WHERE q.id IS NULL OR q.rfq_id <> d.rfq_id
        """)).scalar_one() or 0
    )
    if invalid:
        raise RuntimeError(
            "Award quotation integrity migration blocked: "
            f"{invalid} award decision(s) reference a quotation from another RFQ "
            "or a missing quotation. Review these decisions before retrying."
        )

    if not _has_fk(
        bind,
        "procurement_award_decisions",
        "fk_award_decision_rfq_quotation",
    ):
        op.create_foreign_key(
            "fk_award_decision_rfq_quotation",
            "procurement_award_decisions",
            "procurement_quotations",
            ["rfq_id", "quotation_id"],
            ["rfq_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    if "procurement_award_decisions" not in sa.inspect(bind).get_table_names():
        return
    if _has_fk(
        bind,
        "procurement_award_decisions",
        "fk_award_decision_rfq_quotation",
    ):
        op.drop_constraint(
            "fk_award_decision_rfq_quotation",
            "procurement_award_decisions",
            type_="foreignkey",
        )
