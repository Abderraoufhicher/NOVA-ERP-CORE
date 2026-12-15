#!/bin/sh
set -eu
set -o pipefail

: "${PGHOST:=db}"
: "${PGPORT:=5432}"
: "${PGDATABASE:?PGDATABASE is required}"
: "${PGUSER:?PGUSER is required}"
: "${PGPASSWORD:?PGPASSWORD is required}"
: "${BACKUP_AGE_RECIPIENT:?BACKUP_AGE_RECIPIENT is required}"
: "${BACKUP_RETENTION_DAYS:=30}"

case "$BACKUP_RETENTION_DAYS" in
  ''|*[!0-9]*) echo "BACKUP_RETENTION_DAYS must be a positive integer" >&2; exit 2 ;;
esac
if [ "$BACKUP_RETENTION_DAYS" -lt 1 ] || [ "$BACKUP_RETENTION_DAYS" -gt 3650 ]; then
  echo "BACKUP_RETENTION_DAYS must be between 1 and 3650" >&2
  exit 2
fi
case "$BACKUP_AGE_RECIPIENT" in
  age1*) ;;
  *) echo "BACKUP_AGE_RECIPIENT must be a valid age X25519 recipient" >&2; exit 2 ;;
esac

umask 077
mkdir -p /backups
chgrp 10001 /backups
chmod 0750 /backups
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="/backups/nova-${stamp}.sql.gz.age"
temporary="/backups/.nova-${stamp}.sql.gz.age.tmp"
trap 'rm -f "$temporary"' EXIT HUP INT TERM

# age uses authenticated encryption. The private identity is never installed
# on this host; only the company's public recipient key is configured here.
pg_dump --no-owner --no-acl --format=plain | gzip -c | age -r "$BACKUP_AGE_RECIPIENT" -o "$temporary"

test -s "$temporary"
mv "$temporary" "$target"
find /backups -maxdepth 1 -type f -name 'nova-*.sql.gz.age' \
  -mtime "+$BACKUP_RETENTION_DAYS" -delete
echo "Encrypted NOVA database backup created: $target"
