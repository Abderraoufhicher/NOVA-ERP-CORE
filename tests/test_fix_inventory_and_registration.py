"""H6 + fail-closed company creation / open registration regression tests."""
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register all ORM models
from app import auth_router
from app.config import settings
from app.db import Base
from app.models import User
from app.procurement import inventory_adjustments, router as procurement_router
from app.procurement.inventory_models import (
    InventoryBin,
    InventoryCostTransaction,
    InventoryItem,
    InventoryWarehouse,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.schemas import CompanyCreate
from app.schemas import UserCreate


@pytest.fixture()
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        manager = User(email="mgr@example.com", full_name="Mgr",
                       hashed_password="x", role="client")
        worker = User(email="worker@example.com", full_name="Worker",
                      hashed_password="x", role="client")
        company = Company(name="Fix Co", country="AE", currency="AED",
                          is_active=True)
        db.add_all([manager, worker, company])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company.id, user_id=manager.id,
                              role="procurement_manager", is_active=True),
            CompanyMembership(company_id=company.id, user_id=worker.id,
                              role="procurement_user", is_active=True),
        ])
        warehouse = InventoryWarehouse(
            company_id=company.id, warehouse_code="WH1", name="Main",
            created_by=manager.id, is_active=True)
        item = InventoryItem(
            company_id=company.id, sku="SKU1", name="Widget", unit="EA",
            minimum_stock=Decimal("0"), tracking_mode="none",
            created_by=manager.id, is_active=True)
        db.add_all([warehouse, item])
        db.flush()
        db.add(InventoryBin(
            company_id=company.id, warehouse_id=warehouse.id,
            bin_code="DEFAULT", name="Default", is_default=True,
            is_active=True, created_by=manager.id))
        db.commit()
        yield {"db": db, "manager": manager, "worker": worker,
               "company": company, "warehouse": warehouse, "item": item}
    engine.dispose()


def _adjustment(ctx, **overrides):
    payload = dict(
        warehouse_id=ctx["warehouse"].id, item_id=ctx["item"].id,
        counted_quantity=Decimal("5"), unit_cost=Decimal("10"),
        reason="physical count", reference="COUNT-1",
    )
    payload.update(overrides)
    return inventory_adjustments.StockAdjustmentCreate(**payload)


def test_procurement_user_cannot_post_stock_adjustment(ctx):
    with pytest.raises(HTTPException) as exc:
        inventory_adjustments.create_stock_adjustment(
            ctx["company"].id, _adjustment(ctx),
            user=ctx["worker"], db=ctx["db"])
    assert exc.value.status_code == 403


def test_manager_can_post_stock_adjustment(ctx):
    result = inventory_adjustments.create_stock_adjustment(
        ctx["company"].id, _adjustment(ctx),
        user=ctx["manager"], db=ctx["db"])
    assert result["adjusted"] is True
    assert Decimal(result["balance_after"]) == Decimal("5")


def test_adjustment_reference_is_required(ctx):
    with pytest.raises(ValidationError):
        inventory_adjustments.StockAdjustmentCreate(
            warehouse_id=ctx["warehouse"].id, item_id=ctx["item"].id,
            counted_quantity=Decimal("1"), reason="physical count")


def test_supplied_unit_cost_ignored_when_valuation_pool_exists(ctx):
    # Seed valuation at unit cost 10, then try to inflate with 9999.
    inventory_adjustments.create_stock_adjustment(
        ctx["company"].id, _adjustment(ctx),
        user=ctx["manager"], db=ctx["db"])
    result = inventory_adjustments.create_stock_adjustment(
        ctx["company"].id,
        _adjustment(ctx, counted_quantity=Decimal("6"),
                    unit_cost=Decimal("9999"), reference="COUNT-2"),
        user=ctx["manager"], db=ctx["db"])
    tx = ctx["db"].scalar(select(InventoryCostTransaction).where(
        InventoryCostTransaction.movement_id == result["movement_id"]))
    assert Decimal(str(tx.unit_cost)) == Decimal("10")


def test_direct_company_creation_blocked_by_default(ctx, monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", None)
    monkeypatch.setattr(settings, "allow_direct_company_creation", False)
    with pytest.raises(HTTPException) as exc:
        procurement_router.create_company(
            CompanyCreate(name="Sneaky Co", country="AE", currency="AED"),
            db=ctx["db"], user=ctx["worker"])
    assert exc.value.status_code == 403


def test_direct_company_creation_allowed_only_with_opt_in(ctx, monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", None)
    monkeypatch.setattr(settings, "allow_direct_company_creation", True)
    company = procurement_router.create_company(
        CompanyCreate(name="Opt In Co", country="AE", currency="AED"),
        db=ctx["db"], user=ctx["worker"])
    assert company.name == "Opt In Co"


def test_open_registration_blocked_by_default(ctx, monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", None)
    monkeypatch.setattr(settings, "allow_open_registration", False)
    with pytest.raises(HTTPException) as exc:
        auth_router.register(
            UserCreate(email="new@example.com", full_name="New",
                       password="Str0ngPass", role="store_owner"),
            db=ctx["db"])
    assert exc.value.status_code == 410


def test_open_registration_never_escalates_role(ctx, monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", None)
    monkeypatch.setattr(settings, "allow_open_registration", True)
    monkeypatch.setattr(auth_router, "send_verification_email",
                        lambda user, token: None)
    user = auth_router.register(
        UserCreate(email="new2@example.com", full_name="New",
                   password="Str0ngPass", role="store_owner"),
        db=ctx["db"])
    assert user.role == "client"
