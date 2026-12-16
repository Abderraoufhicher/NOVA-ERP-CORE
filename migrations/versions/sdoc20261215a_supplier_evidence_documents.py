"""Add company-scoped supplier evidence and certificate documents.

Revision ID: sdoc20261215a
Revises: bmk20261215a
"""
from alembic import op
import sqlalchemy as sa

revision = "sdoc20261215a"
down_revision = "bmk20261215a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "procurement_supplier_documents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("supplier_id", sa.String(length=36), nullable=False),
        sa.Column("document_type", sa.String(length=30), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("file_data", sa.LargeBinary(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("deactivated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("company_id", "id", name="uq_proc_supplier_document_company_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_proc_supplier_document_company_supplier",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "file_size > 0 AND file_size <= 10485760",
            name="ck_proc_supplier_document_file_size",
        ),
        sa.CheckConstraint(
            "document_type IN ('bank_evidence','certificate','tax_document','trade_license','quality_certificate','other')",
            name="ck_proc_supplier_document_type",
        ),
    )
    op.create_index(
        "ix_proc_supplier_document_company_supplier",
        "procurement_supplier_documents",
        ["company_id", "supplier_id"],
    )
    op.create_index(
        "ix_procurement_supplier_documents_supplier_id",
        "procurement_supplier_documents",
        ["supplier_id"],
    )
    op.create_index(
        "ix_procurement_supplier_documents_company_id",
        "procurement_supplier_documents",
        ["company_id"],
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE procurement_supplier_documents ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE procurement_supplier_documents FORCE ROW LEVEL SECURITY")
        op.execute("""
            CREATE POLICY procurement_supplier_documents_tenant_isolation
            ON procurement_supplier_documents
            USING (company_id = NULLIF(current_setting('app.company_id', true), ''))
            WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), ''))
        """)


def downgrade():
    op.drop_index("ix_procurement_supplier_documents_supplier_id", table_name="procurement_supplier_documents")
    op.drop_index("ix_procurement_supplier_documents_company_id", table_name="procurement_supplier_documents")
    op.drop_index("ix_proc_supplier_document_company_supplier", table_name="procurement_supplier_documents")
    op.drop_table("procurement_supplier_documents")
