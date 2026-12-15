from app.procurement.developer_execution import (
    ALLOWED_ACTIONS,
    DENIED_ACTIONS,
    ENGINE_ID,
    build_workspace,
    verify_workspace,
)


def _module(module_id="module-a", company_id="company-a", published=False):
    return {
        "id": module_id,
        "company_id": company_id,
        "name": "Asset Register",
        "description": "Company assets",
        "fields": [{"key": "asset_name", "label": "Asset name", "type": "text", "required": True, "options": []}],
        "is_published": published,
    }


def test_workspace_manifest_is_company_scoped_and_allowlisted():
    prepared = build_workspace("company-a", "request-1", [_module()])
    assert prepared["manifest"]["engine"] == ENGINE_ID
    assert prepared["manifest"]["scope"] == "company_only"
    assert prepared["manifest"]["allowed_actions"] == list(ALLOWED_ACTIONS)
    assert prepared["manifest"]["denied_actions"] == list(DENIED_ACTIONS)
    assert prepared["manifest"]["source_execution"] is False
    assert prepared["preview"]["source_files_changed"] == 0
    assert prepared["preview"]["production_changed"] is False


def test_workspace_rejects_cross_company_module_reference():
    try:
        build_workspace("company-a", "request-1", [_module(company_id="company-b")])
    except ValueError as exc:
        assert "Cross-company" in str(exc)
    else:
        raise AssertionError("Cross-company module was accepted")


def test_workspace_integrity_detects_schema_mutation_after_snapshot():
    initial = build_workspace("company-a", "request-1", [_module()])
    workspace = {"manifest": initial["manifest"], "snapshot_digest": initial["digest"]}
    ok, _ = verify_workspace("company-a", "request-1", workspace, [_module()])
    assert ok is True

    changed = _module()
    changed["fields"] = changed["fields"] + [{"key": "asset_code", "label": "Code", "type": "text", "required": False, "options": []}]
    ok, detail = verify_workspace("company-a", "request-1", workspace, [changed])
    assert ok is False
    assert "snapshot changed" in detail


def test_workspace_digest_is_deterministic_independent_of_module_order():
    one = build_workspace("company-a", "request-1", [_module("module-a"), _module("module-b")])
    two = build_workspace("company-a", "request-1", [_module("module-b"), _module("module-a")])
    assert one["digest"] == two["digest"]


def test_workspace_rejects_duplicate_module_ids():
    try:
        build_workspace("company-a", "request-1", [_module(), _module()])
    except ValueError as exc:
        assert "unique" in str(exc)
    else:
        raise AssertionError("Duplicate module IDs were accepted")
