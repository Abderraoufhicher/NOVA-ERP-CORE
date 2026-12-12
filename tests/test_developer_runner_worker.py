import importlib.util
import os
import pathlib
import stat
import sys
import pytest


def _interpreter_reachable_by_nobody():
    # The child drops to uid 65534; if any ancestor of the interpreter
    # lacks other-execute (e.g. a private home directory), exec fails
    # for environmental reasons unrelated to the runner.
    path = pathlib.Path(sys.executable)  # unresolved: child execs this exact path
    for parent in [path, *path.parents]:
        try:
            mode = parent.stat().st_mode
        except OSError:
            return False
        if parent == path:
            if not mode & stat.S_IXOTH:
                return False
        elif not mode & stat.S_IXOTH:
            return False
    return True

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
@pytest.mark.skipif(not _interpreter_reachable_by_nobody(), reason="Interpreter path is not traversable by uid 65534 in this environment")
def test_executes_valid_python_as_unprivileged_child():
    result = worker.execute_job({"job_id": "test-3", "files": {"src/main.py": "answer = 42\n"}})
    assert result["status"] == "passed"
    assert result["phase"] == "smoke"


@pytest.mark.skipif(os.geteuid() != 0, reason="The runner deliberately requires root to drop child jobs to uid 65534")
def test_compile_error_is_reported():
    result = worker.execute_job({"job_id": "test-4", "files": {"src/main.py": "def broken(:\n"}})
    assert result["status"] == "failed"
    assert result["phase"] == "compile"
