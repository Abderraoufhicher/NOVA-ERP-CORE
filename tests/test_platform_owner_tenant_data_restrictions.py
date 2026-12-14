from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import settings
from app.platform_admin import require_scope


@pytest.mark.parametrize("scope", ["companies_read", "registrations_read", "users_read"])
def test_platform_owner_cannot_read_private_tenant_data(monkeypatch, scope):
    monkeypatch.setattr(settings, "nova_platform_owner_email", "owner@example.test")
    owner = SimpleNamespace(email="owner@example.test")

    with pytest.raises(HTTPException) as error:
        require_scope(scope)(user=owner, db=None)

    assert error.value.status_code == 403


def test_platform_owner_can_read_platform_service_metadata(monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", "owner@example.test")
    owner = SimpleNamespace(email="owner@example.test")

    assert require_scope("services_read")(user=owner, db=None) is owner
