"""Controlled, explicitly authorized replay of checks from untrusted artifacts/capsules."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .artifact import verify_artifact
from .constants import (
    DEFAULT_MAX_OUTPUT_BYTES,
    DEFAULT_TIMEOUT_SECONDS,
    REPLAY_DIFFERENT_OUTCOME,
    REPLAY_ENVIRONMENT_MISMATCH,
    REPLAY_ERROR,
    REPLAY_INCONCLUSIVE,
    REPLAY_MATCHING_OUTCOME,
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_TIMEOUT,
)
from .errors import PathSecurityError, ReplayError
from .executor import execute_check
from .models import CheckSpec, ReplayComparison
from .repo import inspect_environment, inspect_repository
from .sanitize import validate_relative_cwd


def _select_check_from_artifact(data: dict[str, Any], check_id: str | None) -> dict[str, Any]:
    artifact_type = data.get("artifact_type")
    if artifact_type == "proofrun.failure_capsule":
        check = data.get("check")
        if not isinstance(check, dict):
            raise ReplayError("Capsule does not contain a check record.")
        if check_id and check.get("id") != check_id:
            raise ReplayError(f"Capsule only contains check {check.get('id')!r}, not {check_id!r}.")
        return check

    checks = data.get("checks", [])
    if not isinstance(checks, list) or not checks:
        raise ReplayError("Artifact contains no checks to replay.")

    if check_id:
        for c in checks:
            if c.get("id") == check_id:
                return c
        raise ReplayError(f"Check id {check_id!r} not found in artifact.")

    for c in checks:
        if c.get("status") in (STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR):
            return c
    return checks[0]


def prepare_replay_preview(
    data: dict[str, Any],
    project_root: Path,
    *,
    check_id: str | None = None,
    cwd_override: str | None = None,
) -> dict[str, Any]:
    """Validate artifact and return a preview comparing recorded vs current conditions."""
    verify_artifact(data)
    check = _select_check_from_artifact(data, check_id)

    rel_cwd = cwd_override if cwd_override is not None else str(check.get("cwd", "."))
    validate_relative_cwd(project_root, rel_cwd)

    orig_repo = data.get("repository", {}).get("before", {})
    orig_env = data.get("environment", {})
    curr_repo = inspect_repository(project_root).to_dict()
    curr_env = inspect_environment().to_dict()

    repo_changed = orig_repo.get("fingerprint_sha256") != curr_repo.get("fingerprint_sha256")
    env_changed = (
        orig_env.get("platform_system") != curr_env.get("platform_system")
        or orig_env.get("architecture") != curr_env.get("architecture")
        or orig_env.get("python_version") != curr_env.get("python_version")
    )

    return {
        "check_id": check.get("id"),
        "command": check.get("command"),
        "cwd": rel_cwd,
        "original_status": check.get("status"),
        "original_exit_code": check.get("exit_code"),
        "expected_exit_codes": check.get("expected_exit_codes", [0]),
        "repository_fingerprint_changed": repo_changed,
        "original_fingerprint": orig_repo.get("fingerprint_sha256"),
        "current_fingerprint": curr_repo.get("fingerprint_sha256"),
        "environment_changed": env_changed,
        "original_environment": orig_env,
        "current_environment": curr_env,
        "limitations": [
            "Imported artifacts are untrusted input.",
            "Replay executes the recorded command directly inside the authorized project directory.",
            "Matching exit code alone does not prove identical root cause.",
        ],
    }


def execute_replay(
    data: dict[str, Any],
    project_root: Path,
    *,
    check_id: str | None = None,
    cwd_override: str | None = None,
    authorized: bool = False,
) -> ReplayComparison:
    """Replay a recorded check only when explicitly authorized."""
    preview = prepare_replay_preview(
        data,
        project_root,
        check_id=check_id,
        cwd_override=cwd_override,
    )
    if not authorized:
        raise ReplayError(
            "Replay requires explicit authorization. Review the command and re-run with --authorize."
        )

    check = _select_check_from_artifact(data, check_id)
    cmd = check.get("command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
        raise ReplayError("Recorded check command is invalid.")

    rel_cwd = str(preview["cwd"])
    try:
        validate_relative_cwd(project_root, rel_cwd)
    except PathSecurityError as exc:
        raise ReplayError(f"Unauthorized replay working directory: {exc}") from exc

    expected = check.get("expected_exit_codes", [0])
    if not isinstance(expected, list) or not expected:
        expected = [0]

    spec = CheckSpec(
        id=str(check.get("id", "replay-check")),
        description=str(check.get("description", "Replayed check")),
        command=tuple(cmd),
        cwd=rel_cwd,
        timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        required=bool(check.get("required", True)),
        expected_exit_codes=tuple(int(x) for x in expected),
        max_output_bytes=DEFAULT_MAX_OUTPUT_BYTES,
    )
    result = execute_check(spec, project_root)

    orig_status = str(check.get("status", ""))
    orig_exit = check.get("exit_code")
    repo_changed = bool(preview["repository_fingerprint_changed"])
    env_changed = bool(preview["environment_changed"])

    notes: list[str] = []
    criteria = (
        "check_status_equal",
        "exit_code_equal",
        "repository_fingerprint_equal",
        "environment_metadata_equal",
    )

    if result.status == STATUS_ERROR or result.status == STATUS_INTERRUPTED:
        classification = REPLAY_ERROR
        notes.append("Replay could not complete reliably.")
    elif env_changed and (result.status != orig_status or result.exit_code != orig_exit):
        classification = REPLAY_ENVIRONMENT_MISMATCH
        notes.append("Environment differs from original run and outcome changed.")
    elif result.status == orig_status and result.exit_code == orig_exit:
        classification = REPLAY_MATCHING_OUTCOME
        notes.append("Replay matched recorded status and exit code.")
        notes.append("Matching exit code does not prove identical underlying root cause.")
    elif repo_changed and result.status != orig_status:
        classification = REPLAY_DIFFERENT_OUTCOME
        notes.append("Repository fingerprint changed since original run; outcome differs.")
    elif result.status != orig_status or result.exit_code != orig_exit:
        classification = REPLAY_DIFFERENT_OUTCOME
        notes.append("Replay produced a different status or exit code than originally recorded.")
    else:
        classification = REPLAY_INCONCLUSIVE
        notes.append("Replay outcome was inconclusive.")

    if env_changed:
        notes.append("Platform, architecture, or Python version differs from original recording.")
    if repo_changed:
        notes.append("Repository content fingerprint differs from original recording.")

    return ReplayComparison(
        check_id=spec.id,
        classification=classification,
        original_status=orig_status,
        replay_status=result.status,
        original_exit_code=orig_exit,
        replay_exit_code=result.exit_code,
        repository_fingerprint_changed=repo_changed,
        environment_changed=env_changed,
        comparison_criteria=criteria,
        notes=tuple(notes),
        replay_result=result,
    )
