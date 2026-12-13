"""Run read-only accounting AI audits for all active NOVA companies.

Schedule this command as a Render Cron Job (recommended every 5 minutes).
It uses the same NOVA database and deterministic audit rules as the API.
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import select

from app.db import SessionLocal, set_tenant_context
from app.procurement.accounting_ai_audit import _run_and_persist, _request_agent_assessments
from app.procurement.models import Company

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("nova.accounting_ai_audit")


def main() -> int:
    with SessionLocal() as db:
        company_ids = list(db.scalars(
            select(Company.id).where(Company.is_active.is_(True)).order_by(Company.id)
        ).all())
    completed = 0
    for company_id in company_ids:
        try:
            with SessionLocal() as db:
                # Revalidate after enumeration; the company may have been
                # deactivated before this per-company job starts.
                company = db.scalar(
                    select(Company).where(
                        Company.id == company_id,
                        Company.is_active.is_(True),
                    )
                )
                if company is None:
                    raise RuntimeError("Company is no longer active")
                set_tenant_context(db, company_id)
                result = _run_and_persist(db, company_id, trigger="scheduled")
                result["fetch_ai"] = _request_agent_assessments(db, company_id, language="ar", force=False)
            completed += 1
            logger.info(
                "Accounting audit completed for company=%s findings=%s",
                company_id, result["findings_count"],
            )
        except Exception:
            logger.exception("Accounting audit failed for company=%s", company_id)
    logger.info("Accounting audit sweep finished: %s/%s companies", completed, len(company_ids))
    return 0 if completed == len(company_ids) else 1


if __name__ == "__main__":
    raise SystemExit(main())
