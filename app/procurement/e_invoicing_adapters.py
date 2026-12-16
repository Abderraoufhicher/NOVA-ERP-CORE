"""Provider adapter contract and registry for electronic invoicing.

Provider-specific HTTP endpoints, authentication flows, payload formats, and
status mappings must be implemented from that ASP's official integration docs.
This module intentionally contains no guessed vendor API or embedded secrets.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from threading import RLock
from typing import Mapping, Protocol, Sequence


@dataclass(frozen=True)
class AdapterHealth:
    ready: bool
    status_code: str
    checked_at: datetime
    detail: str | None = None


@dataclass(frozen=True)
class SubmissionResult:
    provider_document_id: str
    status: str
    accepted_at: datetime | None = None
    response_reference: str | None = None


@dataclass(frozen=True)
class InboundDocument:
    provider_document_id: str
    document_type: str
    payload: bytes
    received_at: datetime


class EInvoicingAdapter(Protocol):
    """Contract implemented by a provider-specific, documentation-backed adapter.

    Credentials are resolved by a future secret-manager integration and passed
    only for the duration of a call. Implementations must not log or persist
    credential values.
    """

    provider_code: str
    country_code: str
    standard_code: str

    async def health_check(
        self, *, credentials: Mapping[str, str], environment: str
    ) -> AdapterHealth: ...

    async def submit_invoice(
        self,
        *,
        payload: bytes,
        idempotency_key: str,
        credentials: Mapping[str, str],
        environment: str,
    ) -> SubmissionResult: ...

    async def get_document_status(
        self,
        *,
        provider_document_id: str,
        credentials: Mapping[str, str],
        environment: str,
    ) -> Mapping[str, object]: ...

    async def receive_documents(
        self,
        *,
        cursor: str | None,
        credentials: Mapping[str, str],
        environment: str,
    ) -> Sequence[InboundDocument]: ...


_registry: dict[str, EInvoicingAdapter] = {}
_registry_lock = RLock()


def register_adapter(adapter: EInvoicingAdapter) -> None:
    code = str(adapter.provider_code).strip()
    if not code:
        raise ValueError("An electronic-invoicing adapter must declare provider_code")
    if not str(adapter.country_code).strip() or not str(adapter.standard_code).strip():
        raise ValueError("An adapter must declare its country_code and standard_code")
    with _registry_lock:
        if code in _registry:
            raise ValueError(f"An adapter is already registered for provider {code}")
        _registry[code] = adapter


def get_adapter(provider_code: str) -> EInvoicingAdapter | None:
    with _registry_lock:
        return _registry.get(str(provider_code).strip())


def registered_provider_codes() -> tuple[str, ...]:
    with _registry_lock:
        return tuple(sorted(_registry))


def clear_adapters_for_tests() -> None:
    """Test-only reset; production code must register adapters at startup."""
    with _registry_lock:
        _registry.clear()
