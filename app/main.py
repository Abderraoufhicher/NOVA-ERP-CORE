
import json
from contextlib import asynccontextmanager
import os
import time
from collections import defaultdict, deque
from hashlib import sha256
from threading import Lock, Thread

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime

from sqlalchemy import select, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

from app.auth_router import router as auth_router
from app.auth_2fa import router as auth_2fa_router
from app.models import UserSecurity  # noqa: F401
from app.company_registration import router as company_registration_router
from app.token_router import router as token_router
from app.procurement.router import router as procurement_router, require_company_module_access, has_company_module_write_permission
from app.procurement.agent_service import router as agent_service_router
from app.procurement.members import router as members_router
from app.procurement.hr_workflow import router as hr_workflow_router
from app.procurement.rfq_router import router as rfq_router
from app.procurement.quotations import router as quotations_router
from app.procurement.awards import router as awards_router
from app.procurement.purchase_orders import router as purchase_orders_router
from app.procurement.manual_purchase_orders import (
    router as manual_purchase_orders_router,
)
from app.procurement.purchase_order_audit import (
    router as purchase_order_audit_router,
)
from app.procurement.inventory import router as inventory_router
from app.procurement.accounts import router as accounts_router
from app.procurement.accounting_ai_audit import router as accounting_ai_audit_router, _run_and_persist as run_accounting_ai_audit, _request_agent_assessments
from app.procurement.general_ledger import router as general_ledger_router
from app.procurement.ar import router as accounts_receivable_router
from app.procurement.banking import router as banking_router
from app.procurement.bank_fx_revaluation import router as bank_fx_revaluation_router
from app.procurement.tax import router as tax_router
from app.procurement.payroll import router as payroll_router
from app.procurement.opening_balances import router as opening_balances_router
from app.procurement import tax_models as tax_models  # noqa: F401
from app.procurement import general_ledger_models as general_ledger_models  # noqa: F401
from app.procurement.email_senders import router as email_senders_router
from app.procurement.agent_control import router as agent_control_router
from app.procurement.developer import router as developer_router
from app.procurement.developer_extensions import router as developer_extensions_router
from app.procurement.developer_runner import router as developer_runner_router
from app.procurement.infrastructure import router as infrastructure_router
from app.procurement.infrastructure_planning import router as infrastructure_planning_router
from app.procurement.infrastructure_execution import router as infrastructure_execution_router
from app.procurement.copilot import router as copilot_router
from app.procurement import copilot_models as copilot_models  # noqa: F401
from app.procurement import developer_models as developer_models  # noqa: F401
from app.procurement import infrastructure as infrastructure_models  # noqa: F401
from app.procurement.materials import router as material_catalog_router
from app.user_preferences import router as user_preferences_router
from app.platform_admin import router as platform_admin_router
from app.platform_admin_models import PlatformAdminGrant  # noqa: F401
from app.procurement.accounts_models import AccountsInvoice, ChequeRequest, ChequeRequestAttachment  # noqa: F401

