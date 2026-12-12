
"""Read-only Microsoft Dynamics 365 Finance & Operations client."""

import os
import re
import time
from typing import Any
from urllib.parse import quote

import httpx


class Dynamics365ConfigurationError(Exception):
    """Raised when Dynamics 365 credentials are missing."""


class Dynamics365Client:
    """Read-only OData client for Microsoft Dynamics 365 F&O."""

    def __init__(self) -> None:
        self.base_url = os.getenv(
            "DYNAMICS365_BASE_URL",
            "https://peikko.operations.dynamics.com",
        ).rstrip("/")

        self.tenant_id = os.getenv("DYNAMICS365_TENANT_ID", "")
        self.client_id = os.getenv("DYNAMICS365_CLIENT_ID", "")
        self.client_secret = os.getenv("DYNAMICS365_CLIENT_SECRET", "")
        self.company_id = os.getenv("DYNAMICS365_COMPANY_ID", "gau")

        self._access_token: str | None = None
        self._token_expires_at = 0

    def _validate_configuration(self) -> None:
        if not all(
            [
                self.tenant_id,
                self.client_id,
                self.client_secret,
                self.base_url,
            ]
        ):
            raise Dynamics365ConfigurationError(
                "Dynamics 365 credentials are not configured."
            )

    async def _get_access_token(self) -> str:
        self._validate_configuration()

        if self._access_token and time.time() < self._token_expires_at:
            return self._access_token

        token_url = (
            "https://login.microsoftonline.com/"
            f"{quote(self.tenant_id, safe='')}/oauth2/token"
        )

        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "resource": self.base_url,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(token_url, data=payload)
            response.raise_for_status()
            token_data = response.json()

        self._access_token = token_data["access_token"]
        expires_in = int(token_data.get("expires_in", 3600))
        self._token_expires_at = time.time() + max(expires_in - 60, 60)

        return self._access_token

    async def get_entity(
        self,
        entity_name: str,
        params: dict[str, Any] | None = None,
        company_scoped: bool = True,
    ) -> dict[str, Any]:
        """Read records from an OData entity. No write operations are exposed."""

        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", entity_name):
            raise ValueError("Invalid Dynamics 365 entity name.")

        token = await self._get_access_token()
        query_params = dict(params or {})

        if company_scoped:
            existing_filter = query_params.get("$filter")
            company_filter = f"dataAreaId eq '{self.company_id}'"

            query_params["$filter"] = (
                f"({existing_filter}) and ({company_filter})"
                if existing_filter
                else company_filter
            )
            query_params["cross-company"] = "true"

        url = f"{self.base_url}/data/{entity_name}"

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=headers,
                params=query_params,
            )
            response.raise_for_status()
            return response.json()
