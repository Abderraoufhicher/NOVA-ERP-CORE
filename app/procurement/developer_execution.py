"""Policy and snapshot helpers for NOVA's company-scoped declarative execution engine.

This module intentionally does not run generated Python, JavaScript, SQL, shell,
containers, migrations, or network requests. It prepares and verifies a tenant-only
declarative workspace which the existing allowlisted module validator can inspect.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

ENGINE_ID = "nova_company_execution_engine_v1"
WORKSPACE_MODE = "declarative_isolated_workspace"
ALLOWED_ACTIONS = (
    "validate_module_schema",
    "validate_related_module_schemas",
    "validate_company_records",
    "verify_company_scope",
    "verify_core_unchanged",
    "verify_snapshot_integrity",
)
DENIED_ACTIONS = (
    "execute_generated_source",
    "run_shell",
    "execute_arbitrary_sql",
    "run_migrations",
    "install_packages",
    "access_network",
    "read_secrets",
    "modify_nova_core",
    "modify_other_companies",
)


def canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_workspace(company_id: str, request_id: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a deterministic workspace manifest and human-readable declarative diff."""
    safe_modules = []
    changes = []
    seen_ids: set[str] = set()
    for module in modules:
        module_id = str(module.get("id") or "")
        if not module_id or module_id in seen_ids:
            raise ValueError("Workspace module IDs must be present and unique")
        if str(module.get("company_id")) != company_id:
            raise ValueError("Cross-company module reference rejected")
        seen_ids.add(module_id)
        fields = module.get("fields") if isinstance(module.get("fields"), list) else []
        safe = {
            "id": module_id,
            "company_id": company_id,
            "name": str(module.get("name") or "")[:120],
            "description": str(module.get("description") or "")[:1000],
            "fields": fields,
            "is_published": bool(module.get("is_published")),
        }
        safe_modules.append(safe)
        changes.append({
            "resource": f"company_custom_modules/{module_id}",
            "operation": "create_company_module" if not safe["is_published"] else "reuse_company_module",
            "after": {"name": safe["name"], "description": safe["description"], "fields": fields},
        })
    safe_modules.sort(key=lambda row: row["id"])
    changes.sort(key=lambda row: row["resource"])
    manifest = {
        "engine": ENGINE_ID,
        "mode": WORKSPACE_MODE,
        "scope": "company_only",
        "company_id": company_id,
        "request_id": request_id,
        "allowed_actions": list(ALLOWED_ACTIONS),
        "denied_actions": list(DENIED_ACTIONS),
        "source_execution": False,
        "network_access": False,
        "secret_access": False,
        "core_write_access": False,
    }
    snapshot = {"company_id": company_id, "request_id": request_id, "modules": safe_modules}
    digest_input = {"manifest": manifest, "snapshot": snapshot}
    return {
        "manifest": manifest,
        "snapshot": snapshot,
        "digest": canonical_digest(digest_input),
        "preview": {
            "kind": "declarative_schema_diff",
            "changes": changes,
            "module_count": len(safe_modules),
            "source_files_changed": 0,
            "production_changed": False,
            "nova_core_changed": False,
        },
    }


def verify_workspace(company_id: str, request_id: str, workspace: dict[str, Any], modules: list[dict[str, Any]]) -> tuple[bool, str]:
    """Rebuild and compare a workspace snapshot before tests or publication."""
    try:
        current = build_workspace(company_id, request_id, modules)
    except (TypeError, ValueError):
        return False, "Workspace contains invalid or cross-company module references"
    if workspace.get("manifest") != current["manifest"]:
        return False, "Workspace policy manifest changed"
    if workspace.get("snapshot_digest") != current["digest"]:
        return False, "Workspace snapshot changed after it was prepared"
    return True, "Workspace manifest and company-scoped snapshot are unchanged"
