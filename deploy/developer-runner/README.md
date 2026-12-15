# NOVA Developer isolated test runner

This is an **opt-in, customer-hosted test worker**, not a production deployment
engine and not a substitute for a VM or microVM security boundary.

## Security model

- Runs as a separate Compose service with `network_mode: none`; it has no
  outbound or inbound network interface and cannot reach ASI:One, the NOVA API,
  PostgreSQL, or other containers.
- The queue volume is the only persistent mount. It contains approved,
  short-lived source bundles and bounded result JSON; no application database,
  secrets, Docker socket, SSH key, or host filesystem is mounted.
- The queue supervisor validates paths and size limits. It launches Python as
  uid/gid 65534 in a fresh temporary directory, with a minimal allowlisted environment,
  isolated Python startup (`-I -S`), standard-library-only compilation and
  unittest discovery, container CPU/memory/PID limits, file-size/open-file ulimits, and a hard timeout.
- It accepts only Python files; it does not run shell commands, package
  installation, arbitrary test commands, migrations, or network operations.
- A passing result is test evidence only. It never publishes code or changes
  NOVA Core or company production data.

This is defense-in-depth inside a dedicated container, **not a formally
verified sandbox**. Kernel vulnerabilities remain in scope. Use a dedicated,
patched customer-controlled Linux host; for high-risk multi-tenant workloads,
move execution to a VM/microVM boundary such as Firecracker or an equivalent
managed isolation runtime. Never enable this profile on a shared Render web
service.

## Enable on a company-controlled self-hosted installation

The Compose profile is disabled by default. After reviewing the threat model,
start it with:

```bash
docker compose --env-file deploy/self-hosted/.env \
  -f deploy/self-hosted/compose.yaml \
  --profile developer-runner up -d --build api developer-runner-queue-init developer-runner
```

The API and worker exchange files through the private `nova_developer_jobs`
volume. A dedicated ACL initializer grants the API uid 10001 queue access while
the runner child uid 65534 cannot read the queue or other companies' jobs. The worker does not expose a port. If the worker is stopped, jobs remain
queued and no test is claimed to have run. The queue must be writable only by
the NOVA API service and the runner supervisor.

## Job contract

An inbox item is JSON with `job_id` and `files` (relative `.py` paths mapped
to UTF-8 source strings). The worker writes a result with status `passed`,
`failed`, `timeout`, or `rejected` to `outbox/<job_id>.json`, then removes
the inbox item. API submission must require company-owner approval, verify the
request and company scope, and use an unguessable job ID. Never accept a caller
provided shell command, image, package list, environment variable, or mount.

## Current delivery boundary

The worker and queue contract are delivered as an opt-in infrastructure
component. Hosted Render has no shared volume connecting the API to this worker,
so hosted companies continue using the existing declarative schema validator.
A company must install the self-hosted stack and explicitly enable this profile
before real source-code test jobs can be executed. Applying code to a company's
application and controlled release/rollback are separate future stages.
