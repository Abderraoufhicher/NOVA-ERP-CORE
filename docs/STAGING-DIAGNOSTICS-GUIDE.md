# Staging/Production Operator Diagnostics — Execution Guide

Pack: `docs/staging-operator-diagnostics.sql` (branch `rls-integration-completion` @50138ce, target head `fnpriv20261213a`).

## Run it
```bash
psql "<connection>" -v ON_ERROR_STOP=1 -v app_role=<REAL_APP_DB_ROLE> \
     -f docs/staging-operator-diagnostics.sql | tee diagnostics-output.txt
```
- `app_role` is mandatory: the actual role the application connects as. If omitted/empty/nonexistent, role sections print `BLOCKED` — no role is assumed (the old pack hardcoded `nova_app`; removed).
- Everything runs inside `BEGIN TRANSACTION READ ONLY … ROLLBACK`. Nothing is modified; no migrations run; no settings change. Output contains no passwords/tokens/connection strings. Send the complete output back.
- For backup/restore comparison, run the same pack on source and restored staging and diff sections 7a–7d.

## Expected results by section
0. **Alembic version** — record current; after deployment must be `fnpriv20261213a`. `BLOCKED` = `alembic_version` missing.
1. **Preset tenant context** — 0 rows. Any `app.company_id`/`app.platform_access` row in `pg_db_role_setting` is a finding (preset context could restrict or, for platform_access, open all tenants). Only these two settings are shown; unrelated config is never exposed.
2. **RLS inventory** — expected inventory is the 98 tables from migrations `rls20261212a`/`rpr20261213a`/`rlsfc20261213a` (97 `company_id` tables + `companies`), embedded as a VALUES list. Expect summary `ENABLED_FORCED = 98` and section 2b empty. `MISSING` / `RLS_DISABLED` / `ENABLED_NOT_FORCED` rows name the exact tables.
3. **Policy audit** — all policies on the 98 tables, not only `tenant_isolation`: name, cmd, permissive/restrictive, roles, USING, WITH CHECK, and a verdict evaluating the actual definitions against the fail-closed predicate `(company_id::text = nullif(current_setting('app.company_id',true),'')) OR (current_setting('app.platform_access',true)='on')` (`id::text` for `companies`). Expect 98 rows, all `OK`. Flags: `UNEXPECTED_POLICY`, `CMD_NOT_ALL`, `BROAD_TRUE_OR_NULL`, `BYPASS_WHEN_UNSET`, `USING/WITH_CHECK_NOT_FAIL_CLOSED`, `USING_WITH_CHECK_MISMATCH`, `RESTRICTIVE_REVIEW`. Section 3b summary must be all zero (missing/duplicate/unexpected/public-broad).
4. **Application role** — `attributes_ok = true` requires NOSUPERUSER + NOBYPASSRLS + LOGIN; createrole/createdb/replication should be false. Privileged-membership query: 0 rows. DML gaps across the 98 tables: all zero. `tenant_tables_owned_by_app_role` ideally 0 (FORCE still subjects the owner, but ownership permits ALTER/DROP — review if >0). Sequence USAGE gaps: 0.
5. **Email function** — exactly 1 row for `nova_email_sender_claimed_by_other(text,text)`: SECURITY DEFINER true, `search_path=pg_catalog, public` pinned, `public_can_execute = false`, `app_role_can_execute = true`. 0 rows = pre-`rlsfc` schema (BLOCKED for fnpriv state).
6. **Legacy/migration-refusal checks** — NOTICE lines `label | violations | expected`. Unknown membership roles (allowlist from `role20261213a`: 9 `KNOWN_ROLES` + 4 legacy), duplicate manual PO numbers and cross-tenant email-sender audits (both refuse `iso20261212a`), orphans, duplicate memberships, pending-invite anomalies, never-expiring API keys must be 0 unless marked info-only. `BLOCKED: table … missing` means that check could not run — not a pass.
7. **Backup/restore comparison** — 7a row counts (~26 entities), 7b referential integrity, 7c business consistency (posted journals balanced), 7d MD5 of ordered IDs for key tables. Matching counts do **not** prove integrity; compare all four, and treat checksum/count equality as necessary-not-sufficient evidence alongside application-level checks.

## Limitations / operator privileges
- Catalog sections (1–5) work for any role that can read `pg_catalog`; `pg_db_role_setting` values for other roles may require membership in `pg_read_all_settings` or superuser to see fully — if section 1 returns 0 rows under a restricted operator role, re-run as admin before concluding.
- Sections 6–7 read business tables: the operator role needs SELECT on them, and under fail-closed RLS a non-owner role without tenant context sees 0 rows — run as the table owner/admin (subject to FORCE but with `app.platform_access` unset the owner is also restricted; use a role with BYPASSRLS for diagnostics only, or set context per company). Counts of 0 everywhere usually mean RLS hid the data, not empty tables — sanity-check against known company count.
- Dynamic checks use `DO` blocks (no libxml dependency); a missing table reports `BLOCKED` instead of aborting the pack.
- The pack assumes `public` schema (as do the migrations).

## Changes from previous version
1. Role-settings query filtered to only `app.company_id`/`app.platform_access` with role/database names (was: all settings).
2. RLS inventory built from the expected 98-table list with MISSING/DISABLED/NOT_FORCED/FORCED statuses (was: counted only already-enabled tables).
3. Policy audit covers all policies with cmd/mode/roles/USING/WITH CHECK verdicts against the fail-closed definition (was: `qual LIKE '%IS NULL%'` on `tenant_isolation` only).
4. `nova_app` hardcoding removed: `-v app_role=` required, BLOCKED otherwise; privilege gaps across all 98 tables + sequences + ownership + privileged memberships.
5. Email function: exact signature, owner/definer/search_path, PUBLIC vs app-role EXECUTE via `aclexplode`/`has_function_privilege`.
6. Legacy checks expanded to migration refusal conditions + orphans/invite/API-key/MFA anomalies, roles derived from source.
7. Backup/restore section expanded to counts + referential + business consistency + ID checksums with integrity disclaimer.
8. Missing tables report BLOCKED per check instead of aborting or silently passing.

## Validation performed (disposable PostgreSQL 16.2, not production)
Fresh upgrade to `fnpriv20261213a` with `NOVA_APP_DB_ROLE=nova_app`, grants applied: pack exits 0 with `app_role=nova_app` (98 ENABLED_FORCED, 98 policies OK, anomalies 0, attributes_ok, no privilege gaps, function ACL `{postgres=X,nova_app=X}`, public_can_execute=false, legacy checks 0); exits 0 with BLOCKED rows when `app_role` unset or nonexistent; repeated runs leave data/settings unchanged (read-only verified). Two pack bugs were found and fixed during validation (quote escaping in dynamic SQL; sequence-privilege check). Damaged-schema flagging (missing/disabled/bad-policy) is implemented in sections 2/3 logic but was not re-executed in the final validation run — treat that path as code-reviewed, and confirm on staging if a damaged state is ever suspected.
