# NOVA Accounting AI Audit Agents

## Scope

The accounting audit service is a separate, read-only team from the six procurement agents.
It currently runs deterministic checks against NOVA's company-scoped database:

- **Ledger auditor**: posted journal debit/credit balance and fiscal-period date checks.
- **Invoice matching auditor**: supplier invoice header versus detail-line total and overdue review queue.
- **Bank reconciliation auditor**: statement opening/closing arithmetic and aged unmatched bank lines.

Findings are persisted per company with stable fingerprints. Repeated scans update the same finding rather than creating duplicate alerts. A finding is automatically resolved only when its underlying deterministic condition is no longer present; a later recurrence reopens the same finding.

## API

- `POST /procurement/companies/{company_id}/accounting-ai/runs` — run an immediate audit (company admin/accounts manager).
- `GET /procurement/companies/{company_id}/accounting-ai/findings` — list findings (accounts roles).
- `PATCH /procurement/companies/{company_id}/accounting-ai/findings/{finding_id}` — acknowledge, assign, or resolve a finding (company admin/accounts manager).

The service never edits journal entries, approves invoices, matches bank transactions, or posts payments. Human users must perform corrections through the existing NOVA workflows.

## Near-real-time and periodic execution

The API triggers a read-only audit after successful writes to company accounts, ledger, banking, tax, receivables and people-finance routes. For changes made outside the NOVA API, schedule the following command as a Render Cron Job every five minutes:

```bash
python -m scripts.run_accounting_ai_audit
```

Use the same `DATABASE_URL` as the NOVA API. Do not expose this command as a public endpoint.

## Fetch.ai integration boundary

The accounting audit data and findings remain authoritative in NOVA. Fetch.ai uAgents/Agentverse and ASI:One are the intended orchestration and explanation layer; an LLM must not invent accounting findings or be granted write access to the ledger. Agent identity/seed credentials and Agentverse tokens must be configured as private environment variables before deploying those remote agents. This PR does not claim that external Agentverse identities have been registered or that an Agentverse deployment has been activated.
