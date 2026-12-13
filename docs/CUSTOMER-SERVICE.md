# Customer Service (batch M4)

Backend module `customer_service` under
`/procurement/companies/{company_id}/customer-service`, migration
`cs20261213a` on `mfg20261213c`. Twelve new tenant tables
(`cs_teams`, `cs_sla_policies`, `cs_sla_holidays`, `cs_tickets`,
`cs_ticket_events`, `cs_communications`, `cs_followup_tasks`,
`cs_complaints`, `cs_warranties`, `cs_return_requests`, `cs_feedback`,
`cs_sla_events`), each with `company_id`, composite tenant foreign
keys and the fail-closed `tenant_isolation` RLS policy. Diagnostics
inventory: 165 -> 177 tenant tables (176 `company_id` + `companies`),
target head `cs20261213a`.

## Roles and permissions

New roles `customer_service_manager` (operate + approve) and
`customer_service_agent` (operate) in the permission matrix,
`KNOWN_ROLES`, member invite/role schemas and the
`ck_company_membership_role` CHECK (widened by the migration).
Sales/quality/finance/production/project roles read; HR has no
access; auditor/board are read-only. Agents work only their own or
unassigned tickets. Neither CS role has finance access: complaint
compensation is visible/settable/approvable by finance roles only,
refunds require finance approval, and customer financials in the
unified profile are finance-gated (documents are shown without
amounts to other read roles).

## What is implemented

- Tickets: unique number, customer/type, category, priority,
  channel, team, assigned agent (validated CS member), linked sales
  order / product (item) / AR invoice / delivery (customer
  consistency enforced), lifecycle
  new -> open -> assigned -> in_progress -> waiting_customer /
  waiting_internal -> resolved -> closed, reopen with mandatory
  reason, idempotency-key duplicate prevention (repeat returns the
  original), append-only timeline events, audit, deduped assignment
  notifications.
- SLA: policies matched by priority + category/customer type
  (exact beats wildcard), working days/hours/timezone/holidays,
  business-minute first-response and resolution deadlines,
  breach marking + escalation via `POST /sla/evaluate` (idempotent,
  deduped events/notifications), append-only SLA history. Deadlines
  cannot be reset by agents: priority changes and SLA resets are
  manager-only, reasoned, and preserve old/new values in history.
  Fallback targets apply when no policy matches.
- Communications: customer-visible messages vs internal notes
  (internal notes are invisible to the customer view and to non-CS
  read roles), phone/meeting records, follow-up tasks, unified
  timeline. External email is never sent: `email_record` rows carry
  `delivery_status='not_sent_by_system'`.
- Complaints: severity, department, root cause, corrective/
  preventive action, escalation with notifications, resolution
  approval (maker-checker) and independent closure verification,
  links to quality NCR/inspection, production order, sales order and
  AR invoice, finance-restricted compensation.
- Returns/warranty: warranty records with coverage/expiry (expired
  or void warranties cannot start claims); RMA request ->
  authorization (manager) -> receipt (quality inspection record) ->
  inspection -> verification (CS/quality manager) -> repair /
  replacement approval / sales-return execution. Execution reuses
  the existing sales-return posting (restock, tracking, costing)
  and places an inventory quality quarantine hold released through
  the quality module. Refunds wait in `refund_pending_finance`;
  finance approval creates the AR credit-note draft through the
  existing sales-return credit-note path (independent finance
  approval/GL posting remain in AR/GL).
- Feedback ratings with trend grouping (month/category/agent/
  rating), unified customer profile, and a dashboard (status/
  priority/category counts, breaches, average first-response and
  resolution minutes, SLA compliance, agent workload, complaint and
  return breakdowns, feedback average).

## Limitations / not implemented

- No frontend in this batch (backend only, as commissioned).
- No external email/WhatsApp sending and no customer portal login;
  customer-visible communications are records for staff to relay.
- Replacement approval links an existing replacement sales order; it
  does not auto-create one. Repair completion is a status record (no
  parts consumption / service costing).
- SLA evaluation is an explicit manager-triggered endpoint (no
  background scheduler was added); breach flags are also computed
  live as `sla_status` on ticket reads.
- PostgreSQL RLS/diagnostics behaviour is covered by the existing
  opt-in PostgreSQL tests (updated counts); it was not run against a
  live PostgreSQL in this batch if none was available.
