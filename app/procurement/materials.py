"""Company-scoped shared material catalog for NOVA."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.quotations import READ_ROLES, require_company_access
from app.security import get_current_user


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MaterialCatalogItem(Base):
    __tablename__ = "material_catalog_items"
    __table_args__ = (
        UniqueConstraint("company_id", "item_no", name="uq_material_item_company_number"),
        UniqueConstraint("company_id", "id", name="uq_material_item_company_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    item_no: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    material_category: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class MaterialCatalogCategory(Base):
    __tablename__ = "material_catalog_categories"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_material_category_company_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MaterialCatalogUnit(Base):
    __tablename__ = "material_catalog_units"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_material_unit_company_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CompanyPaymentTerm(Base):
    __tablename__ = "company_payment_terms"
    __table_args__ = (UniqueConstraint("company_id", "id", name="uq_payment_term_company_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


router = APIRouter(prefix="/procurement/companies/{company_id}/material-catalog", tags=["Material Catalog"])


class CatalogItemInput(BaseModel):
    id: str | None = Field(default=None, max_length=36)
    item_no: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=2000)
    unit: str = Field(min_length=1, max_length=30)
    material_category: str | None = Field(default=None, max_length=120)
    is_active: bool = True

    @field_validator("item_no", "description", "unit")
    @classmethod
    def clean_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("material_category")
    @classmethod
    def clean_category(cls, value):
        value = value.strip() if value else None
        return value or None


class CatalogImport(BaseModel):
    items: list[CatalogItemInput] = Field(default_factory=list, max_length=5000)
    categories: list[str] = Field(default_factory=list, max_length=500)
    units: list[str] = Field(default_factory=list, max_length=200)


class CatalogSettings(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=500)
    units: list[str] = Field(default_factory=list, max_length=200)


class PaymentTermInput(BaseModel):
    """Batch 2: description-based creation.

    Only a description is required; ``name`` defaults to the
    description (truncated) and ``code`` is auto-generated when the
    caller does not supply them.
    """

    id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    code: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True

    @field_validator("name", "code", "description")
    @classmethod
    def clean_term_optional(cls, value):
        value = value.strip() if value else None
        return value or None

    def resolved_name(self) -> str:
        name = self.name or self.description
        if not name:
            raise HTTPException(
                422,
                "A payment term needs at least a description",
            )
        return name[:120]

    def resolved_code(self) -> str | None:
        if self.code:
            return self.code
        # Deterministic auto code from the description/name.
        import re as _re

        base = _re.sub(
            r"[^A-Z0-9]+", "-", self.resolved_name().upper()
        ).strip("-")[:32].strip("-")
        return f"PT-{base}" if base else None


class PaymentTermImport(BaseModel):
    terms: list[PaymentTermInput] = Field(default_factory=list, max_length=500)


def clean_names(values: list[str], max_length: int) -> list[str]:
    result = []
    seen = set()
    for raw in values:
        value = str(raw or "").strip()
        key = value.casefold()
        if value and len(value) <= max_length and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def catalog_response(db: Session, company_id: str) -> dict:
    items = db.scalars(
        select(MaterialCatalogItem)
        .where(MaterialCatalogItem.company_id == company_id)
        .order_by(MaterialCatalogItem.item_no)
    ).all()
    categories = db.scalars(
        select(MaterialCatalogCategory.name)
        .where(MaterialCatalogCategory.company_id == company_id)
        .order_by(MaterialCatalogCategory.name)
    ).all()
    units = db.scalars(
        select(MaterialCatalogUnit.name)
        .where(MaterialCatalogUnit.company_id == company_id)
        .order_by(MaterialCatalogUnit.name)
    ).all()
    return {
        "items": [
            {
                "id": item.id,
                "company_id": item.company_id,
                "item_no": item.item_no,
                "description": item.description,
                "unit": item.unit,
                "material_category": item.material_category,
                "category": item.material_category,
                "is_active": item.is_active,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in items
        ],
        "categories": list(categories),
        "units": list(units),
    }



def payment_terms_response(db: Session, company_id: str) -> list[dict]:
    rows = db.scalars(
        select(CompanyPaymentTerm)
        .where(CompanyPaymentTerm.company_id == company_id)
        .order_by(CompanyPaymentTerm.name)
    ).all()
    return [
        {
            "id": row.id,
            "company_id": row.company_id,
            "name": row.name,
            "code": row.code,
            "description": row.description,
            "is_active": row.is_active,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]


@router.get("/payment-terms")
def get_company_payment_terms(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False, allowed_roles=READ_ROLES)
    return payment_terms_response(db, company_id)


@router.post("/payment-terms/import")
def import_company_payment_terms(
    company_id: str,
    payload: PaymentTermImport,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    existing = db.scalars(
        select(CompanyPaymentTerm).where(CompanyPaymentTerm.company_id == company_id)
    ).all()
    keys = {(row.name.casefold(), (row.code or "").casefold()) for row in existing}
    imported = 0
    for term in payload.terms:
        key = (term.resolved_name().casefold(), (term.resolved_code() or "").casefold())
        if key in keys:
            continue
        candidate_id = term.id if term.id and len(term.id) <= 36 else new_id()
        if db.get(CompanyPaymentTerm, candidate_id) is not None:
            candidate_id = new_id()
        db.add(CompanyPaymentTerm(
            id=candidate_id,
            company_id=company_id,
            name=term.resolved_name(),
            code=term.resolved_code(),
            description=term.description,
            is_active=term.is_active,
        ))
        keys.add(key)
        imported += 1
    db.commit()
    return {"terms": payment_terms_response(db, company_id), "imported_terms": imported}


@router.post("/payment-terms", status_code=201)
def create_company_payment_term(
    company_id: str,
    payload: PaymentTermInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    duplicate = db.scalar(select(CompanyPaymentTerm).where(
        CompanyPaymentTerm.company_id == company_id,
        CompanyPaymentTerm.name.ilike(payload.resolved_name()),
        CompanyPaymentTerm.code == payload.resolved_code(),
    ))
    if duplicate:
        raise HTTPException(409, "This payment term already exists")
    row = CompanyPaymentTerm(
        company_id=company_id,
        name=payload.resolved_name(),
        code=payload.resolved_code(),
        description=payload.description,
        is_active=payload.is_active,
    )
    db.add(row)
    db.commit()
    return payment_terms_response(db, company_id)


@router.put("/payment-terms/{term_id}")
def update_company_payment_term(
    company_id: str,
    term_id: str,
    payload: PaymentTermInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    row = db.scalar(select(CompanyPaymentTerm).where(
        CompanyPaymentTerm.id == term_id,
        CompanyPaymentTerm.company_id == company_id,
    ))
    if row is None:
        raise HTTPException(404, "Payment term not found")
    duplicate = db.scalar(select(CompanyPaymentTerm).where(
        CompanyPaymentTerm.company_id == company_id,
        CompanyPaymentTerm.name.ilike(payload.resolved_name()),
        CompanyPaymentTerm.code == payload.resolved_code(),
        CompanyPaymentTerm.id != term_id,
    ))
    if duplicate:
        raise HTTPException(409, "This payment term already exists")
    row.name = payload.resolved_name()
    row.code = payload.resolved_code()
    row.description = payload.description
    row.is_active = payload.is_active
    row.updated_at = utc_now()
    db.commit()
    return payment_terms_response(db, company_id)


@router.delete("/payment-terms/{term_id}")
def delete_company_payment_term(
    company_id: str,
    term_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    row = db.scalar(select(CompanyPaymentTerm).where(
        CompanyPaymentTerm.id == term_id,
        CompanyPaymentTerm.company_id == company_id,
    ))
    if row is None:
        raise HTTPException(404, "Payment term not found")
    row.is_active = False
    db.commit()
    return {"success": True}


def upsert_names(db: Session, model, company_id: str, values: list[str], max_length: int):
    existing = {
        value.casefold()
        for value in db.scalars(select(model.name).where(model.company_id == company_id)).all()
    }
    for value in clean_names(values, max_length):
        if value.casefold() not in existing:
            db.add(model(company_id=company_id, name=value))
            existing.add(value.casefold())


@router.get("")
def get_material_catalog(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False, allowed_roles=READ_ROLES)
    return catalog_response(db, company_id)


@router.post("/import")
def import_material_catalog(
    company_id: str,
    payload: CatalogImport,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Idempotently merge legacy browser data without overwriting newer server records."""
    require_company_access(db, company_id, user, write=True)
    existing_by_number = {
        row.item_no.casefold(): row
        for row in db.scalars(select(MaterialCatalogItem).where(MaterialCatalogItem.company_id == company_id)).all()
    }
    imported = 0
    for item in payload.items:
        key = item.item_no.casefold()
        if key in existing_by_number:
            continue
        candidate_id = item.id if item.id and len(item.id) <= 36 else new_id()
        if db.get(MaterialCatalogItem, candidate_id) is not None:
            candidate_id = new_id()
        row = MaterialCatalogItem(
            id=candidate_id,
            company_id=company_id,
            item_no=item.item_no,
            description=item.description,
            unit=item.unit,
            material_category=item.material_category,
            is_active=item.is_active,
            created_by=user.id,
        )
        db.add(row)
        existing_by_number[key] = row
        imported += 1
    upsert_names(db, MaterialCatalogCategory, company_id, payload.categories, 120)
    upsert_names(db, MaterialCatalogUnit, company_id, payload.units, 30)
    for item in payload.items:
        if item.material_category:
            upsert_names(db, MaterialCatalogCategory, company_id, [item.material_category], 120)
        upsert_names(db, MaterialCatalogUnit, company_id, [item.unit], 30)
    db.commit()
    return {**catalog_response(db, company_id), "imported_items": imported}


