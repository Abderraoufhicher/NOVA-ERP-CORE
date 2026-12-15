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
    """Every company-scoped table must be covered by an RLS migration.

    rls20261212a is applied and frozen; tables added later must be
    covered by their own migration installing the same fail-closed
    tenant_isolation policy (ent20261213a for audit_events /
    notifications), never by editing the applied migration.
    """
    import app.main  # noqa: F401  (loads every model)
    from app.db import Base

    migration = _load_migration()
    assert migration.down_revision == "ob20261212a"
    ent_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213a_enterprise_foundation.py"
    )
    spec = importlib.util.spec_from_file_location("ent_migration", ent_path)
    ent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ent)
    assert ent.down_revision == "fnpriv20261213a"
    # The enterprise migration really installs RLS on its tables.
    ent_source = ent_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_source
    assert "FORCE ROW LEVEL SECURITY" in ent_source
    assert "tenant_isolation" in ent_source
    # Batch 2 (ent20261213b) covers its own new tenant tables the
    # same way; extend coverage, never edit applied migrations.
    ent_b_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213b_procurement_supplier_po.py"
    )
    spec_b = importlib.util.spec_from_file_location("ent_b_migration", ent_b_path)
    ent_b = importlib.util.module_from_spec(spec_b)
    spec_b.loader.exec_module(ent_b)
    assert ent_b.down_revision == "ent20261213a"
    ent_b_source = ent_b_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_b_source
    assert "FORCE ROW LEVEL SECURITY" in ent_b_source
    assert "tenant_isolation" in ent_b_source
    # Batch 3 (ent20261213c) covers the sales tables the same way.
    ent_c_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213c_sales_inventory.py"
    )
    spec_c = importlib.util.spec_from_file_location("ent_c_migration", ent_c_path)
    ent_c = importlib.util.module_from_spec(spec_c)
    spec_c.loader.exec_module(ent_c)
    assert ent_c.down_revision == "ent20261213b"
    ent_c_source = ent_c_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_c_source
    assert "FORCE ROW LEVEL SECURITY" in ent_c_source
    assert "tenant_isolation" in ent_c_source
    # Batch 4 (ent20261213d) covers the project tables the same way.
    ent_d_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213d_projects_cost_control.py"
    )
    spec_d = importlib.util.spec_from_file_location("ent_d_migration", ent_d_path)
    ent_d = importlib.util.module_from_spec(spec_d)
    spec_d.loader.exec_module(ent_d)
    assert ent_d.down_revision == "ent20261213c"
    ent_d_source = ent_d_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_d_source
    assert "FORCE ROW LEVEL SECURITY" in ent_d_source
    assert "tenant_isolation" in ent_d_source
    # Batch 5 (ent20261213e) covers finance/fixed-asset tables the same way.
    ent_e_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213e_finance_fixed_assets.py"
    )
    spec_e = importlib.util.spec_from_file_location("ent_e_migration", ent_e_path)
    ent_e = importlib.util.module_from_spec(spec_e)
    spec_e.loader.exec_module(ent_e)
    assert ent_e.down_revision == "ent20261213d"
    ent_e_source = ent_e_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_e_source
    assert "FORCE ROW LEVEL SECURITY" in ent_e_source
    assert "tenant_isolation" in ent_e_source
    # Batch 6 (ent20261213f) covers quality tables the same way.
    ent_f_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions" / "ent20261213f_quality.py"
    )
    spec_f = importlib.util.spec_from_file_location("ent_f_migration", ent_f_path)
    ent_f = importlib.util.module_from_spec(spec_f)
    spec_f.loader.exec_module(ent_f)
    assert ent_f.down_revision == "ent20261213e"
    ent_f_source = ent_f_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_f_source
    assert "FORCE ROW LEVEL SECURITY" in ent_f_source
    assert "tenant_isolation" in ent_f_source
    # Batch 7 (ent20261213g) covers productivity tables the same way.
    ent_g_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213g_permissions_productivity.py"
    )
    spec_g = importlib.util.spec_from_file_location("ent_g_migration", ent_g_path)
    ent_g = importlib.util.module_from_spec(spec_g)
    spec_g.loader.exec_module(ent_g)
    assert ent_g.down_revision == "ent20261213f"
    ent_g_source = ent_g_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_g_source
    assert "FORCE ROW LEVEL SECURITY" in ent_g_source
    assert "tenant_isolation" in ent_g_source
    # Batch 8 (ent20261213h) covers platform tables the same way.
    ent_h_path = (
        Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213h_platform_independence.py"
    )
    spec_h = importlib.util.spec_from_file_location("ent_h_migration", ent_h_path)
    ent_h = importlib.util.module_from_spec(spec_h)
    spec_h.loader.exec_module(ent_h)
    assert ent_h.down_revision == "ent20261213g"
    ent_h_source = ent_h_path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in ent_h_source
    assert "FORCE ROW LEVEL SECURITY" in ent_h_source
    assert "tenant_isolation" in ent_h_source
    # Manufacturing M1/M2/M3 (mfg20261213a/b/c) and Customer Service
    # M4 (cs20261213a) cover their tenant tables
    # the same way.
    mfg_modules = []
    for filename, down in (
            ("mfg20261213a_manufacturing_core.py", "ent20261213h"),
            ("mfg20261213b_manufacturing_production.py", "mfg20261213a"),
            ("mfg20261213c_manufacturing_automation_mrp.py",
             "mfg20261213b"),
            ("cs20261213a_customer_service.py", "mfg20261213c")):
        mfg_path = (
            Path(__file__).resolve().parents[1]
            / "migrations" / "versions" / filename
        )
        spec_mfg = importlib.util.spec_from_file_location(
            f"mfg_migration_{down}", mfg_path)
        mfg = importlib.util.module_from_spec(spec_mfg)
        spec_mfg.loader.exec_module(mfg)
        assert mfg.down_revision == down
        mfg_source = mfg_path.read_text()
        assert "ENABLE ROW LEVEL SECURITY" in mfg_source
        assert "FORCE ROW LEVEL SECURITY" in mfg_source
        assert "tenant_isolation" in mfg_source
        mfg_modules.append(mfg)
    # Project Management batches 1-3 (pm20261215a/b/c) likewise.
    pm_modules = []
    for filename, down in (
            ("pm20261215a_project_management_core.py", "cs20261213a"),
            ("pm20261215b_project_material_requests.py", "pm20261215a"),
            ("pm20261215c_project_finance.py", "pm20261215b")):
        pm_path = (
            Path(__file__).resolve().parents[1]
            / "migrations" / "versions" / filename
        )
        spec_pm = importlib.util.spec_from_file_location(
            f"pm_migration_{down}", pm_path)
        pm = importlib.util.module_from_spec(spec_pm)
        spec_pm.loader.exec_module(pm)
        assert pm.down_revision == down
        pm_source = pm_path.read_text()
        assert "ENABLE ROW LEVEL SECURITY" in pm_source
        assert "FORCE ROW LEVEL SECURITY" in pm_source
        assert "tenant_isolation" in pm_source
        pm_modules.append(pm)
    model_tables = {
        name for name, table in Base.metadata.tables.items()
        if "company_id" in table.c
    }
    covered = (
        set(migration.COMPANY_TABLES)
        | set(ent.NEW_TABLES)
        | set(ent_b.NEW_TABLES)
        | set(ent_c.NEW_TABLES)
        | set(ent_d.NEW_TABLES)
        | set(ent_e.NEW_TABLES)
        | set(ent_f.NEW_TABLES)
        | set(ent_g.NEW_TABLES)
        | set(ent_h.NEW_TABLES)
        | set(mfg_modules[0].NEW_TABLES)
        | set(mfg_modules[1].NEW_TABLES)
        | set(mfg_modules[2].NEW_TABLES)
        | set(mfg_modules[3].NEW_TABLES)
        | set(pm_modules[0].NEW_TABLES)
        | set(pm_modules[1].RLS_TABLES)
        | set(pm_modules[2].NEW_TABLES)
    )
    assert covered == model_tables
    # No table is double-covered or listed twice.
    assert not set(migration.COMPANY_TABLES) & set(ent.NEW_TABLES)
    assert not set(migration.COMPANY_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent.NEW_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent_c.NEW_TABLES) & set(migration.COMPANY_TABLES)
    assert not set(ent_c.NEW_TABLES) & set(ent.NEW_TABLES)
    assert not set(ent_c.NEW_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent_d.NEW_TABLES) & set(migration.COMPANY_TABLES)
    assert not set(ent_d.NEW_TABLES) & set(ent.NEW_TABLES)
    assert not set(ent_d.NEW_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent_d.NEW_TABLES) & set(ent_c.NEW_TABLES)
    assert not set(ent_e.NEW_TABLES) & set(migration.COMPANY_TABLES)
    assert not set(ent_e.NEW_TABLES) & set(ent.NEW_TABLES)
    assert not set(ent_e.NEW_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent_e.NEW_TABLES) & set(ent_c.NEW_TABLES)
    assert not set(ent_e.NEW_TABLES) & set(ent_d.NEW_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(migration.COMPANY_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(ent.NEW_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(ent_b.NEW_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(ent_c.NEW_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(ent_d.NEW_TABLES)
    assert not set(ent_f.NEW_TABLES) & set(ent_e.NEW_TABLES)
    assert not set(ent_g.NEW_TABLES) & set(migration.COMPANY_TABLES)
    assert not set(ent_g.NEW_TABLES) & set(ent_f.NEW_TABLES)
    assert len(ent_g.NEW_TABLES) == len(set(ent_g.NEW_TABLES))
    assert len(ent_f.NEW_TABLES) == len(set(ent_f.NEW_TABLES))
    assert len(ent_e.NEW_TABLES) == len(set(ent_e.NEW_TABLES))
    assert len(ent_d.NEW_TABLES) == len(set(ent_d.NEW_TABLES))
    assert len(ent_c.NEW_TABLES) == len(set(ent_c.NEW_TABLES))
    assert len(migration.COMPANY_TABLES) == len(set(migration.COMPANY_TABLES))
    assert len(ent.NEW_TABLES) == len(set(ent.NEW_TABLES))
    assert len(ent_b.NEW_TABLES) == len(set(ent_b.NEW_TABLES))
    assert migration.COMPANY_ID_TABLES == {"companies": "id"}
