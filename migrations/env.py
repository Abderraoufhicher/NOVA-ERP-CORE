
"""Alembic environment for NOVA database migrations."""

from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import create_engine, inspect, pool
from sqlalchemy.engine import make_url

from app.config import settings
from app.db import Base, database_url, resolve_migration_database_url

# Migrations may use a privileged, one-shot credential separate from the API role.
# DATABASE_URL remains required for application settings and is the safe fallback.
migration_database_url = resolve_migration_database_url(
    database_url, os.getenv("MIGRATION_DATABASE_URL")
)

# Import all models so SQLAlchemy registers every table.
from app import models as legacy_models  # noqa: F401
from app.procurement import models as procurement_models  # noqa: F401
from app.procurement import award_models  # noqa: F401
from app.procurement import purchase_orders as purchase_order_models  # noqa: F401
from app.procurement import inventory_models  # noqa: F401
from app.procurement import manual_purchase_orders as manual_purchase_order_models  # noqa: F401
from app.procurement import accounts_models  # noqa: F401
from app.procurement import general_ledger_models  # noqa: F401
from app.procurement import accounting_ai_audit as accounting_ai_audit_models  # noqa: F401
from app.procurement import tax_models  # noqa: F401
from app.procurement import ar_models  # noqa: F401
from app.procurement import bank_models  # noqa: F401
from app.procurement import payroll_models  # noqa: F401
from app.procurement import opening_balance_models  # noqa: F401
from app.procurement import developer_models  # noqa: F401
from app.procurement import copilot_models  # noqa: F401
from app.procurement import infrastructure as infrastructure_models  # noqa: F401
from app.procurement import developer_extensions  # noqa: F401
from app.procurement import hr_workflow  # noqa: F401
from app.procurement import materials as material_catalog_models  # noqa: F401
from app import user_preferences as user_preference_models  # noqa: F401
from app import platform_admin_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without creating a database connection."""

    context.configure(
        url=migration_database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using a live database connection."""

    target = make_url(migration_database_url)
    print(
        "NOVA Alembic database target:",
        f"host={target.host or 'local'}",
        f"database={target.database or 'default'}",
    )
    connectable = create_engine(
        migration_database_url,
        poolclass=pool.NullPool,
    )

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )

            with context.begin_transaction():
                if inspect(connection).has_table("alembic_version"):
                    before = connection.exec_driver_sql(
                        "SELECT version_num FROM alembic_version ORDER BY version_num"
                    ).scalars().all()
                else:
                    before = ["alembic_version_not_present"]
                print("NOVA Alembic revisions before upgrade:", before)
                context.run_migrations()
                after = connection.exec_driver_sql(
                    "SELECT version_num FROM alembic_version ORDER BY version_num"
                ).scalars().all()
                print("NOVA Alembic revisions after upgrade:", after)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
