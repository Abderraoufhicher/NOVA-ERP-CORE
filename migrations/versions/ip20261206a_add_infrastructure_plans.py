"""Create infrastructure plan tables before execution records.

Track which tables this revision creates so downgrade never deletes tables
that existed before the migration (for example, from SQLAlchemy create_all).
"""

from alembic import op
import sqlalchemy as sa

revision = "ip20261206a"
down_revision = "if20261206a"
branch_labels = None
depends_on = None

MARKER = "_nova_ip20261206a_created_objects"


def _marker_table():
    return sa.Table(
        MARKER, sa.MetaData(),
        sa.Column("object_name", sa.String(length=100), primary_key=True),
    )


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    if MARKER not in existing:
        op.create_table(
            MARKER,
            sa.Column("object_name", sa.String(length=100), primary_key=True),
        )
    marker = _marker_table()

    if "company_infrastructure_plans" not in existing:
        op.create_table(
            "company_infrastructure_plans",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("environment_name", sa.String(length=80), nullable=False),
            sa.Column("provider_key", sa.String(length=60), nullable=False),
            sa.Column("region", sa.String(length=100), nullable=True),
            sa.Column("plan_digest", sa.String(length=64), nullable=False),
            sa.Column("plan_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_infrastructure_plans_company_id", "company_infrastructure_plans", ["company_id"])
        op.create_index("ix_company_infrastructure_plans_plan_digest", "company_infrastructure_plans", ["plan_digest"])
        op.create_index("ix_company_infrastructure_plans_status", "company_infrastructure_plans", ["status"])
        bind.execute(marker.insert().values(object_name="company_infrastructure_plans"))

    if "company_infrastructure_plan_audits" not in existing:
        op.create_table(
            "company_infrastructure_plan_audits",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("company_infrastructure_plans.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("action", sa.String(length=32), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_infrastructure_plan_audits_company_id", "company_infrastructure_plan_audits", ["company_id"])
        op.create_index("ix_company_infrastructure_plan_audits_plan_id", "company_infrastructure_plan_audits", ["plan_id"])
        bind.execute(marker.insert().values(object_name="company_infrastructure_plan_audits"))


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if MARKER not in tables:
        # This revision is an ancestor of already-upgraded databases. If it
        # was never executed there, preserve any pre-existing create_all tables.
        return
    marker = _marker_table()
    created = {
        row[0] for row in bind.execute(sa.select(marker.c.object_name)).fetchall()
    }
    if "company_infrastructure_plan_audits" in created:
        op.drop_index("ix_company_infrastructure_plan_audits_plan_id", table_name="company_infrastructure_plan_audits")
        op.drop_index("ix_company_infrastructure_plan_audits_company_id", table_name="company_infrastructure_plan_audits")
        op.drop_table("company_infrastructure_plan_audits")
    if "company_infrastructure_plans" in created:
        op.drop_index("ix_company_infrastructure_plans_status", table_name="company_infrastructure_plans")
        op.drop_index("ix_company_infrastructure_plans_plan_digest", table_name="company_infrastructure_plans")
        op.drop_index("ix_company_infrastructure_plans_company_id", table_name="company_infrastructure_plans")
        op.drop_table("company_infrastructure_plans")
    op.drop_table(MARKER)
