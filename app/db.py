
from sqlalchemy import create_engine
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
    """Fail closed when PostgreSQL runtime credentials can bypass row security.

    PostgreSQL superusers and roles with BYPASSRLS ignore row-level security,
    including FORCE ROW LEVEL SECURITY. SQLite and other local test backends
    do not expose PostgreSQL role attributes and are intentionally unaffected.
    """
    if database_engine.dialect.name != "postgresql":
        return

    query = text(
        "SELECT current_user, rolsuper, rolbypassrls "
        "FROM pg_roles WHERE rolname = current_user"
    )
    with database_engine.connect() as connection:
        role = connection.execute(query).one_or_none()

    if role is None:
        raise RuntimeError(
            "NOVA database runtime role could not be verified; refusing to start."
        )

    role_name, is_superuser, bypasses_rls = role
    if bool(is_superuser) or bool(bypasses_rls):
        raise RuntimeError(
            "NOVA database runtime role is over-privileged "
            f"({role_name}); application credentials must be a non-superuser "
            "role without BYPASSRLS. Keep schema migrations on a separate "
            "privileged credential."
        )
