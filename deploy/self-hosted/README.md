# NOVA Self-Hosted — Initial Single-Node Deployment

This is an initial self-hosting package for a customer-controlled server. It is not a high-availability design or a certification that every NOVA feature is independent of external services.

## What runs on the customer's server

- PostgreSQL 16 stores the NOVA application database.
- The NOVA API runs as a non-root user in its own container.
- The frontend runs in an unprivileged Nginx container and proxies API paths over the private Compose network.
- PostgreSQL and the API are not published directly to the host. The web container binds to `127.0.0.1:8080`.
- PostgreSQL data is stored in the named Docker volume `nova_postgres_data`.

No external database, Redis, object store or paid hosting provider is required for this initial stack. Optional integrations such as ASI:One, SMTP, Dynamics 365 and WhatsApp remain separately configured and may have their own costs.

## Prerequisites

- A maintained Linux server with Docker Engine and the Docker Compose plugin.
- A domain name and a TLS reverse proxy already managed by the company (or a company-managed VPN for private access).
- Firewall rules that expose only the approved HTTPS entry point. Do not expose PostgreSQL port 5432 or API port 8000 to the public internet.
- Sufficient disk space and a tested backup destination controlled by the company.

## Install

From the repository root:

1. Copy the environment template:

   ```bash
   cp deploy/self-hosted/.env.example deploy/self-hosted/.env
   chmod 600 deploy/self-hosted/.env
   ```

2. Generate a database password and a separate application signing secret:

   ```bash
   openssl rand -hex 32
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

3. Put the first value into `POSTGRES_PASSWORD` for the bootstrap database administrator only. Provision separate `nova_runtime` and `nova_migrator` logins with unique passwords, then put the runtime login in `DATABASE_URL` and the migration login in `MIGRATION_DATABASE_URL`. Both must be distinct from the bootstrap administrator. The example uses hexadecimal passwords, which are safe to place directly in URLs. Put the second generated value in `SECRET_KEY`. Never reuse these values. See [PostgreSQL role separation](DB-ROLE-SEPARATION.md) before startup.

4. Generate an age keypair on a trusted administration workstation, not on the NOVA server. Keep the private identity offline in the company's secrets vault and place only the public recipient key in `BACKUP_AGE_RECIPIENT`:

   ```bash
   age-keygen -o nova-backup-identity.txt
   # Copy the age1... value from the '# public key:' line into BACKUP_AGE_RECIPIENT.
   # Keep nova-backup-identity.txt offline; never copy it to the server.
   ```

   The backup container uses authenticated age encryption and only receives the public key. Losing the private identity makes backups unrecoverable.

5. Replace `nova.example.com` in `FRONTEND_BASE_URL` and `CORS_ORIGINS` with the company's HTTPS origin. Keep `.env` private and never commit it.

6. Build and start:

   ```bash
   docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml up -d --build
   ```

7. Check service health:

   ```bash
   docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml ps
   docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml logs --tail=100 api web backup
   ```

8. Configure the company's existing TLS reverse proxy to forward its HTTPS origin to `http://127.0.0.1:8080`. Preserve the `Host` header. Do not expose port 8080 directly to the public internet without TLS.

The one-shot `migrate` service applies Alembic using `MIGRATION_DATABASE_URL`; the API starts only after that service succeeds and connects using the separate least-privilege `DATABASE_URL`. The API process never runs migrations. The database is not exposed on a host port.

## Encrypted scheduled backups and restore

The stack now includes a dedicated backup container. It creates an encrypted database backup immediately after startup and then every day at 02:00 UTC. Backups are streamed from `pg_dump` through gzip and age's authenticated encryption; plaintext SQL is not written to the backup volume. The backup directory is `deploy/self-hosted/backups` on the host. The backup service sets directory permissions to `0750` with group ID `10001`; encrypted archive files remain mode `0600`. The connector shares only the directory's read/list permission and cannot read the archive contents. The default retention period is 30 days and can be changed with `BACKUP_RETENTION_DAYS` (1–3650).

The private age identity is separate from the database password and NOVA signing key. Keep it offline in the company's approved secrets vault, and keep a second copy of encrypted backups outside this server. If the private identity is lost, the backups cannot be decrypted. The local backup folder alone is not disaster recovery: arrange an encrypted off-host copy to a company-controlled destination and monitor backup freshness.

Check backup service health and recent output:

```bash
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml ps backup
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml logs --tail=100 backup
ls -lh deploy/self-hosted/backups/
```

