# NOVA Infrastructure Provisioning Contract

Status: architecture specification only. This document does not provision resources, connect a cloud account, migrate data, or authorize spending.

## Goals

Provide one provider-neutral control contract for NOVA Cloud, Private Cloud and Hybrid Cloud. Provider-specific implementations must sit behind adapters; company-facing APIs must not expose provider credentials or raw provider SDK payloads.

## Non-negotiable boundaries

- Every request, plan, approval, task and audit event is scoped to exactly one `company_id`.
- An active `company_admin` is required to create, approve, cancel or retry a provisioning operation. Other company members may read permitted status only.
- Planning is read-only and must not create, modify or delete provider resources.
- Applying a plan requires a separate, explicit approval of the exact immutable plan digest, its region, resource inventory, estimated recurring/one-time cost, data classes, backup design and rollback limits.
- No provider credentials, private keys, access tokens, database passwords or connection strings may be returned to the browser, stored in plan JSON, written to audit details, or sent to ASI:One.
- Never execute arbitrary shell, SQL, Terraform supplied by a user, or model-generated code. Adapters accept typed allowlisted operations only.
- Destructive actions, public network exposure, data deletion, tenant migration, key rotation and production traffic cutover require separate approvals.
- No automatic fallback to another region/provider. Region and residency constraints are hard policy gates.
- All provider calls must be idempotent, bounded by timeouts and retry budgets, and recorded in an append-only audit trail.
- NOVA must preserve customer export, restore and exit paths.

## Canonical resource intent

A provider-neutral deployment intent may describe only approved resource classes:

- `application_runtime`: NOVA API and frontend runtime.
- `relational_database`: PostgreSQL with explicit version, storage, backup and availability policy.
- `object_storage`: private bucket/container for company-owned files and encrypted backups.
- `network_boundary`: private networking, ingress policy and TLS termination.
- `secrets_reference`: reference to a provider-managed secret; never the secret value.
- `observability`: health checks, metrics, logs and alert destinations.
- `backup_target`: encrypted backup destination with retention and restore-test policy.

Each resource intent must include a stable logical key, company ID, environment, region, sizing tier, data classification, retention, encryption requirement and whether it is stateful. Unknown resource classes or provider-specific free-form arguments are rejected.

## Provider adapter interface

Adapters implement a narrow interface:

1. `validate(intent, company_policy) -> validation_report`: no network-side mutations.
2. `plan(intent, company_policy) -> immutable_plan`: provider read-only discovery plus a proposed change set.
3. `apply(plan_digest, approval_record) -> operation_status`: only the exact approved plan may be applied.
4. `inspect(operation_id) -> operation_status`: read-only state inspection.
5. `rollback(operation_id, rollback_approval) -> operation_status`: only reversible changes; destructive recovery is a separate workflow.
6. `estimate_cost(plan) -> cost_estimate`: show currency, assumptions, billing period, uncertainty and any unavailable pricing data.

The first implementation must ship with a `manual_private_cloud` adapter that exports a reviewed deployment checklist and Compose configuration reference. It must not claim that a VM or cloud resources were created. Provider-specific AWS, Azure, GCP or other adapters remain separate, opt-in integrations.

## Immutable plan envelope

Every plan records:

- `company_id`, `environment_id`, `provider_key`, `region`, `created_by`, timestamps and expiry.
- A canonical hash/digest over normalized intent, provider change set, policy snapshot and estimated cost.
- Resource additions, updates and removals separately.
- Data residency, encryption, backup/restore, network exposure and availability findings.
- Required approvals, blockers, warnings, rollback strategy and provider API versions.
- A clear `read_only_plan` marker until approval and apply are separately completed.

Any change to intent, price estimate, region, resource set or provider change set invalidates the prior approval and requires a new plan and approval.

## State machine

`draft -> validating -> planned -> awaiting_approval -> approved -> applying -> ready`

Failure paths: `validation_failed`, `plan_expired`, `rejected`, `apply_failed`, `rollback_pending`, `rolled_back`, `cancelled`.

Only server-side transitions are permitted. The browser cannot set a status directly. An approved plan is single-use and bound to its digest. Duplicate apply requests return the existing operation instead of creating duplicate resources.

## Company approval record

Approval captures the approving user, company ID, exact plan digest, estimated cost ceiling, region, resource list, data classes, approval timestamp, expiry and explicit acknowledgement of recurring charges. Approval of a design document or a chat message is not a cloud-provider account authorization and is not consent to incur unquoted charges.

## Hybrid-specific requirements

Hybrid deployments require a separate data-placement manifest for every data class and integration. Before enabling synchronization, NOVA must implement and test:

- stable event IDs, idempotent consumers and replay protection;
- per-company identity mapping and least-privilege service credentials;
- encryption in transit and at rest with customer key ownership options;
- retry queues, dead-letter handling, back-pressure and observable lag;
- conflict policy and explicit source-of-truth for each data class;
- outage, recovery, reconciliation and data deletion drills.

Until those controls exist, Hybrid remains a saved preference only; no cross-cloud replication or automatic routing may be implied.

## Tenant-aware migration gate

Migration is a distinct workflow, never a side effect of provisioning. It must inventory every company-owned table, foreign key, file, user identity, audit row and integration. It must export only the selected tenant, verify counts and referential integrity, validate encryption and restore in an isolated target, obtain a second approval for cutover, run a rollback rehearsal and preserve a bounded rollback window. A full shared-database dump is prohibited for a single-company move.

## Delivery gates

1. Contract and threat-model review.
2. Database models, migration and company-admin-only request/approval API.
3. Deterministic plan validator and manual Private Cloud adapter.
4. Unit, authorization, idempotency, migration-safety and tenant-isolation tests.
5. Provider adapter sandbox integration with zero-cost plan-only mode.
6. Cost and policy review before any provider adapter can apply resources.
7. Separate opt-in enablement for each company and provider account.

## Current implementation truth

The existing Infrastructure Preferences panel, encrypted backup package and heartbeat-only connector remain the current supported features. This specification adds no provisioning capability by itself. No customer cloud account is linked, no cloud resources are created, no tenant data is migrated, and no hybrid synchronization is active.
