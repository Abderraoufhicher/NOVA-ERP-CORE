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



def test_maintenance_model_links_project_expense_with_company_scope():
    from app.procurement.finance_models import FixedAssetMaintenance

    table = FixedAssetMaintenance.__table__
    assert "project_expense_id" in table.c
    fk = next(
        constraint for constraint in table.foreign_key_constraints
        if constraint.name == "fk_fixed_asset_maintenance_company_expense"
    )
    assert {element.parent.name for element in fk.elements} == {
        "company_id", "project_expense_id"
    }
    assert {element.target_fullname for element in fk.elements} == {
        "project_expenses.company_id", "project_expenses.id"
    }


def test_maintenance_output_reflects_real_project_expense_status():
    from types import SimpleNamespace
    from app.procurement.enterprise_finance import _maintenance_out

    row = SimpleNamespace(
        id="maintenance-1", asset_id="asset-1",
        maintenance_date=__import__("datetime").date(2026, 12, 16),
        description="Engine repair", cost="125.0000", currency="AED",
        supplier_id=None, project_expense_id="expense-1", status="completed",
        next_due_date=None, document_ref=None, created_by=7, created_at=None,
    )
    assert _maintenance_out(row, "approved")["project_expense_status"] == "approved"
    assert _maintenance_out(row, None)["project_expense_status"] is None
