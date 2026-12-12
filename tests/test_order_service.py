
import os
import threading
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool, StaticPool

from app.db import Base
from app.models import Order, Product, Store, User
from app.order_service import (
    OrderServiceError,
    create_order_transaction,
    update_order_status_transaction,
)
from app.schemas import OrderCreate, OrderItemIn


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("NOVA_PLATFORM_OWNER_EMAIL", "owner@example.com")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    try:
        with Session(engine, expire_on_commit=False) as session:
            client = User(
                phone="+11111111",
                full_name="Client",
                hashed_password="x",
                role="client",
            )
            owner = User(
                phone="+22222222",
                full_name="Owner",
                hashed_password="x",
                role="store_owner",
            )
            other = User(
                phone="+33333333",
                full_name="Other Client",
                hashed_password="x",
                role="client",
            )
            other_owner = User(
                phone="+55555555",
                full_name="Other Owner",
                hashed_password="x",
                role="store_owner",
            )
            admin = User(
                email="owner@example.com",
                phone="+44444444",
                full_name="Admin",
                hashed_password="x",
                role="admin",
            )

            session.add_all([client, owner, other, other_owner, admin])
            session.flush()

            store = Store(
                owner_id=owner.id,
                name="Shop",
                city="City",
                phone="123",
                is_approved=True,
            )
            session.add(store)
            session.flush()

            product = Product(
                store_id=store.id,
                name="Item",
                category="General",
                unit="each",
                price=Decimal("4.50"),
                stock_qty=10,
            )
            session.add(product)
            session.commit()

            yield (
                session,
                client,
                owner,
                other,
                other_owner,
                admin,
                store,
                product,
            )
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_order(db, client, store, items, note=None):
    with db.begin():
        order = create_order_transaction(
            db,
            client,
            store.id,
            note,
            items,
        )
    return order


def update_status(db, order_id, user, status):
    with db.begin():
        order = update_order_status_transaction(
            db,
            order_id,
            user,
            status,
        )
    return order


def test_create_order_reserves_stock_and_saves_price(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=3)],
        note="Test order",
    )

    assert order.id is not None
    assert order.status == "pending"
    assert order.note == "Test order"
    assert len(order.items) == 1
    assert order.items[0].qty == 3
    assert Decimal(str(order.items[0].unit_price)) == Decimal("4.50")

    with session.begin():
        current_stock = session.get(Product, product.id).stock_qty

    assert current_stock == 7


def test_duplicate_product_lines_are_combined(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [
            OrderItemIn(product_id=product.id, qty=2),
            OrderItemIn(product_id=product.id, qty=3),
        ],
    )

    assert len(order.items) == 1
    assert order.items[0].qty == 5

    with session.begin():
        current_stock = session.get(Product, product.id).stock_qty

    assert current_stock == 5


def test_insufficient_stock_does_not_create_order_or_deduct_stock(db):
    session, client, owner, other, other_owner, admin, store, product = db

    with pytest.raises(OrderServiceError) as error:
        create_order(
            session,
            client,
            store,
            [OrderItemIn(product_id=product.id, qty=11)],
        )

    assert error.value.status_code == 409

    with session.begin():
        current_stock = session.get(Product, product.id).stock_qty
        order_count = session.scalar(
            select(func.count()).select_from(Order)
        )

    assert current_stock == 10
    assert order_count == 0


def test_product_from_another_store_is_rejected(db):
    session, client, owner, other, other_owner, admin, store, product = db

    with pytest.raises(OrderServiceError) as error:
        create_order(
            session,
            client,
            store,
            [OrderItemIn(product_id=999999, qty=1)],
        )

    assert error.value.status_code == 400

    with session.begin():
        current_stock = session.get(Product, product.id).stock_qty

    assert current_stock == 10