To inspect an archive without restoring it, use the private age identity on a trusted administration workstation:

```bash
BACKUP_FILE="$(find deploy/self-hosted/backups -maxdepth 1 -type f -name 'nova-*.sql.gz.age' | sort | tail -n 1)"
age -d -i /secure/path/nova-backup-identity.txt "$BACKUP_FILE" | gzip -t
```

For a production restore, first stop writes and the API, take a separate copy of the current database volume, and restore into a prepared empty database. Never overwrite the only production copy. Example for an isolated restore database named `nova_restore_check`:

```bash
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml exec -T db createdb -U nova nova_restore_check
BACKUP_FILE="$(find deploy/self-hosted/backups -maxdepth 1 -type f -name 'nova-*.sql.gz.age' | sort | tail -n 1)"
age -d -i /secure/path/nova-backup-identity.txt "$BACKUP_FILE" | gzip -dc | docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml exec -T db psql -U nova -d nova_restore_check -v ON_ERROR_STOP=1
```

The restore check is a separate database and does not change the live NOVA database. Verify schema version, row counts and application behavior before considering any production recovery complete. Remove the isolated check database only after its test is finished.

## Updates and rollback

- Back up the database and verify the backup before each update.
- Pull the approved NOVA release/commit, then rebuild with the same Compose command.
- Review migration notes before allowing the API container to start.
- Keep the previous release image or Git commit available for rollback. Database schema rollback is not guaranteed for every future release; restore a verified backup if a migration is not backward-compatible.
- Review logs and verify login, company selection, core procurement pages and Developer before reopening normal access.

## Security boundaries

- Use TLS at the company-controlled reverse proxy; restrict inbound ports with the host firewall.
- Keep `.env` readable only by the deployment administrator. Never put credentials in images, source code, logs or browser configuration.
- Use unique secrets per company deployment. Rotate them under a documented procedure.
- Keep the Docker host, operating system, Docker Engine, PostgreSQL image and NOVA images patched.
- Restrict Docker daemon access: membership in the Docker group is effectively root access.
- Keep encrypted backups off-host as well as locally, protect the private age identity in a secrets vault, and test restores.
- This initial package does not provide a remote management connector. NOVA Developer cannot run commands on this server.

## Optional outbound-only Infrastructure Manager connector

After the company saves a customer-hosted or hybrid profile in NOVA, a company admin can create a connector token from the Infrastructure Preferences panel. The token is displayed once. Copy it into the protected `.env` file on the customer server:

```dotenv
NOVA_INFRA_CONTROL_PLANE_URL=https://nova-api-xpv0.onrender.com
NOVA_INFRA_CONNECTOR_TOKEN=PASTE_THE_ONE_TIME_TOKEN_HERE
NOVA_INFRA_HEARTBEAT_INTERVAL_SECONDS=1200
```

Start the optional connector profile:

```bash
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml --profile infra-connector up -d --build connector
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml logs --tail=50 connector
```

The connector initiates HTTPS requests outbound to NOVA every 20 minutes by default, with short retries to handle a sleeping free-tier API. You can set the interval to 300 seconds for five-minute reporting, but more frequent requests may keep a free web service awake and consume its monthly free-instance hours. It reports only local API health and the freshness state of encrypted backup files. The backup folder is mounted read-only. The container runs as an unprivileged user, has a read-only root filesystem, exposes no port, and receives no Docker socket, database credentials, shell, SQL client, or arbitrary command runner.

To rotate the credential, use the Infrastructure Preferences panel to create a new token, replace `NOVA_INFRA_CONNECTOR_TOKEN` in the server's protected `.env`, then recreate the connector container. Rotation invalidates the previous token immediately. To disconnect, revoke the connector in NOVA and stop the optional connector service:

```bash
docker compose --env-file deploy/self-hosted/.env -f deploy/self-hosted/compose.yaml --profile infra-connector stop connector
```

The control plane stores the credential hash, not the raw token. The token is scoped to one company, can be rotated or revoked in the UI, and permits only the fixed heartbeat schema. No remote command execution, update, restore, file transfer, or database access is implemented by this connector. Do not interpret a heartbeat as proof of full server security or successful off-host backup replication.

## Optional ASI:One / NOVA Developer connection

The platform can use the existing private NOVA agent bridge for ASI:One-assisted planning when the customer deliberately configures it. Set `NOVA_AGENT_BRIDGE_URL` to the HTTPS bridge endpoint and `NOVA_AGENT_BRIDGE_TOKEN` to a private, server-side credential in the protected `.env` file. Never put this token in frontend build arguments, browser storage, screenshots or support logs.