from app.config import settings
from app.db import (
    Base, engine, get_db, SessionLocal,
    set_actor_context, set_tenant_context,
    assert_runtime_role_is_not_privileged,
)
from app.models import AgentEvent, Order, Product, Store, User
from app.procurement.models import CompanyMembership, ProcurementRFQ
from app.order_service import (
    OrderServiceError,
    create_order_transaction,
    update_order_status_transaction,
)
from app.schemas import (
    OrderCreate,
    OrderOut,
    OrderStatusUpdate,
    ProductCreate,
    ProductOut,
    PublicProductOut,
    PublicStoreOut,
    StoreCreate,
    StoreOut,
    AgentEventCreate,
    AgentEventOut,
)
from app.security import get_current_user, require_roles, _get_redis_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize resources without allowing unsafe PostgreSQL runtime credentials."""
    # RLS never constrains superusers or roles with BYPASSRLS. Refuse to serve
    # requests until the API uses a least-privilege PostgreSQL login.
    assert_runtime_role_is_not_privileged(engine)
    if engine.dialect.name == "postgresql":
        # PostgreSQL schema changes are owned by Alembic, never create_all().
        alembic_config = AlembicConfig("alembic.ini")
        migration_script = ScriptDirectory.from_config(alembic_config)
        expected_heads = set(migration_script.get_heads())
        with engine.connect() as connection:
            if not inspect(connection).has_table("alembic_version"):
                raise RuntimeError(
                    "NOVA PostgreSQL database has no Alembic version table; "
                    "run 'alembic upgrade head' before starting the API."
                )
            applied_heads = set(
                connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
            )
            inspector = inspect(connection)
            missing_tables = sorted(
                table.fullname
                for table in Base.metadata.sorted_tables
                if not inspector.has_table(table.name, schema=table.schema)
            )
        if applied_heads != expected_heads:
            raise RuntimeError(
                "NOVA PostgreSQL migrations are not at the repository heads; "
                f"applied={sorted(applied_heads)}, expected={sorted(expected_heads)}. "
                "Run 'alembic upgrade head' before starting the API."
            )
        if missing_tables:
            preview = ", ".join(missing_tables)
            raise RuntimeError(
                "NOVA PostgreSQL schema is missing "
                f"{len(missing_tables)} application tables registered in SQLAlchemy "
                f"metadata: {preview}. Adopt/create these tables through reviewed "
                "Alembic migrations."
            )
    else:
        # SQLite/local development keeps disposable ORM schema creation.
        Base.metadata.create_all(bind=engine)
    if os.getenv("AGENTS_SERVICE_AUTO_SEED", "").lower() == "true":
        from scripts.seed_agent_service import main as seed_agent_service
        seed_agent_service()
    yield


app = FastAPI(
    title="Nova Platform API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
    # Preserve compatibility with legacy clients that omit the JSON Content-Type header.
    strict_content_type=False,
)


def _audit_accounting_company_in_background(company_id: str) -> None:
    try:
        with SessionLocal() as audit_db:
            result = run_accounting_ai_audit(audit_db, company_id, trigger="event")
            if result.get("findings_count"):
                _request_agent_assessments(audit_db, company_id, language="ar", force=False)
    except Exception:
        import logging
        logging.getLogger("nova.accounting_ai_audit").exception(
            "Event-triggered accounting audit failed for company=%s", company_id
        )

@app.middleware("http")
async def trigger_accounting_ai_audit_after_finance_write(request: Request, call_next):
    """Refresh accounting findings after successful company finance mutations."""
    response = await call_next(request)
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"} or not (200 <= response.status_code < 300):
        return response
    parts = request.url.path.strip("/").split("/")
    finance_modules = {
        "accounts", "ledger", "banking", "tax", "receivables",
        "people-finance", "payroll", "opening-balances", "opening-balance-batches",
    }
    if len(parts) < 4 or parts[0] != "procurement" or parts[1] != "companies" or parts[3] not in finance_modules:
        return response
    company_id = parts[2]
    # Run the full scan and optional Fetch.ai explanation off the request path.
    # The scheduled sweep retries any scan that is missed during process shutdown.
    Thread(
        target=_audit_accounting_company_in_background,
        args=(company_id,),
        daemon=True,
    ).start()
    return response

# Authentication
app.include_router(auth_router)
app.include_router(auth_2fa_router)
app.include_router(company_registration_router)
app.include_router(token_router)

# Procurement
app.include_router(procurement_router, dependencies=[Depends(require_company_module_access("procurement"))])
app.include_router(agent_service_router)
app.include_router(members_router)
app.include_router(hr_workflow_router, dependencies=[Depends(require_company_module_access("hr"))])
app.include_router(rfq_router, dependencies=[Depends(require_company_module_access("procurement"))])
app.include_router(quotations_router, dependencies=[Depends(require_company_module_access("procurement"))])
app.include_router(inventory_router, dependencies=[Depends(require_company_module_access("inventory"))])
app.include_router(accounts_router, dependencies=[Depends(require_company_module_access("accounts"))])
app.include_router(accounting_ai_audit_router, dependencies=[Depends(require_company_module_access("accounts"))])
app.include_router(general_ledger_router, dependencies=[Depends(require_company_module_access("general_ledger"))])
app.include_router(accounts_receivable_router, dependencies=[Depends(require_company_module_access("accounts_receivable"))])
app.include_router(banking_router, dependencies=[Depends(require_company_module_access("banking"))])
app.include_router(bank_fx_revaluation_router, dependencies=[Depends(require_company_module_access("banking"))])
app.include_router(tax_router, dependencies=[Depends(require_company_module_access("tax"))])
app.include_router(payroll_router, dependencies=[Depends(require_company_module_access("payroll"))])
app.include_router(opening_balances_router, dependencies=[Depends(require_company_module_access("opening_balances"))])
app.include_router(email_senders_router, dependencies=[Depends(require_company_module_access("email"))])
app.include_router(agent_control_router, dependencies=[Depends(require_company_module_access("agents"))])
app.include_router(developer_router, dependencies=[Depends(require_company_module_access("developer"))])
app.include_router(developer_extensions_router, dependencies=[Depends(require_company_module_access("developer"))])
app.include_router(developer_runner_router, dependencies=[Depends(require_company_module_access("developer"))])
app.include_router(infrastructure_router, dependencies=[Depends(require_company_module_access("infrastructure"))])
app.include_router(infrastructure_planning_router, dependencies=[Depends(require_company_module_access("infrastructure"))])
app.include_router(infrastructure_execution_router, dependencies=[Depends(require_company_module_access("infrastructure"))])
app.include_router(copilot_router, dependencies=[Depends(require_company_module_access("copilot"))])
app.include_router(material_catalog_router, dependencies=[Depends(require_company_module_access("items"))])
app.include_router(user_preferences_router)
app.include_router(platform_admin_router)

# Supplier award decisions and approval workflow
app.include_router(awards_router, prefix="/procurement", dependencies=[Depends(require_company_module_access("procurement"))])

# Purchase orders generated from approved awards
app.include_router(purchase_orders_router, dependencies=[Depends(require_company_module_access("purchase_orders"))])

# Manual purchase orders independent from RFQ and awards
app.include_router(manual_purchase_orders_router, dependencies=[Depends(require_company_module_access("purchase_orders"))])

# Purchase order audit history
app.include_router(purchase_order_audit_router, dependencies=[Depends(require_company_module_access("purchase_orders"))])


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "X-API-Key",
        "X-Requested-With",
    ],
    allow_credentials="*" not in settings.allowed_origins,
)


_request_buckets: dict[str, deque[float]] = defaultdict(deque)
_request_buckets_lock = Lock()
_REQUEST_LIMIT = settings.api_rate_limit_requests
_REQUEST_WINDOW_SECONDS = settings.api_rate_limit_window_seconds
_REQUEST_RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""


def _apply_security_headers(response, request: Request):
    """Apply browser-facing defense-in-depth headers to API responses."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.url.path.startswith(("/auth", "/tokens", "/procurement", "/agents")):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Pragma", "no-cache")
    return response