def test_unapproved_store_cannot_receive_orders(db):
    session, client, owner, other, other_owner, admin, store, product = db

    with session.begin():
        session.get(Store, store.id).is_approved = False

    with pytest.raises(OrderServiceError) as error:
        create_order(
            session,
            client,
            store,
            [OrderItemIn(product_id=product.id, qty=1)],
        )

    assert error.value.status_code == 404

    with session.begin():
        current_stock = session.get(Product, product.id).stock_qty

    assert current_stock == 10


def test_cancellation_restores_stock_exactly_once(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=4)],
    )

    with session.begin():
        assert session.get(Product, product.id).stock_qty == 6

    cancelled = update_status(
        session,
        order.id,
        client,
        "cancelled",
    )

    assert cancelled.status == "cancelled"

    with session.begin():
        assert session.get(Product, product.id).stock_qty == 10

    with pytest.raises(OrderServiceError) as error:
        update_status(
            session,
            order.id,
            client,
            "cancelled",
        )

    assert error.value.status_code == 409

    with session.begin():
        assert session.get(Product, product.id).stock_qty == 10


def test_owner_can_confirm_order(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=2)],
    )

    updated = update_status(
        session,
        order.id,
        owner,
        "confirmed",
    )

    assert updated.status == "confirmed"


def test_client_cannot_cancel_confirmed_order(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=2)],
    )

    update_status(session, order.id, owner, "confirmed")

    with pytest.raises(OrderServiceError) as error:
        update_status(
            session,
            order.id,
            client,
            "cancelled",
        )

    assert error.value.status_code == 403

    with session.begin():
        saved_order = session.get(Order, order.id)
        current_stock = session.get(Product, product.id).stock_qty

    assert saved_order.status == "confirmed"
    assert current_stock == 8


def test_other_client_cannot_cancel_order(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=1)],
    )

    with pytest.raises(OrderServiceError) as error:
        update_status(
            session,
            order.id,
            other,
            "cancelled",
        )

    assert error.value.status_code == 403


def test_other_store_owner_cannot_update_order(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=1)],
    )

    another_store = Store(
        owner_id=other_owner.id,
        name="Other Shop",
        city="City",
        phone="456",
        is_approved=True,
    )

    with session.begin():
        session.add(another_store)

    with pytest.raises(OrderServiceError) as error:
        update_status(
            session,
            order.id,
            other_owner,
            "confirmed",
        )

    assert error.value.status_code == 403


def test_admin_can_update_order(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=1)],
    )

    updated = update_status(
        session,
        order.id,
        admin,
        "confirmed",
    )

    assert updated.status == "confirmed"


def test_invalid_status_transition_is_rejected(db):
    session, client, owner, other, other_owner, admin, store, product = db

    order = create_order(
        session,
        client,
        store,
        [OrderItemIn(product_id=product.id, qty=1)],
    )

    with pytest.raises(OrderServiceError) as error:
        update_status(
            session,
            order.id,
            admin,
            "shipped",
        )

    assert error.value.status_code == 409


def test_service_requires_caller_owned_transaction(db):
    session, client, owner, other, other_owner, admin, store, product = db

    with pytest.raises(RuntimeError):
        create_order_transaction(
            session,
            client,
            store.id,
            None,
            [OrderItemIn(product_id=product.id, qty=1)],
        )

    with session.begin():
        order = create_order_transaction(
            session,
            client,
            store.id,
            None,
            [OrderItemIn(product_id=product.id, qty=1)],
        )

        assert session.in_transaction()
        assert order.id is not None

    assert not session.in_transaction()


def test_order_schema_rejects_invalid_quantities():
    with pytest.raises(Exception):
        OrderCreate(
            store_id=1,
            items=[{"product_id": 1, "qty": 0}],
        )

    with pytest.raises(Exception):
        OrderCreate(
            store_id=1,
            items=[],
        )


