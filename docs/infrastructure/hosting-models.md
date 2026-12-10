# NOVA company hosting models

This document defines the three company-facing hosting choices. A saved profile is a company policy/desired state; it is not proof that cloud infrastructure has been provisioned, that data has moved, or that a connector is online.

## 1. NOVA Cloud

NOVA operates the application and its hosting environment. The company uses its NOVA tenant and company-admin controls. The current hosted deployment is a shared application/control plane with company-scoped application records; it must not be described as a dedicated database or dedicated cloud account unless that isolation tier is separately provisioned and verified.

Current capability:
- Company-specific hosting preference can be saved and read under active company membership.
- Company-admin role is required to change the preference.
- Existing tenant-scoped application access controls remain authoritative.

Not yet included:
- Automated per-company dedicated cloud account/database provisioning.
- A self-service region picker backed by guaranteed data residency.
- A company-only exporter/importer from the shared database.
- A documented SLA, HA topology, or dedicated isolation tier provisioned by a cloud control plane.

## 2. Private Cloud

The company controls the cloud account and runtime (for example, a VM or a customer-managed Kubernetes environment). The current self-hosted Compose package is the supported initial single-node deployment target and is cloud-provider-neutral; it can be deployed on a suitable VM from a cloud provider, but NOVA does not create that VM or configure the provider account.

Current capability:
- Customer-hosted profile and company-admin connector enrollment.
- Docker Compose package with PostgreSQL, NOVA API, frontend, encrypted local backups and an optional outbound-only heartbeat connector.
- The connector reports allowlisted API health and encrypted-backup freshness only.

Not yet included:
- AWS/Azure/GCP account linking or automated resource provisioning.
- Managed PostgreSQL, object storage, load balancer, autoscaling or HA deployment automation.
- Remote command execution, remote updates, restore orchestration or file transfer.
- Automated migration of one tenant out of NOVA's shared database.

## 3. Hybrid Cloud

The company keeps selected services/data in NOVA and operates other selected components in its own cloud environment. This requires an explicit data-placement map, API contracts, identity federation, event delivery, retry/idempotency, observability and a tested failure/recovery model.

Current capability:
- Hybrid can be selected and saved as a company-scoped desired-state profile.
- The outbound connector can report health/backup metadata from the customer environment.

Not yet included:
- Automatic data partitioning, cross-cloud replication or synchronization.
- Per-data-class routing or storage placement enforcement.
- Conflict resolution, distributed transactions or failover between the hosted and customer environments.

## Security and approval rules

- Company infrastructure preferences and connector records are scoped to one `company_id`.
- Only an active `company_admin` may save hosting preferences, enroll/rotate a connector token, or revoke it. Other authorized company members are read-only.
- Connector tokens are displayed once; only a SHA-256 hash is stored. The connector is outbound-only and heartbeat-only.
- Never expose PostgreSQL, API, Docker socket, shell, or arbitrary SQL/command execution to the control plane.
- Never run a full shared-database dump to migrate a single tenant: it would include other companies' records.
- Before migration, inventory all company-owned tables, foreign keys, attachments, user identities, secrets/integrations and audit records; build a tenant-aware export/import; verify row counts and relationships; run a restore drill; obtain company-admin approval; switch traffic only after sign-off; retain a rollback path.
- Never create paid cloud resources or transmit company data to an external provider/model without explicit company authorization.

## Delivery sequence

1. **Company policy UI and authorization** — implemented for the three canonical choices in the Infrastructure Preferences panel. Legacy database-only profile values remain accepted by the API for backward compatibility but are not presented as a fourth user-facing option.
2. **Private Cloud deployment package** — initial single-node Compose deployment and encrypted local backups are available. A company still supplies and administers its cloud VM, DNS/TLS, secrets and off-site backup destination.
3. **Cloud provider provisioning adapters** — not implemented. Requires provider account authorization, scoped IAM roles, cost limits, region constraints, plan/apply review, audit events and destroy/rollback controls.
4. **Tenant-aware migration** — not implemented. Must be separately designed and tested before any NOVA Cloud tenant can be moved to a private or hybrid environment.
5. **Hybrid data placement and synchronization** — not implemented. Must follow the migration inventory and include consistency, retries, idempotency and recovery tests.
6. **Production readiness** — HA, monitoring, disaster recovery, security assessment, restore drills, data residency and contractual SLA are environment-specific and must be verified before production claims.

The current profile status `planning` means exactly that: preferences have been saved, not that a cloud environment is live.
