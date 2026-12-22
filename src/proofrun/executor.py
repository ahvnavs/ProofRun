"""Subprocess execution engine with bounded capture, timeouts, and process-group cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .constants import (
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_PASS,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
)
from .errors import PathSecurityError
from .models import CheckResult, CheckSpec
from .sanitize import sanitize_output, validate_relative_cwd


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _drain_stream_bounded(stream, max_bytes: int, sink: dict[str, object]) -> None:
    """Read a binary stream to EOF without deadlocking, retaining up to max_bytes."""
    buf = bytearray()
    total_seen = 0
    truncated = False
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            total_seen += len(chunk)
            remaining = max_bytes - len(buf)
            if remaining > 0:
                buf.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    truncated = True
            else:
                truncated = True
    finally:
        try:
            stream.close()
        except OSError:
            pass
    sink["bytes"] = bytes(buf)
    sink["seen"] = total_seen
    sink["truncated"] = truncated


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Best-effort process-group termination on POSIX, fallback to proc.kill()."""
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=1.5)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
            except OSError:
                pass


def execute_check(
    spec: CheckSpec,
    project_root: Path,
    *,
    redact: bool = True,
) -> CheckResult:
    """Execute a single CheckSpec safely with no implicit shell."""
    started_at = _utc_now_iso()
    start_mono = time.monotonic()

    if spec.skip:
        return CheckResult(
            id=spec.id,
            description=spec.description,
            command=spec.command,
            cwd=spec.cwd,
            required=spec.required,
            expected_exit_codes=spec.expected_exit_codes,
            status=STATUS_SKIPPED,
            started_at=started_at,
            finished_at=_utc_now_iso(),
            duration_seconds=time.monotonic() - start_mono,
            exit_code=None,
            stdout="",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            stdout_bytes_seen=0,
            stderr_bytes_seen=0,
            timed_out=False,
            interrupted=False,
            redactions_applied=0,
            skip_reason=spec.skip_reason or "Marked skip in plan.",
        )

    try:
        resolved_cwd = validate_relative_cwd(project_root, spec.cwd)
    except PathSecurityError as exc:
        return CheckResult(
            id=spec.id,
            description=spec.description,
            command=spec.command,
            cwd=spec.cwd,
            required=spec.required,
            expected_exit_codes=spec.expected_exit_codes,
            status=STATUS_ERROR,
            started_at=started_at,
            finished_at=_utc_now_iso(),
            duration_seconds=time.monotonic() - start_mono,
            exit_code=None,
            stdout="",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            stdout_bytes_seen=0,
            stderr_bytes_seen=0,
            timed_out=False,
            interrupted=False,
            redactions_applied=0,
            error_message=str(exc),
        )

    popen_kwargs: dict[str, object] = {
        "cwd": str(resolved_cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "shell": False,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
    elif os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

    try:
        proc = subprocess.Popen(list(spec.command), **popen_kwargs)  # noqa: S603
    except FileNotFoundError as exc:
        return CheckResult(
            id=spec.id,
            description=spec.description,
            command=spec.command,
            cwd=spec.cwd,
            required=spec.required,
            expected_exit_codes=spec.expected_exit_codes,
            status=STATUS_ERROR,
            started_at=started_at,
            finished_at=_utc_now_iso(),
            duration_seconds=time.monotonic() - start_mono,
            exit_code=None,
            stdout="",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            stdout_bytes_seen=0,
            stderr_bytes_seen=0,
            timed_out=False,
            interrupted=False,
            redactions_applied=0,
            error_message=f"Executable not found: {exc.filename or spec.command[0]}",
        )
    except OSError as exc:
        return CheckResult(
            id=spec.id,
            description=spec.description,
            command=spec.command,
            cwd=spec.cwd,
            required=spec.required,
            expected_exit_codes=spec.expected_exit_codes,
            status=STATUS_ERROR,
            started_at=started_at,
            finished_at=_utc_now_iso(),
            duration_seconds=time.monotonic() - start_mono,
            exit_code=None,
            stdout="",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            stdout_bytes_seen=0,
            stderr_bytes_seen=0,
            timed_out=False,
            interrupted=False,
            redactions_applied=0,
            error_message=f"Failed to start process: {exc}",
        )

    out_sink: dict[str, object] = {"bytes": b"", "seen": 0, "truncated": False}
    err_sink: dict[str, object] = {"bytes": b"", "seen": 0, "truncated": False}

    t_out = threading.Thread(
        target=_drain_stream_bounded,
        args=(proc.stdout, spec.max_output_bytes, out_sink),
        daemon=True,
    )
    t_err = threading.Thread(
        target=_drain_stream_bounded,
        args=(proc.stderr, spec.max_output_bytes, err_sink),
        daemon=True,
    )
    t_out.start()
    t_err.start()

    timed_out = False
    interrupted = False
    error_message = ""

    try:
        exit_code: int | None = proc.wait(timeout=spec.timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        _terminate_process_tree(proc)
        try:
            exit_code = proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            exit_code = None
        error_message = f"Check exceeded timeout of {spec.timeout_seconds} seconds."
    except KeyboardInterrupt:
        interrupted = True
        _terminate_process_tree(proc)
        exit_code = proc.poll()
        error_message = "Check was interrupted by user signal."

    t_out.join(timeout=2.0)
    t_err.join(timeout=2.0)

    duration = time.monotonic() - start_mono
    finished_at = _utc_now_iso()

    raw_stdout = (out_sink["bytes"]).decode("utf-8", errors="replace")  # type: ignore[union-attr]
    raw_stderr = (err_sink["bytes"]).decode("utf-8", errors="replace")  # type: ignore[union-attr]

    stdout_clean, out_redactions = sanitize_output(raw_stdout, redact=redact)
    stderr_clean, err_redactions = sanitize_output(raw_stderr, redact=redact)

    if interrupted:
        status = STATUS_INTERRUPTED
    elif timed_out:
        status = STATUS_TIMEOUT
    elif exit_code is None:
        status = STATUS_ERROR
        if not error_message:
            error_message = "Process did not report an exit code."
    elif exit_code in spec.expected_exit_codes:
        status = STATUS_PASS
    else:
        status = STATUS_FAIL

    return CheckResult(
        id=spec.id,
        description=spec.description,
        command=spec.command,
        cwd=spec.cwd,
        required=spec.required,
        expected_exit_codes=spec.expected_exit_codes,
        status=status,
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=duration,
        exit_code=exit_code,
        stdout=stdout_clean,
        stderr=stderr_clean,
        stdout_truncated=bool(out_sink["truncated"]),
        stderr_truncated=bool(err_sink["truncated"]),
        stdout_bytes_seen=int(out_sink["seen"]),  # type: ignore[arg-type]
        stderr_bytes_seen=int(err_sink["seen"]),  # type: ignore[arg-type]
        timed_out=timed_out,
        interrupted=interrupted,
        redactions_applied=out_redactions + err_redactions,
        error_message=error_message,
    )
