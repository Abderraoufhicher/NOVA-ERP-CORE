from app.config import settings


def test_nova_app_custom_domain_is_allowed_for_cors():
    assert "https://app.nova-erp.io" in settings.allowed_origins
