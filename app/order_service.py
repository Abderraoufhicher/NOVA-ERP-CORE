
import os
from collections import defaultdict
from typing import Sequence

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, Product, Store, User


# ---------------------------------------------------------------------------
# Legacy store lockdown
#
# The public store/product/order system predates the tenant ERP and is not
# part of it. It is disabled unless LEGACY_STORE_ENABLED=true is set
# explicitly; when disabled every legacy endpoint must answer 404 (not 403)
# so the surface is not advertised. The routes live in app/main.py, which
# must attach ``Depends(require_legacy_store_enabled)`` to each legacy route
# (POST/GET /stores, GET /stores/{id}, POST/GET /stores/{id}/products,
# GET /products, POST/GET /orders, PATCH /orders/{id}/status,
# GET /admin/stores, PATCH /admin/stores/{id}/approve). The order service
# functions below enforce the same gate themselves as defense in depth.
# ---------------------------------------------------------------------------

LEGACY_STORE_ENABLED_ENV = "LEGACY_STORE_ENABLED"
PLATFORM_OWNER_EMAIL_ENV = "NOVA_PLATFORM_OWNER_EMAIL"


def legacy_store_enabled() -> bool:
    """True only when the legacy store was explicitly opted in via env."""
    return os.getenv(LEGACY_STORE_ENABLED_ENV, "").strip().lower() in (
        "true",
        "1",
        "yes",
        "on",
    )


def require_legacy_store_enabled() -> None:
    """FastAPI dependency: 404 for every legacy store route when disabled."""
    if not legacy_store_enabled():
        raise HTTPException(status_code=404, detail="Not found")


def _platform_owner_email() -> str:
    email = os.getenv(PLATFORM_OWNER_EMAIL_ENV, "").strip().lower()
    if email:
        return email
    try:  # owner email may live only in the .env file loaded by settings
        from app.config import settings

        return (settings.nova_platform_owner_email or "").strip().lower()
    except Exception:
        return ""


def is_legacy_store_admin(user: User) -> bool:
    """Legacy-store administration is platform-owner only.

    The global ``admin`` role alone is not sufficient, and delegated
    platform-admin grants carry read-only scopes with no store scope, so
    they do not qualify either. Fails closed when no owner email is set.
    """
    owner_email = _platform_owner_email()
    return bool(
        owner_email
        and (getattr(user, "email", None) or "").strip().lower() == owner_email
    )


def assert_legacy_store_admin(user: User) -> User:
    """Gate (404) then platform-owner check (403) for admin store routes."""
    require_legacy_store_enabled()
    if not is_legacy_store_admin(user):
        raise HTTPException(
            status_code=403, detail="Platform owner access required"
        )
    return user