def _validated_postgres_test_url():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        return None

    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.fail(
            "PostgreSQL tests were enabled but TEST_POSTGRES_URL is missing"
        )

    url = make_url(raw_url)

    expected_host = os.environ.get("NOVA_TEST_POSTGRES_HOST")
    expected_database = os.environ.get("NOVA_TEST_POSTGRES_DB")
    expected_user = os.environ.get("NOVA_TEST_POSTGRES_USER")

    if not all([expected_host, expected_database, expected_user]):
        pytest.fail(
            "PostgreSQL tests require NOVA_TEST_POSTGRES_HOST, "
            "NOVA_TEST_POSTGRES_DB and NOVA_TEST_POSTGRES_USER"
        )

    if not url.drivername.startswith("postgresql"):
        pytest.fail("TEST_POSTGRES_URL must use PostgreSQL")

    if url.host != expected_host:
        pytest.fail("PostgreSQL host does not match the explicit test allowlist")

    if url.database != expected_database:
        pytest.fail("PostgreSQL database does not match the explicit test allowlist")

    if url.username != expected_user:
        pytest.fail("PostgreSQL user does not match the explicit test allowlist")

    if "test" not in (url.database or "").lower():
        pytest.fail("PostgreSQL database name must clearly identify a test database")

    return url


def test_postgres_concurrent_orders_never_oversell():
    url = _validated_postgres_test_url()

    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")

    schema_name = f"nova_test_{uuid4().hex}"
    admin_engine = create_engine(url, poolclass=NullPool)

    try:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                f'CREATE SCHEMA "{schema_name}"'
            )
    except Exception:
        admin_engine.dispose()
        raise

    test_engine = create_engine(url, pool_size=5, max_overflow=0)

    @event.listens_for(test_engine, "connect")
    def set_test_schema(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute(f'SET search_path TO "{schema_name}"')
        cursor.close()

    try:
        Base.metadata.create_all(test_engine)

        with Session(test_engine, expire_on_commit=False) as session:
            client = User(
                phone=f"+1{uuid4().int % 10**9:09d}",
                full_name="Concurrent Client",
                hashed_password="x",
                role="client",
            )
            owner = User(
                phone=f"+2{uuid4().int % 10**9:09d}",
                full_name="Concurrent Owner",
                hashed_password="x",
                role="store_owner",
            )
            session.add_all([client, owner])
            session.flush()

            store = Store(
                owner_id=owner.id,
                name="Concurrent Test Shop",
                city="Test City",
                phone="123",
                is_approved=True,
            )
            session.add(store)
            session.flush()

            product = Product(
                store_id=store.id,
                name="Limited Stock",
                category="Test",
                unit="each",
                price=Decimal("10.00"),
                stock_qty=1,
            )
            session.add(product)
            session.commit()

            client_id = client.id
            store_id = store.id
            product_id = product.id

        barrier = threading.Barrier(2)
        outcomes = []
        outcomes_lock = threading.Lock()

        def place_order():
            result = None

            try:
                with Session(test_engine) as session:
                    # Start the transaction before reading the user.
                    with session.begin():
                        user = session.get(User, client_id)
                        barrier.wait(timeout=10)

                        create_order_transaction(
                            session,
                            user,
                            store_id,
                            None,
                            [OrderItemIn(product_id=product_id, qty=1)],
                        )

                result = "success"

            except OrderServiceError as error:
                if error.status_code == 409:
                    result = "insufficient_stock"
                else:
                    result = f"unexpected_service_error:{error.status_code}"

            except Exception as error:
                result = f"unexpected_error:{type(error).__name__}"

            with outcomes_lock:
                outcomes.append(result)

        threads = [
            threading.Thread(target=place_order),
            threading.Thread(target=place_order),
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=30)

        assert all(not thread.is_alive() for thread in threads)
        assert outcomes.count("success") == 1
        assert outcomes.count("insufficient_stock") == 1

        with Session(test_engine) as session:
            saved_stock = session.get(Product, product_id).stock_qty
            saved_orders = session.scalar(
                select(func.count()).select_from(Order)
            )

        assert saved_stock == 0
        assert saved_orders == 1

    finally:
        test_engine.dispose()

        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'
            )

        admin_engine.dispose()
