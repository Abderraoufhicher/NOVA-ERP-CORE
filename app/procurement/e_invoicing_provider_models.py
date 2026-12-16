"""Shared directory of jurisdiction-scoped electronic-invoicing ASPs."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class EInvoicingProvider(Base):
    __tablename__ = "e_invoicing_providers"
    __table_args__ = (
        UniqueConstraint("provider_code", name="uq_einv_provider_code"),
        CheckConstraint("length(country_code) = 2", name="ck_einv_provider_country"),
        CheckConstraint(
            "accreditation_status IN ('pending_verification', 'accredited', 'suspended', 'withdrawn')",
            name="ck_einv_provider_accreditation_status",
        ),
        Index("ix_einv_provider_country_active", "country_code", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    provider_code: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    accreditation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_verification")
    accreditation_number: Mapped[str | None] = mapped_column(String(120))
    website_url: Mapped[str | None] = mapped_column(String(1000))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(120))
    official_source_url: Mapped[str | None] = mapped_column(String(1000))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    supported_standards_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    capabilities_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
