from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.procurement.enterprise_finance import FixedAssetUsageCreate
from app.procurement.finance_models import FixedAssetUsageRecord


def test_usage_payload_accepts_engine_hours_and_fuel_together():
    payload = FixedAssetUsageCreate(
        usage_date="2026-12-16",
        engine_hours_start="125.5",
        engine_hours_end="130.25",
        fuel_quantity="42.75",
        fuel_unit_price="3.2",
    )
    assert payload.usage_date == date(2026, 12, 16)
    assert payload.engine_hours_end - payload.engine_hours_start == Decimal("4.75")
    assert payload.fuel_quantity * payload.fuel_unit_price == Decimal("136.800")


@pytest.mark.parametrize(
    "payload",
    [
        {"fuel_quantity": "-1", "fuel_unit_price": "3"},
        {"fuel_quantity": "10", "fuel_unit_price": "0"},
        {"engine_hours_start": "-0.1", "engine_hours_end": "2"},
        {"engine_hours_start": "1", "engine_hours_end": "NaN"},
    ],
)
def test_usage_payload_rejects_invalid_meter_and_fuel_values(payload):
    with pytest.raises(ValidationError):
        FixedAssetUsageCreate(usage_date="2026-12-16", **payload)


def test_usage_record_computes_engine_hours_delta_without_rounding_loss():
    row = FixedAssetUsageRecord(
        id="usage-1",
        company_id="company-1",
        asset_id="asset-1",
        usage_date=date(2026, 12, 16),
        engine_hours_start=Decimal("120.1250"),
        engine_hours_end=Decimal("123.8750"),
        currency="AED",
        source="manual",
        recorded_by=1,
    )
    assert row.engine_hours_delta == Decimal("3.7500")



def test_project_team_roles_do_not_receive_company_wide_asset_write():
    from app.permissions import role_has_access

    assert role_has_access("project_engineer", "projects", "update")
    assert not role_has_access("project_engineer", "fixed_assets", "update")
    assert role_has_access("project_manager", "projects", "update")
    assert not role_has_access("project_manager", "fixed_assets", "update")
