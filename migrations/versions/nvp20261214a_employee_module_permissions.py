"""Merge current migration heads and add employee module and owner permissions."""
from alembic import op
import sqlalchemy as sa

revision = "nvp20261214a"
down_revision = ("nvs20261214c", "proc20261213a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    membership_columns = {column["name"] for column in inspector.get_columns("company_memberships")}
    if "visible_modules" not in membership_columns:
        op.add_column("company_memberships", sa.Column("visible_modules", sa.JSON(), nullable=True))
    if "editable_modules" not in membership_columns:
        op.add_column("company_memberships", sa.Column("editable_modules", sa.JSON(), nullable=True))
    if "can_manage_member_modules" not in membership_columns:
        op.add_column("company_memberships", sa.Column("can_manage_member_modules", sa.Boolean(), nullable=False, server_default=sa.false()))

    company_columns = {column["name"] for column in inspector.get_columns("companies")}
    if "owner_user_id" not in company_columns:
        op.add_column(
            "companies",
            sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        )

    # Existing installations predate an explicit owner pointer. The oldest
    # company_admin membership is the original creator; new registrations set
    # owner_user_id directly at creation time.
    op.execute(sa.text("""
        UPDATE companies
        SET owner_user_id = (
            SELECT cm.user_id
            FROM company_memberships AS cm
            WHERE cm.company_id = companies.id
              AND cm.role = 'company_admin'
            ORDER BY cm.created_at ASC, cm.id ASC
            LIMIT 1
        )
        WHERE owner_user_id IS NULL
    """))

    # A company has one primary administrator. Older secondary company_admin
    # records become limited admins and must receive explicit delegation.
    op.execute(sa.text("""
        UPDATE company_memberships
        SET role = 'company_admin_limited',
            can_manage_member_modules = FALSE,
            visible_modules = '[]',
            editable_modules = '[]'
        WHERE role = 'company_admin'
          AND EXISTS (
              SELECT 1 FROM companies c
              WHERE c.id = company_memberships.company_id
                AND c.owner_user_id IS NOT NULL
                AND c.owner_user_id <> company_memberships.user_id
          )
    """))

    company_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("companies")}
    if "ix_companies_owner_user_id" not in company_indexes:
        op.create_index("ix_companies_owner_user_id", "companies", ["owner_user_id"])

    membership_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("company_memberships")}
    if bind.dialect.name in {"postgresql", "sqlite"} and "uq_company_memberships_primary_admin" not in membership_indexes:
        op.create_index(
            "uq_company_memberships_primary_admin",
            "company_memberships",
            ["company_id"],
            unique=True,
            postgresql_where=sa.text("role = 'company_admin'"),
            sqlite_where=sa.text("role = 'company_admin'"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    membership_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("company_memberships")}
    if "uq_company_memberships_primary_admin" in membership_indexes:
        op.drop_index("uq_company_memberships_primary_admin", table_name="company_memberships")

    company_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("companies")}
    if "ix_companies_owner_user_id" in company_indexes:
        op.drop_index("ix_companies_owner_user_id", table_name="companies")

    company_columns = {column["name"] for column in sa.inspect(bind).get_columns("companies")}
    if "owner_user_id" in company_columns:
        op.drop_column("companies", "owner_user_id")

    membership_columns = {column["name"] for column in sa.inspect(bind).get_columns("company_memberships")}
    for name in ("can_manage_member_modules", "editable_modules", "visible_modules"):
        if name in membership_columns:
            op.drop_column("company_memberships", name)
