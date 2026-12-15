import os

# Tests must never inherit a production or developer database URL.
os.environ["SECRET_KEY"] = (
    "test-only-random-secret-0123456789-abcdefgh"
)
os.environ["DATABASE_URL"] = "sqlite:///./nova-test-app.db"

# Explicitly enable direct company creation only inside the isolated test suite.
# Production remains fail-closed and uses the platform approval workflow.
os.environ["ALLOW_DIRECT_COMPANY_CREATION"] = "true"
os.environ.pop("NOVA_PLATFORM_OWNER_EMAIL", None)

# Opt into the legacy storefront only for its isolated compatibility tests.
# Production continues to return 404 unless explicitly configured.
os.environ["LEGACY_STORE_ENABLED"] = "true"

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
