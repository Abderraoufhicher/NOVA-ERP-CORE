# NOVA Developer and Customer-Controlled Infrastructure

## Decision

NOVA must not require a customer to store business data on infrastructure operated by NOVA. Each company chooses its deployment and data-residency model. NOVA Developer is the guided operator; the customer remains the infrastructure owner and final approver.

This document is an architecture and delivery contract. It does not claim that customer-hosted deployment or autonomous source-code deployment is already implemented.

## Current implementation verified in `nova-repair`

The platform already contains a company-scoped NOVA Developer foundation:

- Development requests and audit events are stored with `company_id`.
- Active company membership is checked on each request.
- Only `company_admin` can approve, reject, test and publish generated sandbox modules.
- ASI:One planning uses a dedicated private bridge task and sends only the request plus existing module names; the deterministic offline planner remains the fallback when the bridge is unavailable or returns invalid structured output.
- The sandbox creates declarative company modules and records from validated ASI:One module plans or deterministic templates. It does not execute generated Python, JavaScript or shell commands.
- Sandbox checks cover schema validity, record validation, tenant ownership, and the fact that NOVA Core is not modified.
- Publishing exposes tested declarative modules in that company's workspace; it is not a source-code deployment.
- Existing tests exercise company isolation, approval gates, sandbox build/test/publish and HR approval workflows.
- NOVA Developer analysis can now call the private ASI:One bridge with a dedicated `developer_plan` task. Only the request text and existing module names are sent; no business records or credentials are included.
- ASI output is accepted only as strict JSON matching typed module/field schemas, and only when owner approval is explicitly required. Invalid or unavailable AI output falls back to the deterministic planner.
- After owner approval, validated AI module definitions can be materialized as unpublished company-only declarative sandbox modules and run through the existing sandbox validator. This does not generate or execute arbitrary source code.
- A first Infrastructure Manager profile API records company hosting preferences (customer-hosted, customer-managed database, hybrid or current cloud-hosted), region, data classes, backup mode and encryption mode. It is company-scoped, owner-write-only and audited. The profile is desired-state metadata only; it does not connect to or modify a customer server.

The existing implementation is useful and should be extended, not replaced.

## Target architecture

### 1. Shared NOVA control plane

The shared NOVA service may host common application code, authentication, tenant routing, billing/entitlements and a customer-facing control panel. It must not become the only location where customer business records can live.

### 2. Customer data plane

Each customer may choose one of these modes:

1. **Customer-hosted:** API, database, file storage, backups and operational services run in infrastructure controlled by the customer.
2. **Customer-managed database and storage:** NOVA application services run in an approved hosting environment while the customer's database and file store remain under customer control.
3. **Hybrid:** the customer explicitly chooses which services and data classes remain local and which may be hosted externally.

A deployment profile is company-specific and records the selected mode, region, endpoints (never credentials), data classes, backup policy, encryption policy and health status.

### 3. NOVA Infrastructure Manager

Infrastructure Manager is a privileged, auditable service—not an unrestricted shell exposed to the model. It coordinates:

- preflight checks and infrastructure compatibility;
- installation and versioned upgrades;
- database migration planning and validation;
- encrypted backup and restore drills;
- health checks, capacity and security posture reports;
- controlled export and migration away from NOVA.

The initial customer-side connector should make outbound HTTPS connections to a NOVA control endpoint, so customers do not need to expose SSH or an inbound management port to the public internet. It should run under a dedicated OS identity with a minimal allowlist of actions.

### 4. NOVA Developer and ASI:One

ASI:One may interpret a request and prepare a structured plan. The trusted NOVA backend validates the plan against a strict schema and company permissions. Deterministic tools perform approved operations.

The model must never receive database passwords, cloud credentials, signing keys, unrestricted shell access, or a general-purpose production database connection. Keep the ASI:One credential in the existing private agent bridge; do not copy it into browser code or customer logs.

For developer planning, pass only the user's request and the minimum company-scoped metadata required. Do not send employee, payroll, financial or other sensitive records unless a separately approved, purpose-limited flow explicitly requires them.

