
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

    if (
        current_company_id is not None
        and current_company_id != normalized_company_id
        and db.in_transaction()
    ):
        raise RuntimeError(
            "Cannot switch tenant context inside an active transaction"
        )

    db.info[_TENANT_CONTEXT_INFO_KEY] = normalized_company_id

    # If a transaction already exists (for example, membership was just
    # checked), set its local GUC now. Otherwise this SELECT begins the
    # transaction and the after_begin hook installs the context.
    db.execute(
        text("SELECT set_config('app.company_id', :company_id, true)"),
        {"company_id": normalized_company_id},
    )
    return True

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
