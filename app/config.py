
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(min_length=1)
    secret_key: str = Field(min_length=32)

    # API documentation is disabled by default; enable only in trusted non-production environments.
    api_docs_enabled: bool = False

    access_token_expire_minutes: int = Field(
        default=60,
        ge=1,
        le=1440,
    )

    # CORS
    cors_origins: str = (
        "https://nova-platform-9imo.onrender.com,"
        "http://localhost:3000,http://127.0.0.1:3000"
    )

    login_rate_limit_attempts: int = Field(
        default=5,
        ge=1,
        le=20,
    )

    login_rate_limit_window_seconds: int = Field(
        default=900,
        ge=60,
        le=86400,
    )

    rate_limit_redis_url: str | None = None

    # Shared API throttling. Redis coordinates limits across instances; the
    # in-process fallback keeps single-instance deployments operational.
    api_rate_limit_requests: int = Field(default=60, ge=10, le=10000)
    api_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)

    # Platform owner receives company registration approval requests.
    nova_platform_owner_email: str | None = None

    # Fail-closed opt-ins (default off). Direct company creation bypasses the
    # platform-owner approval workflow, and open registration bypasses the
    # create-a-company request flow; enable only deliberately (e.g. tests or
    # a private single-tenant deployment), never merely because the owner
    # email above is unset.
    allow_direct_company_creation: bool = False
    allow_open_registration: bool = False

    # Mandatory TOTP MFA for privileged accounts (platform owner, delegated
    # platform admins, company admins, HR and accounts managers). On by
    # default; disabling is a deliberate, visible weakening of account
    # security and should only be done temporarily (e.g. tests, or a
    # break-glass recovery while re-enrolling a locked-out admin).
    require_mfa_for_privileged_roles: bool = True

    # Brevo
    brevo_api_key: str | None = None

    # SMTP
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "NOVA Platform"
    smtp_use_tls: bool = True
    smtp_timeout_seconds: int = Field(default=15, ge=5, le=60)

    # Microsoft Graph (Outlook) supplier RFQ delivery
    ms_graph_tenant_id: str | None = None
    ms_graph_client_id: str | None = None
    ms_graph_client_secret: str | None = None
    ms_graph_sender_email: str | None = None

    # WhatsApp Business Cloud API
    whatsapp_cloud_api_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_api_version: str = "v23.0"
    whatsapp_rfq_template_name: str | None = None
    whatsapp_rfq_template_language: str = "en"

    # Private procurement agent gateway
    procurement_agent_gateway_url: str | None = None
    procurement_agent_gateway_token: str | None = None

    # Frontend
    frontend_base_url: str = "http://localhost:3000"

    email_verification_token_minutes: int = Field(
        default=30,
        ge=5,
        le=1440,
    )

    password_reset_token_minutes: int = Field(
        default=30,
        ge=5,
        le=120,
    )

    # Password policy (batch 7). Applied only when a password is set
    # (registration, reset, change) -- existing passwords keep
    # working, so raising these never locks out current users,
    # including the platform owner and company admins.
    password_min_length: int = Field(default=10, ge=8, le=64)
    password_require_symbol: bool = False
    # Number of previous password hashes that may not be reused.
    password_history_count: int = Field(default=5, ge=0, le=24)

    # Company subdomains (batch 8). Routing enforcement is opt-in:
    # until wildcard DNS + TLS for *.{base} exist and this is enabled,
    # host headers are ignored exactly as before. When enabled, a
    # company-scoped request arriving on another company's subdomain
    # (or an unknown slug) is rejected.
    company_subdomain_base_domain: str = "operation.nova.com"
    company_subdomain_routing_enabled: bool = False

    # Outlook / Gmail OAuth (batch 8). All optional and fail-closed:
    # without a client id the connect endpoint reports not_configured
    # (503) instead of fabricating a connection. Client secrets are
    # server-side only and never returned by any API.
    outlook_oauth_client_id: str | None = None
    outlook_oauth_client_secret: str | None = None
    outlook_oauth_tenant_id: str = "common"
    outlook_oauth_redirect_uri: str | None = None
    gmail_oauth_client_id: str | None = None
    gmail_oauth_client_secret: str | None = None
    gmail_oauth_redirect_uri: str | None = None
    # Dedicated secret (>=32 chars) encrypting stored OAuth tokens.
    # Unset => token storage is refused outright (no plaintext, and no
    # reuse of SECRET_KEY / the TOTP key for a third purpose).
    integration_token_encryption_secret: str | None = None

    @field_validator("secret_key")
    @classmethod
    def reject_example_or_weak_secret(cls, value: str) -> str:
        if (
            len(set(value)) < 12
            or "replace-with" in value.lower()
            or "change-me" in value.lower()
        ):
            raise ValueError(
                "SECRET_KEY must be a unique, random secret of at least 32 characters"
            )
        return value

    @field_validator("frontend_base_url")
    @classmethod
    def validate_frontend_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("https://", "http://")):
            raise ValueError(
                "FRONTEND_BASE_URL must start with http:// or https://"
            )
        return value

    @property
    def allowed_origins(self) -> list[str]:
        configured = [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]
        # Keep the GitLab-backed Render preview authorized without replacing
        # any deployment-specific CORS origins configured in the environment.
        required = [
            "https://nova-platform-9imo.onrender.com",
            "https://nova-platform-github-v2.onrender.com",
            "https://nova-erp-core.pages.dev",
            "https://nova-platform-gitlab-preview.onrender.com",
            "https://nova-design-review-7cg9.onrender.com",
        ]
        return list(dict.fromkeys([*configured, *required]))


settings = Settings()
