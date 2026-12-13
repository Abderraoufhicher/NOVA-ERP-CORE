
import json
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import settings


def validate_email_address(value: str) -> str:
    value = value.strip().lower()

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("Invalid email address")

    return value


def validate_password_strength(value: str) -> str:
    """Configurable policy (batch 7); set-time only, never login."""
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 UTF-8 bytes")
    if len(value) < settings.password_min_length:
        raise ValueError(
            f"Password must be at least {settings.password_min_length} "
            "characters long"
        )
    if (
        not any(char.islower() for char in value)
        or not any(char.isupper() for char in value)
        or not any(char.isdigit() for char in value)
    ):
        raise ValueError(
            "Password must contain uppercase, lowercase, and numeric characters"
        )
    if settings.password_require_symbol and not any(
        not char.isalnum() for char in value
    ):
        raise ValueError("Password must contain a symbol character")
    return value


class UserCreate(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=72)
    phone: str | None = Field(default=None, max_length=20)
    role: Literal["client", "store_owner"] = "client"

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return validate_email_address(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("phone", "full_name")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value else value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str | None
    email_verified: bool
    phone: str | None
    full_name: str
    role: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int | None = None


class EmailRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return validate_email_address(value)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        return validate_password_strength(value)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        return validate_password_strength(value)


class StoreCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    city: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=3, max_length=20)


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    city: str
    phone: str
    is_approved: bool
    owner_id: int


class PublicStoreOut(BaseModel):
    """Allowlisted fields intended for the public, approved-store catalogue."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    city: str


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None
    category: str = Field(min_length=1, max_length=80)
    unit: str = Field(min_length=1, max_length=20)
    price: float = Field(ge=0, allow_inf_nan=False)
    stock_qty: int = Field(default=0, ge=0)


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    store_id: int
    name: str
    description: str | None
    category: str
    unit: str
    price: float
    stock_qty: int


class PublicProductOut(BaseModel):
    """Public catalogue fields; internal inventory quantities stay private."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    store_id: int
    name: str
    description: str | None
    category: str
    unit: str
    price: float


class OrderItemIn(BaseModel):
    product_id: int = Field(gt=0)
    qty: int = Field(gt=0)


class OrderCreate(BaseModel):
    store_id: int = Field(gt=0)
    note: str | None = None
    items: list[OrderItemIn] = Field(min_length=1, max_length=100)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    qty: int
    unit_price: float


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    store_id: int
    status: str
    note: str | None
    created_at: datetime
    items: list[OrderItemOut]


class OrderStatusUpdate(BaseModel):
    status: Literal["confirmed", "shipped", "delivered", "cancelled"]


class AgentEventCreate(BaseModel):
    """Validated event payload posted by the authenticated NOVA agent bridge."""

    company_id: str = Field(min_length=1, max_length=36)
    event_key: str = Field(min_length=8, max_length=200)
    event_type: Literal[
        "request_status",
        "agent_status",
        "quotation_received",
        "quotation_analysis",
        "purchase_order",
        "purchase_order_draft",
        "negotiation_plan",
        "follow_up_update",
        "inventory_update",
        "demand_forecast",
    ]
    request_id: str = Field(min_length=1, max_length=100)
    rfq_id: str | None = Field(default=None, max_length=36)
    source_agent: Literal[
        "procurement_manager",
        "quotation_analysis",
        "negotiation",
        "purchase_orders",
        "supplier_follow_up",
        "inventory_demand_forecasting",
    ]
    payload: dict[str, Any]

    @field_validator("company_id", "event_key", "request_id")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("rfq_id")
    @classmethod
    def clean_rfq_id(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None

    @field_validator("payload")
    @classmethod
    def validate_payload_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Payload must contain JSON-compatible values") from exc
        if len(encoded.encode("utf-8")) > 24_000:
            raise ValueError("Agent event payload exceeds 24 KB")
        return value


class AgentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: str
    event_key: str
    event_type: str
    request_id: str
    rfq_id: str | None
    source_agent: str
    payload: dict[str, Any]
    created_at: datetime


class APIKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(default=90, ge=1, le=365)


class APIKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    key_prefix: str
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class APIKeyCreated(APIKeyOut):
    api_key: str
