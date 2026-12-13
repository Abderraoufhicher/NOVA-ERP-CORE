-- NOVA ERP — read-only PostgreSQL runtime-role and ownership diagnostics
-- Run against the target database using the exact credentials used by the API.
-- This script reads catalog metadata only; it does not alter roles, grants,
-- tables, policies, or application data.

BEGIN READ ONLY;

SELECT
    current_database() AS database_name,
    session_user AS login_role,
    current_user AS effective_role,
    current_setting('role', true) AS explicitly_set_role,
    current_setting('row_security', true) AS row_security_setting;

SELECT
    r.rolname,
    r.rolcanlogin,
    r.rolsuper,
    r.rolbypassrls,
    r.rolcreatedb,
    r.rolcreaterole,
    r.rolinherit
FROM pg_roles AS r
WHERE r.rolname IN (session_user, current_user)
ORDER BY r.rolname;

SELECT
    granted.rolname AS granted_role,
    member.rolname AS member_role,
    membership.admin_option,
    membership.inherit_option,
    membership.set_option
FROM pg_auth_members AS membership
JOIN pg_roles AS granted ON granted.oid = membership.roleid
JOIN pg_roles AS member ON member.oid = membership.member
WHERE member.rolname IN (session_user, current_user)
ORDER BY member.rolname, granted.rolname;

SELECT
    n.nspname AS schema_name,
    c.relname AS table_name,
    pg_get_userbyid(c.relowner) AS table_owner,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls,
    has_table_privilege(current_user, c.oid, 'SELECT') AS can_select,
    has_table_privilege(current_user, c.oid, 'INSERT') AS can_insert,
    has_table_privilege(current_user, c.oid, 'UPDATE') AS can_update,
    has_table_privilege(current_user, c.oid, 'DELETE') AS can_delete,
    has_table_privilege(current_user, c.oid, 'TRUNCATE') AS can_truncate,
    has_table_privilege(current_user, c.oid, 'REFERENCES') AS can_reference,
    has_table_privilege(current_user, c.oid, 'TRIGGER') AS can_trigger
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg_toast%'
ORDER BY n.nspname, c.relname;

SELECT
    schemaname,
    tablename,
    policyname,
    permissive,
    roles,
    cmd,
    qual,
    with_check
FROM pg_policies
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY schemaname, tablename, policyname;

ROLLBACK;
