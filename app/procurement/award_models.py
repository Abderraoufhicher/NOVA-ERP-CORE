
"""Award decisions and audit models for NOVA procurement."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def generate_award_id() -> str:
    return str(uuid4())


def award_utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProcurementAwardDecision(Base):
    __tablename__ = "procurement_award_decisions"

    __table_args__ = (
        UniqueConstraint(
            "rfq_id",
            name="uq_procurement_award_decision_rfq",
        ),
        UniqueConstraint("company_id", "id", name="uq_award_decision_company_id"),
        UniqueConstraint(
            "company_id", "id", "rfq_id", "quotation_id", "supplier_id",
            name="uq_award_decision_company_source_chain",
        ),
        ForeignKeyConstraint(
            ["company_id", "rfq_id"],
            ["procurement_rfqs.company_id", "procurement_rfqs.id"],
            name="fk_award_decision_company_rfq",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_award_decision_company_supplier",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_award_decision_company_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "quotation_id"],
            ["procurement_quotations.rfq_id", "procurement_quotations.id"],
            name="fk_award_decision_rfq_quotation",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_award_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    quotation_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_quotations.id"), nullable=False, index=True
    )
    supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_suppliers.id"), nullable=False, index=True
    )
    # Batch 2: project provenance snapshot from RFQ/source request.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="pending_approval", nullable=False, index=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    awarded_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    selection_reason: Mapped[str] = mapped_column(Text, nullable=False)
    decision_notes: Mapped[str | None] = mapped_column(Text)
    decision_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)

    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=award_utc_now, nullable=False
    )
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_comment: Mapped[str | None] = mapped_column(Text)


class ProcurementAwardAudit(Base):
    __tablename__ = "procurement_award_audits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "decision_id"],
            ["procurement_award_decisions.company_id", "procurement_award_decisions.id"],
            name="fk_award_audit_company_decision",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_award_id
    )
    decision_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_award_decisions.id"),
        nullable=False,
        index=True,
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    before_state: Mapped[dict | None] = mapped_column(JSON)
    after_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=award_utc_now,
        nullable=False,
        index=True,
    )


class MembershipPermissionAudit(Base):
    """Immutable history of employee award permission changes."""

    __tablename__ = "membership_permission_audits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_membership_permission_audit_company_membership",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_award_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    membership_id: Mapped[str] = mapped_column(
        ForeignKey("company_memberships.id"), nullable=False, index=True
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    target_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    before_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    after_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=award_utc_now,
        nullable=False,
        index=True,
    )
