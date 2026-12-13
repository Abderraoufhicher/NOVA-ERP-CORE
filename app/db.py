
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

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