def _route_uses_explicit_pagination(request: Request) -> bool:
    """Avoid re-slicing lists already paginated by their FastAPI route."""
    route = request.scope.get("route")
    dependant = getattr(route, "dependant", None)
    query_params = getattr(dependant, "query_params", ())
    return any(
        getattr(parameter, "name", None) in {"limit", "offset"}
        for parameter in query_params
    )


@app.middleware("http")
async def rate_limit_and_paginate(request: Request, call_next):
    """Configurable per-credential/IP limits, shared through Redis when configured."""
    remaining = _REQUEST_LIMIT
    reset = _REQUEST_WINDOW_SECONDS
    if request.method != "OPTIONS":
        authorization = request.headers.get("authorization", "")
        api_key = request.headers.get("X-API-Key", "")
        if api_key:
            raw_identity = "api-key:" + api_key
        elif authorization.lower().startswith("bearer "):
            raw_identity = "bearer:" + authorization[7:].strip()
        else:
            raw_identity = "ip:" + (request.client.host if request.client else "unknown")
        identity = sha256(raw_identity.encode("utf-8")).hexdigest()
        now = time.time()
        redis_client = _get_redis_client()
        redis_count = None
        redis_ttl = None
        if redis_client is not None:
            try:
                redis_count, redis_ttl = redis_client.eval(
                    _REQUEST_RATE_LIMIT_SCRIPT,
                    1,
                    "nova:api:rate:" + identity,
                    _REQUEST_WINDOW_SECONDS,
                )
            except Exception:
                # Keep the service available; local throttling remains active if Redis is down.
                redis_count = None
        if redis_count is not None:
            count = int(redis_count)
            reset = max(1, int(redis_ttl or _REQUEST_WINDOW_SECONDS))
            remaining = max(0, _REQUEST_LIMIT - count)
        else:
            with _request_buckets_lock:
                bucket = _request_buckets[identity]
                while bucket and bucket[0] <= now - _REQUEST_WINDOW_SECONDS:
                    bucket.popleft()
                bucket.append(now)
                count = len(bucket)
                reset = max(1, int(_REQUEST_WINDOW_SECONDS - (now - bucket[0])))
                remaining = max(0, _REQUEST_LIMIT - count)
        if count > _REQUEST_LIMIT:
            limit_headers = {
                "Retry-After": str(reset),
                "X-RateLimit-Limit": str(_REQUEST_LIMIT),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(int(now + reset)),
            }
            origin = request.headers.get("origin")
            if origin and ("*" in settings.allowed_origins or origin in settings.allowed_origins):
                limit_headers["Access-Control-Allow-Origin"] = (
                    "*" if "*" in settings.allowed_origins else origin
                )
                limit_headers["Vary"] = "Origin"
                if "*" not in settings.allowed_origins:
                    limit_headers["Access-Control-Allow-Credentials"] = "true"
            limited = JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Try again shortly."},
                headers=limit_headers,
            )
            return _apply_security_headers(limited, request)

    response = await call_next(request)

    if request.method != "OPTIONS":
        response.headers["X-RateLimit-Limit"] = str(_REQUEST_LIMIT)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(int(time.time() + reset))

    if (
        request.url.path.startswith("/procurement")
        or request.url.path == "/agents/events"
    ) and "application/json" in response.headers.get("content-type", ""):
        try:
            body = b"".join([chunk async for chunk in response.body_iterator])
            data = json.loads(body)
            headers = dict(response.headers)
            headers.pop("content-length", None)
            headers.pop("content-type", None)
            if isinstance(data, list) and not _route_uses_explicit_pagination(request):
                total = len(data)
                try:
                    limit = int(request.query_params.get("limit", "50"))
                    offset = int(request.query_params.get("offset", "0"))
                except ValueError:
                    return _apply_security_headers(JSONResponse(status_code=422, content={"detail": "limit and offset must be integers"}), request)
                limit = max(1, min(limit, 200))
                offset = max(0, offset)
                data = data[offset:offset + limit]
                headers["X-Total-Count"] = str(total)
                links = [f"<{request.url.include_query_params(limit=limit, offset=offset)}>; rel=self"]
                if offset > 0:
                    previous = max(0, offset - limit)
                    links.append(f"<{request.url.include_query_params(limit=limit, offset=previous)}>; rel=prev")
                if offset + limit < total:
                    links.append(f"<{request.url.include_query_params(limit=limit, offset=offset + limit)}>; rel=next")
                headers["Link"] = ", ".join(links)
            response = JSONResponse(
                content=data,
                status_code=response.status_code,
                headers=headers,
            )
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
            pass
    return _apply_security_headers(response, request)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok"}




