import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import set_actor_context, set_tenant_context


def test_security_context_helpers_are_explicitly_noop_on_sqlite():
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        assert set_actor_context(db, 42) is False
        assert set_tenant_context(db, "company-a") is False
        assert "nova.actor_user_id" not in db.info
        assert "nova.tenant_company_id" not in db.info
    engine.dispose()


@pytest.mark.parametrize("user_id", [0, -1, True, "42", None])
def test_actor_context_rejects_untrusted_or_invalid_ids(user_id):
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        with pytest.raises(ValueError):
            set_actor_context(db, user_id)
    engine.dispose()


@pytest.mark.parametrize("company_id", ["", "   ", None, 42])
def test_tenant_context_rejects_empty_or_non_string_company_ids(company_id):
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        with pytest.raises(ValueError):
            set_tenant_context(db, company_id)
    engine.dispose()



class _PostgresDialect:
    name = "postgresql"


class _FakePostgresSession:
    def __init__(self):
        self.info = {}
        self.executed = []

    def get_bind(self):
        return type("Bind", (), {"dialect": _PostgresDialect()})()

    def in_transaction(self):
        return False

    def execute(self, statement, params):
        self.executed.append((str(statement), params))


def test_tenant_context_cannot_switch_after_transaction_boundary():
    db = _FakePostgresSession()
    assert set_tenant_context(db, "company-a") is True

    # Simulate a commit: the next transaction is not active, but this Session
    # must remain permanently bound to the original company.
    with pytest.raises(RuntimeError, match="Cannot change tenant context"):
        set_tenant_context(db, "company-b")

    assert db.info["nova.tenant_company_id"] == "company-a"
    assert len(db.executed) == 1
