# NOVA Accounting AI Audit Agents

## What is implemented

NOVA runs deterministic, company-scoped accounting checks. Those checks are authoritative; Fetch.ai specialists explain only the verified findings and cannot modify financial records.

The four specialist roles are:

- **Ledger auditor** — posted journal debit/credit balance and fiscal-period date checks.
- **Invoice matching auditor** — supplier invoice header/line total differences and overdue review.
- **Bank reconciliation auditor** — bank statement opening/closing arithmetic and aged unmatched transactions.
- **Tax auditor** — supplier invoice header tax versus the sum of line-level tax amounts.

Findings are stored per company with stable fingerprints. Repeated scans update existing findings instead of creating duplicate alerts. A finding is automatically resolved when its underlying condition disappears and reopened if it returns. Staff can acknowledge, assign, resolve or reopen findings in the Accounts workspace.

## NOVA API

- `POST /procurement/companies/{company_id}/accounting-ai/runs` — run an immediate deterministic audit (company admin/accounts manager).
- `GET /procurement/companies/{company_id}/accounting-ai/findings` — list company findings.
- `PATCH /procurement/companies/{company_id}/accounting-ai/findings/{finding_id}` — acknowledge, assign or resolve a finding (company admin/accounts manager).
- `POST /procurement/companies/{company_id}/accounting-ai/agent-reports` — request Fetch.ai/ASI:One specialist explanations for open findings.
- `GET /procurement/companies/{company_id}/accounting-ai/agent-reports` — retrieve saved specialist reports.

The audit service never edits journal entries, approves invoices, matches bank transactions, posts payments, releases purchase orders or executes payments. Staff make corrections through existing NOVA workflows.

## Automatic and periodic checks

Successful writes to company Accounts, General Ledger, Banking, Tax, Receivables, Payroll and Opening Balances routes trigger a read-only audit scan.

For imports or changes made outside the NOVA API, schedule a Render Cron Job every five minutes with:

```bash
python -m scripts.run_accounting_ai_audit
```

Use the same `DATABASE_URL` as the NOVA API. This cron command performs deterministic checks and persists findings. Fetch.ai explanatory reports can be requested from the Accounts dashboard; live uAgent responses require the bridge and agent identities to be configured.

## Fetch.ai / ASI:One integration

The uAgents and authenticated bridge are implemented in the separate repository:
https://github.com/Abderraoufhicher/nova-procurement-agents/pull/25

The accounting team has four independent uAgents and does not replace the six procurement agents. Each agent receives only findings for its own role. The bridge checks company access through the NOVA service JWT, and agent messages are authenticated with HMAC signatures. ASI:One (`asi1`) is used to explain supplied evidence; its output is advisory and does not create or alter findings.

Run the dedicated team as a separate worker:

```bash
python -m scripts.run_accounting_audit_team
```

Configure these private environment variables on the agent worker:

- `NOVA_ACCOUNTING_LEDGER_AUDITOR_SEED`
- `NOVA_ACCOUNTING_INVOICE_AUDITOR_SEED`
- `NOVA_ACCOUNTING_BANK_AUDITOR_SEED`
- `NOVA_ACCOUNTING_TAX_AUDITOR_SEED`
- `NOVA_ACCOUNTING_AUDIT_SHARED_TOKEN` (at least 32 random characters)
- `ASI_ONE_API_KEY` (or `ASI1_API_KEY`)

Use four distinct uAgent seeds. The agents use Agentverse mailbox networking and log their registered addresses at startup. Copy those addresses into the bridge service:

- `NOVA_ACCOUNTING_LEDGER_AUDITOR_ADDRESS`
- `NOVA_ACCOUNTING_INVOICE_AUDITOR_ADDRESS`
- `NOVA_ACCOUNTING_BANK_AUDITOR_ADDRESS`
- `NOVA_ACCOUNTING_TAX_AUDITOR_ADDRESS`

The bridge service also needs the same `NOVA_ACCOUNTING_AUDIT_SHARED_TOKEN`, plus its existing `NOVA_BRIDGE_API_TOKEN`, `NOVA_API_URL` and valid `NOVA_API_TOKEN` service JWT. The NOVA API service needs:

- `NOVA_ACCOUNTING_AUDIT_BRIDGE_URL` — HTTPS base URL of the bridge.
- `NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN` — same private value as the bridge's `NOVA_BRIDGE_API_TOKEN`.

Never commit seeds, JWTs, ASI:One keys or shared tokens.

## Deployment status

The NOVA code, API, dashboard, migrations, tests and scheduled sweep command are in PR #38. The four-agent Fetch.ai code and authenticated bridge are in PR #25 in the agent repository. Both PRs remain unmerged. No production Render service, Cron Job, Agentverse identity or production secret has been changed. Live Fetch.ai responses and five-minute scheduled execution must be verified after the private environment variables and Render workers are configured.
