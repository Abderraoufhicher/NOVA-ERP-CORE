"""Enterprise batch 7: favorites, standard views, signatures, exports.

Favorites and personal standard views are per (company, user) and
bound to the caller's membership by composite FK, so they can never
address another tenant. Shared standard views are company-wide and
admin-managed. Exports are permission-scoped by the central matrix,
audited, and never include salary data; supplier bank details are
included only for the existing bank-read roles.

Signatures here are *image-signature records*: an authorized
signatory attests a document payload whose SHA-256 is stored for
tamper evidence. This is not a PKI/cryptographic digital signature
(no private key, no certificate chain, no trusted timestamp), and
responses say so explicitly.
"""

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from uuid import uuid4
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.enterprise_foundation import log_audit
from app.models import User
from app.permissions import MODULES, require_module_access, role_has_access
from app.procurement.models import CompanyMembership, ProcurementSupplier
from app.procurement.router import SUPPLIER_BANK_READ_ROLES, require_membership
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}",
    tags=["Enterprise Productivity"],
)

ADMIN_ROLES = ("company_admin",)
SIGNATURE_KIND = "image_signature_record"
SIGNATURE_NOTE = (
    "Image-signature record with SHA-256 payload hash for tamper "
    "evidence. Not a PKI/cryptographic digital signature."
)

#: Standard-view module key -> permission-matrix module.
VIEW_MODULES = {module: module for module in MODULES}
VIEW_MODULES.update({
    "purchase_orders": "procurement",
    "suppliers": "procurement",
    "sales_orders": "sales",
})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid4())


class UserFavorite(Base):
    __tablename__ = "user_favorites"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_user_favorite_company_id"),
        UniqueConstraint(
            "company_id", "user_id", "screen_key",
            name="uq_user_favorite_company_user_screen",
        ),
        ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_user_favorite_company_member",
        ),
        Index("ix_user_favorites_company_user", "company_id", "user_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    screen_key: Mapped[str] = mapped_column(String(80), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)


class StandardView(Base):
    __tablename__ = "standard_views"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_standard_view_company_id"),
        UniqueConstraint(
            "company_id", "owner_user_id", "module", "scope", "name",
            name="uq_standard_view_owner_module_name",
        ),
        ForeignKeyConstraint(
            ["company_id", "owner_user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_standard_view_company_owner",
        ),
        CheckConstraint(
            "scope IN ('personal', 'shared')", name="ck_standard_view_scope"),
        Index("ix_standard_views_company_module", "company_id", "module", "scope"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    module: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope: Mapped[str] = mapped_column(
        String(10), default="personal", server_default="personal", nullable=False)
    columns: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    filters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    sort: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Signatory(Base):
    """Registry of members authorized to sign, with image/stamp refs."""

    __tablename__ = "signatories"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_signatory_company_id"),
        UniqueConstraint(
            "company_id", "user_id", name="uq_signatory_company_user"),
        ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_signatory_company_member",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str | None] = mapped_column(String(160))
    # References (https URL or storage key) to signature/stamp images.
    # The image itself is not stored or verified here.
    signature_image_ref: Mapped[str | None] = mapped_column(String(500))
    stamp_image_ref: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class DocumentSignature(Base):
    __tablename__ = "document_signatures"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_document_signature_company_id"),
        ForeignKeyConstraint(
            ["company_id", "signatory_id"],
            ["signatories.company_id", "signatories.id"],
            name="fk_document_signature_company_signatory",
        ),
        CheckConstraint(
            "status IN ('signed', 'revoked')",
            name="ck_document_signature_status"),
        Index(
            "ix_document_signatures_company_document",
            "company_id", "document_type", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    signatory_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    signer_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(60), nullable=False)
    document_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # SHA-256 of the canonical JSON of {company_id, document_type,
    # document_id, payload}; the payload itself is not stored.
    document_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_kind: Mapped[str] = mapped_column(
        String(40), default=SIGNATURE_KIND, server_default=SIGNATURE_KIND,
        nullable=False)
    stamp_image_ref: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(10), default="signed", server_default="signed", nullable=False)
    signed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revoke_reason: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

_SCREEN_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/]{0,79}$")


class FavoriteCreate(BaseModel):
    screen_key: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=120)
    sort_order: int = Field(default=0, ge=0, le=10000)

    @field_validator("screen_key")
    @classmethod
    def _key(cls, value):
        value = value.strip()
        if not _SCREEN_KEY.match(value):
            raise ValueError("Invalid screen key")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Label is required")
        return value


