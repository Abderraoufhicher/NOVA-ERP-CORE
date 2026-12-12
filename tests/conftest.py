import os

# Tests must never inherit a production or developer database URL.
os.environ["SECRET_KEY"] = (
    "test-only-random-secret-0123456789-abcdefgh"
)
os.environ["DATABASE_URL"] = "sqlite:///./nova-test-app.db"
# Test fixtures create users/companies directly; production defaults stay fail-closed.
os.environ.setdefault("ALLOW_DIRECT_COMPANY_CREATION", "true")
os.environ.setdefault("ALLOW_OPEN_REGISTRATION", "true")
# Existing fixtures log privileged users in without TOTP; production default
# (mandatory MFA for privileged roles) stays on. MFA policy tests opt back in
# explicitly via monkeypatch.
os.environ.setdefault("REQUIRE_MFA_FOR_PRIVILEGED_ROLES", "false")
# Legacy store + developer runner are opt-in in production (default off);
# existing fixtures exercise them, gate tests opt back out via monkeypatch.
os.environ.setdefault("LEGACY_STORE_ENABLED", "true")
os.environ.setdefault("DEVELOPER_RUNNER_ENABLED", "true")

# PostgreSQL integration tests require an explicit opt-in.
# Without it, a previously exported database URL is ignored.
if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
    os.environ.pop("TEST_POSTGRES_URL", None)



import pytest


@pytest.fixture(autouse=True)
def reset_in_process_api_rate_limit_between_tests():
    """Keep the production 60/minute policy while isolating test clients."""
    try:
        from app.main import _request_buckets
    except Exception:
        yield
        return

    _request_buckets.clear()
    yield
    _request_buckets.clear()


@pytest.fixture(autouse=True)
def reset_rls_context_between_tests():
    """TestClient can propagate handler contextvar sets back to the test
    thread; production requests run in isolated contexts and middleware
    force-clears. Reset here for test isolation."""
    try:
        from app.db import current_company_id, current_platform_access
    except Exception:
        yield
        return
    current_company_id.set(None)
    current_platform_access.set(False)
    yield
    current_company_id.set(None)
    current_platform_access.set(False)
