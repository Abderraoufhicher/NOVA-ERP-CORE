# NOVA accounting AI audit deployment

## What runs

- NOVA's accounting audit rules are deterministic and read-only. They create company-scoped findings; they never post, edit, reverse, or approve financial transactions.
- The API refreshes findings after successful mutations in the accounting, ledger, banking, tax, receivables, payroll, and opening-balance areas.
- The Render Cron Job defined in render.yaml runs every five minutes. It refreshes findings for active companies and asks the Fetch.ai bridge to prepare specialist explanations for open findings.
- The Accounts dashboard can also request an on-demand Fetch.ai assessment. Human review remains mandatory.

## Render scheduler environment

Create/sync the nova-accounting-audit-scheduler Cron Job from this repository's render.yaml, then configure:

- DATABASE_URL: the same private PostgreSQL connection string used by the NOVA API.
- SECRET_KEY: the same application secret used by the NOVA API.
- NOVA_ACCOUNTING_AUDIT_BRIDGE_URL: the public base URL of the NOVA procurement-agent bridge, without an API path.
- NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN: the same private value as NOVA_BRIDGE_API_TOKEN on the bridge service.
- LOG_LEVEL: optional; defaults to INFO.

## Fetch.ai bridge and agents

The separate accounting worker in the nova-procurement-agents Render blueprint runs one coordinator and three specialists:

- NOVA_ACCOUNTING_AUDIT_MANAGER_SEED
- NOVA_LEDGER_AUDITOR_SEED
- NOVA_INVOICE_MATCH_AUDITOR_SEED
- NOVA_BANK_RECONCILIATION_AUDITOR_SEED

Configure the four corresponding Agentverse mailbox addresses in the *_ADDRESS variables in the Render blueprint. Set NOVA_ACCOUNTING_AGENT_SHARED_TOKEN to one private random value of at least 32 characters on the bridge and all four agents. Set NOVA_BRIDGE_API_TOKEN on the bridge and the NOVA API to the same private bridge credential. Configure ASI_ONE_API_KEY on the bridge if ASI:One management summaries are required.

Never commit seeds, tokens, database URLs, or API keys to GitHub. Do not reuse the agent shared token as an Agentverse seed.

## Activation and verification

1. Deploy the bridge and accounting worker from the nova-procurement-agents repository after configuring the secrets and mailbox addresses.
2. Sync the Cron Job blueprint from this repository and set the scheduler environment variables.
3. Confirm the cron job's first run completed successfully and that the Accounts dashboard lists the findings and agent reports.
4. Keep NOVA's existing procurement worker separate; the accounting roster does not replace or rename it.

The GitHub changes define the services and runtime wiring; they do not create Render resources or populate private secrets automatically.