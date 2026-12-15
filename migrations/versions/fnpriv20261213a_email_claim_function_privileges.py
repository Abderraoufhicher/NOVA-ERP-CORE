"""Restrict EXECUTE on the email-sender claim function to the app role.

rlsfc20261213a installed public.nova_email_sender_claimed_by_other(
text, text) -- a SECURITY DEFINER, boolean-only existence check --
with EXECUTE granted to PUBLIC because the application role name is
deployment-specific. That is broader than necessary: any database
role could probe whether an address is claimed by another company.
This migration removes PUBLIC execute and grants it only to the
intended application role:

* If the NOVA_APP_DB_ROLE environment variable is set at migration
  time, it must be a plain identifier
  (^[A-Za-z_][A-Za-z0-9_]*$) naming an existing role; EXECUTE is
  granted to that role. An invalid or nonexistent value fails the
  migration loudly rather than silently granting the wrong role.
* Otherwise EXECUTE is granted to current_user (the migration role).
  OPERATOR NOTE: if the application connects as a different role
  than the one running migrations, either set NOVA_APP_DB_ROLE for
  the migration run or grant manually afterwards:
      GRANT EXECUTE ON FUNCTION
        public.nova_email_sender_claimed_by_other(text, text)
        TO <app_role>;
  Without it the app's claim check raises permission denied (the
  email-sender endpoints fail closed with an error, never silently
  allow a claim).

Function owner, SECURITY DEFINER, pinned search_path
(pg_catalog, public) and boolean-only return are unchanged; no data
or policy changes. Idempotent (REVOKE/GRANT are naturally so).
PostgreSQL only; no-op elsewhere. Downgrade restores PUBLIC execute
with a warning -- broader than necessary, emergency rollback only.
"""

import os
import re

from alembic import op
import sqlalchemy as sa


revision = "fnpriv20261213a"
down_revision = "rlsfc20261213a"
branch_labels = None
depends_on = None

_FUNCTION = "public.nova_email_sender_claimed_by_other(text, text)"
_ROLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _function_exists(bind) -> bool:
    return bool(bind.execute(sa.text(
        "SELECT to_regprocedure(:sig) IS NOT NULL"
    ), {"sig": _FUNCTION}).scalar())


def _target_role(bind) -> str:
    configured = (os.getenv("NOVA_APP_DB_ROLE") or "").strip()
    if not configured:
        return bind.execute(sa.text("SELECT current_user")).scalar()
    if not _ROLE_RE.match(configured):
        raise RuntimeError(
            "NOVA_APP_DB_ROLE must be a plain PostgreSQL identifier "
            f"(got {configured!r}); refusing to grant EXECUTE."
        )
    exists = bind.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :role)"
    ), {"role": configured}).scalar()
    if not exists:
        raise RuntimeError(
            f"NOVA_APP_DB_ROLE={configured!r} does not name an existing "
            "role; create it or unset the variable before migrating."
        )
    return configured


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    if not _function_exists(bind):
        raise RuntimeError(
            f"{_FUNCTION} is missing; rlsfc20261213a must run first. "
            "Refusing to silently skip the privilege restriction."
        )
    role = _target_role(bind)
    op.execute(f"REVOKE ALL ON FUNCTION {_FUNCTION} FROM PUBLIC")
    # role is regex-validated or current_user; quote as identifier.
    op.execute(f'GRANT EXECUTE ON FUNCTION {_FUNCTION} TO "{role}"')


def downgrade():
    # WARNING: restores EXECUTE to PUBLIC -- any database role can
    # again probe claim existence. Emergency rollback only.
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    if _function_exists(bind):
        op.execute(f"GRANT EXECUTE ON FUNCTION {_FUNCTION} TO PUBLIC")
