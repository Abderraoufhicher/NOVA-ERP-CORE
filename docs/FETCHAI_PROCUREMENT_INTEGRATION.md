# NOVA Procurement — Fetch.ai Agent Integration Contract

## Purpose

Keep the procurement workflow in NOVA as the authoritative business system. Fetch.ai uAgents coordinate procurement-only assistants; they do not become a second database or a parallel purchase-order application.

## Canonical workflow

1. Department user creates a purchase request in the Purchase Orders workspace.
2. Procurement Manager agent may triage the request and delegate supplier research, RFQ preparation, quotation analysis, negotiation support, inventory checks, and demand forecasting.
3. NOVA remains the system of record for suppliers, RFQs, quotations, award decisions, purchase orders, receipts, invoices, and approvals.
4. An agent may return structured recommendations or a draft. It must not issue a purchase order, approve an award, commit funds, approve an invoice, or record a payment.
5. A permitted NOVA user reviews and explicitly approves sensitive actions in the application. The existing server-side role checks and audit records remain authoritative.

## Integration boundary

- Agents communicate through versioned uAgents protocols and a protected NOVA API gateway.
- The gateway authenticates the company, user, role, request ID, and agent identity; it validates payloads and applies idempotency keys.
- Agent messages carry stable NOVA identifiers (company, purchase request, RFQ, quotation, supplier, purchase order) and correlation IDs. Agents must not invent or allocate canonical PO numbers.
- Agent outputs are recommendations with provenance, confidence, supporting evidence, and timestamps. They are not trusted commands.
- The procurement database remains the source of truth. Agents do not connect directly to PostgreSQL or call internal database models.
- No agent receives payment credentials, private keys, or authority to perform a financial transaction.

## Finance and inventory controls

- A supplier invoice must reference one issued NOVA purchase order and the matching supplier.
- The existing invoice-to-PO checks, goods-receipt checks, manager review, payment schedule, and external payment reference remain server-enforced.
- Agents may flag mismatches, price variance, missing receipts, delivery risks, and budget exceptions; they cannot override a failed validation or approve the exception.
- Purchase-order issuance and financial commitments always require an authorized human action.

## Blockchain phase (deferred)

Blockchain is a later audit/attestation layer, not the transactional database. After the uAgents workflows are built and tested, NOVA may anchor hashes of approved event records (for example, a PO issuance or approval event) and their timestamps. Do not put invoices, supplier documents, personal data, bank details, credentials, or full business payloads on-chain. Any signing key must remain outside agents and be controlled by an explicitly authorized signer.

## Versioning and event envelope

Future gateway events should use a versioned envelope with:
- `schema_version`
- `event_id` and `correlation_id`
- `company_id` and `actor_id`
- `agent_id` and `agent_role`
- `entity_type` and `entity_id`
- `event_type`
- `occurred_at`
- `payload`
- `evidence_refs`

Start with read-only context and recommendations. Add draft-writing capabilities only after protocol validation, permission checks, idempotency, audit logging, and human approval are tested end to end.
