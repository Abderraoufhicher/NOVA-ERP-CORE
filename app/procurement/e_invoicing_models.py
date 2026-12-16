"""Company-scoped electronic-invoicing configuration and append-only audit events.

The existing AP and AR subledgers remain the accounting source of truth.
This module stores the optional electronic channel configuration only.
"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CompanyEInvoicingSettings(Base):
    __tablename__ = "company_e_invoicing_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_company_e_invoicing_settings_company"),
        CheckConstraint("length(country_code) = 2", name="ck_einv_settings_country_code"),
        CheckConstraint(
            "environment IN ('sandbox', 'production')",
            name="ck_einv_settings_environment",
        ),
        CheckConstraint(
            "standard_code IS NULL OR length(standard_code) <= 40",
            name="ck_einv_settings_standard_code",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    e_invoicing_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, default="AE", server_default="AE")
    standard_code: Mapped[str | None] = mapped_column(String(40))
    provider_code: Mapped[str | None] = mapped_column(String(80))
    provider_change_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    environment: Mapped[str] = mapped_column(
        String(16), nullable=False, default="sandbox", server_default="sandbox"
    )
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    enabled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class CompanyEInvoicingAuditEvent(Base):
    __tablename__ = "company_e_invoicing_audit_events"
    __table_args__ = (
        Index("ix_einv_audit_company_created", "company_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    old_value_json: Mapped[str | None] = mapped_column(Text)
    new_value_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