## Mandatory security boundaries

- Resolve the authenticated user's active membership and company on the server for every operation. Never trust a client-supplied `company_id` without membership validation.
- Every customer-owned row and every lookup/write must be scoped by `company_id`; related resources must be joined through a verified company-owned parent.
- A customer connector is bound to one company and one deployment. No cross-company credentials or shared writable workspaces.
- Use short-lived, revocable, narrowly scoped credentials; store only hashes where token verification is required.
- Encrypt traffic in transit and backups at rest. Support customer-managed encryption keys where the deployment mode permits it.
- Treat prompts, uploaded files, generated plans and repository content as untrusted input.
- Use allowlisted typed operations. No model-authored shell commands, arbitrary SQL, dynamic imports, unrestricted filesystem access or direct production code execution.
- Require explicit company-owner approval for production changes, schema migrations, restore, data export, infrastructure changes and any operation that may interrupt service.
- Separate approval from execution. The agent that proposes a change cannot approve it.
- Run changes in an isolated, disposable staging environment; record the artifact digest, test results and approver; use a rollback plan.
- Log actor, company, action, target, approval, result and timestamps without logging secrets or sensitive payloads.
- Provide tested backup restoration and a complete customer data export path.

## Delivery phases

### Phase A — Safe Developer intelligence

- Reuse the existing request, approval, declarative sandbox and audit tables.
- Add ASI:One planning through the existing private bridge using a dedicated developer task type and a strict structured response schema.
- Keep the deterministic planner as a clearly labelled fallback when ASI:One is unavailable.
- Store model provenance, plan version and a hash of the approved plan.
- Do not let ASI plans directly write to production.

**Acceptance:** ASI provenance is truthful; invalid model output is rejected; tenant-isolation and owner-approval tests pass; fallback remains functional.

### Phase B — Infrastructure inventory and readiness

- Add company deployment profiles and a read-only infrastructure readiness report.
- Add a customer-side connector with outbound-only authenticated polling, signed job envelopes, replay protection and capability allowlists.
- Begin with diagnostics only; no remote command execution.

**Acceptance:** connector is bound to one company, cannot access another tenant, exposes no inbound admin port, and reports no secret values.

### Phase C — Customer-hosted installation

- Publish versioned self-host deployment artifacts for the API, frontend/reverse proxy, PostgreSQL and file storage.
- Pin image versions and provide checksums, health checks, resource limits, non-root containers, private networking and secure secret injection.
- Support tested backup/restore and upgrade/rollback procedures.
- Verify the actual application boot path, migrations and frontend/API routing before declaring a supported release.

**Acceptance:** a clean customer environment can be installed, upgraded, backed up, restored and exported using documented steps.

### Phase D — Controlled infrastructure operations

- Add typed jobs for approved upgrades, backups, restore drills and configuration changes.
- Require a preview, risk classification, explicit owner approval and a separate execution identity.
- Keep destructive operations disabled by default.

**Acceptance:** every job is auditable, idempotent where possible, scoped to one company, and has a tested rollback or recovery procedure.

### Phase E — Advanced code development

Only after isolated build runners and artifact signing exist, consider source-code changes. Use per-company ephemeral workspaces, no production secrets, dependency allowlists, static analysis, tests, artifact signing and a human-reviewed deployment promotion. Shared NOVA Core changes remain a separate platform-owner workflow and cannot be made by a tenant developer.

## Non-goals and launch restrictions

- Do not promise that every customer can self-host for free: hardware, cloud, storage, backups, networking and AI usage may cost money.
- Do not claim that customer-hosting is available until a complete installation and recovery test passes.
- Do not enable arbitrary autonomous code changes or production shell access.
- Do not change the existing Render deployment or production database as part of the initial foundation work.
- Do not weaken existing company membership, approval or audit controls to make automation easier.

## Release checklist

A phase is complete only when its code, automated tests, security review, deployment instructions and operational verification are all present. A merged document or passing unit tests alone do not establish production readiness.
