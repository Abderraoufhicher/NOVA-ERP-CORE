from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.procurement.tax_calculator import calculate_tax


def objects(rate="10", **rule_overrides):
    code = SimpleNamespace(
        id="code-1", code="VAT", treatment="standard",
        supply_direction="both", recoverability_percent=Decimal("100"),
        price_inclusive_default=False,
    )
    rule = SimpleNamespace(
        id="rule-1", version_number=1, rate=Decimal(rate),
        calculation_method="percentage", currency=None,
        rounding_precision=2, rounding_mode="half_up",
        price_inclusive=False, compound=False,
    )
    for key, value in rule_overrides.items():
        setattr(rule, key, value)
    return code, rule


def test_exclusive_percentage_and_discount():
    code, rule = objects("10")
    result = calculate_tax(code=code, rule=rule, amount=Decimal("100"),
        discount=Decimal("20"), currency="AED", base_currency="AED")
    assert result["taxable_base"] == "80.00"
    assert result["tax_amount"] == "8.00"
    assert result["gross_amount"] == "88.00"


def test_inclusive_percentage_reconciles_exactly():
    code, rule = objects("10", price_inclusive=True)
    result = calculate_tax(code=code, rule=rule, amount=Decimal("110"),
        currency="AED", base_currency="AED")
    assert result["taxable_base"] == "100.00"
    assert result["tax_amount"] == "10.00"
    assert Decimal(result["taxable_base"]) + Decimal(result["tax_amount"]) == Decimal(result["gross_amount"])


def test_purchase_recoverability_and_base_currency_conversion():
    code, rule = objects("5")
    code.recoverability_percent = Decimal("60")
    result = calculate_tax(code=code, rule=rule, amount=Decimal("100"),
        direction="purchase", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.67"))
    assert result["recoverable_tax_amount"] == "3.00"
    assert result["nonrecoverable_tax_amount"] == "2.00"
    assert result["base_currency_tax_amount"] == "18.35"


def test_fixed_tax_requires_matching_currency_and_multiplies_quantity():
    code, rule = objects("2.5", calculation_method="fixed", currency="EUR")
    result = calculate_tax(code=code, rule=rule, amount=Decimal("50"),
        quantity=Decimal("3"), currency="EUR", base_currency="EUR")
    assert result["tax_amount"] == "7.50"
    with pytest.raises(ValueError, match="currency"):
        calculate_tax(code=code, rule=rule, amount=Decimal("50"),
            quantity=Decimal("3"), currency="USD", base_currency="USD")


def test_exempt_zero_rated_codes_reject_nonzero_rule():
    code, rule = objects("5")
    code.treatment = "exempt"
    with pytest.raises(ValueError, match="zero-rate"):
        calculate_tax(code=code, rule=rule, amount=Decimal("100"),
            currency="AED", base_currency="AED")


def test_compound_rule_is_not_silently_miscalculated():
    code, rule = objects("5", compound=True)
    with pytest.raises(ValueError, match="Compound"):
        calculate_tax(code=code, rule=rule, amount=Decimal("100"),
            currency="AED", base_currency="AED")


def test_reverse_charge_preview_does_not_increase_supplier_amount_due():
    code, rule = objects("5")
    code.treatment = "reverse_charge"
    result = calculate_tax(code=code, rule=rule, amount=Decimal("100"),
        direction="purchase", currency="AED", base_currency="AED")
    assert result["tax_amount"] == "5.00"
    assert result["amount_due"] == "100.00"
    assert result["reverse_charge"] is True