class FavoriteReorder(BaseModel):
    favorite_ids: list[str] = Field(max_length=200)


class FavoriteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    user_id: int
    screen_key: str
    label: str
    sort_order: int
    created_at: datetime


class StandardViewCreate(BaseModel):
    module: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    scope: str = Field(default="personal", pattern="^(personal|shared)$")
    columns: list[str] = Field(default_factory=list, max_length=50)
    filters: dict = Field(default_factory=dict)
    sort: dict = Field(default_factory=dict)
    is_default: bool = False

    @field_validator("module")
    @classmethod
    def _module(cls, value):
        value = value.strip().lower()
        if value not in VIEW_MODULES:
            raise ValueError("Unknown standard-view module")
        return value

    @field_validator("columns")
    @classmethod
    def _columns(cls, value):
        cleaned = [str(item).strip() for item in value]
        if any(not item or len(item) > 80 for item in cleaned):
            raise ValueError("Invalid column name")
        return cleaned

    @field_validator("filters", "sort")
    @classmethod
    def _json_size(cls, value):
        if len(json.dumps(value)) > 10000:
            raise ValueError("View definition is too large")
        return value


class StandardViewUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    columns: list[str] | None = Field(default=None, max_length=50)
    filters: dict | None = None
    sort: dict | None = None
    is_default: bool | None = None


class StandardViewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    owner_user_id: int
    module: str
    name: str
    scope: str
    columns: list
    filters: dict
    sort: dict
    is_default: bool
    created_at: datetime
    updated_at: datetime


def _validate_image_ref(value):
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.lower().startswith(("javascript:", "data:", "vbscript:")):
        raise ValueError("Image reference must be an https URL or storage key")
    if "://" in value and not value.lower().startswith("https://"):
        raise ValueError("Image reference URL must use https")
    return value


class SignatoryCreate(BaseModel):
    user_id: int
    display_name: str = Field(min_length=1, max_length=160)
    title: str | None = Field(default=None, max_length=160)
    signature_image_ref: str | None = Field(default=None, max_length=500)
    stamp_image_ref: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    _refs = field_validator("signature_image_ref", "stamp_image_ref")(
        classmethod(lambda cls, v: _validate_image_ref(v)))


class SignatoryUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    title: str | None = Field(default=None, max_length=160)
    signature_image_ref: str | None = Field(default=None, max_length=500)
    stamp_image_ref: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    _refs = field_validator("signature_image_ref", "stamp_image_ref")(
        classmethod(lambda cls, v: _validate_image_ref(v)))


class SignatoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    user_id: int
    display_name: str
    title: str | None = None
    signature_image_ref: str | None = None
    stamp_image_ref: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


DOCUMENT_TYPES = (
    "purchase_order", "manual_purchase_order", "sales_order",
    "project", "supplier", "generic",
)


class SignDocumentRequest(BaseModel):
    document_type: str = Field(pattern="^(" + "|".join(DOCUMENT_TYPES) + ")$")
    document_id: str = Field(min_length=1, max_length=64)
    payload: dict = Field(default_factory=dict)
    apply_stamp: bool = False

    @field_validator("payload")
    @classmethod
    def _payload_size(cls, value):
        if len(json.dumps(value, default=str)) > 100000:
            raise ValueError("Document payload is too large")
        return value


class VerifySignatureRequest(BaseModel):
    payload: dict = Field(default_factory=dict)


class RevokeSignatureRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


