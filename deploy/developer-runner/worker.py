#!/usr/bin/env python3
"""Offline, resource-limited NOVA Developer test worker.

This worker consumes JSON jobs from a shared local queue. It has no network
interface. Untrusted Python is executed as uid 65534 in a fresh temporary
directory; the worker itself keeps queue ownership and never passes secrets.
"""
from __future__ import annotations

import json
import os
import pathlib
import selectors
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone

QUEUE = pathlib.Path(os.getenv("NOVA_DEVELOPER_RUNNER_QUEUE", "/developer-jobs"))
INBOX = QUEUE / "inbox"
OUTBOX = QUEUE / "outbox"
MAX_SOURCE_BYTES = 256 * 1024
MAX_FILES = 20
MAX_RUNTIME_SECONDS = 12
MAX_OUTPUT_BYTES = 16_000


def _safe_file_path(value: str) -> pathlib.PurePosixPath:
    path = pathlib.PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("Unsafe source path")
    if path.suffix != ".py" or len(path.parts) > 5:
        raise ValueError("Only bounded Python source files are accepted")
    return path


def _drop_privileges():
    os.setgid(65534)
    os.setuid(65534)


def _run_bounded(command, *, cwd, env, timeout, max_output_bytes):
    """Run one job in its own process group and retain only bounded output.

    Pipes are continuously drained after the retention limit is reached, so a
    noisy child cannot exhaust supervisor memory or block on a full pipe.
    On timeout the complete process group is killed and the direct child reaped.
    """
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        preexec_fn=_drop_privileges,
        start_new_session=True,
        close_fds=True,
    )
    selector = selectors.DefaultSelector()
    captured = {"stdout": bytearray(), "stderr": bytearray()}
    for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
        selector.register(stream, selectors.EVENT_READ, name)

    deadline = time.monotonic() + timeout
    timed_out = False
    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            for key, _ in selector.select(min(remaining, 0.1)):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                buffer = captured[key.data]
                room = max(0, max_output_bytes - len(buffer))
                if room:
                    buffer.extend(chunk[:room])

        # A child may close both output streams and continue running. Do not
        # let an empty selector map bypass the wall-clock deadline.
        if not timed_out:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
        if timed_out:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return_code = process.wait()
        # A child may have exited while a descendant still holds a pipe open.
        # The timeout path kills the group; finish draining EOF without retaining
        # more than max_output_bytes per stream.
        while selector.get_map():
            for key, _ in selector.select(0.1):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                buffer = captured[key.data]
                room = max(0, max_output_bytes - len(buffer))
                if room:
                    buffer.extend(chunk[:room])
        return return_code, bytes(captured["stdout"]), bytes(captured["stderr"]), timed_out
    finally:
        selector.close()
        for stream in (process.stdout, process.stderr):
            if stream and not stream.closed:
                stream.close()
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def execute_job(job: dict) -> dict:
    job_id = str(job.get("job_id") or "")
    if not job_id or len(job_id) > 80 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in job_id):
        raise ValueError("Invalid job identifier")
    files = job.get("files")
    if not isinstance(files, dict) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("A job must contain between 1 and 20 Python files")
    validated = []
    total = 0
    for name, source in files.items():
        safe_path = _safe_file_path(str(name))
        if not isinstance(source, str):
            raise ValueError("Source files must be UTF-8 text")
        encoded = source.encode("utf-8")
        total += len(encoded)
        if total > MAX_SOURCE_BYTES:
            raise ValueError("Source bundle exceeds 256 KiB")
        validated.append((safe_path, encoded))
    if os.geteuid() != 0:
        raise RuntimeError("The isolated runner supervisor must start as root to drop jobs to uid 65534")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nova-job-") as temp_dir:
        root = pathlib.Path(temp_dir)
        for relative, content in validated:
            target = root.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            os.chmod(target, 0o644)
            os.chmod(target.parent, 0o755)
        # The job directory is unique, contains no secrets or shared files, and
        # is writable only on the runner's private tmpfs. Keep it root-owned so
        # the supervisor can reliably clean it after the unprivileged child exits.
        os.chmod(root, 0o755)
        # Compile and run only the standard-library unittest discovery entrypoint.
        # -I and -S isolate Python startup; no pip, shell, arbitrary test command,
        # network interface, credentials, or host mounts are exposed to the child.
        for relative, content in validated:
            try:
                compile(content.decode("utf-8"), str(root.joinpath(*relative.parts)), "exec")
            except SyntaxError as exc:
                return {
                    "job_id": job_id, "status": "failed", "phase": "compile",
                    "exit_code": 1, "stdout": "",
                    "stderr": str(exc)[:MAX_OUTPUT_BYTES],
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
        tests_dir = root / "tests"
        if tests_dir.is_dir():
            command = [sys.executable, "-I", "-B", "-S", "-c", "import os,sys,unittest; sys.path.insert(0, os.getcwd()); suite=unittest.defaultTestLoader.discover(\'tests\'); result=unittest.TextTestRunner(verbosity=2).run(suite); sys.exit(not result.wasSuccessful())"]
            phase = "tests"
        else:
            command = [sys.executable, "-I", "-S", "-c", "print('Compilation passed; no tests/ directory supplied')"]
            phase = "smoke"
        return_code, stdout, stderr, timed_out = _run_bounded(
            command,
            cwd=root,
            timeout=MAX_RUNTIME_SECONDS,
            max_output_bytes=MAX_OUTPUT_BYTES,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        return {
            "job_id": job_id,
            "status": "timeout" if timed_out else ("passed" if return_code == 0 else "failed"),
            "phase": phase,
            "exit_code": None if timed_out else return_code,
            "stdout": stdout.decode("utf-8", "replace"),
            "stderr": stderr.decode("utf-8", "replace"),
            "duration_ms": int((time.monotonic() - started) * 1000),
        }


def main():
    INBOX.mkdir(parents=True, exist_ok=True)
    OUTBOX.mkdir(parents=True, exist_ok=True)
    print("NOVA isolated developer runner online", flush=True)
    while True:
        heartbeat_tmp = QUEUE / "worker.heartbeat.tmp"
        heartbeat_tmp.write_text(str(time.time()), encoding="ascii")
        heartbeat_tmp.replace(QUEUE / "worker.heartbeat")
        for path in sorted(INBOX.glob("*.json"))[:4]:
            claimed = path.with_suffix(".working")
            try:
                path.rename(claimed)
            except FileNotFoundError:
                continue
            print(f"Claimed isolated job {claimed.stem}", flush=True)
            try:
                job = json.loads(claimed.read_text(encoding="utf-8"))
                result = execute_job(job)
            except Exception as exc:
                print(f"Rejected isolated job {claimed.stem}: {exc}", flush=True)
                traceback.print_exc()
                result = {"job_id": claimed.stem, "status": "rejected", "phase": "validation", "error": str(exc)[:500]}
            result["completed_at"] = datetime.now(timezone.utc).isoformat()
            output = OUTBOX / (claimed.stem + ".json")
            temp = output.with_suffix(".tmp")
            temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            temp.replace(output)
            claimed.unlink(missing_ok=True)
            print(f"Completed isolated job {claimed.stem}: {result.get('status')}", flush=True)
        time.sleep(1)


if __name__ == "__main__":
    main()
