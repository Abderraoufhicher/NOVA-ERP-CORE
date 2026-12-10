import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("nova_connector_agent", Path(__file__).with_name("agent.py"))
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _limit):
        return b'{"status":"ok"}'


class ConnectorAgentTests(unittest.TestCase):
    def test_configuration_requires_https_and_long_token(self):
        with patch.object(agent, "CONTROL_PLANE", "http://example.test"):
            with self.assertRaises(SystemExit):
                agent.validate_configuration()
        with patch.object(agent, "CONTROL_PLANE", "https://example.test"), patch.object(agent, "TOKEN", "short"):
            with self.assertRaises(SystemExit):
                agent.validate_configuration()
        with patch.object(agent, "CONTROL_PLANE", "https://user:pass@example.test/path"), patch.object(agent, "TOKEN", "T" * 60):
            with self.assertRaises(SystemExit):
                agent.validate_configuration()

    @patch.object(agent.urllib.request, "urlopen", return_value=FakeResponse())
    def test_local_api_health_is_read_only(self, _urlopen):
        self.assertEqual(agent.local_api_status(), "healthy")

    def test_backup_status_distinguishes_current_missing_and_stale(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(agent, "BACKUP_DIRECTORY", Path(directory)):
                self.assertEqual(agent.backup_status(), "missing")
                backup = Path(directory) / "nova-test.sql.gz.age"
                backup.write_bytes(b"encrypted")
                self.assertEqual(agent.backup_status(), "current")
                os.utime(backup, (1, 1))
                self.assertEqual(agent.backup_status(), "failed")

    @patch.object(agent.urllib.request, "build_opener")
    @patch.object(agent, "local_api_status", return_value="healthy")
    @patch.object(agent, "backup_status", return_value="current")
    def test_heartbeat_contains_only_allowlisted_health_metadata(self, _backup, _health, build_opener):
        captured = {}

        class FakeOpener:
            def open(self, request, timeout):
                captured["request"] = request
                captured["timeout"] = timeout
                return FakeResponse()

        build_opener.return_value = FakeOpener()
        with patch.object(agent, "CONTROL_PLANE", "https://control.example.test"), patch.object(agent, "TOKEN", "T" * 60):
            agent.send_heartbeat()
        request = captured["request"]
        self.assertEqual(request.full_url, "https://control.example.test/procurement/infrastructure/connector/heartbeat")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + "T" * 60)
        payload = json.loads(request.data)
        self.assertEqual(set(payload), {"connector_version", "health_status", "backup_status", "capabilities"})
        self.assertEqual(payload["capabilities"], ["api_health", "encrypted_backup_status"])


if __name__ == "__main__":
    unittest.main()