@router.post("/items", status_code=201)
def create_material_item(
    company_id: str,
    payload: CatalogItemInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    duplicate = db.scalar(
        select(MaterialCatalogItem).where(
            MaterialCatalogItem.company_id == company_id,
            MaterialCatalogItem.item_no.ilike(payload.item_no),
        )
    )
    if duplicate:
        raise HTTPException(409, "Item number already exists in this company")
    item = MaterialCatalogItem(
        company_id=company_id,
        item_no=payload.item_no,
        description=payload.description,
        unit=payload.unit,
        material_category=payload.material_category,
        is_active=payload.is_active,
        created_by=user.id,
    )
    db.add(item)
    upsert_names(db, MaterialCatalogCategory, company_id, [payload.material_category or ""], 120)
    upsert_names(db, MaterialCatalogUnit, company_id, [payload.unit], 30)
    db.commit()
    db.refresh(item)
    return catalog_response(db, company_id)


@router.put("/items/{item_id}")
def update_material_item(
    company_id: str,
    item_id: str,
    payload: CatalogItemInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    item = db.scalar(select(MaterialCatalogItem).where(
        MaterialCatalogItem.id == item_id,
        MaterialCatalogItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(404, "Material item not found")
    duplicate = db.scalar(select(MaterialCatalogItem).where(
        MaterialCatalogItem.company_id == company_id,
        MaterialCatalogItem.item_no.ilike(payload.item_no),
        MaterialCatalogItem.id != item_id,
    ))
    if duplicate:
        raise HTTPException(409, "Item number already exists in this company")

    # Keep linked inventory master data aligned with its source catalog.
    # A code or unit cannot be changed after stock movements exist because
    # historical ledger quantities must retain their original unit semantics.
    from app.procurement.inventory_models import (
        InventoryBalance,
        InventoryItem,
        InventoryMovement,
    )

    linked_items = list(db.scalars(
        select(InventoryItem)
        .where(
            InventoryItem.company_id == company_id,
            InventoryItem.material_catalog_item_id == item.id,
        )
        .with_for_update()
    ).all())

    code_changed = payload.item_no.strip().casefold() != item.item_no.strip().casefold()
    unit_changed = payload.unit.strip().casefold() != item.unit.strip().casefold()
    if linked_items and (code_changed or unit_changed):
        for linked in linked_items:
            movement_count = db.scalar(
                select(func.count(InventoryMovement.id)).where(
                    InventoryMovement.company_id == company_id,
                    InventoryMovement.item_id == linked.id,
                )
            )
            nonzero_balance_count = db.scalar(
                select(func.count(InventoryBalance.id)).where(
                    InventoryBalance.company_id == company_id,
                    InventoryBalance.item_id == linked.id,
                    InventoryBalance.quantity != 0,
                )
            )
            if movement_count or nonzero_balance_count:
                raise HTTPException(
                    409,
                    "Material code or unit cannot change after inventory movements exist. Create a new catalog item instead.",
                )

            sku_conflict = db.scalar(
                select(InventoryItem.id).where(
                    InventoryItem.company_id == company_id,
                    InventoryItem.sku == payload.item_no.strip().upper(),
                    InventoryItem.id != linked.id,
                )
            )
            if sku_conflict:
                raise HTTPException(
                    409,
                    "The new material number conflicts with an existing inventory SKU.",
                )

            linked.sku = payload.item_no.strip().upper()
            linked.unit = payload.unit.strip()

    for linked in linked_items:
        linked.name = payload.description.strip()[:250]
        linked.description = payload.description.strip()
        linked.category = payload.material_category

    item.item_no = payload.item_no
    item.description = payload.description
    item.unit = payload.unit
    item.material_category = payload.material_category
    item.is_active = payload.is_active
    item.updated_at = utc_now()
    upsert_names(db, MaterialCatalogCategory, company_id, [payload.material_category or ""], 120)
    upsert_names(db, MaterialCatalogUnit, company_id, [payload.unit], 30)
    db.commit()
    return catalog_response(db, company_id)


@router.delete("/items/{item_id}")
def delete_material_item(
    company_id: str,
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    item = db.scalar(select(MaterialCatalogItem).where(
        MaterialCatalogItem.id == item_id,
        MaterialCatalogItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(404, "Material item not found")
    item.is_active = False
    db.commit()
    return {"success": True}


@router.put("/settings")
def update_material_catalog_settings(
    company_id: str,
    payload: CatalogSettings,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=True)
    upsert_names(db, MaterialCatalogCategory, company_id, payload.categories, 120)
    upsert_names(db, MaterialCatalogUnit, company_id, payload.units, 30)
    db.commit()
    return catalog_response(db, company_id)