# =========================================================
# STORES
# =========================================================

@app.post("/stores", response_model=StoreOut)
def create_store(
    data: StoreCreate,
    user: User = Depends(
        require_roles("store_owner", "admin")
    ),
    db: Session = Depends(get_db),
):
    store = Store(
        **data.model_dump(),
        owner_id=user.id,
        is_approved=user.role == "admin",
    )

    db.add(store)
    db.commit()
    db.refresh(store)

    return store


@app.get("/stores", response_model=list[PublicStoreOut])
def list_stores(
    city: str | None = None,
    db: Session = Depends(get_db),
):
    query = select(Store).where(
        Store.is_approved.is_(True)
    )

    if city:
        query = query.where(Store.city == city)

    return list(db.scalars(query))


@app.get("/stores/{store_id}", response_model=PublicStoreOut)
def get_store(
    store_id: int,
    db: Session = Depends(get_db),
):
    store = db.get(Store, store_id)

    if not store or not store.is_approved:
        raise HTTPException(
            status_code=404,
            detail="Store not found",
        )

    return store


# =========================================================
# PRODUCTS
# =========================================================

@app.post(
    "/stores/{store_id}/products",
    response_model=ProductOut,
)
def create_product(
    store_id: int,
    data: ProductCreate,
    user: User = Depends(
        require_roles("store_owner", "admin")
    ),
    db: Session = Depends(get_db),
):
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        raise HTTPException(status_code=403, detail="The platform owner cannot inspect or manage private business records.")

    store = db.get(Store, store_id)

    if not store:
        raise HTTPException(
            status_code=404,
            detail="Store not found",
        )

    if store.owner_id != user.id and user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Not your store",
        )

    product = Product(
        **data.model_dump(),
        store_id=store_id,
    )

    db.add(product)
    db.commit()
    db.refresh(product)

    return product


