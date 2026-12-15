"""Shared, company-scoped purchase order numbering."""

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.procurement.models import Company


def generate_purchase_order_number(
    db: Session,
    company_id: str,
) -> str:
    """
    Generate a shared PO number across manual and RFQ purchase orders.

    The company row lock serializes number generation for the same company,
    preventing concurrent requests from receiving the same sequence number.
    """

    company = db.scalar(
        select(Company)
        .where(Company.id == company_id)
        .with_for_update()
    )

    if company is None:
        raise HTTPException(
            status_code=404,
            detail="Company not found",
        )

    year = datetime.now(timezone.utc).year % 100
    prefix = f"PO-{year:02d}-"

    # Import lazily to avoid circular imports between procurement modules.
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder
    from app.procurement.purchase_orders import PurchaseOrder

    manual_numbers = db.scalars(
        select(ManualPurchaseOrder.po_number).where(
            ManualPurchaseOrder.company_id == company_id,
            ManualPurchaseOrder.po_number.like(f"{prefix}%"),
        )
    ).all()

    rfq_numbers = db.scalars(
        select(PurchaseOrder.po_number).where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.po_number.like(f"{prefix}%"),
        )
    ).all()

    highest_sequence = 0

    for number in [*manual_numbers, *rfq_numbers]:
        if not isinstance(number, str) or not number.startswith(prefix):
            continue

        sequence_text = number[len(prefix):]

        if sequence_text.isdigit():
            highest_sequence = max(
                highest_sequence,
                int(sequence_text),
            )

    next_sequence = highest_sequence + 1

    return f"{prefix}{next_sequence:04d}"
