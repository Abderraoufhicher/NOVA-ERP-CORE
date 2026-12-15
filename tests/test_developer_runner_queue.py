import json
import pathlib

import pytest

from app.procurement import developer_runner_queue as queue


def test_validate_source_bundle_rejects_traversal_and_non_python():
    for files in ({"../escape.py": "pass"}, {"/tmp/x.py": "pass"}, {"src/app.txt": "pass"}):
        with pytest.raises(ValueError):
            queue.validate_source_bundle(files)


def test_validate_source_bundle_enforces_file_count_and_size():
    with pytest.raises(ValueError):
        queue.validate_source_bundle({})
    with pytest.raises(ValueError):
        queue.validate_source_bundle({f"{i}.py": "pass" for i in range(21)})
    with pytest.raises(ValueError):
        queue.validate_source_bundle({"large.py": "x" * (257 * 1024)})


def test_enqueue_writes_company_scoped_atomic_job(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "QUEUE_ROOT", tmp_path)
    (tmp_path / "inbox").mkdir()
    (tmp_path / "outbox").mkdir()
    (tmp_path / "worker.heartbeat").write_text("online")
    job_id = queue.enqueue_source_test("company-a", "request-a", 17, {"src/main.py": "answer = 42"})
    path = tmp_path / "inbox" / f"{job_id}.json"
    payload = json.loads(path.read_text())
    assert payload["company_id"] == "company-a"
    assert payload["request_id"] == "request-a"
    assert payload["submitted_by"] == 17
    assert payload["files"] == {"src/main.py": "answer = 42"}
    assert path.stat().st_mode & 0o777 == 0o644


def test_read_result_checks_job_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "QUEUE_ROOT", tmp_path)
    (tmp_path / "outbox").mkdir()
    (tmp_path / "outbox" / ("a" * 32 + ".json")).write_text(
        json.dumps({"job_id": "a" * 32, "status": "passed"})
    )
    assert queue.read_source_test_result("a" * 32)["status"] == "passed"
    with pytest.raises(ValueError):
        queue.read_source_test_result("../not-a-job")