@app.get(
    "/stores/{store_id}/products",
    response_model=list[PublicProductOut],
)
def list_products(
    store_id: int,
    db: Session = Depends(get_db),
):
    store = db.get(Store, store_id)

    if not store or not store.is_approved:
        raise HTTPException(
            status_code=404,
            detail="Store not found",
        )

    return list(
        db.scalars(
            select(Product).where(
                Product.store_id == store_id
            )
        )
    )


@app.get("/products", response_model=list[PublicProductOut])
def search_products(
    q: str | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
):
    query = (
        select(Product)
        .join(Store)
        .where(Store.is_approved.is_(True))
    )

    if q:
        query = query.where(
            Product.name.ilike(f"%{q}%")
        )

    if category:
        query = query.where(
            Product.category == category
        )

    return list(db.scalars(query))


# =========================================================
# ORDERS
# =========================================================

@app.post(
    "/orders",
    response_model=OrderOut,
    status_code=201,
)
def create_order(
    data: OrderCreate,
    user: User = Depends(require_roles("client")),
    db: Session = Depends(get_db),
):
    try:
        order = create_order_transaction(
            db,
            user,
            data.store_id,
            data.note,
            data.items,
        )

        response = OrderOut.model_validate(order)
        db.commit()

        return response

    except OrderServiceError as error:
        db.rollback()

        raise HTTPException(
            status_code=error.status_code,
            detail=error.detail,
        )

    except Exception:
        db.rollback()
        raise


@app.get("/orders", response_model=list[OrderOut])
def list_my_orders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(Order)

    if user.role == "store_owner":
        query = query.where(
            Order.store_id.in_(
                select(Store.id).where(
                    Store.owner_id == user.id
                )
            )
        )

    elif user.role != "admin":
        query = query.where(
            Order.client_id == user.id
        )

    return list(
        db.scalars(
            query.order_by(
                Order.created_at.desc(),
                Order.id.desc(),
            )
        )
    )


@app.patch(
    "/orders/{order_id}/status",
    response_model=OrderOut,
)
def update_status(
    order_id: int,
    data: OrderStatusUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        order = update_order_status_transaction(
            db,
            order_id,
            user,
            data.status,
        )

        response = OrderOut.model_validate(order)
        db.commit()

        return response

    except OrderServiceError as error:
        db.rollback()

        raise HTTPException(
            status_code=error.status_code,
            detail=error.detail,
        )

    except Exception:
        db.rollback()
        raise


# =========================================================
# ADMIN
# =========================================================

@app.get(
    "/admin/stores",
    response_model=list[StoreOut],
)
def admin_pending(
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            select(Store).where(
                Store.is_approved.is_(False)
            )
        )
    )


