import pytest
from pydantic import ValidationError

from app.procurement.enterprise_finance import MaintenanceCreate


def test_maintenance_currency_is_normalized_to_iso_style_code():
    payload = MaintenanceCreate(
        maintenance_date="2026-12-16",
        description="Scheduled engine service",
        currency="aed",
    )
    assert payload.currency == "AED"


@pytest.mark.parametrize("currency", ["US", "USDD", "1$D"])
def test_maintenance_rejects_invalid_currency_codes(currency):
    with pytest.raises(ValidationError):
        MaintenanceCreate(
            maintenance_date="2026-12-16",
            description="Scheduled engine service",
            currency=currency,
        )


def test_maintenance_rejects_next_due_date_before_service_date():
    with pytest.raises(ValidationError):
        MaintenanceCreate(
            maintenance_date="2026-12-16",
            description="Scheduled engine service",
            next_due_date="2026-12-15",
        )


def test_maintenance_accepts_due_date_on_or_after_service_date():
    payload = MaintenanceCreate(
        maintenance_date="2026-12-16",
        description="Scheduled engine service",
        next_due_date="2027-01-16",
    )
    assert payload.next_due_date.isoformat() == "2027-01-16"
