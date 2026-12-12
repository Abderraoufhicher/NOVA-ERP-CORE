
import os
import re
from contextvars import ContextVar

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs and tolerate accidental surrounding quotes."""
    url = (url or "").strip()
    if len(url) >= 2 and url[0] == url[-1] and url[0] in (chr(39), chr(34)):
        url = url[1:-1].strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]

    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]

    return url


database_url = normalize_database_url(settings.database_url)

engine = create_engine(
    database_url,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# PostgreSQL row-level security — FAIL-CLOSED tenant context
#
# Defense-in-depth behind application-layer company_id scoping. The
# tenant_isolation policy on the 98 company-scoped tables is:
#
#   company_id::text = nullif(current_setting('app.company_id', true), '')
#   OR current_setting('app.platform_access', true) = 'on'
#   (companies: id::text = ... instead of company_id)
#
# Missing/empty/invalid tenant context therefore exposes NO tenant rows.
# Context is NOT authorization: membership/role checks in the endpoints
# remain mandatory and are what grant access; the GUCs only restrict
# which rows a query can see/write.
#
# The app must ALWAYS set context (this is no longer gated on
# RLS_ENABLED — that variable is deprecated/no-op for context setting;
# enforcement lives in the predicate, and ENABLE+FORCE ROW LEVEL
# SECURITY are set at table level by the migrations):
#
# * Company routes: RLSCompanyContextMiddleware binds the path company.
# * Non-company paths that legitimately span tenants use
#   platform_access_context() — grep for it; every site carries a
#   justification and runs only after credential/authorization checks,
#   around the narrowest query possible.
# * Paths acting on one known company outside a company URL use
#   company_context()/set_company_context().
#
# GUCs are transaction-local (set_config(..., true)) and re-applied on
# every transaction begin, explicitly writing '' when no context is set
# so neither a pooled connection nor a role/database-level setting can
# leak a previous tenant into a request. SQLite is unaffected (no RLS;
# helpers still track contextvars so code paths are identical).
# ---------------------------------------------------------------------------

from contextlib import contextmanager

#: Company id of the current request/task, if any.
current_company_id: ContextVar[str | None] = ContextVar(
    "nova_current_company_id", default=None
)

#: True only inside platform_access_context() (authorized cross-tenant).
current_platform_access: ContextVar[bool] = ContextVar(
    "nova_current_platform_access", default=False
)

_COMPANY_PATH_RE = re.compile(r"/companies/([^/]+)/")


def rls_enabled() -> bool:
    """Deprecated: RLS_ENABLED no longer gates context setting.

    Kept for backward-compatible imports/config reading. Fail-closed
    predicates enforce regardless; context is always set on PostgreSQL.
    """
    return os.getenv("RLS_ENABLED", "").strip().lower() in (
        "true", "1", "yes", "on",
    )


def company_id_from_path(path: str) -> str | None:
    match = _COMPANY_PATH_RE.search(path or "")
    return match.group(1) if match else None


def _apply_context_to_connection(connection) -> None:
    """Write both GUCs transaction-locally from the contextvars.

    Always writes (empty string when unset) so inherited role/database
    settings or a reused pooled connection cannot supply stale context.
    """
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        text(
            "SELECT set_config('app.company_id', :company_id, true), "
            "set_config('app.platform_access', :platform_access, true)"
        ),
        {
            "company_id": current_company_id.get() or "",
            "platform_access": "on" if current_platform_access.get() else "",
        },
    )


def _apply_context_to_session(db: Session) -> None:
    """Apply current contextvars to the session's live transaction.

    Needed when context is established mid-request (after auth), when
    after_begin has already fired. On PostgreSQL, db.connection()
    begins a transaction if none is active (after_begin then applies
    the contextvars); if one is active we set_config on it directly.
    No-op on SQLite.
    """
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return
    _apply_context_to_connection(db.connection())


def _restore_context_to_session(db: Session) -> None:
    """Best-effort GUC restore; never mask an in-flight error.

    If the transaction already failed, set_config would raise
    InFailedSqlTransaction; the caller is about to roll back, and the
    next transaction's after_begin re-applies contextvars anyway.
    """
    try:
        _apply_context_to_session(db)
    except Exception:
        pass


def set_company_context(db: Session, company_id: str | None) -> None:
    """Bind tenant context for the rest of this request/task.

    For handlers acting on one known company outside a company URL
    (body/payload company, newly created company, device connector).
    The middleware resets contextvars at request end; background code
    should prefer the company_context() context manager.
    """
    current_company_id.set(str(company_id) if company_id else None)
    _apply_context_to_session(db)


@contextmanager
def company_context(db: Session, company_id: str | None):
    """Scope tenant context to a block, restoring the previous value."""
    token = current_company_id.set(str(company_id) if company_id else None)
    try:
        _apply_context_to_session(db)
        yield
    finally:
        current_company_id.reset(token)
        _restore_context_to_session(db)


@contextmanager
def platform_access_context(db: Session, *, justification: str):
    """Authorized cross-tenant access for one narrow operation.

    Sets app.platform_access='on' (policy bypass branch) only inside
    this block. Callers MUST have already authenticated and authorized
    the actor for the cross-tenant operation, and MUST keep the block
    around the narrowest query/mutation possible — queries inside must
    still be explicitly scoped (e.g. by user_id) in application code.
    ``justification`` is required so every site is grep-able/auditable.
    """
    if not justification or not justification.strip():
        raise ValueError("platform_access_context requires a justification")
    token = current_platform_access.set(True)
    try:
        _apply_context_to_session(db)
        yield
    finally:
        current_platform_access.reset(token)
        _restore_context_to_session(db)


def grant_platform_access(db: Session, *, justification: str) -> None:
    """Platform access for the remainder of this request/task.

    Only for handlers that are cross-tenant by design and have already
    completed platform-owner/delegate authorization (platform-admin).
    Middleware resets the contextvar at request end; background code
    must use platform_access_context() instead. Justification required
    for auditability, as with platform_access_context().
    """
    if not justification or not justification.strip():
        raise ValueError("grant_platform_access requires a justification")
    current_platform_access.set(True)
    _apply_context_to_session(db)


class RLSCompanyContextMiddleware:
    """Pure-ASGI middleware: bind path company + reset platform access.

    Pure ASGI (not BaseHTTPMiddleware) so contextvars are set in the
    same context the endpoint runs in; anyio propagates them to the
    threadpool for sync endpoints. Always active (not env-gated):
    fail-closed policies need context on every request, and paths
    without a company explicitly get none. The path value never grants
    access by itself — membership checks still run server-side.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        # Force-clear rather than token-restore: ambient context leaked by
        # earlier non-request code must never carry into a request, and
        # handler-established context must never carry out of one.
        current_company_id.set(company_id_from_path(scope.get("path", "")))
        current_platform_access.set(False)
        try:
            await self.app(scope, receive, send)
        finally:
            current_platform_access.set(False)
            current_company_id.set(None)


@event.listens_for(Session, "after_begin")
def _apply_rls_context_setting(session, transaction, connection):
    """Set tenant GUCs transaction-locally on every PostgreSQL txn.

    Fires again after each commit/rollback beginning a new transaction
    within the same request, so pooled connections never leak context.
    """
    _apply_context_to_connection(connection)
