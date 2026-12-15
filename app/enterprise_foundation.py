"""Enterprise foundation: generic audit trail + notifications.

Batch 1 of the enterprise expansion. Before this module, auditing was
per-module (award audits, PO audits, tax audit events, membership
permission audits, ...) and the only notifications were HR leave
notifications (``company_hr_notifications``, membership-addressed and
leave-specific). Those keep working unchanged; new modules record
into the generic tables here, and existing modules adopt
:func:`log_audit` / :func:`notify` incrementally in later batches.

Both helpers add to the caller's session and flush, but never commit:
the audit/notification row must succeed or fail together with the
business change it describes, in the caller's transaction.

Tenant isolation: every row carries ``company_id``; notifications are
additionally bound to the recipient's membership in that company by a
composite FK, and the migration installs the fail-closed
``tenant_isolation`` RLS policy (ENABLE + FORCE) on both tables.
Endpoints scope by the path company and, for notifications, by the
caller's own user id -- another user's notification is a 404, never
visible or mutable.
"""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.permissions import require_module_access
from app.procurement.models import CompanyMembership
from app.procurement.router import require_membership
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}",
    tags=["Enterprise Foundation"],
)

#: Only these roles may read the generic audit trail. Deliberately
#: narrower than the matrix "audit: read" row (GM/board also have it
#: there for future reporting views): the raw trail, with before/after
#: payloads, is admin/auditor only.
AUDIT_READ_ROLES = ("company_admin", "internal_auditor")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid4())


class AuditEvent(Base):
    """Append-only generic audit record for one company."""

    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_audit_event_company_id"),
        Index("ix_audit_events_company_created", "company_id", "created_at"),
        Index(
            "ix_audit_events_company_record",
            "company_id", "record_type", "record_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Role snapshot at action time: the actor's role may change later,
    # the audit record must show what they acted as.
    actor_role: Mapped[str | None] = mapped_column(String(40))
    module: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    record_type: Mapped[str | None] = mapped_column(String(80))
    record_id: Mapped[str | None] = mapped_column(String(64))
    before_state: Mapped[dict | None] = mapped_column(JSON)
    after_state: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class Notification(Base):
    """One in-app notification addressed to a company member."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_notification_company_id"),
        # Idempotency: one notification per (company, recipient,
        # dedupe_key). Scoped, not global, so two companies (or two
        # recipients) may reuse the same key without colliding or
        # leaking each other's existence. NULL keys never dedupe.
        UniqueConstraint(
            "company_id", "user_id", "dedupe_key",
            name="uq_notification_company_user_dedupe",
        ),
        # The recipient must be a member of this company; a
        # notification can never be addressed across tenants.
        ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_notification_company_recipient",
        ),
        Index(
            "ix_notifications_company_user_read",
            "company_id", "user_id", "is_read",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(500))
    entity_type: Mapped[str | None] = mapped_column(String(80))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    is_read: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


def log_audit(
    db: Session,
    *,
    company_id: str,
    module: str,
    action: str,
    actor_user_id: int | None = None,
    actor_role: str | None = None,
    record_type: str | None = None,
    record_id: str | None = None,
    before_state: dict | None = None,
    after_state: dict | None = None,
    reason: str | None = None,
) -> AuditEvent:
    """Append an audit event in the caller's transaction (no commit)."""
    event = AuditEvent(
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        module=module,
        action=action,
        record_type=record_type,
        record_id=str(record_id) if record_id is not None else None,
        before_state=before_state,
        after_state=after_state,
        reason=reason,
    )
    db.add(event)
    db.flush()
    return event


def notify(
    db: Session,
    *,
    company_id: str,
    user_id: int,
    type: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_key: str | None = None,
) -> Notification:
    """Create a notification idempotently (no commit).

    With a ``dedupe_key``, a repeat call for the same company and
    recipient returns the existing row instead of creating a second
    one -- including under a concurrent insert, via a savepoint.
    The recipient must hold a membership row in the company
    (checked here and by composite FK); addressing a non-member
    raises ValueError instead of creating a cross-tenant row.
    """
    is_member = db.scalar(
        select(CompanyMembership.id).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == user_id,
        )
    )
    if is_member is None:
        raise ValueError(
            "Notification recipient is not a member of the company"
        )
    if dedupe_key is not None:
        existing = db.scalar(
            select(Notification).where(
                Notification.company_id == company_id,
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
            )
        )
        if existing is not None:
            return existing
    row = Notification(
        company_id=company_id,
        user_id=user_id,
        type=type,
        title=title,
        body=body,
        link=link,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        dedupe_key=dedupe_key,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        if dedupe_key is None:
            raise
        existing = db.scalar(
            select(Notification).where(
                Notification.company_id == company_id,
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
            )
        )
        if existing is None:
            raise
        return existing
    return row


def notify_roles(
    db: Session,
    *,
    company_id: str,
    roles,
    type: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_key: str | None = None,
    exclude_user_id: int | None = None,
) -> list[Notification]:
    """Notify every active member holding one of ``roles`` (no commit).

    Used for approval queues: the dedupe key makes repeat submits /
    retries idempotent per recipient.
    """
    user_ids = db.scalars(
        select(CompanyMembership.user_id).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.role.in_(tuple(roles)),
            CompanyMembership.is_active.is_(True),
        )
    ).all()
    created = []
    for user_id in dict.fromkeys(user_ids):
        if exclude_user_id is not None and user_id == exclude_user_id:
            continue
        created.append(notify(
            db, company_id=company_id, user_id=user_id, type=type,
            title=title, body=body, link=link, entity_type=entity_type,
            entity_id=entity_id, dedupe_key=dedupe_key))
    return created


