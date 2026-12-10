#!/bin/sh
set -eu
QUEUE_ROOT="${NOVA_DEVELOPER_RUNNER_QUEUE:-/jobs}"
mkdir -p "$QUEUE_ROOT/inbox" "$QUEUE_ROOT/outbox"
chown -R 0:0 "$QUEUE_ROOT"
chmod 0700 "$QUEUE_ROOT" "$QUEUE_ROOT/inbox" "$QUEUE_ROOT/outbox"
for directory in "$QUEUE_ROOT" "$QUEUE_ROOT/inbox" "$QUEUE_ROOT/outbox"; do
  setfacl -m u:10001:rwx,m:rwx "$directory"
  setfacl -d -m u:10001:rwx,m:rwx "$directory"
done
echo "NOVA developer queue ACLs configured for API uid 10001; runner child users remain excluded."
