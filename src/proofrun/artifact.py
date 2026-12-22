"""Canonical verification artifacts, SHA-256 digest verification, and failure capsules."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .constants import (
    ARTIFACT_SCHEMA_VERSION,
    CAPSULE_SCHEMA_VERSION,
    MAX_ARTIFACT_INPUT_BYTES,
    MAX_JSON_NESTING_DEPTH,
    MAX_PLAN_CHECKS,
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_PASS,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
    SUPPORTED_ARTIFACT_SCHEMAS,
    SUPPORTED_CAPSULE_SCHEMAS,
    VALID_CHECK_STATUSES,
    VALID_VERDICTS,
    VERDICT_ERROR,
    VERDICT_FAILED,
    VERDICT_INCOMPLETE,
    VERDICT_PASSED,
)
from .errors import ArtifactError
from .models import CheckResult, EnvironmentInfo, RepositoryState, VerificationPlan
from .plan import compute_plan_digest

LIMITATIONS_NOTICE = [
    "A valid content digest confirms internal consistency only; it does not prove author authenticity.",
    "Unsigned local artifacts are not cryptographically authenticated attestations.",
    "Passing checks demonstrate declared checks succeeded under recorded conditions, not total correctness.",
    "Secret redaction is best-effort; review artifacts before sharing externally.",
    "Environment capture excludes environment variables and does not guarantee full reproducibility.",
    "ProofRun is not an operating-system sandbox.",
]


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize payload into deterministic canonical JSON bytes for hashing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def compute_content_digest(artifact: dict[str, Any]) -> str:
    """Compute SHA-256 digest over artifact excluding the content_digest field itself."""
    body = {k: v for k, v in artifact.items() if k != "content_digest"}
    return hashlib.sha256(canonical_json_bytes(body)).hexdigest()


def calculate_verdict(results: list[CheckResult]) -> str:
    """Compute an honest overall verdict from actual check results."""
    required = [r for r in results if r.required]
    if not required:
        return VERDICT_INCOMPLETE

    has_error = any(r.status == STATUS_ERROR for r in required)
    has_failure = any(r.status in (STATUS_FAIL, STATUS_TIMEOUT) for r in required)
    has_incomplete = any(r.status in (STATUS_SKIPPED, STATUS_INTERRUPTED) for r in required)

    if has_failure:
        return VERDICT_FAILED
    if has_error:
        return VERDICT_ERROR
    if has_incomplete:
        return VERDICT_INCOMPLETE
    if all(r.status == STATUS_PASS for r in required):
        return VERDICT_PASSED
    return VERDICT_INCOMPLETE


def build_run_id(plan_name: str, started_at: str) -> str:
    slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in plan_name).strip("-") or "run"
    slug = slug[:24]
    ts = started_at.replace(":", "").replace("-", "").replace(".", "")[:15]
    short_hash = hashlib.sha256(f"{plan_name}:{started_at}".encode("utf-8")).hexdigest()[:8]
    return f"{ts}-{slug}-{short_hash}"


def build_artifact(
    *,
    plan: VerificationPlan,
    results: list[CheckResult],
    repo_before: RepositoryState,
    repo_after: RepositoryState,
    environment: EnvironmentInfo,
    started_at: str | None = None,
    finished_at: str | None = None,
) -> dict[str, Any]:
    """Build a self-contained, versioned verification artifact with canonical SHA-256 digest."""
    now = datetime.now(timezone.utc).isoformat()
    run_started = started_at or (results[0].started_at if results else now)
    run_finished = finished_at or (results[-1].finished_at if results else now)
    verdict = calculate_verdict(results)
    run_id = build_run_id(plan.name, run_started)

    notices: list[str] = []
    for r in results:
        if r.stdout_truncated or r.stderr_truncated:
            notices.append(f"Output truncated for check '{r.id}'.")
        if r.redactions_applied > 0:
            notices.append(f"Best-effort redaction applied ({r.redactions_applied}) for check '{r.id}'.")
        if r.status == STATUS_SKIPPED:
            notices.append(f"Check '{r.id}' was skipped ({r.skip_reason}).")
    repo_mutated = repo_before.fingerprint_sha256 != repo_after.fingerprint_sha256
    if repo_mutated:
        notices.append("Repository fingerprint changed during execution.")

    artifact: dict[str, Any] = {
        "artifact_type": "proofrun.verification_artifact",
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "proofrun_version": __version__,
        "run_id": run_id,
        "started_at": run_started,
        "finished_at": run_finished,
        "plan": {
            "name": plan.name,
            "schema_version": plan.schema_version,
            "description": plan.description,
            "digest_sha256": compute_plan_digest(plan),
        },
        "repository": {
            "before": repo_before.to_dict(),
            "after": repo_after.to_dict(),
            "mutated_during_run": repo_mutated,
        },
        "environment": environment.to_dict(),
        "verdict": verdict,
        "summary": {
            "total": len(results),
            "required_total": sum(1 for r in results if r.required),
            "passed": sum(1 for r in results if r.status == STATUS_PASS),
            "failed": sum(1 for r in results if r.status in (STATUS_FAIL, STATUS_TIMEOUT)),
            "errors": sum(1 for r in results if r.status == STATUS_ERROR),
            "skipped": sum(1 for r in results if r.status == STATUS_SKIPPED),
            "interrupted": sum(1 for r in results if r.status == STATUS_INTERRUPTED),
        },
        "checks": [r.to_dict() for r in results],
        "notices": notices,
        "reproduction": {
            "command_hint": "proofrun replay <ARTIFACT_PATH> --authorize",
            "requires_explicit_authorization": True,
        },
        "limitations": list(LIMITATIONS_NOTICE),
    }
    artifact["content_digest"] = compute_content_digest(artifact)
    return artifact


def build_failure_capsule(
    artifact: dict[str, Any],
    *,
    check_id: str | None = None,
) -> dict[str, Any]:
    """Export a portable failure capsule for a single failed/error/timeout check."""
    verify_artifact(artifact)
    checks = artifact.get("checks", [])
    target: dict[str, Any] | None = None
    if check_id:
        for c in checks:
            if c.get("id") == check_id:
                target = c
                break
        if target is None:
            raise ArtifactError(f"Check id {check_id!r} not found in artifact.")
    else:
        for c in checks:
            if c.get("status") in (STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR):
                target = c
                break
        if target is None:
            raise ArtifactError("No failed, timed-out, or errored check found to export.")

    redactions = int(target.get("redactions_applied", 0))
    omissions: list[str] = [
        "Full repository source files are not included.",
        "Environment variables are not included.",
    ]
    if target.get("stdout_truncated") or target.get("stderr_truncated"):
        omissions.append("Process output was truncated to configured bounds.")
    if redactions > 0:
        omissions.append("Best-effort secret redaction altered captured output; reproduction may be incomplete.")

    capsule: dict[str, Any] = {
        "artifact_type": "proofrun.failure_capsule",
        "schema_version": CAPSULE_SCHEMA_VERSION,
        "proofrun_version": __version__,
        "source_run_id": artifact.get("run_id"),
        "source_artifact_digest": artifact.get("content_digest"),
        "check": target,
        "repository": {
            "before": artifact.get("repository", {}).get("before", {}),
        },
        "environment": artifact.get("environment", {}),
        "replayable": redactions == 0,
        "omissions": omissions,
        "reproduction_instructions": [
            "Inspect the recorded command, cwd, and environment differences before running.",
            f"Run: proofrun replay <CAPSULE_PATH> --authorize",
        ],
        "limitations": list(LIMITATIONS_NOTICE),
    }
    capsule["content_digest"] = compute_content_digest(capsule)
    return capsule


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ArtifactError(f"Duplicate JSON key detected: {key!r}")
        obj[key] = val
    return obj


def _reject_non_finite(token: str) -> Any:
    raise ArtifactError(f"Non-finite JSON number is not allowed: {token!r}")


def _check_nesting_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_NESTING_DEPTH:
        raise ArtifactError(f"Artifact JSON exceeds maximum nesting depth ({MAX_JSON_NESTING_DEPTH}).")
    if isinstance(value, dict):
        for v in value.values():
            _check_nesting_depth(v, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_nesting_depth(item, depth + 1)


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdefABCDEF" for ch in value)
    )


def load_artifact_file(path: Path) -> dict[str, Any]:
    """Safely load a JSON artifact or capsule file with size, duplicate-key, and depth limits."""
    if not path.exists() or not path.is_file():
        raise ArtifactError(f"Artifact file not found: {path}")
    if path.stat().st_size > MAX_ARTIFACT_INPUT_BYTES:
        raise ArtifactError(f"Artifact file exceeds maximum allowed size ({MAX_ARTIFACT_INPUT_BYTES} bytes).")
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except ArtifactError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArtifactError(f"Malformed JSON artifact: {exc}") from exc
    if not isinstance(data, dict):
        raise ArtifactError("Artifact JSON root must be an object.")
    _check_nesting_depth(data)
    return data


def verify_artifact(data: dict[str, Any]) -> dict[str, Any]:
    """Structurally validate and verify SHA-256 content_digest of an artifact or capsule."""
    artifact_type = data.get("artifact_type")
    if artifact_type not in ("proofrun.verification_artifact", "proofrun.failure_capsule"):
        raise ArtifactError(f"Unsupported artifact_type: {artifact_type!r}")

    schema_version = data.get("schema_version")
    if artifact_type == "proofrun.verification_artifact":
        if schema_version not in SUPPORTED_ARTIFACT_SCHEMAS:
            raise ArtifactError(f"Unsupported artifact schema_version: {schema_version!r}")
        if data.get("verdict") not in VALID_VERDICTS:
            raise ArtifactError(f"Invalid verdict: {data.get('verdict')!r}")
        checks = data.get("checks")
        if not isinstance(checks, list):
            raise ArtifactError("Artifact 'checks' must be a list.")
        if len(checks) > MAX_PLAN_CHECKS:
            raise ArtifactError(f"Artifact exceeds maximum allowed check count ({MAX_PLAN_CHECKS}).")
        seen: set[str] = set()
        for c in checks:
            if not isinstance(c, dict) or not isinstance(c.get("id"), str):
                raise ArtifactError("Malformed check entry in artifact.")
            if c["id"] in seen:
                raise ArtifactError(f"Duplicate check id in artifact: {c['id']!r}")
            seen.add(c["id"])
            if c.get("status") not in VALID_CHECK_STATUSES:
                raise ArtifactError(f"Invalid check status: {c.get('status')!r}")
            if not isinstance(c.get("required", True), bool):
                raise ArtifactError(f"Check {c['id']!r} field 'required' must be a boolean.")

        # Recalculate verdict from check results to reject contradictory artifacts.
        required_checks = [c for c in checks if c.get("required", True)]
        if not required_checks:
            expected_verdict = VERDICT_INCOMPLETE
        elif any(c.get("status") in (STATUS_FAIL, STATUS_TIMEOUT) for c in required_checks):
            expected_verdict = VERDICT_FAILED
        elif any(c.get("status") == STATUS_ERROR for c in required_checks):
            expected_verdict = VERDICT_ERROR
        elif any(c.get("status") in (STATUS_SKIPPED, STATUS_INTERRUPTED) for c in required_checks):
            expected_verdict = VERDICT_INCOMPLETE
        elif all(c.get("status") == STATUS_PASS for c in required_checks):
            expected_verdict = VERDICT_PASSED
        else:
            expected_verdict = VERDICT_INCOMPLETE
        if data.get("verdict") != expected_verdict:
            raise ArtifactError(
                f"Contradictory verdict: artifact claims {data.get('verdict')!r}, "
                f"but check results require {expected_verdict!r}."
            )

        summary = data.get("summary")
        if isinstance(summary, dict) and summary.get("total") != len(checks):
            raise ArtifactError(
                f"Inconsistent summary.total ({summary.get('total')!r} != {len(checks)})."
            )

        repo_before = data.get("repository", {}).get("before", {}) if isinstance(data.get("repository"), dict) else {}
        fp = repo_before.get("fingerprint_sha256")
        if fp is not None and not _is_sha256_hex(fp):
            raise ArtifactError("Invalid repository fingerprint_sha256 format.")
    else:
        if schema_version not in SUPPORTED_CAPSULE_SCHEMAS:
            raise ArtifactError(f"Unsupported capsule schema_version: {schema_version!r}")
        c = data.get("check")
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            raise ArtifactError("Capsule must contain a valid 'check' object.")
        if c.get("status") not in VALID_CHECK_STATUSES:
            raise ArtifactError(f"Invalid check status in capsule: {c.get('status')!r}")

    recorded_digest = data.get("content_digest")
    if not isinstance(recorded_digest, str) or len(recorded_digest) != 64:
        raise ArtifactError("Missing or invalid 'content_digest' SHA-256 string.")
    expected_digest = compute_content_digest(data)
    if recorded_digest != expected_digest:
        raise ArtifactError(
            f"Content digest mismatch! Recorded={recorded_digest}, computed={expected_digest}. "
            "The artifact may have been modified or corrupted."
        )

    return {
        "valid": True,
        "artifact_type": artifact_type,
        "schema_version": schema_version,
        "content_digest": recorded_digest,
        "note": "Digest confirms content consistency only; it does not authenticate the author.",
    }