def notify_user(
    db: Session,
    *,
    company_id: str,
    user_id: int | None,
    type: str,
    title: str,
    body: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_key: str | None = None,
    exclude_user_id: int | None = None,
) -> Notification | None:
    """Notify one member if present and not the actor (no commit)."""
    if user_id is None or user_id == exclude_user_id:
        return None
    is_member = db.scalar(
        select(CompanyMembership.id).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == user_id,
            CompanyMembership.is_active.is_(True),
        )
    )
    if is_member is None:
        return None
    return notify(
        db, company_id=company_id, user_id=user_id, type=type, title=title,
        body=body, entity_type=entity_type, entity_id=entity_id,
        dedupe_key=dedupe_key)


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    actor_user_id: int | None = None
    actor_role: str | None = None
    module: str
    action: str
    record_type: str | None = None
    record_id: str | None = None
    before_state: dict | None = None
    after_state: dict | None = None
    reason: str | None = None
    created_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    user_id: int
    type: str
    title: str
    body: str | None = None
    link: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    is_read: bool
    dedupe_key: str | None = None
    read_at: datetime | None = None
    created_at: datetime


@router.get("/audit-events", response_model=list[AuditEventOut])
def list_audit_events(
    company_id: str,
    module: str | None = None,
    action: str | None = None,
    record_type: str | None = None,
    record_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read the company audit trail (company admin / auditor only)."""
    require_membership(company_id, db, user, allowed_roles=AUDIT_READ_ROLES)
    # Defense in depth: the matrix must also grant audit read.
    require_module_access(db, company_id, user, "audit", "read")
    query = select(AuditEvent).where(AuditEvent.company_id == company_id)
    if module:
        query = query.where(AuditEvent.module == module)
    if action:
        query = query.where(AuditEvent.action == action)
    if record_type:
        query = query.where(AuditEvent.record_type == record_type)
    if record_id:
        query = query.where(AuditEvent.record_id == record_id)
    return list(
        db.scalars(
            query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )


@router.get("/notifications", response_model=list[NotificationOut])
def list_my_notifications(
    company_id: str,
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List the caller's own notifications in this company only."""
    require_membership(company_id, db, user)
    query = select(Notification).where(
        Notification.company_id == company_id,
        Notification.user_id == user.id,
    )
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    return list(
        db.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )


@router.post(
    "/notifications/{notification_id}/read",
    response_model=NotificationOut,
)
def mark_notification_read(
    company_id: str,
    notification_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark one of the caller's own notifications read (idempotent).

    Another user's (or another company's) notification is a 404:
    its existence is not disclosed.
    """
    require_membership(company_id, db, user)
    row = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.company_id == company_id,
            Notification.user_id == user.id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found",
        )
    if not row.is_read:
        row.is_read = True
        row.read_at = _utcnow()
        db.commit()
        db.refresh(row)
    return row
