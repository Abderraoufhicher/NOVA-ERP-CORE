import os

# Tests must never inherit a production or developer database URL.
os.environ["SECRET_KEY"] = (
    "test-only-random-secret-0123456789-abcdefgh"
)
os.environ["DATABASE_URL"] = "sqlite:///./nova-test-app.db"

# PostgreSQL integration tests require an explicit opt-in.
# Without it, a previously exported database URL is ignored.
if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
    os.environ.pop("TEST_POSTGRES_URL", None)



import pytest


@pytest.fixture(autouse=True)
def enable_direct_company_creation_for_test_fixtures(monkeypatch):
    """Allow fixture setup to create isolated companies; production stays disabled."""
    from app.config import settings

    monkeypatch.setattr(settings, "allow_direct_company_creation", True)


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