If the bridge is not configured or returns an invalid structured plan, NOVA Developer falls back to its deterministic local planner. The bridge addition does not automatically authorize sending arbitrary company records to ASI:One. Review the company's data-sharing policy before enabling any AI feature that transmits company context.

## Optional NOVA Developer isolated source-test runner

The customer-controlled stack includes an opt-in offline runner for testing
small Python source drafts. It is separate from the API, has no network
interface, and receives no database credentials, ASI token, Docker socket, SSH
keys or host filesystem mounts. The API and runner exchange bounded job files
through a private named volume.

Enable it only on a maintained company-controlled Linux host after reviewing
the threat model:

```bash
docker compose --env-file deploy/self-hosted/.env \
  -f deploy/self-hosted/compose.yaml \
  --profile developer-runner up -d --build api developer-runner-queue-init developer-runner
```

The company owner/admin can then submit a bounded Python draft through the
NOVA Developer source-test endpoint for an already approved sandbox request.
The runner accepts up to 20 relative `.py` files and 256 KiB total, compiles
them, and runs only Python standard-library unittest discovery in a temporary
directory as uid 65534. It applies CPU, memory, file-size, process and timeout
limits. Shell commands, arbitrary test commands, package installs, network
access and production deployment are not supported. Results are returned to
the same company-scoped request; they are evidence only and never publish code.

This is an additional container boundary, not a formally verified sandbox.
For untrusted multi-tenant workloads, use a dedicated VM/microVM execution
boundary and a patched host. Do not enable this worker on shared Render. On
Render the runner is not connected to the API and the source-test endpoint
fails closed; the existing declarative schema validator remains available.

## Hosted-to-self-hosted migration boundary

The encrypted backup utility backs up an entire PostgreSQL database. It must not be run against NOVA's shared hosted database to extract one company: that dump would include other tenants' records. There is no automated company-only export/import workflow in this release. A safe move from a shared NOVA database requires a separately tested tenant-aware exporter/importer that inventories every company-owned table, related records, attachments, identity references and external integrations. Until that exists, do not attempt a direct shared-database dump or copy.

The current backup/restore process is suitable for recovery or migration of a dedicated single-company database. For that case, freeze writes, create and verify an encrypted backup, transfer only the encrypted archive, restore to a separate target database, validate users, company scope, records, attachments and integrations, and switch traffic only after owner sign-off. Keep the source read-only until the company confirms the target.

## High-availability boundary

This Compose stack is a single-node starter, not a high-availability deployment. It does not provide database replication, automatic failover, multiple API replicas, a load balancer, point-in-time recovery, or replicated file storage. A high-availability production topology needs a supported PostgreSQL HA service or tested replication/failover, at least two API instances behind a TLS load balancer, shared durable file/object storage, centralized rate-limit/session coordination where required, off-site encrypted backups, monitoring and a tested disaster-recovery runbook. These components have their own infrastructure costs and are not provisioned by this package.

## Current limitations

- Single-node deployment only; no high availability or automatic failover.
- Automatic local encrypted backups are included; off-host replication, key rotation and automated restore orchestration are still customer-operated.
- The outbound connector currently reports read-only health and backup freshness only; remote management actions are deliberately not enabled.
- No verified automated migration of an existing hosted company's data to this stack.
- Optional AI and third-party integrations need their own approved configuration. Do not send sensitive company records to an external model unless the company has explicitly enabled that data flow.
- Before production use, perform a company-specific installation, restore drill, access-control review and security assessment.


## NOVA company hosting models

NOVA exposes three company-level choices in Developer → Infrastructure Preferences:

- **NOVA Cloud** — NOVA operates the hosted environment. A selected preference does not imply a dedicated database, dedicated region, or an independently provisioned cloud account.
- **Private Cloud** — the company controls the cloud account and runtime. The current Compose package can run on a suitable company-controlled cloud VM, but NOVA does not provision the VM or configure the cloud provider account.
- **Hybrid Cloud** — selected services/data may be split between NOVA and the company's environment. The profile can be saved, but automatic data placement, replication and synchronization are not yet implemented.

See [the hosting model and delivery-boundary guide](../../docs/infrastructure/hosting-models.md) before selecting a production topology. In particular, tenant-aware export/import from the shared NOVA database and provider account provisioning are not yet available. Do not use a full shared-database dump to move one company.
