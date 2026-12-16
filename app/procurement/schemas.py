
"""Validated API schemas for NOVA procurement."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CompanyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    legal_name: str | None = Field(default=None, max_length=250)
    country: str = Field(default="AE", min_length=2, max_length=2)
    currency: str = Field(default="AED", min_length=3, max_length=3)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Company name must contain at least 2 characters")
        return value

    @field_validator("legal_name")
    @classmethod
    def clean_legal_name(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("country", "currency")
    @classmethod
    def uppercase_codes(cls, value: str) -> str:
        return value.strip().upper()


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    legal_name: str | None
    country: str
    currency: str
    is_active: bool
    created_at: datetime


class SupplierCreate(BaseModel):
    organization_number: str | None = Field(default=None, max_length=100)
    supplier_code: str | None = Field(default=None, max_length=60)
    name: str = Field(min_length=2, max_length=200)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    whatsapp: str | None = Field(default=None, max_length=40)
    address: str | None = None
    legal_name: str | None = Field(default=None, max_length=250)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    bank_account_holder: str | None = Field(default=None, max_length=200)
    bank_iban_last4: str | None = Field(default=None, min_length=4, max_length=4, pattern=r"^\d{4}$")
    bank_swift_bic: str | None = Field(default=None, min_length=8, max_length=11, pattern=r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
    certification_reference: str | None = Field(default=None, max_length=150)
    certification_expiry_date: datetime | None = None
    notes: str | None = None
    classification: Literal["supplier", "subcontractor", "service_provider"] = "supplier"
    contact_person: str | None = Field(default=None, max_length=150)
    tax_registration_number: str | None = Field(default=None, max_length=100)
    payment_term_id: str | None = Field(default=None, max_length=36)
    payment_terms_text: str | None = Field(default=None, max_length=2000)
    bank_name: str | None = Field(default=None, max_length=200)
    bank_account_name: str | None = Field(default=None, max_length=200)
    bank_account_number: str | None = Field(default=None, max_length=80)
    bank_iban: str | None = Field(default=None, max_length=80)
    bank_swift: str | None = Field(default=None, max_length=30)
    status: Literal["active", "inactive", "suspended"] = "active"
    approval_status: Literal["pending", "approved", "rejected"] = "approved"

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Supplier name must contain at least 2 characters")
        return value

    @field_validator("supplier_code", "organization_number", "email", "phone", "whatsapp", "contact_person", "tax_registration_number", "payment_term_id", "payment_terms_text", "bank_name", "bank_account_name", "bank_account_number", "bank_iban", "bank_swift", "legal_name", "bank_account_holder", "bank_iban_last4", "bank_swift_bic", "certification_reference")
    @classmethod
    def clean_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("country")
    @classmethod
    def uppercase_country(cls, value):
        value = value.strip().upper() if value else None
        return value or None

    @field_validator("default_currency", "bank_swift_bic", mode="before")
    @classmethod
    def uppercase_supplier_codes(cls, value):
        value = value.strip().upper() if value else None
        return value or None


class SupplierUpdate(BaseModel):
    organization_number: str | None = Field(default=None, max_length=100)
    supplier_code: str | None = Field(default=None, max_length=60)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    whatsapp: str | None = Field(default=None, max_length=40)
    address: str | None = None
    legal_name: str | None = Field(default=None, max_length=250)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    bank_account_holder: str | None = Field(default=None, max_length=200)
    bank_iban_last4: str | None = Field(default=None, min_length=4, max_length=4, pattern=r"^\d{4}$")
    bank_swift_bic: str | None = Field(default=None, min_length=8, max_length=11, pattern=r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
    certification_reference: str | None = Field(default=None, max_length=150)
    certification_expiry_date: datetime | None = None
    notes: str | None = None
    classification: Literal["supplier", "subcontractor", "service_provider"] | None = None
    contact_person: str | None = Field(default=None, max_length=150)
    tax_registration_number: str | None = Field(default=None, max_length=100)
    payment_term_id: str | None = Field(default=None, max_length=36)
    payment_terms_text: str | None = Field(default=None, max_length=2000)
    bank_name: str | None = Field(default=None, max_length=200)
    bank_account_name: str | None = Field(default=None, max_length=200)
    bank_account_number: str | None = Field(default=None, max_length=80)
    bank_iban: str | None = Field(default=None, max_length=80)
    bank_swift: str | None = Field(default=None, max_length=30)
    status: Literal["active", "inactive", "suspended"] | None = None
    approval_status: Literal["pending", "approved", "rejected"] | None = None

    @field_validator("name")
    @classmethod
    def clean_updated_name(cls, value):
        if value is None:
            return None
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Supplier name must contain at least 2 characters")
        return value

    @field_validator("supplier_code", "organization_number", "email", "phone", "whatsapp", "contact_person", "tax_registration_number", "payment_term_id", "payment_terms_text", "bank_name", "bank_account_name", "bank_account_number", "bank_iban", "bank_swift", "legal_name", "bank_account_holder", "bank_iban_last4", "bank_swift_bic", "certification_reference")
    @classmethod
    def clean_updated_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("country")
    @classmethod
    def uppercase_updated_country(cls, value):
        value = value.strip().upper() if value else None
        return value or None

    @field_validator("default_currency", "bank_swift_bic", mode="before")
    @classmethod
    def uppercase_updated_supplier_codes(cls, value):
        value = value.strip().upper() if value else None
        return value or None


class SupplierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    supplier_code: str | None
    organization_number: str | None
    name: str
    country: str | None
    email: str | None
    phone: str | None
    whatsapp: str | None
    address: str | None
    legal_name: str | None = None
    default_currency: str | None = None
    payment_terms_days: int | None = None
    bank_account_holder: str | None = None
    bank_iban_last4: str | None = None
    bank_swift_bic: str | None = None
    bank_verification_status: str = "unverified"
    bank_details_updated_by: int | None = None
    bank_details_updated_at: datetime | None = None
    bank_reviewed_at: datetime | None = None
    bank_reviewed_by: int | None = None
    bank_verification_note: str | None = None
    certification_reference: str | None = None
    certification_expiry_date: datetime | None = None
    notes: str | None
    classification: str = "supplier"
    contact_person: str | None = None
    tax_registration_number: str | None = None
    payment_term_id: str | None = None
    payment_terms_text: str | None = None
    bank_name: str | None = None
    bank_account_name: str | None = None
    bank_account_number: str | None = None
    bank_iban: str | None = None
    bank_swift: str | None = None
    bank_details_masked: bool = False
    status: str = "active"
    approval_status: str = "approved"
    is_active: bool
    created_by: int | None = None
    updated_by: int | None = None
    created_at: datetime
    updated_at: datetime | None = None


class SupplierDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    supplier_id: str
    document_type: Literal["bank_evidence", "certificate", "tax_document", "trade_license", "quality_certificate", "other"]
    original_filename: str
    content_type: str
    file_size: int
    sha256: str
    expires_on: date | None
    notes: str | None
    uploaded_by: int
    uploaded_at: datetime
    is_active: bool
    deactivated_by: int | None
    deactivated_at: datetime | None


class SupplierBankVerificationDecision(BaseModel):
    status: Literal["verified", "rejected"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def clean_note(cls, value):
        value = value.strip() if value else None
        return value or None


class SupplierContactCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    job_title: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    whatsapp: str | None = Field(default=None, max_length=40)
    is_primary: bool = False

    @field_validator("name")
    @classmethod
    def clean_contact_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Contact name must contain at least 2 characters")
        return value

    @field_validator("job_title", "email", "phone", "whatsapp")
    @classmethod
    def clean_contact_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None


class SupplierContactUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    job_title: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    whatsapp: str | None = Field(default=None, max_length=40)
    is_primary: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_updated_contact_name(cls, value):
        if value is None:
            return None
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Contact name must contain at least 2 characters")
        return value

    @field_validator("job_title", "email", "phone", "whatsapp")
    @classmethod
    def clean_updated_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None


class SupplierContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    supplier_id: str
    name: str
    job_title: str | None
    email: str | None
    phone: str | None
    whatsapp: str | None = None
    is_primary: bool
    created_by: int | None = None
    updated_by: int | None = None
    created_at: datetime
    updated_at: datetime | None = None


class PurchaseRequestItemCreate(BaseModel):
    item_description: str = Field(min_length=2, max_length=5000)
    specification: str | None = None
    category: str | None = Field(default=None, max_length=120)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    estimated_unit_price: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=18,
        decimal_places=4,
    )
    currency: str = Field(default="AED", min_length=3, max_length=3)
    notes: str | None = None

    @field_validator("item_description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Item description must contain at least 2 characters")
        return value

    @field_validator("unit")
    @classmethod
    def clean_unit(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Unit cannot be empty")
        return value

    @field_validator("category")
    @classmethod
    def clean_category(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, value: str) -> str:
        return value.strip().upper()


class PurchaseRequestCreate(BaseModel):
    project_id: str | None = Field(default=None, max_length=36)
    department: str | None = Field(default=None, max_length=120)
    description: str | None = None
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    required_date: datetime | None = None
    items: list[PurchaseRequestItemCreate] = Field(
        min_length=1,
        max_length=200,
    )

    @field_validator("department")
    @classmethod
    def clean_department(cls, value):
        value = value.strip() if value else None
        return value or None


class PurchaseRequestItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    purchase_request_id: str
    item_description: str
    specification: str | None
    category: str | None = None
    quantity: Decimal
    unit: str
    estimated_unit_price: Decimal | None
    currency: str
    notes: str | None
    # Batch 2 project-material line fields.
    company_id: str | None = None
    project_phase_id: str | None = None
    catalog_item_id: str | None = None
    item_code: str | None = None
    preferred_supplier_id: str | None = None
    estimated_total: Decimal | None = None


class PurchaseRequestOut(BaseModel):
    id: str
    company_id: str
    request_number: str
    requested_by: int
    project_id: str | None = None
    department: str | None
    description: str | None
    priority: str
    status: str
    required_date: datetime | None
    created_at: datetime
    reviewed_by: int | None = None
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None
    # Batch 2: project-material provenance on the procurement view.
    source_type: str = "procurement"
    project_phase_id: str | None = None
    engineer_membership_id: str | None = None
    engineer_user_id: int | None = None
    justification: str | None = None
    delivery_location: str | None = None
    preferred_supplier_id: str | None = None
    currency: str | None = None
    estimated_total: Decimal | None = None
    approval_round: int = 0
    current_approval_level: int = 0
    submitted_at: datetime | None = None
    final_approved_by: int | None = None
    final_approved_at: datetime | None = None
    transferred_at: datetime | None = None
    items: list[PurchaseRequestItemOut]


class PurchaseRequestApprovalStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    step_order: int
    approver_role: Literal["company_admin", "procurement_manager"]
    status: Literal["queued", "pending", "approved", "rejected"]
    decided_by: int | None = None
    decided_at: datetime | None = None
    comment: str | None = None


class PurchaseRequestOut(BaseModel):
    id: str
    company_id: str
    request_number: str
    requested_by: int
    department: str | None
    project_name: str | None = None
    project_id: str | None = None
    description: str | None
    priority: str
    status: str
    required_date: datetime | None
    created_at: datetime
    reviewed_by: int | None = None
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None
    approval_steps: list[PurchaseRequestApprovalStepOut] = Field(default_factory=list)
    items: list[PurchaseRequestItemOut]


class PurchaseApprovalPolicyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    project_name: str | None = Field(default=None, max_length=250)
    currency: str = Field(min_length=3, max_length=3)
    min_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    max_amount: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    approval_roles: list[Literal["procurement_manager", "company_admin"]] = Field(min_length=1, max_length=2)
    priority: int = Field(default=0, ge=0, le=1000)

    @field_validator("name", "department", "project_name")
    @classmethod
    def clean_policy_text(cls, value):
        value = value.strip() if value else None
        if value is not None and len(value) < 2:
            raise ValueError("Text must contain at least two characters")
        return value

    @field_validator("currency")
    @classmethod
    def uppercase_policy_currency(cls, value):
        return value.strip().upper()

    @field_validator("approval_roles")
    @classmethod
    def unique_approval_roles(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Approval roles must be unique and ordered")
        return value

    @model_validator(mode="after")
    def validate_amount_range(self):
        if self.max_amount is not None and self.max_amount < self.min_amount:
            raise ValueError("Maximum amount must be greater than or equal to minimum amount")
        return self


class PurchaseApprovalPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    name: str
    department: str | None
    project_name: str | None
    currency: str
    min_amount: Decimal
    max_amount: Decimal | None
    approval_roles: list[str]
    priority: int
    is_active: bool
    created_at: datetime


MembershipRole = Literal[
    "company_admin",
    "procurement_manager",
    "procurement_user",
    "requester",
    "viewer",
]


class MembershipCreate(BaseModel):
    user_id: int = Field(gt=0)
    role: MembershipRole = "requester"


class MembershipRoleUpdate(BaseModel):
    role: MembershipRole


class MembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    user_id: int
    role: MembershipRole
    is_active: bool
    created_at: datetime


class ProcurementRFQCreate(BaseModel):
    purchase_request_id: str
    title: str = Field(min_length=2, max_length=250)
    description: str | None = None
    project_name: str | None = Field(default=None, max_length=250)
    # Batch 2: optional; must match the source request's project
    # when the request has one (provenance cannot be reassigned).
    project_id: str | None = Field(default=None, max_length=36)
    cost_center: str | None = Field(default=None, max_length=120)
    currency: str = Field(default="AED", min_length=3, max_length=3)
    delivery_location: str | None = None
    delivery_terms: str | None = None
    payment_terms: str | None = None
    closing_at: datetime | None = None
    supplier_ids: list[str] = Field(default_factory=list)
    supplier_category_id: str | None = None
    excluded_supplier_ids: list[str] = Field(default_factory=list)
    workflow_mode: Literal['manual', 'ai_assisted'] = 'manual'
    channels: list[Literal['email', 'whatsapp']] = Field(default_factory=lambda: ['email'], min_length=1, max_length=2)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("RFQ title must contain at least 2 characters")
        return value

    @field_validator("project_name", "cost_center")
    @classmethod
    def clean_project_fields(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("currency")
    @classmethod
    def uppercase_rfq_currency(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("supplier_ids", "excluded_supplier_ids")
    @classmethod
    def validate_supplier_ids(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("Supplier IDs cannot be blank")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Duplicate supplier IDs are not allowed")
        return cleaned

    @field_validator("supplier_category_id")
    @classmethod
    def clean_supplier_category_id(cls, value):
        value = value.strip() if value else None
        return value or None

    @model_validator(mode="after")
    def validate_supplier_selection(self):
        if not self.supplier_category_id and not self.supplier_ids:
            raise ValueError("Select a supplier category or at least one supplier")
        if self.supplier_category_id and self.supplier_ids:
            raise ValueError("Use either supplier_category_id or supplier_ids, not both")
        if self.excluded_supplier_ids and not self.supplier_category_id:
            raise ValueError("excluded_supplier_ids can only be used with supplier_category_id")
        return self

    @field_validator('channels')
    @classmethod
    def validate_channels(cls, value):
        cleaned = list(dict.fromkeys(value))
        if not cleaned:
            raise ValueError('Select at least one communication channel')
        return cleaned


class ProcurementRFQItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    rfq_id: str
    source_purchase_request_item_id: str | None
    project_phase_id: str | None = None
    item_description: str
    specification: str | None
    category: str | None = None
    quantity: Decimal
    unit: str
    currency: str
    notes: str | None


class ProcurementRFQSupplierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    rfq_id: str
    supplier_id: str
    contact_id: str | None
    invitation_status: str
    communication_channel: str
    # Auto-pulled from the supplier profile at read time (batch 2).
    supplier_name: str | None = None
    supplier_email: str | None = None
    supplier_whatsapp: str | None = None
    supplier_phone: str | None = None
    contact_person: str | None = None
    # Latest communication outcome: pending/sent/failed/not_configured.
    delivery_status: str = "pending"
    invited_at: datetime | None
    responded_at: datetime | None
    notes: str | None
    created_at: datetime


class ProcurementRFQOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    purchase_request_id: str
    rfq_number: str
    title: str
    description: str | None
    project_id: str | None = None
    project_phase_id: str | None = None
    project_code: str | None = None
    project_name: str | None = None
    cost_center: str | None = None
    status: str
    workflow_mode: str = "manual"
    currency: str
    delivery_location: str | None
    delivery_terms: str | None
    payment_terms: str | None
    closing_at: datetime | None
    issued_at: datetime | None
    created_by: int
    created_at: datetime
    updated_at: datetime
    items: list[ProcurementRFQItemOut] = Field(default_factory=list)
    suppliers: list[ProcurementRFQSupplierOut] = Field(default_factory=list)


class ProcurementQuotationItemCreate(BaseModel):
    rfq_item_id: str = Field(min_length=1, max_length=36)
    quoted_description: str | None = None
    quoted_specification: str | None = None
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    lead_time_days: int | None = Field(default=None, ge=0, le=36500)
    notes: str | None = None

    @field_validator("rfq_item_id", "unit")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("quoted_description", "quoted_specification", "notes")
    @classmethod
    def clean_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None


class ProcurementQuotationCreate(BaseModel):
    quotation_number: str | None = Field(default=None, max_length=100)
    currency: str = Field(min_length=3, max_length=3)
    tax_amount: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        max_digits=18,
        decimal_places=4,
    )
    discount_amount: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        max_digits=18,
        decimal_places=4,
    )
    delivery_days: int | None = Field(default=None, ge=0, le=36500)
    payment_terms: str | None = None
    delivery_terms: str | None = None
    validity_until: datetime | None = None
    supplier_notes: str | None = None
    items: list[ProcurementQuotationItemCreate] = Field(
        min_length=1,
        max_length=200,
    )

    @field_validator(
        "quotation_number",
        "payment_terms",
        "delivery_terms",
        "supplier_notes",
    )
    @classmethod
    def clean_quotation_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None

    @field_validator("currency")
    @classmethod
    def uppercase_quotation_currency(cls, value: str) -> str:
        return value.strip().upper()


class ProcurementQuotationItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    quotation_id: str
    rfq_item_id: str
    quoted_description: str | None
    quoted_specification: str | None
    quantity: Decimal
    unit: str
    unit_price: Decimal
    line_total: Decimal
    currency: str
    lead_time_days: int | None
    notes: str | None


class ProcurementQuotationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    rfq_supplier_id: str
    rfq_id: str | None = None
    project_id: str | None = None
    project_code: str | None = None
    project_name: str | None = None
    quotation_number: str | None
    status: str
    currency: str
    subtotal: Decimal | None
    tax_amount: Decimal | None
    discount_amount: Decimal | None
    total_amount: Decimal | None
    delivery_days: int | None
    payment_terms: str | None
    delivery_terms: str | None
    validity_until: datetime | None
    supplier_notes: str | None
    received_at: datetime
    entered_by: int | None = None
    created_at: datetime
    items: list[ProcurementQuotationItemOut] = Field(default_factory=list)


class SupplierCategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def clean_category_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Category name must contain at least 2 characters")
        return value


class SupplierCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    name: str
    description: str | None
    is_active: bool
    created_by: int | None = None
    created_at: datetime


class SupplierCategoryAssignment(BaseModel):
    category_ids: list[str] = Field(default_factory=list)


class PurchaseRequestDecision(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)
