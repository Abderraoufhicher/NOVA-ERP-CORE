from app.procurement.developer_ecc import (
    ECC_LICENSE,
    ECC_SOURCE_REF,
    ENGINEERING_PHASES,
    METHODOLOGY_ID,
    attach_engineering_workflow,
    build_ecc_context,
)


def test_ecc_context_is_compact_and_company_metadata_only():
    context = build_ecc_context("ar", ["HR", "Projects"], "company_admin")
    assert context["methodology"] == METHODOLOGY_ID
    assert context["license"] == ECC_LICENSE
    assert context["source_ref"] == ECC_SOURCE_REF
    assert context["existing_company_module_names"] == ["HR", "Projects"]
    assert "company_id" in " ".join(context["security_guardrails"])
    assert all("record" not in name.lower() for name in context["existing_company_module_names"])


def test_ecc_context_limits_module_names_and_normalizes_language():
    names = [f"module-{index}" for index in range(150)]
    context = build_ecc_context("xx", names, "employee")
    assert context["language"] == "en"
    assert len(context["existing_company_module_names"]) == 100


def test_workflow_is_pending_and_never_claims_execution():
    result = attach_engineering_workflow({"summary": "Plan", "production_changed": False})
    method = result["engineering_methodology"]
    assert method["status"] == "planning_guidance_only"
    assert method["execution_capability"] == "not_enabled"
    assert all(step["status"] == "pending" for step in method["workflow"])
    assert len(method["workflow"]) == len(ENGINEERING_PHASES)


def test_workflow_does_not_mutate_original_plan():
    original = {"summary": "Plan"}
    result = attach_engineering_workflow(original)
    assert "engineering_methodology" not in original
    assert "engineering_methodology" in result


def test_security_guardrails_prohibit_generated_code_execution():
    context = build_ecc_context("en", [], "company_admin")
    guardrails = " ".join(context["security_guardrails"]).lower()
    assert "do not execute model-generated" in guardrails
    assert "other companies" in guardrails


def test_asi1_ecc_review_is_strict_and_never_approves_production(monkeypatch):
    import json
    from app.procurement import developer as developer_module

    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.example.test")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    valid_review = {
        "review_status": "pass",
        "summary": "The proposal is bounded to one company workspace.",
        "acceptance_criteria": ["Every module query includes the company ID."],
        "test_cases": ["A different company cannot read the draft."],
        "security_findings": ["No credentials are included in the planner evidence."],
        "blocking_findings": [],
        "requires_owner_approval": True,
    }
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "provider": "ASI:One",
                "model": "asi1",
                "status": "completed",
                "answer": json.dumps(captured["payload"]),
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            captured["request"] = {"url": url, **kwargs}
            return FakeResponse()

    monkeypatch.setattr(developer_module.httpx, "Client", FakeClient)
    captured["payload"] = valid_review
    result = developer_module._asi1_development_review(
        "Add a company-only asset register", "en",
        {"domain": "asset_management", "modules": [{"name": "Assets"}]},
        "company_admin",
    )
    assert result["provider"] == "ASI:One"
    assert result["role"] == "independent_ecc_engineering_review"
    assert result["review_status"] == "pass"
    assert result["requires_owner_approval"] is True
    assert result["production_changed"] is False
    request = captured["request"]["json"]
    assert request["task_type"] == "developer_ecc_review"
    assert "security_guardrails" in request["evidence"]
    assert "company-only" in request["evidence"]

    captured["payload"] = {**valid_review, "requires_owner_approval": False}
    assert developer_module._asi1_development_review(
        "Add a company-only asset register", "en",
        {"domain": "asset_management", "modules": [{"name": "Assets"}]},
        "company_admin",
    ) is None

    captured["payload"] = {
        **valid_review,
        "review_status": "pass",
        "blocking_findings": ["Cross-tenant access is not adequately constrained."],
    }
    assert developer_module._asi1_development_review(
        "Add a company-only asset register", "en",
        {"domain": "asset_management", "modules": [{"name": "Assets"}]},
        "company_admin",
    ) is None
