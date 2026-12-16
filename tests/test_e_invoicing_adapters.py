import pytest

from app.procurement.e_invoicing_adapters import (
    clear_adapters_for_tests,
    get_adapter,
    register_adapter,
    registered_provider_codes,
)


class DummyAdapter:
    provider_code = "AE-TEST"
    country_code = "AE"
    standard_code = "UAE_PINT_AE"


def teardown_function():
    clear_adapters_for_tests()


def test_adapter_registry_registers_and_resolves_provider_adapter():
    adapter = DummyAdapter()
    register_adapter(adapter)
    assert get_adapter("AE-TEST") is adapter
    assert registered_provider_codes() == ("AE-TEST",)


def test_adapter_registry_rejects_duplicate_provider_adapter():
    register_adapter(DummyAdapter())
    with pytest.raises(ValueError, match="already registered"):
        register_adapter(DummyAdapter())


def test_adapter_registry_rejects_incomplete_adapter_identity():
    adapter = DummyAdapter()
    adapter.provider_code = " "
    with pytest.raises(ValueError, match="provider_code"):
        register_adapter(adapter)
