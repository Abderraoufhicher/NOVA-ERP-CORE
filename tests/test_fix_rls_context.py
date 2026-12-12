"""RLS context plumbing: fail-closed policies require context ALWAYS set
(SQLite-safe; policies are Postgres-only). RLS_ENABLED no longer gates it."""
import importlib.util
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import (
    RLSCompanyContextMiddleware,
    company_id_from_path,
    current_company_id,
    rls_enabled,
)


def _client():
    app = FastAPI()
    app.add_middleware(RLSCompanyContextMiddleware)

    @app.get("/procurement/companies/{company_id}/suppliers")
    def suppliers(company_id: str):
        return {"context": current_company_id.get()}

    @app.get("/auth/me")
    def me():
        return {"context": current_company_id.get()}

    return TestClient(app)


def test_company_id_from_path():
    assert company_id_from_path("/procurement/companies/abc-123/suppliers") == "abc-123"
    assert company_id_from_path("/companies/xyz/members") == "xyz"
    assert company_id_from_path("/auth/me") is None
    assert company_id_from_path("/procurement/companies") is None
    assert company_id_from_path("") is None


def test_context_set_regardless_of_rls_enabled(monkeypatch):
    # Fail-closed predicate: missing context = no rows, so context must be
    # set even when the deprecated RLS_ENABLED flag is off/unset.
    monkeypatch.delenv("RLS_ENABLED", raising=False)
    assert rls_enabled() is False
    client = _client()
    assert client.get("/procurement/companies/co-1/suppliers").json() == {"context": "co-1"}
    assert client.get("/auth/me").json() == {"context": None}


def test_gate_on_sets_and_clears_context(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "true")
    assert rls_enabled() is True
    client = _client()
    assert client.get("/procurement/companies/co-1/suppliers").json() == {"context": "co-1"}
    assert client.get("/procurement/companies/co-2/suppliers").json() == {"context": "co-2"}
    # Non-company path: no context, and no leak from the previous request.
    assert client.get("/auth/me").json() == {"context": None}
    assert current_company_id.get() is None


def test_rls_enabled_parsing(monkeypatch):
    for value in ("true", "TRUE", "1", "yes", "on"):
        monkeypatch.setenv("RLS_ENABLED", value)
        assert rls_enabled() is True
    for value in ("false", "0", "", "no"):
        monkeypatch.setenv("RLS_ENABLED", value)
        assert rls_enabled() is False


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions" / "rls20261212a_tenant_row_level_security.py"
    )
    spec = importlib.util.spec_from_file_location("rls_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_table_list_matches_models():
    """Future company-scoped tables must be added to the RLS migration."""
    import app.main  # noqa: F401  (loads every model)
    from app.db import Base

    migration = _load_migration()
    assert migration.down_revision == "ob20261212a"
    model_tables = {
        name for name, table in Base.metadata.tables.items()
        if "company_id" in table.c
    }
    assert set(migration.COMPANY_TABLES) == model_tables
    assert len(migration.COMPANY_TABLES) == len(set(migration.COMPANY_TABLES))
    assert migration.COMPANY_ID_TABLES == {"companies": "id"}
