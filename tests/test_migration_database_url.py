from app.db import resolve_migration_database_url


def test_migration_database_url_uses_dedicated_migration_credential():
    runtime_url = "postgresql://nova_runtime:runtime-secret@db.example/nova"
    migration_url = "postgresql://nova_migrator:migration-secret@db.example/nova"

    resolved = resolve_migration_database_url(runtime_url, migration_url)

    assert resolved == "postgresql+psycopg://nova_migrator:migration-secret@db.example/nova"


def test_migration_database_url_falls_back_to_runtime_url_when_unset():
    runtime_url = "postgres://nova_runtime:runtime-secret@db.example/nova"

    assert resolve_migration_database_url(runtime_url) == (
        "postgresql+psycopg://nova_runtime:runtime-secret@db.example/nova"
    )


def test_migration_database_url_strips_wrapping_quotes():
    runtime_url = '"postgresql://nova_runtime:runtime-secret@db.example/nova"'

    assert resolve_migration_database_url(runtime_url) == (
        "postgresql+psycopg://nova_runtime:runtime-secret@db.example/nova"
    )


def test_blank_migration_database_url_falls_back_to_runtime_url():
    runtime_url = "postgresql://nova_runtime:runtime-secret@db.example/nova"

    assert resolve_migration_database_url(runtime_url, "   ") == (
        "postgresql+psycopg://nova_runtime:runtime-secret@db.example/nova"
    )
