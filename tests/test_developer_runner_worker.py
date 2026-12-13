import importlib.util
import os
import pathlib
import sys
import time
import pytest

ROOT = pathlib.Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nova_runner_worker", ROOT / "deploy" / "developer-runner" / "worker.py"
)
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


def test_rejects_path_traversal_and_absolute_paths():
    for path in ("../escape.py", "/tmp/x.py", "a/../../b.py", "app/main.txt"):
        with pytest.raises(ValueError):
            worker._safe_file_path(path)


def test_accepts_bounded_python_relative_path():
    assert str(worker._safe_file_path("src/nested/main.py")) == "src/nested/main.py"


def test_rejects_empty_or_too_many_files():
    for files in ({}, {f"{i}.py": "pass" for i in range(21)}):
        with pytest.raises(ValueError):
            worker.execute_job({"job_id": "test-1", "files": files})


def test_rejects_oversized_source_bundle():
    with pytest.raises(ValueError):
        worker.execute_job({"job_id": "test-2", "files": {"main.py": "x" * (257 * 1024)}})


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_executes_valid_python_as_unprivileged_child():
    result = worker.execute_job({"job_id": "test-3", "files": {"src/main.py": "answer = 42\n"}})
    assert result["status"] == "passed"
    assert result["phase"] == "smoke"


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_compile_error_is_reported():
    result = worker.execute_job({"job_id": "test-4", "files": {"src/main.py": "def broken(:\n"}})
    assert result["status"] == "failed"
    assert result["phase"] == "compile"


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_bounded_runner_caps_output_while_draining_both_pipes(tmp_path):
    code = "import sys; sys.stdout.write('o' * 200000); sys.stderr.write('e' * 200000)"
    return_code, stdout, stderr, timed_out = worker._run_bounded(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "")},
        timeout=5,
        max_output_bytes=1024,
    )
    assert return_code == 0
    assert not timed_out
    assert len(stdout) == 1024
    assert len(stderr) == 1024


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_bounded_runner_kills_timed_out_process_group(tmp_path):
    worker_timeout = 0.25
    code = (
        "import subprocess,sys,time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        "time.sleep(30)"
    )
    started = time.monotonic()
    return_code, stdout, stderr, timed_out = worker._run_bounded(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "")},
        timeout=worker_timeout,
        max_output_bytes=1024,
    )
    assert timed_out
    assert return_code is not None
    assert time.monotonic() - started < 5


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_bounded_runner_enforces_deadline_after_child_closes_output(tmp_path):
    code = "import os,time; os.close(1); os.close(2); time.sleep(30)"
    started = time.monotonic()
    return_code, stdout, stderr, timed_out = worker._run_bounded(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "")},
        timeout=0.25,
        max_output_bytes=1024,
    )
    assert timed_out
    assert return_code is not None
    assert time.monotonic() - started < 5
