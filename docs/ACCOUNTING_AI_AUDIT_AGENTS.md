# NOVA Accounting AI Audit Agents

## What is implemented

NOVA performs deterministic, company-scoped accounting checks. These checks are authoritative; Fetch.ai specialists explain only the findings already detected by NOVA, and ASI:One prepares human-readable explanations. The four accounting specialist roles are:

- **Ledger auditor** — posted journal debit/credit balance and fiscal-period date checks.
- **Invoice matching auditor** — supplier invoice header/line total differences and overdue review.
- **Bank reconciliation auditor** — statement opening/closing arithmetic and aged unmatched transactions.
- **Tax auditor** — supplier invoice header tax versus the sum of line-level tax amounts.

Findings are stored per company with stable fingerprints. Repeated scans update existing findings rather than creating duplicate alerts. A finding is resolved when its condition disappears and reopened if it returns. Staff can acknowledge, assign, resolve or reopen findings in the Accounts workspace.

## NOVA API

- POST /procurement/companies/{company_id}/accounting-ai/runs?language=ar|en|fr — run an immediate audit and request specialist explanations.
- GET /procurement/companies/{company_id}/accounting-ai/findings — list company findings.
- PATCH /procurement/companies/{company_id}/accounting-ai/findings/{finding_id} — acknowledge, assign or resolve a finding.
- POST /procurement/companies/{company_id}/accounting-ai/agent-reports — request a fresh specialist assessment.
- GET /procurement/companies/{company_id}/accounting-ai/agent-reports — retrieve saved reports.

The audit service never edits journal entries, approves invoices, matches bank transactions, posts payments, releases purchase orders or executes payments. Staff make corrections through existing NOVA workflows.

## Automatic and periodic checks

Successful writes to company Accounts, General Ledger, Banking, Tax, Receivables, Payroll and Opening Balances routes trigger a read-only audit scan. When findings exist, a background task requests a Fetch.ai explanation; repeat assessments are rate-limited per finding to avoid repeated reports.

A Render Cron Job blueprint is included in this repository's render.yaml. It is scheduled every five minutes and runs:

    python scripts/run_accounting_ai_audit.py

It uses the same DATABASE_URL as the NOVA API. The sweep refreshes deterministic findings and requests Fetch.ai reports only for findings that have not received a recent specialist assessment. The job is defined in source but has not been deployed or configured with production secrets.

## Fetch.ai and ASI:One connection

The uAgents and authenticated bridge are implemented in the separate repository:
https://github.com/Abderraoufhicher/nova-procurement-agents/pull/25

That PR adds four independent Fetch.ai specialists and keeps the six procurement agents unchanged. Each specialist receives only minimal evidence assigned to its role. The bridge checks company access using the NOVA service JWT and signs agent messages with HMAC-SHA256. The shared HMAC secret is never sent in the message. ASI:One (model identifier asi1) explains the supplied findings; it cannot create new findings or alter financial records.

Configure these private values on the agent worker:

- NOVA_ACCOUNTING_LEDGER_AUDITOR_SEED
- NOVA_ACCOUNTING_INVOICE_AUDITOR_SEED
- NOVA_ACCOUNTING_BANK_AUDITOR_SEED
- NOVA_ACCOUNTING_TAX_AUDITOR_SEED
- NOVA_ACCOUNTING_AUDIT_SHARED_TOKEN (at least 32 random characters)
- ASI_ONE_API_KEY (or ASI1_API_KEY)

Use four distinct uAgent seeds and register the agents with Agentverse Mailbox. Copy the registered addresses into the bridge service:

- NOVA_ACCOUNTING_LEDGER_AUDITOR_ADDRESS
- NOVA_ACCOUNTING_INVOICE_AUDITOR_ADDRESS
- NOVA_ACCOUNTING_BANK_AUDITOR_ADDRESS
- NOVA_ACCOUNTING_TAX_AUDITOR_ADDRESS

The bridge service also needs the same NOVA_ACCOUNTING_AUDIT_SHARED_TOKEN, NOVA_API_URL and NOVA_BRIDGE_API_TOKEN. Set NOVA_AGENT_BRIDGE_TOKEN on the NOVA API to the same value as NOVA_BRIDGE_API_TOKEN so the bridge can verify company access. The NOVA API and its Cron Job need:

- NOVA_ACCOUNTING_AUDIT_BRIDGE_URL — HTTPS base URL of the authenticated bridge.
- NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN — same private value as the bridge's NOVA_BRIDGE_API_TOKEN.

Never commit seeds, JWTs, ASI:One keys or shared tokens.

## Deployment status

The NOVA implementation is in draft PR #38. The Fetch.ai specialists are in draft PR #25 in the agent repository. The Render Cron Job is defined in source but has not been deployed. No production Render service, Agentverse identity or production secret has been changed. Live specialist responses and the five-minute schedule must be verified after the PRs are reviewed, the Agentverse identities are registered, and the private Render environment variables are configured.
