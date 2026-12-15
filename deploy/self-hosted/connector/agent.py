"""Read-only NOVA infrastructure heartbeat agent.

The agent has no Docker socket, shell runner, SQL client, or inbound listener.
It reports only local API health and encrypted-backup freshness to the approved
NOVA control-plane endpoint over HTTPS.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit

CONTROL_PLANE = os.getenv("NOVA_INFRA_CONTROL_PLANE_URL", "").strip().rstrip("/")
TOKEN = os.getenv("NOVA_INFRA_CONNECTOR_TOKEN", "").strip()
LOCAL_API_HEALTH_URL = os.getenv("NOVA_INFRA_LOCAL_API_HEALTH_URL", "http://api:8000/health").strip()
BACKUP_DIRECTORY = Path(os.getenv("NOVA_INFRA_BACKUP_DIRECTORY", "/backups"))
INTERVAL = int(os.getenv("NOVA_INFRA_HEARTBEAT_INTERVAL_SECONDS", "1200"))
VERSION = "1.0.0"
MAX_BACKUP_AGE_SECONDS = 36 * 60 * 60


def validate_configuration() -> None:
    parts = urlsplit(CONTROL_PLANE)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise SystemExit("NOVA_INFRA_CONTROL_PLANE_URL must be an HTTPS origin without credentials, path, query or fragment")
    if len(TOKEN) < 48:
        raise SystemExit("NOVA_INFRA_CONNECTOR_TOKEN is missing or invalid")
    if not LOCAL_API_HEALTH_URL.startswith(("http://", "https://")):
        raise SystemExit("NOVA_INFRA_LOCAL_API_HEALTH_URL must be an HTTP(S) URL")
    if INTERVAL < 60 or INTERVAL > 3600:
        raise SystemExit("NOVA_INFRA_HEARTBEAT_INTERVAL_SECONDS must be between 60 and 3600")


def local_api_status() -> str:
    request = urllib.request.Request(
        LOCAL_API_HEALTH_URL,
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.status != 200:
                return "degraded"
            data = json.loads(response.read(4096).decode("utf-8"))
            return "healthy" if isinstance(data, dict) and data.get("status") == "ok" else "degraded"
    except (OSError, ValueError, urllib.error.URLError):
        return "unavailable"


def backup_status() -> str:
    try:
        files = list(BACKUP_DIRECTORY.glob("nova-*.sql.gz.age"))
        if not files:
            return "missing"
        latest = max(files, key=lambda item: item.stat().st_mtime)
        age_seconds = time.time() - latest.stat().st_mtime
        return "current" if 0 <= age_seconds <= MAX_BACKUP_AGE_SECONDS else "failed"
    except OSError:
        return "unknown"


def send_heartbeat() -> None:
    health = local_api_status()
    backup = backup_status()
    payload = {
        "connector_version": VERSION,
        "health_status": health,
        "backup_status": backup,
        "capabilities": ["api_health", "encrypted_backup_status"],
    }
    request = urllib.request.Request(
        CONTROL_PLANE + "/procurement/infrastructure/connector/heartbeat",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + TOKEN,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            # Never forward the connector bearer token to a redirect destination.
            return None

    try:
        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(request, timeout=15) as response:
            if response.status != 200:
                raise RuntimeError("control plane rejected heartbeat")
        print(json.dumps({
            "event": "heartbeat_sent",
            "at": datetime.now(timezone.utc).isoformat(),
            "health_status": health,
            "backup_status": backup,
        }), flush=True)
        return True
    except (OSError, urllib.error.URLError, RuntimeError):
        # Do not log request headers, bearer tokens, response bodies, or local paths.
        print(json.dumps({
            "event": "heartbeat_failed",
            "at": datetime.now(timezone.utc).isoformat(),
        }), flush=True)
        return False


def main() -> None:
    validate_configuration()
    while True:
        # Retry briefly after a cold start (for example, a sleeping free-tier API).
        for attempt in range(3):
            if send_heartbeat():
                break
            if attempt < 2:
                time.sleep(30 * (attempt + 1))
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