@app.patch(
    "/admin/stores/{store_id}/approve",
    response_model=StoreOut,
)
def admin_approve_store(
    store_id: int,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    store = db.get(Store, store_id)

    if not store:
        raise HTTPException(
            status_code=404,
            detail="Store not found",
        )

    store.is_approved = True

    db.commit()
    db.refresh(store)

    return store


# =========================================================
# PROCUREMENT AGENT EVENT INGESTION
# =========================================================

@app.get(
    "/agents/events",
    response_model=list[AgentEventOut],
    tags=["Procurement Agents"],
    dependencies=[Depends(require_company_module_access("agents"))],
)
def list_agent_events(
    request: Request,
    company_id: str | None = None,
    since: datetime | None = None,
    event_type: str | None = None,
    status: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read events only for companies where the caller has active procurement access."""
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        raise HTTPException(status_code=403, detail="The platform owner cannot access private company events.")
    set_actor_context(db, user.id)
    memberships = db.scalars(
        select(CompanyMembership).where(
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True),
        )
    ).all()
    legacy_agent_roles = {"company_admin", "procurement_manager", "procurement_user"}
    company_ids = [
        membership.company_id
        for membership in memberships
        if (
            membership.role in legacy_agent_roles
            and membership.visible_modules is None
        )
        or membership.role == "company_admin_limited"
        or "agents" in (membership.visible_modules or [])
    ]
    if company_id:
        company_ids = [item for item in company_ids if item == company_id]
    if company_id and not company_ids:
        raise HTTPException(status_code=403, detail="Active procurement company membership is required")
    if not company_ids:
        return []

    # RLS has one active company scope per transaction. Read each authorized
    # company in its own transaction instead of relying on a broad IN query.
    events = []
    for authorized_company_id in company_ids:
        require_company_module_access("agents")(
            request=request,
            company_id=authorized_company_id,
            db=db,
            user=user,
        )
        query = select(AgentEvent).where(
            AgentEvent.company_id == authorized_company_id
        )
        if since is not None:
            query = query.where(AgentEvent.created_at >= since)
        if event_type:
            query = query.where(AgentEvent.event_type == event_type)
        if status:
            query = query.where(AgentEvent.payload["status"].as_string() == status)
        rows = db.scalars(
            query.order_by(AgentEvent.created_at.desc(), AgentEvent.id.desc())
        ).all()
        # Copy response fields before commit expires ORM instances and before
        # the next company scope is installed on this Session.
        events.extend({
            "id": row.id,
            "company_id": row.company_id,
            "event_key": row.event_key,
            "event_type": row.event_type,
            "request_id": row.request_id,
            "rfq_id": row.rfq_id,
            "source_agent": row.source_agent,
            "payload": row.payload,
            "created_at": row.created_at,
        } for row in rows)
        db.commit()

    return sorted(
        events,
        key=lambda event: (event["created_at"], event["id"]),
        reverse=True,
    )


@app.post(
    "/agents/events",
    response_model=AgentEventOut,
    status_code=201,
    tags=["Procurement Agents"],
)
def ingest_agent_event(
    payload: AgentEventCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist an idempotent agent event, scoped to a company the JWT user belongs to."""
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        raise HTTPException(status_code=403, detail="The platform owner cannot access private company events.")
    require_company_module_access("agents")(
        request=request,
        company_id=payload.company_id,
        db=db,
        user=user,
    )
    set_actor_context(db, user.id)
    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == payload.company_id,
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True),
        )
    )
    if membership is None or (
        membership.role not in ("company_admin", "procurement_manager", "procurement_user")
        and not has_company_module_write_permission(db, payload.company_id, "agents")
    ):
        raise HTTPException(status_code=403, detail="Active procurement company membership is required")

    set_tenant_context(db, payload.company_id)

    if payload.rfq_id is not None:
        rfq_exists = db.scalar(
            select(ProcurementRFQ.id).where(
                ProcurementRFQ.id == payload.rfq_id,
                ProcurementRFQ.company_id == payload.company_id,
            )
        )
        if rfq_exists is None:
            raise HTTPException(status_code=404, detail="RFQ not found in the event company")

    existing = db.scalar(
        select(AgentEvent).where(
            AgentEvent.company_id == payload.company_id,
            AgentEvent.event_key == payload.event_key,
        )
    )
    if existing is not None:
        same_event = (
            existing.event_type == payload.event_type
            and existing.request_id == payload.request_id
            and existing.rfq_id == payload.rfq_id
            and existing.source_agent == payload.source_agent
            and existing.payload == payload.payload
        )
        if not same_event:
            raise HTTPException(status_code=409, detail="Event key was already used for a different event")
        return existing

    event = AgentEvent(
        company_id=payload.company_id,
        event_key=payload.event_key,
        event_type=payload.event_type,
        request_id=payload.request_id,
        rfq_id=payload.rfq_id,
        source_agent=payload.source_agent,
        payload=payload.payload,
    )
    db.add(event)
    try:
        db.commit()
        db.refresh(event)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(AgentEvent).where(
                AgentEvent.company_id == payload.company_id,
                AgentEvent.event_key == payload.event_key,
            )
        )
        if existing is None:
            raise
        if (
            existing.event_type != payload.event_type
            or existing.request_id != payload.request_id
            or existing.rfq_id != payload.rfq_id
            or existing.source_agent != payload.source_agent
            or existing.payload != payload.payload
        ):
            raise HTTPException(status_code=409, detail="Event key was already used for a different event")
        return existing
    return event
