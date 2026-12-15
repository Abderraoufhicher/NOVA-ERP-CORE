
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


def assert_runtime_role_is_not_privileged(database_engine=engine) -> None:
    """Refuse PostgreSQL API startup when credentials can bypass tenant RLS.

    Checks the login and active roles plus inherited memberships. SQLite and
    other local development engines are unaffected.
    """
    if database_engine.dialect.name != "postgresql":
        return

    query = text(
        """
        WITH RECURSIVE reachable_roles(oid) AS (
            SELECT oid FROM pg_roles
            WHERE rolname IN (session_user, current_user)
            UNION
            SELECT membership.roleid
            FROM pg_auth_members AS membership
            JOIN reachable_roles AS reachable
              ON membership.member = reachable.oid
        )
        SELECT
            session_user,
            current_user,
            EXISTS (
                SELECT 1
                FROM pg_roles AS role
                JOIN reachable_roles AS reachable ON reachable.oid = role.oid
                WHERE role.rolsuper OR role.rolbypassrls
            )
        """
    )
    with database_engine.connect() as connection:
        role = connection.execute(query).one_or_none()

    if role is None:
        raise RuntimeError(
            "NOVA database runtime role could not be verified; refusing to start."
        )

    login_role, active_role, has_privileged_membership = role
    if bool(has_privileged_membership):
        raise RuntimeError(
            "NOVA database credentials are over-privileged "
            f"(login={login_role}, active={active_role}); application credentials "
            "must not be superuser, have BYPASSRLS, or inherit either privilege. "
            "Use separate least-privilege runtime credentials and a migration login."
        )



_ACTOR_CONTEXT_INFO_KEY = "nova.actor_user_id"
_TENANT_CONTEXT_INFO_KEY = "nova.tenant_company_id"


@event.listens_for(Session, "after_begin")
def _apply_transaction_local_security_context(session, transaction, connection):
    """Reapply verified actor and tenant contexts in every PostgreSQL transaction."""
    if connection.dialect.name != "postgresql":
        return

    actor_user_id = session.info.get(_ACTOR_CONTEXT_INFO_KEY)
    if actor_user_id is not None:
        connection.execute(
            text("SELECT set_config('app.user_id', :user_id, true)"),
            {"user_id": str(actor_user_id)},
        )

    company_id = session.info.get(_TENANT_CONTEXT_INFO_KEY)
    if company_id is not None:
        connection.execute(
            text("SELECT set_config('app.company_id', :company_id, true)"),
            {"company_id": company_id},
        )


def set_actor_context(db: Session, user_id: int) -> bool:
    """Bind a Session to one authenticated actor for membership resolution.

    Call only with the internal ID from a successfully authenticated User.
    The actor cannot be changed during the lifetime of this Session. The
    PostgreSQL setting is transaction-local and is never stored on a pooled
    connection.
    """
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("A positive authenticated user_id is required")

    if db.get_bind().dialect.name != "postgresql":
        return False

    current_user_id = db.info.get(_ACTOR_CONTEXT_INFO_KEY)
    if current_user_id is not None and current_user_id != user_id:
        raise RuntimeError("Cannot change authenticated actor within one Session")

    db.info[_ACTOR_CONTEXT_INFO_KEY] = user_id
    db.execute(
        text("SELECT set_config('app.user_id', :user_id, true)"),
        {"user_id": str(user_id)},
    )
    return True


def set_tenant_context(db: Session, company_id: str) -> bool:
    """Set a verified company scope on this Session, never on the pooled connection.

    Call only after the caller has validated active membership or an equivalent
    trusted service authorization. PostgreSQL transaction-local state is
    re-applied after commits by the Session after_begin hook. Non-PostgreSQL
    backends return False and do not pretend to enforce tenant isolation.
    """
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A non-empty verified company_id is required")

    if db.get_bind().dialect.name != "postgresql":
        return False

    normalized_company_id = company_id.strip()
    current_company_id = db.info.get(_TENANT_CONTEXT_INFO_KEY)

    if current_company_id is not None and current_company_id != normalized_company_id:
        # A Session is request-scoped and must remain bound to one tenant for
        # its entire lifetime. Allowing a switch after commit could expose
        # previously loaded ORM objects under a different tenant context.
        raise RuntimeError("Cannot change tenant context within one Session")

    db.info[_TENANT_CONTEXT_INFO_KEY] = normalized_company_id

    # If a transaction already exists (for example, membership was just
    # checked), set its local GUC now. Otherwise this SELECT begins the
    # transaction and the after_begin hook installs the context.
    db.execute(
        text("SELECT set_config('app.company_id', :company_id, true)"),
        {"company_id": normalized_company_id},
    )
    return True
