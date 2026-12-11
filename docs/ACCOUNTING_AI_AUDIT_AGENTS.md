# NOVA Accounting AI Audit Agents

## What is implemented

NOVA runs deterministic, company-scoped accounting checks. These checks are the source of truth; Fetch.ai specialists explain the verified findings and ASI:One prepares a concise management summary.

The specialist roles are:

- **Ledger auditor** — posted journal balance and fiscal-period date checks.
- **Invoice matching auditor** — supplier invoice header/line-total differences and overdue review.
- **Bank reconciliation auditor** — statement balance arithmetic and aged unmatched bank transactions.

Findings are persisted per company with stable fingerprints. Repeated scans update the same finding rather than creating duplicates. A finding is resolved when its condition disappears and reopened if the condition returns. The Accounts dashboard displays severity, source, recommendation, status, and the separate Fetch.ai/ASI:One explanation.

## API

- POST /procurement/companies/{company_id}/accounting-ai/runs?language=ar|fr|en — run an immediate audit and request specialist explanations.
- GET /procurement/companies/{company_id}/accounting-ai/findings — list findings.
- PATCH /procurement/companies/{company_id}/accounting-ai/findings/{finding_id} — acknowledge, assign, or resolve a finding.

The service never edits journal entries, approves invoices, matches bank transactions, posts payments, releases purchase orders, or executes payments. Staff must make corrections through existing NOVA workflows.

## Automatic and periodic execution

Successful writes to company Accounts, General Ledger, Banking, Tax, Receivables, Payroll and Opening Balances routes trigger a read-only audit. For imports and changes made outside the NOVA API, create a Render Cron Job with this command and run it every five minutes:

    python -m scripts.run_accounting_ai_audit

Use the same DATABASE_URL as the NOVA API. Also provide the two bridge environment variables below to the Cron Job so scheduled findings receive Fetch.ai explanations. Do not expose the script as a public endpoint.

## Fetch.ai and ASI:One connection

The accounting uAgents live in the separate repository nova-procurement-agents. The new four-agent accounting team is separate from the existing six procurement agents:

1. Accounting Audit Manager
2. Ledger Auditor
3. Invoice Match Auditor
4. Bank Reconciliation Auditor

Create/register four unique uAgents in the same Fetch.ai Agentverse account and network used by the procurement agents. The Render blueprint in nova-procurement-agents adds a separate worker named nova-accounting-audit-agents and the bridge configuration.

Configure these private values on the nova-procurement-agents Render services:

- NOVA_ACCOUNTING_AUDIT_MANAGER_SEED
- NOVA_LEDGER_AUDITOR_SEED
- NOVA_INVOICE_MATCH_AUDITOR_SEED
- NOVA_BANK_RECONCILIATION_AUDITOR_SEED
- NOVA_ACCOUNTING_AUDIT_MANAGER_ADDRESS
- NOVA_LEDGER_AUDITOR_ADDRESS
- NOVA_INVOICE_MATCH_AUDITOR_ADDRESS
- NOVA_BANK_RECONCILIATION_AUDITOR_ADDRESS
- NOVA_ACCOUNTING_AGENT_SHARED_TOKEN (at least 32 random characters)
- ASI_ONE_API_KEY (on the API bridge service)

Set these private values on the NOVA API service and on its accounting Cron Job:

- NOVA_ACCOUNTING_AGENT_BRIDGE_URL — HTTPS base URL of the existing nova-agents-bridge Render web service.
- NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN — the same private value configured as NOVA_BRIDGE_API_TOKEN on that bridge.

The bridge's NOVA_API_TOKEN must remain a valid NOVA Platform JWT with access to the target company. NOVA_BRIDGE_API_TOKEN must continue to match NOVA_AGENT_BRIDGE_TOKEN for the private platform event-ingestion route. Never commit seeds, JWTs, ASI:One keys, or shared tokens.

The bridge verifies its caller, checks that the NOVA JWT can access the requested company, sends only a minimal finding summary to the relevant specialist, and optionally asks ASI:One (model identifier asi1) to consolidate the results in Arabic, French or English. Raw invoice files, bank account numbers and full ledger details are not sent to ASI:One. If the external agents are unavailable, the deterministic NOVA finding remains visible and unchanged.

## Operational status

Code, API, dashboard panel, migration, scheduled sweep command and the separate Fetch.ai agent source are committed on working branches. The Fetch.ai team is not yet live: its four Agentverse identities and private Render environment values must be registered/configured, and the NOVA API bridge URL/token plus the five-minute Render Cron Job must be configured before live periodic specialist reports can be confirmed. CI success alone does not prove external Agentverse or Render configuration.
