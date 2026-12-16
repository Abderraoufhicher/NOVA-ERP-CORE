from datetime import datetime, timezone

import pytest

from app.procurement.telematics import (
    TelematicsAdapterRegistry,
    TelematicsError,
    normalize_device_event,
)


class FakeAdapter:
    provider_code = "demo"

    async def health_check(self):
        raise NotImplementedError

    async def fetch_events(self, *, device_id, since=None):
        return []


def test_normalizes_device_event_with_explicit_provenance():
    received = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    event = normalize_device_event(
        {
            "observed_at": "2026-12-16T09:59:00Z",
            "latitude": "25.2",
            "longitude": "55.3",
            "engine_hours": "120.5",
            "fuel_level": "64.2",
            "ignition_on": True,
        },
        provider_code="DEMO",
        device_id="device-1",
        asset_id="asset-1",
        received_at=received,
    )

    assert event.source == "device"
    assert event.provider_code == "demo"
    assert str(event.latitude) == "25.2"
    assert event.observed_at.tzinfo is timezone.utc
    assert event.as_dict()["fuel_level"] == "64.2"


@pytest.mark.parametrize(
    "payload",
    [
        {"observed_at": "2026-12-16T09:59:00", "latitude": 25, "longitude": 55},
        {"observed_at": "2026-12-16T09:59:00Z", "latitude": 91, "longitude": 55},
        {"observed_at": "2026-12-16T09:59:00Z", "latitude": 25},
        {"observed_at": "2026-12-16T09:59:00Z", "fuel_level": 101},
        {"observed_at": "2026-12-16T11:00:00Z"},
        {"observed_at": "2026-12-16T09:59:00Z", "ignition_on": "yes"},
    ],
)
def test_rejects_invalid_or_untrustworthy_device_payloads(payload):
    with pytest.raises(TelematicsError):
        normalize_device_event(
            payload,
            provider_code="demo",
            device_id="device-1",
            asset_id="asset-1",
            received_at=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
        )


def test_registry_requires_contract_and_prevents_duplicate_provider():
    registry = TelematicsAdapterRegistry()
    adapter = FakeAdapter()
    registry.register(adapter)

    assert registry.get("DEMO") is adapter
    assert registry.providers() == ("demo",)
    with pytest.raises(TelematicsError, match="already registered"):
        registry.register(FakeAdapter())


def test_registry_rejects_incomplete_adapter():
    registry = TelematicsAdapterRegistry()

    class InvalidAdapter:
        provider_code = "broken"

    with pytest.raises(TelematicsError, match="contract"):
        registry.register(InvalidAdapter())


def test_normalized_event_rejects_non_finite_and_negative_operating_values():
    received = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    base = {"observed_at": "2026-12-16T09:59:00Z"}
    invalid_payloads = [
        {**base, "engine_hours": "NaN"},
        {**base, "engine_hours": -0.1},
        {**base, "speed_kph": -1},
        {**base, "fuel_level": -0.1},
        {**base, "fuel_level": 100.1},
        {**base, "latitude": 25},
        {**base, "longitude": 55},
    ]

    for payload in invalid_payloads:
        with pytest.raises(TelematicsError):
            normalize_device_event(
                payload,
                provider_code="demo",
                device_id="device-1",
                asset_id="asset-1",
                received_at=received,
            )


def test_normalized_event_rejects_missing_identity_and_future_timestamp():
    received = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    with pytest.raises(TelematicsError, match="required"):
        normalize_device_event(
            {"observed_at": "2026-12-16T09:59:00Z"},
            provider_code="",
            device_id="device-1",
            asset_id="asset-1",
            received_at=received,
        )
    with pytest.raises(TelematicsError, match="future"):
        normalize_device_event(
            {"observed_at": "2026-12-16T10:01:00Z"},
            provider_code="demo",
            device_id="device-1",
            asset_id="asset-1",
            received_at=received,
        )
