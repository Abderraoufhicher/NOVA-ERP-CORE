"""Run read-only accounting AI audits for all active NOVA companies.

Schedule this command as a Render Cron Job (recommended every 5 minutes).
It uses the same NOVA database and deterministic audit rules as the API.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# Documented invocation is `python scripts/run_accounting_ai_audit.py`
# (render.yaml), which puts scripts/ — not the repo root — on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal
from app.procurement.accounting_ai_audit import (
    _run_and_persist,
    _request_agent_assessments,
    list_active_company_ids,
)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("nova.accounting_ai_audit")


def main() -> int:
    with SessionLocal() as db:
        # Fail-closed RLS: unscoped Company query returns no rows; the
        # helper confines platform access to this id-only listing.
        company_ids = list_active_company_ids(db)
    completed = 0
    for company_id in company_ids:
        try:
            with SessionLocal() as db:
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
