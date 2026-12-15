import importlib.util
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "ip20261206a_add_infrastructure_plans.py"
)
SPEC = importlib.util.spec_from_file_location("ip20261206a_migration", MIGRATION_PATH)
migration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(migration)


def _run_migration(connection, function):
    with Operations.context(MigrationContext.configure(connection)):
        function()


def _base_tables(connection):
    connection.execute(text("CREATE TABLE companies (id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))


def test_downgrade_preserves_both_preexisting_infrastructure_tables():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        _base_tables(connection)
        connection.execute(text("CREATE TABLE company_infrastructure_plans (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE company_infrastructure_plan_audits (id VARCHAR(36) PRIMARY KEY)"))
        _run_migration(connection, migration.upgrade)
        _run_migration(connection, migration.downgrade)
        tables = set(inspect(connection).get_table_names())
        assert "company_infrastructure_plans" in tables
        assert "company_infrastructure_plan_audits" in tables
        assert migration.MARKER not in tables


def test_downgrade_removes_only_the_missing_table_created_by_migration():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        _base_tables(connection)
        connection.execute(text("CREATE TABLE company_infrastructure_plans (id VARCHAR(36) PRIMARY KEY)"))
        _run_migration(connection, migration.upgrade)
        assert "company_infrastructure_plan_audits" in inspect(connection).get_table_names()
        _run_migration(connection, migration.downgrade)
        tables = set(inspect(connection).get_table_names())
        assert "company_infrastructure_plans" in tables
        assert "company_infrastructure_plan_audits" not in tables


def test_fresh_schema_tables_are_removed_on_rollback():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        _base_tables(connection)
        _run_migration(connection, migration.upgrade)
        tables = set(inspect(connection).get_table_names())
        assert "company_infrastructure_plans" in tables
        assert "company_infrastructure_plan_audits" in tables
        _run_migration(connection, migration.downgrade)
        tables = set(inspect(connection).get_table_names())
        assert "company_infrastructure_plans" not in tables
        assert "company_infrastructure_plan_audits" not in tables
        assert migration.MARKER not in tables
