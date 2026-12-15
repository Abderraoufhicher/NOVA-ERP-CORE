"""Company-isolated NOVA Developer request and approval records.

This first layer records owner instructions and approval/audit state. It deliberately
does not execute generated code; code changes require a later isolated sandbox runner.
"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CompanyDevelopmentRequest(Base):
    __tablename__ = "company_development_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="ar")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="submitted", index=True)
    proposed_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    implementation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    test_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)


class CompanyDevelopmentAudit(Base):
    __tablename__ = "company_development_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class CompanyDeveloperWorkspace(Base):
    """Company-isolated declarative execution workspace; never stores executable source."""
    __tablename__ = "company_developer_workspaces"
    __table_args__ = (
        UniqueConstraint("company_id", "request_id", name="uq_developer_workspace_company_request"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("company_development_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ready", index=True)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    snapshot: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    snapshot_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    preview: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    test_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
