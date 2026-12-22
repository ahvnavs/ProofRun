"""Typed data models for ProofRun plans, results, artifacts, and replay."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class CheckSpec:
    """Declarative specification for a single verification check."""

    id: str
    description: str
    command: tuple[str, ...]
    cwd: str = "."
    timeout_seconds: float = 60.0
    required: bool = True
    expected_exit_codes: tuple[int, ...] = (0,)
    max_output_bytes: int = 65_536
    skip: bool = False
    skip_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "command": list(self.command),
            "cwd": self.cwd,
            "timeout_seconds": self.timeout_seconds,
            "required": self.required,
            "expected_exit_codes": list(self.expected_exit_codes),
            "max_output_bytes": self.max_output_bytes,
            "skip": self.skip,
            "skip_reason": self.skip_reason,
        }


@dataclass(frozen=True)
class VerificationPlan:
    """Versioned verification plan."""

    name: str
    schema_version: str
    checks: tuple[CheckSpec, ...]
    description: str = ""
    source_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "schema_version": self.schema_version,
            "description": self.description,
            "checks": [c.to_dict() for c in self.checks],
        }


@dataclass(frozen=True)
class CheckResult:
    """Recorded outcome of executing a single check."""

    id: str
    description: str
    command: tuple[str, ...]
    cwd: str
    required: bool
    expected_exit_codes: tuple[int, ...]
    status: str
    started_at: str
    finished_at: str
    duration_seconds: float
    exit_code: int | None
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool
    stdout_bytes_seen: int
    stderr_bytes_seen: int
    timed_out: bool
    interrupted: bool
    redactions_applied: int
    error_message: str = ""
    skip_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "command": list(self.command),
            "cwd": self.cwd,
            "required": self.required,
            "expected_exit_codes": list(self.expected_exit_codes),
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 6),
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "stdout_truncated": self.stdout_truncated,
            "stderr_truncated": self.stderr_truncated,
            "stdout_bytes_seen": self.stdout_bytes_seen,
            "stderr_bytes_seen": self.stderr_bytes_seen,
            "timed_out": self.timed_out,
            "interrupted": self.interrupted,
            "redactions_applied": self.redactions_applied,
            "error_message": self.error_message,
            "skip_reason": self.skip_reason,
        }


@dataclass(frozen=True)
class RepositoryState:
    """Snapshot of repository state without dumping raw source or secrets."""

    project_name: str
    is_git_repo: bool
    git_revision: str | None
    git_branch: str | None
    detached_head: bool
    dirty: bool | None
    changed_paths_count: int
    untracked_paths_count: int
    fingerprint_sha256: str
    fingerprint_scope: str
    fingerprint_file_count: int
    fingerprint_omitted_count: int
    fingerprint_omission_reasons: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["fingerprint_omission_reasons"] = list(self.fingerprint_omission_reasons)
        return data


@dataclass(frozen=True)
class EnvironmentInfo:
    """Minimal, non-secret runtime environment metadata."""

    proofrun_version: str
    python_version: str
    platform_system: str
    platform_release: str
    architecture: str
    tool_versions: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReplayComparison:
    """Comparison between an original recorded check result and a fresh replay."""

    check_id: str
    classification: str
    original_status: str
    replay_status: str
    original_exit_code: int | None
    replay_exit_code: int | None
    repository_fingerprint_changed: bool
    environment_changed: bool
    comparison_criteria: tuple[str, ...]
    notes: tuple[str, ...]
    replay_result: CheckResult | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "classification": self.classification,
            "original_status": self.original_status,
            "replay_status": self.replay_status,
            "original_exit_code": self.original_exit_code,
            "replay_exit_code": self.replay_exit_code,
            "repository_fingerprint_changed": self.repository_fingerprint_changed,
            "environment_changed": self.environment_changed,
            "comparison_criteria": list(self.comparison_criteria),
            "notes": list(self.notes),
            "replay_result": self.replay_result.to_dict() if self.replay_result else None,
        }
