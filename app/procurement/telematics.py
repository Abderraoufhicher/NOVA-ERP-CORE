"""Provider-neutral telematics contracts for fleet and equipment integrations.

This module deliberately contains no vendor credentials or network client.
A provider adapter must be explicitly registered by the application before
any device data can be treated as live. Manual observations remain distinct
from device-originated telemetry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Protocol, runtime_checkable


class TelematicsError(ValueError):
    """Raised when a provider or telemetry payload is invalid."""


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    provider_code: str
    connected: bool
    checked_at: datetime
    message: str | None = None


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    provider_code: str
    device_id: str
    asset_id: str
    observed_at: datetime
    received_at: datetime
    source: str
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    engine_hours: Decimal | None = None
    fuel_level: Decimal | None = None
    speed_kph: Decimal | None = None
    ignition_on: bool | None = None
    external_event_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider_code": self.provider_code,
            "device_id": self.device_id,
            "asset_id": self.asset_id,
            "observed_at": self.observed_at.isoformat(),
            "received_at": self.received_at.isoformat(),
            "source": self.source,
            "latitude": str(self.latitude) if self.latitude is not None else None,
            "longitude": str(self.longitude) if self.longitude is not None else None,
            "engine_hours": str(self.engine_hours) if self.engine_hours is not None else None,
            "fuel_level": str(self.fuel_level) if self.fuel_level is not None else None,
            "speed_kph": str(self.speed_kph) if self.speed_kph is not None else None,
            "ignition_on": self.ignition_on,
            "external_event_id": self.external_event_id,
        }


@runtime_checkable
class TelematicsAdapter(Protocol):
    """Minimal adapter contract; implementations own vendor API details."""

    provider_code: str

    async def health_check(self) -> ProviderHealth: ...

    async def fetch_events(
        self, *, device_id: str, since: datetime | None = None
    ) -> list[Mapping[str, Any]]: ...


def _decimal(value: Any, field: str, *, minimum: Decimal | None = None,
             maximum: Decimal | None = None) -> Decimal | None:
    if value is None:
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise TelematicsError(f"{field} must be a valid decimal") from None
    if not result.is_finite():
        raise TelematicsError(f"{field} must be finite")
    if minimum is not None and result < minimum:
        raise TelematicsError(f"{field} is below its permitted minimum")
    if maximum is not None and result > maximum:
        raise TelematicsError(f"{field} is above its permitted maximum")
    return result


def _timestamp(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise TelematicsError(f"{field} must be an ISO-8601 timestamp") from None
    else:
        raise TelematicsError(f"{field} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise TelematicsError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def normalize_device_event(
    payload: Mapping[str, Any], *, provider_code: str, device_id: str,
    asset_id: str, received_at: datetime | None = None,
) -> TelemetryEvent:
    """Validate and normalize one device event; never label manual input live."""
    provider = str(provider_code or "").strip().lower()
    device = str(device_id or "").strip()
    asset = str(asset_id or "").strip()
    if not provider or not device or not asset:
        raise TelematicsError("provider_code, device_id and asset_id are required")
    if not isinstance(payload, Mapping):
        raise TelematicsError("telemetry payload must be an object")

    latitude = _decimal(payload.get("latitude"), "latitude",
                        minimum=Decimal("-90"), maximum=Decimal("90"))
    longitude = _decimal(payload.get("longitude"), "longitude",
                         minimum=Decimal("-180"), maximum=Decimal("180"))
    if (latitude is None) != (longitude is None):
        raise TelematicsError("latitude and longitude must be supplied together")

    ignition = payload.get("ignition_on")
    if ignition is not None and not isinstance(ignition, bool):
        raise TelematicsError("ignition_on must be a boolean")

    observed = _timestamp(payload.get("observed_at"), "observed_at")
    received = _timestamp(received_at or datetime.now(timezone.utc), "received_at")
    if observed > received:
        raise TelematicsError("observed_at cannot be in the future")

    return TelemetryEvent(
        provider_code=provider,
        device_id=device,
        asset_id=asset,
        observed_at=observed,
        received_at=received,
        source="device",
        latitude=latitude,
        longitude=longitude,
        engine_hours=_decimal(payload.get("engine_hours"), "engine_hours",
                              minimum=Decimal("0")),
        fuel_level=_decimal(payload.get("fuel_level"), "fuel_level",
                            minimum=Decimal("0"), maximum=Decimal("100")),
        speed_kph=_decimal(payload.get("speed_kph"), "speed_kph",
                           minimum=Decimal("0")),
        ignition_on=ignition,
        external_event_id=(
            str(payload["external_event_id"]).strip()[:160]
            if payload.get("external_event_id") is not None else None
        ),
    )


class TelematicsAdapterRegistry:
    """Explicit allow-list of configured adapters, keyed by provider code."""

    def __init__(self) -> None:
        self._adapters: dict[str, TelematicsAdapter] = {}

    def register(self, adapter: TelematicsAdapter) -> None:
        code = str(getattr(adapter, "provider_code", "") or "").strip().lower()
        if not code:
            raise TelematicsError("adapter provider_code is required")
        if not isinstance(adapter, TelematicsAdapter):
            raise TelematicsError("adapter does not implement the telematics contract")
        if code in self._adapters:
            raise TelematicsError(f"adapter already registered: {code}")
        self._adapters[code] = adapter

    def get(self, provider_code: str) -> TelematicsAdapter | None:
        return self._adapters.get(str(provider_code or "").strip().lower())

    def providers(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))


registry = TelematicsAdapterRegistry()
