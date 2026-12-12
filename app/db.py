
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
# PostgreSQL row-level security (opt-in rollout, batch 4)
#
# Defense-in-depth behind the application-layer company_id scoping. The
# migration rls20261212a installs a tenant_isolation policy on every
# company-scoped table: rows are visible/writable only when the
# transaction-local setting app.company_id is unset/empty (platform, auth
# and background paths) or equals the row's company_id.
#
# Everything here is a no-op unless RLS_ENABLED is truthy, so deploying
# this code changes nothing until an operator enables it after staging
# verification (see the migration docstring for the rollout checklist).
# SQLite (tests/local) is never affected.
# ---------------------------------------------------------------------------

#: Company id of the current request, set by RLSCompanyContextMiddleware.
current_company_id: ContextVar[str | None] = ContextVar(
    "nova_current_company_id", default=None
)

_COMPANY_PATH_RE = re.compile(r"/companies/([^/]+)/")


def rls_enabled() -> bool:
    return os.getenv("RLS_ENABLED", "").strip().lower() in (
        "true", "1", "yes", "on",
    )


def company_id_from_path(path: str) -> str | None:
    match = _COMPANY_PATH_RE.search(path or "")
    return match.group(1) if match else None


class RLSCompanyContextMiddleware:
    """Pure-ASGI middleware: bind the path company id to a contextvar.

    Pure ASGI (not BaseHTTPMiddleware) so the contextvar is set in the
    same context the endpoint runs in; anyio propagates it to the
    threadpool for sync endpoints. The value comes from the URL path
    only — it never grants access by itself: membership checks still run
    server-side, and RLS merely restricts rows to that same company.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not rls_enabled():
            await self.app(scope, receive, send)
            return
        token = current_company_id.set(company_id_from_path(scope.get("path", "")))
        try:
            await self.app(scope, receive, send)
        finally:
            current_company_id.reset(token)


@event.listens_for(Session, "after_begin")
def _apply_rls_company_setting(session, transaction, connection):
    """Set app.company_id transaction-locally on PostgreSQL.

    set_config(..., true) scopes the setting to the current transaction,
    so pooled connections never leak a company context into the next
    request. Fires again after each commit/rollback that begins a new
    transaction within the same request.
    """
    if not rls_enabled() or connection.dialect.name != "postgresql":
        return
    company_id = current_company_id.get()
    if not company_id:
        return
    connection.execute(
        text("SELECT set_config('app.company_id', :company_id, true)"),
        {"company_id": company_id},
    )
