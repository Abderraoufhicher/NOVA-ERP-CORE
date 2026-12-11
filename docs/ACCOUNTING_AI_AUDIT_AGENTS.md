# NOVA Accounting AI Audit

## What is implemented

NOVA performs deterministic, company-scoped accounting checks. These checks are authoritative. The **single shared ASI:One agent** already used by NOVA Procurement explains the verified findings for the Accounts department. It uses scoped specialist roles:

- **Ledger auditor** — posted journal debit/credit balance and fiscal-period date checks.
- **Invoice matching auditor** — supplier invoice header/line total differences and overdue review.
- **Bank reconciliation auditor** — statement opening/closing arithmetic and aged unmatched transactions.
- **Tax auditor** — supplier invoice header tax versus the sum of line-level tax amounts.
- **Accounting audit manager** — consolidates the specialist explanations into a concise management report.

These are logical roles handled by one ASI:One model, not separate uAgents or Agentverse identities. The same ASI:One credential and bridge service are reused for procurement and accounting.

Findings are stored per company with stable fingerprints. Repeated scans update existing findings rather than creating duplicate alerts. A finding is resolved when its condition disappears and reopened if it returns. Staff can acknowledge, assign, resolve or reopen findings in the Accounts workspace.

## NOVA API

- POST /procurement/companies/{company_id}/accounting-ai/runs?language=ar|en|fr — run an immediate audit and request specialist explanations.
- GET /procurement/companies/{company_id}/accounting-ai/findings — list company findings.
- PATCH /procurement/companies/{company_id}/accounting-ai/findings/{finding_id} — acknowledge, assign or resolve a finding.
- POST /procurement/companies/{company_id}/accounting-ai/agent-reports — request a fresh specialist assessment.
- GET /procurement/companies/{company_id}/accounting-ai/agent-reports — retrieve saved reports.

The audit service never edits journal entries, approves invoices, matches bank transactions, posts payments, releases purchase orders or executes payments. Staff make corrections through existing NOVA workflows.

## Automatic and periodic checks

Successful writes to company Accounts, General Ledger, Banking, Tax, Receivables, Payroll and Opening Balances routes trigger a read-only audit scan. When findings exist, a background task requests an explanation from the shared ASI:One bridge; repeat assessments are rate-limited per finding to avoid repeated reports.

A Render Cron Job blueprint is included in this repository's render.yaml. It is scheduled every five minutes and runs:

    python scripts/run_accounting_ai_audit.py

It uses the same DATABASE_URL as the NOVA API. The sweep refreshes deterministic findings and requests ASI:One reports only for findings that have not received a recent assessment. The job is defined in source but has not been deployed or configured with production secrets.

## Shared ASI:One connection

The existing procurement bridge in the agent repository serves both domains:
https://github.com/Abderraoufhicher/nova-procurement-agents/pull/27

The bridge calls the same ASI:One model (`asi1`) used for procurement. Accounting Manager, Ledger Auditor, Invoice Match Auditor, Bank Reconciliation Auditor and Tax Auditor are scoped roles in the accounting prompt; no additional uAgents, Agentverse registrations, mailbox addresses, seeds, accounting worker or accounting-specific shared token are required.

The bridge validates company access using the existing NOVA service credential. It sends only bounded finding metadata (finding ID, role, rule, severity, title, concise description, recommendation and limited source identifiers) to ASI:One. Raw invoice files, bank account numbers and full ledger details are not sent.

The existing bridge service requires its current `ASI_ONE_API_KEY` (or supported legacy `ASI1_API_KEY`), `NOVA_API_URL`, `NOVA_API_TOKEN` and `NOVA_BRIDGE_API_TOKEN`. Do not create a separate accounting worker or configure accounting Agentverse secrets.

The NOVA API reuses its existing shared bridge configuration (`NOVA_AGENT_BRIDGE_URL` and `NOVA_AGENT_BRIDGE_TOKEN`). Optional accounting-specific overrides are `NOVA_ACCOUNTING_AUDIT_BRIDGE_URL` and `NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN`; when present they take precedence. The bearer token must match `NOVA_BRIDGE_API_TOKEN` on the existing bridge service. The Cron Job uses the same NOVA environment configuration.

Never commit API keys, JWTs or bridge tokens.

## Deployment status

- Shared bridge PR #27 is merged. The existing `nova-procurement-agents` Render service is deployed and live with the shared ASI:One accounting routes.
- NOVA PR #38 is merged. The `nova-api` Render service is deployed and live; the accounting audit migrations reached revision `aib20261211b`.
- GitHub Actions passed for NOVA automated tests, frontend build and self-hosted container build on the final reviewed code. The self-hosted health-check port mismatch was corrected by explicitly setting `PORT=8000` in the Compose API service.
- Render confirmed the existing ASI:One model credential is configured, and the bridge successfully verified NOVA central agent-service connectivity.
- Accounting roles are handled by the same ASI:One model as procurement. No separate accounting uAgents, Agentverse registrations, seeds, addresses or worker were created.
- The five-minute Cron Job remains defined in `render.yaml` but is not deployed. Render's Blueprint planning returned `need_payment_info`; no Cron resource was created and no billing change was made.
- A real, authenticated accounting finding has not yet been submitted through the live route, so a completed end-to-end ASI:One assessment is not claimed. Finance-write event triggers and manual audit routes are deployed.