class PublicStoreOut(BaseModel):
    """Public catalogue serializer: never expose seller phone/email.

    app/main.py should import this instead of app.schemas.PublicStoreOut
    (which still carries ``phone``), or drop ``phone`` there.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    city: str


def public_store_dict(store: Store) -> dict:
    """Allowlisted public view of a store (no phone, email, or owner)."""
    return PublicStoreOut.model_validate(store).model_dump()


class OrderServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


ALLOWED_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}


def _require_active_transaction(db: Session) -> None:
    """Require the caller to own an active transaction."""
    if not db.in_transaction():
        raise RuntimeError(
            "Order services must be called inside an explicit transaction"
        )

    if not db.is_active:
        raise RuntimeError("Database session is not active")


def create_order_transaction(
    db: Session,
    user: User,
    store_id: int,
    note: str | None,
    items: Sequence[object],
) -> Order:
    """Create an order and reserve stock inside the caller's transaction."""
    if not legacy_store_enabled():
        raise OrderServiceError(404, "Not found")
    if user.role != "client":
        raise OrderServiceError(403, "Only clients may place orders")
    _require_active_transaction(db)

    if not items:
        raise OrderServiceError(400, "Order must have items")

    quantities: dict[int, int] = defaultdict(int)

    for item in items:
        if item.qty <= 0:
            raise OrderServiceError(422, "Item quantities must be positive")
        quantities[item.product_id] += item.qty

    store = db.scalar(
        select(Store)
        .where(Store.id == store_id)
        .with_for_update()
    )

    if store is None or not store.is_approved:
        raise OrderServiceError(404, "Approved store not found")

    products = list(
        db.scalars(
            select(Product)
            .where(
                Product.id.in_(sorted(quantities)),
                Product.store_id == store_id,
            )
            .order_by(Product.id)
            .with_for_update()
        )
    )

    products_by_id = {product.id: product for product in products}

    if len(products_by_id) != len(quantities):
        raise OrderServiceError(
            400,
            "One or more products do not belong to this store",
        )

    for product_id, qty in sorted(quantities.items()):
        product = products_by_id[product_id]

        result = db.execute(
            update(Product)
            .where(
                Product.id == product_id,
                Product.store_id == store_id,
                Product.stock_qty >= qty,
            )
            .values(stock_qty=Product.stock_qty - qty)
            .execution_options(synchronize_session=False)
        )

        if result.rowcount != 1:
            raise OrderServiceError(
                409,
                f"Insufficient stock for {product.name}",
            )

        product.stock_qty -= qty

    order = Order(
        client_id=user.id,
        store_id=store_id,
        note=note,
    )
    db.add(order)
    db.flush()

    for product_id, qty in sorted(quantities.items()):
        product = products_by_id[product_id]

        order.items.append(
            OrderItem(
                product_id=product_id,
                qty=qty,
                unit_price=product.price,
            )
        )

    db.flush()
    return order


def update_order_status_transaction(
    db: Session,
    order_id: int,
    user: User,
    new_status: str,
) -> Order:
    """Update an order and restore reserved stock exactly once on cancellation."""
    if not legacy_store_enabled():
        raise OrderServiceError(404, "Not found")
    _require_active_transaction(db)

    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
    )

    if order is None:
        raise OrderServiceError(404, "Order not found")

    # Repeated cancellation must return a conflict.
    if order.status == "cancelled" and new_status == "cancelled":
        raise OrderServiceError(
            409,
            "Invalid order transition: cancelled to cancelled",
        )

    store = db.get(Store, order.store_id)

    if is_legacy_store_admin(user):
        # Platform owner only; the legacy global "admin" role no longer
        # grants cross-store access on its own.
        pass

    elif user.role == "store_owner":
        if store is None or store.owner_id != user.id:
            raise OrderServiceError(403, "Not your store")

    elif user.role == "client":
        if order.client_id != user.id:
            raise OrderServiceError(403, "Not your order")

        if order.status != "pending" or new_status != "cancelled":
            raise OrderServiceError(
                403,
                "Clients may only cancel their pending orders",
            )

    else:
        raise OrderServiceError(403, "Not enough permissions")

    if new_status not in ALLOWED_TRANSITIONS.get(order.status, set()):
        raise OrderServiceError(
            409,
            f"Invalid order transition: {order.status} to {new_status}",
        )

    if new_status == "cancelled":
        items = list(
            db.scalars(
                select(OrderItem).where(OrderItem.order_id == order.id)
            )
        )

        product_ids = sorted({item.product_id for item in items})

        products = (
            list(
                db.scalars(
                    select(Product)
                    .where(
                        Product.id.in_(product_ids),
                        Product.store_id == order.store_id,
                    )
                    .order_by(Product.id)
                    .with_for_update()
                )
            )
            if product_ids
            else []
        )

        products_by_id = {
            product.id: product
            for product in products
        }

        for item in items:
            product = products_by_id.get(item.product_id)

            if product is None:
                raise OrderServiceError(
                    409,
                    "Order inventory record is missing",
                )

            product.stock_qty += item.qty

    order.status = new_status
    db.flush()

    return order