def document_hash(company_id: str, document_type: str, document_id: str,
                  payload: dict) -> str:
    canonical = json.dumps(
        {
            "company_id": company_id,
            "document_type": document_type,
            "document_id": document_id,
            "payload": payload,
        },
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _signature_out(row: DocumentSignature) -> dict:
    return {
        "id": row.id, "company_id": row.company_id,
        "signatory_id": row.signatory_id,
        "signer_user_id": row.signer_user_id,
        "document_type": row.document_type,
        "document_id": row.document_id,
        "document_hash": row.document_hash,
        "signature_kind": row.signature_kind,
        "signature_note": SIGNATURE_NOTE,
        "stamp_image_ref": row.stamp_image_ref,
        "status": row.status, "signed_at": row.signed_at,
        "revoked_at": row.revoked_at, "revoked_by": row.revoked_by,
        "revoke_reason": row.revoke_reason,
    }


# ---------------------------------------------------------------------------
# Favorites (own rows only; read-only roles allowed by the guard)
# ---------------------------------------------------------------------------

@router.get("/favorites", response_model=list[FavoriteOut])
def list_favorites(company_id: str, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    require_membership(company_id, db, user)
    return list(db.scalars(
        select(UserFavorite).where(
            UserFavorite.company_id == company_id,
            UserFavorite.user_id == user.id,
        ).order_by(UserFavorite.sort_order, UserFavorite.created_at)
    ).all())


@router.post("/favorites", response_model=FavoriteOut,
             status_code=status.HTTP_201_CREATED)
def create_favorite(company_id: str, payload: FavoriteCreate,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    require_membership(company_id, db, user)
    existing = db.scalar(select(UserFavorite).where(
        UserFavorite.company_id == company_id,
        UserFavorite.user_id == user.id,
        UserFavorite.screen_key == payload.screen_key,
    ))
    if existing is not None:
        existing.label = payload.label
        existing.sort_order = payload.sort_order
        db.commit()
        db.refresh(existing)
        return existing
    row = UserFavorite(
        company_id=company_id, user_id=user.id,
        screen_key=payload.screen_key, label=payload.label,
        sort_order=payload.sort_order)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Favorite already exists")
    db.refresh(row)
    return row


@router.post("/favorites/reorder", response_model=list[FavoriteOut])
def reorder_favorites(company_id: str, payload: FavoriteReorder,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    require_membership(company_id, db, user)
    rows = {row.id: row for row in db.scalars(select(UserFavorite).where(
        UserFavorite.company_id == company_id,
        UserFavorite.user_id == user.id,
    )).all()}
    if set(payload.favorite_ids) != set(rows):
        raise HTTPException(
            422, "Reorder must list exactly your favorites in this company")
    for index, favorite_id in enumerate(payload.favorite_ids):
        rows[favorite_id].sort_order = index
    db.commit()
    return list_favorites(company_id, user, db)


@router.delete("/favorites/{favorite_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_favorite(company_id: str, favorite_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    require_membership(company_id, db, user)
    row = db.scalar(select(UserFavorite).where(
        UserFavorite.id == favorite_id,
        UserFavorite.company_id == company_id,
        UserFavorite.user_id == user.id,
    ))
    if row is None:
        raise HTTPException(404, "Favorite not found")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Standard views
# ---------------------------------------------------------------------------

def _require_view_module_read(db, company_id, user, module: str):
    return require_module_access(
        db, company_id, user, VIEW_MODULES[module], "read")


def _clear_other_defaults(db, row: StandardView):
    query = select(StandardView).where(
        StandardView.company_id == row.company_id,
        StandardView.module == row.module,
        StandardView.scope == row.scope,
        StandardView.is_default.is_(True),
        StandardView.id != row.id,
    )
    if row.scope == "personal":
        query = query.where(StandardView.owner_user_id == row.owner_user_id)
    for other in db.scalars(query).all():
        other.is_default = False


@router.get("/standard-views", response_model=list[StandardViewOut])
def list_standard_views(company_id: str, module: str | None = None,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    if module is not None:
        module = module.strip().lower()
        if module not in VIEW_MODULES:
            raise HTTPException(422, "Unknown standard-view module")
        _require_view_module_read(db, company_id, user, module)
    query = select(StandardView).where(
        StandardView.company_id == company_id,
        (StandardView.scope == "shared")
        | (StandardView.owner_user_id == user.id),
    )
    if module:
        query = query.where(StandardView.module == module)
    rows = list(db.scalars(
        query.order_by(StandardView.scope.desc(), StandardView.name)).all())
    # A shared view for a module the caller cannot read stays hidden.
    return [
        row for row in rows
        if role_has_access(membership.role, VIEW_MODULES[row.module], "read")
    ]


@router.get("/standard-views/default")
def get_default_standard_view(company_id: str, module: str,
                              user: User = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    """Personal default, else shared default, else the built-in view.

    This is the restore-default path: applying the built-in view
    clears saved columns/filters/sort.
    """
    module = module.strip().lower()
    if module not in VIEW_MODULES:
        raise HTTPException(422, "Unknown standard-view module")
    _require_view_module_read(db, company_id, user, module)
    for scope, owner in (("personal", user.id), ("shared", None)):
        query = select(StandardView).where(
            StandardView.company_id == company_id,
            StandardView.module == module,
            StandardView.scope == scope,
            StandardView.is_default.is_(True),
        )
        if owner is not None:
            query = query.where(StandardView.owner_user_id == owner)
        row = db.scalar(query)
        if row is not None:
            return StandardViewOut.model_validate(row)
    return {
        "id": None, "company_id": company_id, "owner_user_id": user.id,
        "module": module, "name": "Default", "scope": "builtin",
        "columns": [], "filters": {}, "sort": {}, "is_default": True,
    }


@router.post("/standard-views", response_model=StandardViewOut,
             status_code=status.HTTP_201_CREATED)
def create_standard_view(company_id: str, payload: StandardViewCreate,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership = _require_view_module_read(db, company_id, user, payload.module)
    if payload.scope == "shared" and membership.role not in ADMIN_ROLES:
        raise HTTPException(
            403, "Only a company admin may publish a shared standard view")
    row = StandardView(
        company_id=company_id, owner_user_id=user.id, module=payload.module,
        name=payload.name.strip(), scope=payload.scope,
        columns=payload.columns, filters=payload.filters, sort=payload.sort,
        is_default=payload.is_default)
    db.add(row)
    try:
        db.flush()
        if row.is_default:
            _clear_other_defaults(db, row)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "A view with this name already exists for this module")
    db.refresh(row)
    return row


def _get_view_or_404(db, company_id, view_id) -> StandardView:
    row = db.scalar(select(StandardView).where(
        StandardView.id == view_id,
        StandardView.company_id == company_id,
    ))
    if row is None:
        raise HTTPException(404, "Standard view not found")
    return row


def _assert_can_manage_view(membership, user, row: StandardView):
    if row.scope == "shared":
        if membership.role not in ADMIN_ROLES:
            raise HTTPException(
                403, "Only a company admin may manage a shared standard view")
    elif row.owner_user_id != user.id:
        # Another user's personal view: existence is not disclosed.
        raise HTTPException(404, "Standard view not found")


@router.patch("/standard-views/{view_id}", response_model=StandardViewOut)
def update_standard_view(company_id: str, view_id: str,
                         payload: StandardViewUpdate,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    row = _get_view_or_404(db, company_id, view_id)
    _assert_can_manage_view(membership, user, row)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(row, field, value.strip() if field == "name" and value else value)
    try:
        db.flush()
        if row.is_default:
            _clear_other_defaults(db, row)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "A view with this name already exists for this module")
    db.refresh(row)
    return row


@router.delete("/standard-views/{view_id}",
               status_code=status.HTTP_204_NO_CONTENT)
def delete_standard_view(company_id: str, view_id: str,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    row = _get_view_or_404(db, company_id, view_id)
    _assert_can_manage_view(membership, user, row)
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Signatories and document signatures
# ---------------------------------------------------------------------------

@router.get("/signatories", response_model=list[SignatoryOut])
def list_signatories(company_id: str, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    query = select(Signatory).where(Signatory.company_id == company_id)
    if membership.role not in (
            "company_admin", "general_manager", "internal_auditor"):
        query = query.where(Signatory.user_id == user.id)
    return list(db.scalars(query.order_by(Signatory.display_name)).all())


@router.post("/signatories", response_model=SignatoryOut,
             status_code=status.HTTP_201_CREATED)
def create_signatory(company_id: str, payload: SignatoryCreate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    require_membership(company_id, db, user, allowed_roles=ADMIN_ROLES)
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == payload.user_id,
        CompanyMembership.is_active.is_(True),
    ))
    if member is None:
        raise HTTPException(
            422, "Signatory must be an active member of this company")
    row = Signatory(
        company_id=company_id, user_id=payload.user_id,
        display_name=payload.display_name.strip(), title=payload.title,
        signature_image_ref=payload.signature_image_ref,
        stamp_image_ref=payload.stamp_image_ref,
        is_active=payload.is_active, created_by=user.id)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This member is already a signatory")
    db.refresh(row)
    return row


@router.patch("/signatories/{signatory_id}", response_model=SignatoryOut)
def update_signatory(company_id: str, signatory_id: str,
                     payload: SignatoryUpdate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    require_membership(company_id, db, user, allowed_roles=ADMIN_ROLES)
    row = db.scalar(select(Signatory).where(
        Signatory.id == signatory_id,
        Signatory.company_id == company_id,
    ))
    if row is None:
        raise HTTPException(404, "Signatory not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return row


def _assert_document_exists(db, company_id, document_type, document_id):
    if document_type == "generic":
        return
    from app.procurement.enterprise_sales import SalesOrder
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder
    from app.procurement.project_models import Project
    from app.procurement.purchase_orders import PurchaseOrder

    model = {
        "purchase_order": PurchaseOrder,
        "manual_purchase_order": ManualPurchaseOrder,
        "sales_order": SalesOrder,
        "project": Project,
        "supplier": ProcurementSupplier,
    }[document_type]
    found = db.scalar(select(model.id).where(
        model.id == document_id, model.company_id == company_id))
    if found is None:
        raise HTTPException(404, "Document not found in this company")


@router.post("/document-signatures", status_code=status.HTTP_201_CREATED)
def sign_document(company_id: str, payload: SignDocumentRequest,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    signatory = db.scalar(select(Signatory).where(
        Signatory.company_id == company_id,
        Signatory.user_id == user.id,
        Signatory.is_active.is_(True),
    ))
    if signatory is None:
        raise HTTPException(
            403, "You are not an active registered signatory in this company")
    _assert_document_exists(
        db, company_id, payload.document_type, payload.document_id)
    if payload.apply_stamp and not signatory.stamp_image_ref:
        raise HTTPException(
            422, "No stamp image is configured for this signatory")
    row = DocumentSignature(
        company_id=company_id, signatory_id=signatory.id,
        signer_user_id=user.id, document_type=payload.document_type,
        document_id=payload.document_id,
        document_hash=document_hash(
            company_id, payload.document_type, payload.document_id,
            payload.payload),
        stamp_image_ref=signatory.stamp_image_ref if payload.apply_stamp else None,
    )
    db.add(row)
    db.flush()
    log_audit(
        db, company_id=company_id, module="administration",
        action="document_signed", actor_user_id=user.id,
        actor_role=membership.role, record_type=payload.document_type,
        record_id=payload.document_id,
        after_state={"signature_id": row.id,
                     "document_hash": row.document_hash,
                     "signature_kind": SIGNATURE_KIND})
    db.commit()
    db.refresh(row)
    return _signature_out(row)


@router.get("/document-signatures")
def list_document_signatures(
    company_id: str, document_type: str | None = None,
    document_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    require_membership(company_id, db, user)
    query = select(DocumentSignature).where(
        DocumentSignature.company_id == company_id)
    if document_type:
        query = query.where(DocumentSignature.document_type == document_type)
    if document_id:
        query = query.where(DocumentSignature.document_id == document_id)
    rows = db.scalars(
        query.order_by(DocumentSignature.signed_at.desc()).limit(200)).all()
    return [_signature_out(row) for row in rows]


def _get_signature_or_404(db, company_id, signature_id) -> DocumentSignature:
    row = db.scalar(select(DocumentSignature).where(
        DocumentSignature.id == signature_id,
        DocumentSignature.company_id == company_id,
    ))
    if row is None:
        raise HTTPException(404, "Document signature not found")
    return row


@router.post("/document-signatures/{signature_id}/verify")
def verify_document_signature(company_id: str, signature_id: str,
                              payload: VerifySignatureRequest,
                              user: User = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    require_membership(company_id, db, user)
    row = _get_signature_or_404(db, company_id, signature_id)
    recomputed = document_hash(
        company_id, row.document_type, row.document_id, payload.payload)
    return {
        "signature_id": row.id,
        "status": row.status,
        "hash_matches": recomputed == row.document_hash,
        "valid": row.status == "signed" and recomputed == row.document_hash,
        "signature_kind": row.signature_kind,
        "signature_note": SIGNATURE_NOTE,
    }


@router.post("/document-signatures/{signature_id}/revoke")
def revoke_document_signature(company_id: str, signature_id: str,
                              payload: RevokeSignatureRequest,
                              user: User = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    row = _get_signature_or_404(db, company_id, signature_id)
    if row.signer_user_id != user.id and membership.role not in ADMIN_ROLES:
        raise HTTPException(
            403, "Only the signer or a company admin may revoke this signature")
    if row.status == "revoked":
        raise HTTPException(409, "Signature is already revoked")
    row.status = "revoked"
    row.revoked_at = _utcnow()
    row.revoked_by = user.id
    row.revoke_reason = payload.reason.strip()
    log_audit(
        db, company_id=company_id, module="administration",
        action="document_signature_revoked", actor_user_id=user.id,
        actor_role=membership.role, record_type=row.document_type,
        record_id=row.document_id, reason=row.revoke_reason,
        after_state={"signature_id": row.id})
    db.commit()
    db.refresh(row)
    return _signature_out(row)


# ---------------------------------------------------------------------------
# Exports (XLSX via stdlib zip/XML -- no new dependency -- or CSV)
# ---------------------------------------------------------------------------

EXPORT_LIMIT = 5000


def _safe_cell(value):
    """Neutralize spreadsheet formula injection in text cells."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _xlsx_bytes(headers: list[str], rows: list[list]) -> bytes:
    def col_name(index: int) -> str:
        name = ""
        index += 1
        while index:
            index, rem = divmod(index - 1, 26)
            name = chr(65 + rem) + name
        return name

    sheet_rows = []
    for r_index, row in enumerate([headers, *rows], start=1):
        cells = []
        for c_index, value in enumerate(row):
            ref = f"{col_name(c_index)}{r_index}"
            text = xml_escape(_safe_cell(value))
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">'
                f"{text}</t></is></c>")
        sheet_rows.append(f'<row r="{r_index}">{"".join(cells)}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><sheetData>'
        + "".join(sheet_rows) + "</sheetData></worksheet>")
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships"><sheets>'
        '<sheet name="Export" sheetId="1" r:id="rId1"/></sheets></workbook>')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/vnd.'
        'openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.spreadsheetml.'
        'worksheet+xml"/></Types>')
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>')
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def _csv_bytes(headers: list[str], rows: list[list]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_cell(value) for value in row])
    # BOM so Excel opens UTF-8 (Arabic names) correctly.
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def _export_response(db, company_id, membership, user, *, dataset, module,
                     fmt, headers, rows, filters):
    log_audit(
        db, company_id=company_id, module=module, action="data_exported",
        actor_user_id=user.id, actor_role=membership.role,
        record_type=dataset,
        after_state={"format": fmt, "row_count": len(rows),
                     "columns": headers, "filters": filters})
    db.commit()
    if fmt == "csv":
        return Response(
            content=_csv_bytes(headers, rows), media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="{dataset}.csv"'})
    return Response(
        content=_xlsx_bytes(headers, rows),
        media_type=("application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"),
        headers={"Content-Disposition":
                 f'attachment; filename="{dataset}.xlsx"'})


def _matches_search(values, search: str | None) -> bool:
    if not search:
        return True
    needle = search.strip().lower()
    return any(needle in str(value or "").lower() for value in values)


@router.get("/exports/suppliers")
def export_suppliers(company_id: str, format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
                     status_filter: str | None = Query(default=None, alias="status"),
                     search: str | None = None,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = require_module_access(
        db, company_id, user, "procurement", "read")
    query = select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id)
    if status_filter:
        query = query.where(ProcurementSupplier.status == status_filter)
    suppliers = db.scalars(
        query.order_by(ProcurementSupplier.name).limit(EXPORT_LIMIT)).all()
    include_bank = membership.role in SUPPLIER_BANK_READ_ROLES
    headers = ["supplier_code", "name", "classification", "status",
               "approval_status", "country", "email", "phone",
               "contact_person", "tax_registration_number"]
    if include_bank:
        headers += ["bank_name", "bank_account_name",
                    "bank_account_number", "bank_iban", "bank_swift"]
    rows = []
    for supplier in suppliers:
        if not _matches_search(
                (supplier.supplier_code, supplier.name, supplier.email), search):
            continue
        row = [supplier.supplier_code, supplier.name, supplier.classification,
               supplier.status, supplier.approval_status, supplier.country,
               supplier.email, supplier.phone, supplier.contact_person,
               supplier.tax_registration_number]
        if include_bank:
            row += [supplier.bank_name, supplier.bank_account_name,
                    supplier.bank_account_number, supplier.bank_iban,
                    supplier.bank_swift]
        rows.append(row)
    return _export_response(
        db, company_id, membership, user, dataset="suppliers",
        module="procurement", fmt=format, headers=headers, rows=rows,
        filters={"status": status_filter, "search": search,
                 "bank_details_included": include_bank})


@router.get("/exports/purchase-orders")
def export_purchase_orders(
        company_id: str, format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = None,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder
    from app.procurement.purchase_orders import PurchaseOrder

    membership = require_module_access(
        db, company_id, user, "procurement", "read")
    headers = ["source", "po_number", "supplier_name", "status", "currency",
               "subtotal", "tax_amount", "total_amount", "project_name",
               "cost_center", "created_at", "issued_at"]
    rows = []
    for source, model in (("rfq_award", PurchaseOrder),
                          ("manual", ManualPurchaseOrder)):
        query = select(model).where(model.company_id == company_id)
        if status_filter:
            query = query.where(model.status == status_filter)
        for order in db.scalars(
                query.order_by(model.created_at.desc())
                .limit(EXPORT_LIMIT)).all():
            supplier_name = getattr(order, "supplier_name_snapshot", None)
            if not _matches_search(
                    (order.po_number, supplier_name, order.project_name),
                    search):
                continue
            rows.append([
                source, order.po_number, supplier_name, order.status,
                order.currency, order.subtotal,
                getattr(order, "tax_amount", None), order.total_amount,
                order.project_name, order.cost_center,
                order.created_at, getattr(order, "issued_at", None)])
    rows = rows[:EXPORT_LIMIT]
    return _export_response(
        db, company_id, membership, user, dataset="purchase-orders",
        module="procurement", fmt=format, headers=headers, rows=rows,
        filters={"status": status_filter, "search": search})


@router.get("/exports/sales-orders")
def export_sales_orders(
        company_id: str, format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = None,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.procurement.enterprise_sales import SalesOrder

    membership = require_module_access(db, company_id, user, "sales", "read")
    query = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if status_filter:
        query = query.where(SalesOrder.status == status_filter)
    headers = ["order_number", "order_date", "status", "currency",
               "subtotal", "discount_total", "tax_total", "total_amount",
               "customer_id", "project_id", "created_at"]
    rows = []
    for order in db.scalars(
            query.order_by(SalesOrder.order_date.desc())
            .limit(EXPORT_LIMIT)).all():
        if not _matches_search((order.order_number,), search):
            continue
        rows.append([
            order.order_number, order.order_date, order.status,
            order.currency, order.subtotal, order.discount_total,
            order.tax_total, order.total_amount, order.customer_id,
            order.project_id, order.created_at])
    return _export_response(
        db, company_id, membership, user, dataset="sales-orders",
        module="sales", fmt=format, headers=headers, rows=rows,
        filters={"status": status_filter, "search": search})


@router.get("/exports/projects")
def export_projects(
        company_id: str, format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
        status_filter: str | None = Query(default=None, alias="status"),
        search: str | None = None,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.procurement.project_models import Project

    membership = require_module_access(
        db, company_id, user, "projects", "read")
    # Assignment-scoped roles export only their own projects.
    from app.procurement.enterprise_projects import _scope_stmt
    query = _scope_stmt(db, select(Project).where(
        Project.company_id == company_id), company_id, membership, user)
    if status_filter:
        query = query.where(Project.status == status_filter)
    # Contract value/budget are profit-adjacent: only roles with
    # project profit access (batch 4) receive them in exports.
    from app.procurement.enterprise_projects import PROFIT_ROLES
    include_financials = membership.role in PROFIT_ROLES
    headers = ["project_code", "name", "status", "currency", "start_date",
               "end_date", "completion_percent", "tender_reference"]
    if include_financials:
        headers += ["contract_value", "approved_budget"]
    rows = []
    for project in db.scalars(
            query.order_by(Project.project_code).limit(EXPORT_LIMIT)).all():
        if not _matches_search(
                (project.project_code, project.name), search):
            continue
        row = [project.project_code, project.name, project.status,
               project.currency, project.start_date, project.end_date,
               project.completion_percent, project.tender_reference]
        if include_financials:
            row += [project.contract_value, project.approved_budget]
        rows.append(row)
    return _export_response(
        db, company_id, membership, user, dataset="projects",
        module="projects", fmt=format, headers=headers, rows=rows,
        filters={"status": status_filter, "search": search,
                 "financials_included": include_financials})
