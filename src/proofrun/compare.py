"""Deterministic verification artifact comparison engine."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import __version__
from .artifact import compute_content_digest, verify_artifact
from .constants import (
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_PASS,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
)
from .errors import ArtifactError

COMPARISON_SCHEMA_VERSION = "1.0"

# Check comparison classifications
CMP_NEWLY_PASSING = "NEWLY_PASSING"
CMP_NEWLY_FAILING = "NEWLY_FAILING"
CMP_UNCHANGED_PASSING = "UNCHANGED_PASSING"
CMP_UNCHANGED_FAILING = "UNCHANGED_FAILING"
CMP_ADDED = "ADDED"
CMP_REMOVED = "REMOVED"
CMP_CHANGED_DEFINITION = "CHANGED_DEFINITION"
CMP_TIMEOUT_CHANGE = "TIMEOUT_CHANGE"
CMP_ERROR = "EXECUTION_ERROR"
CMP_INTERRUPTED = "INTERRUPTED"
CMP_SKIPPED = "SKIPPED"
CMP_INCONCLUSIVE = "INCONCLUSIVE"

# Overall comparability levels
COMP_COMPARABLE = "COMPARABLE"
COMP_PARTIAL = "PARTIALLY_COMPARABLE"
COMP_LIMITED = "MATERIAL_LIMITATIONS"
COMP_INSUFFICIENT = "INSUFFICIENT_EVIDENCE"


def compute_check_definition_id(check: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 identity for a check's declared definition."""
    payload = {
        "id": check.get("id"),
        "command": check.get("command"),
        "cwd": check.get("cwd"),
        "required": check.get("required", True),
        "expected_exit_codes": check.get("expected_exit_codes", [0]),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _normalize_output(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _compare_pair(base: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any]:
    cid = str(cand.get("id"))
    base_def = compute_check_definition_id(base)
    cand_def = compute_check_definition_id(cand)
    def_changed = base_def != cand_def

    b_status = str(base.get("status", ""))
    c_status = str(cand.get("status", ""))
    b_exit = base.get("exit_code")
    c_exit = cand.get("exit_code")
    b_dur = float(base.get("duration_seconds", 0.0) or 0.0)
    c_dur = float(cand.get("duration_seconds", 0.0) or 0.0)

    if def_changed:
        classification = CMP_CHANGED_DEFINITION
    elif c_status == STATUS_INTERRUPTED:
        classification = CMP_INTERRUPTED
    elif c_status == STATUS_SKIPPED:
        classification = CMP_SKIPPED
    elif c_status == STATUS_ERROR:
        classification = CMP_ERROR
    elif (b_status == STATUS_TIMEOUT) != (c_status == STATUS_TIMEOUT):
        classification = CMP_TIMEOUT_CHANGE
    elif b_status == STATUS_PASS and c_status == STATUS_PASS:
        classification = CMP_UNCHANGED_PASSING
    elif b_status == STATUS_PASS and c_status in (STATUS_FAIL, STATUS_TIMEOUT):
        classification = CMP_NEWLY_FAILING
    elif b_status in (STATUS_FAIL, STATUS_TIMEOUT) and c_status == STATUS_PASS:
        classification = CMP_NEWLY_PASSING
    elif b_status in (STATUS_FAIL, STATUS_TIMEOUT) and c_status in (STATUS_FAIL, STATUS_TIMEOUT):
        classification = CMP_UNCHANGED_FAILING
    else:
        classification = CMP_INCONCLUSIVE

    b_out = str(base.get("stdout", "")) + str(base.get("stderr", ""))
    c_out = str(cand.get("stdout", "")) + str(cand.get("stderr", ""))
    exact_output_match = b_out == c_out
    normalized_output_match = _normalize_output(b_out) == _normalize_output(c_out)
    truncated = bool(
        base.get("stdout_truncated")
        or base.get("stderr_truncated")
        or cand.get("stdout_truncated")
        or cand.get("stderr_truncated")
    )
    redacted = int(base.get("redactions_applied", 0)) > 0 or int(cand.get("redactions_applied", 0)) > 0

    return {
        "id": cid,
        "required": bool(cand.get("required", True)),
        "classification": classification,
        "definition_changed": def_changed,
        "baseline_definition_id": base_def,
        "candidate_definition_id": cand_def,
        "baseline_status": b_status,
        "candidate_status": c_status,
        "baseline_exit_code": b_exit,
        "candidate_exit_code": c_exit,
        "duration_delta_seconds": round(c_dur - b_dur, 6),
        "exact_output_match": exact_output_match,
        "normalized_output_match": normalized_output_match,
        "output_truncated": truncated,
        "output_redacted": redacted,
    }


def compare_artifacts(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically compare two verified verification artifacts."""
    verify_artifact(baseline)
    verify_artifact(candidate)
    if baseline.get("artifact_type") != "proofrun.verification_artifact":
        raise ArtifactError("Baseline must be a verification artifact.")
    if candidate.get("artifact_type") != "proofrun.verification_artifact":
        raise ArtifactError("Candidate must be a verification artifact.")

    base_checks = {str(c["id"]): c for c in baseline.get("checks", [])}
    cand_checks = {str(c["id"]): c for c in candidate.get("checks", [])}
    all_ids = sorted(set(base_checks.keys()) | set(cand_checks.keys()))

    entries: list[dict[str, Any]] = []
    for cid in all_ids:
        in_base = cid in base_checks
        in_cand = cid in cand_checks
        if in_base and in_cand:
            entries.append(_compare_pair(base_checks[cid], cand_checks[cid]))
        elif in_cand and not in_base:
            c = cand_checks[cid]
            entries.append(
                {
                    "id": cid,
                    "required": bool(c.get("required", True)),
                    "classification": CMP_ADDED,
                    "definition_changed": False,
                    "baseline_definition_id": None,
                    "candidate_definition_id": compute_check_definition_id(c),
                    "baseline_status": None,
                    "candidate_status": c.get("status"),
                    "baseline_exit_code": None,
                    "candidate_exit_code": c.get("exit_code"),
                    "duration_delta_seconds": None,
                    "exact_output_match": False,
                    "normalized_output_match": False,
                    "output_truncated": bool(c.get("stdout_truncated") or c.get("stderr_truncated")),
                    "output_redacted": int(c.get("redactions_applied", 0)) > 0,
                }
            )
        else:
            b = base_checks[cid]
            entries.append(
                {
                    "id": cid,
                    "required": bool(b.get("required", True)),
                    "classification": CMP_REMOVED,
                    "definition_changed": False,
                    "baseline_definition_id": compute_check_definition_id(b),
                    "candidate_definition_id": None,
                    "baseline_status": b.get("status"),
                    "candidate_status": None,
                    "baseline_exit_code": b.get("exit_code"),
                    "candidate_exit_code": None,
                    "duration_delta_seconds": None,
                    "exact_output_match": False,
                    "normalized_output_match": False,
                    "output_truncated": bool(b.get("stdout_truncated") or b.get("stderr_truncated")),
                    "output_redacted": int(b.get("redactions_applied", 0)) > 0,
                }
            )

    b_env = baseline.get("environment", {})
    c_env = candidate.get("environment", {})
    env_diffs: list[str] = []
    for key in ("platform_system", "architecture", "python_version"):
        if b_env.get(key) != c_env.get(key):
            env_diffs.append(f"{key}: {b_env.get(key)!r} -> {c_env.get(key)!r}")

    has_def_change = any(e["definition_changed"] for e in entries)
    has_missing_or_added = any(e["classification"] in (CMP_ADDED, CMP_REMOVED) for e in entries)
    plan_mismatch = (
        baseline.get("plan", {}).get("digest_sha256")
        != candidate.get("plan", {}).get("digest_sha256")
    )

    limitations: list[str] = [
        "Comparison does not establish causal effect of any specific code change.",
        "Duration deltas are observational only and are not performance regression verdicts.",
    ]
    if env_diffs:
        limitations.append("Execution environments differ between baseline and candidate.")
    if plan_mismatch:
        limitations.append("Plan digests differ between baseline and candidate.")
    if has_def_change:
        limitations.append("One or more checks changed their command or contract definition.")
    if any(e["output_truncated"] for e in entries):
        limitations.append("One or more check outputs were truncated.")
    if any(e["output_redacted"] for e in entries):
        limitations.append("One or more check outputs were redacted (best-effort).")

    if not env_diffs and not plan_mismatch and not has_def_change:
        comparability = COMP_COMPARABLE
    elif env_diffs and (plan_mismatch or has_def_change):
        comparability = COMP_LIMITED
    else:
        comparability = COMP_PARTIAL

    report: dict[str, Any] = {
        "artifact_type": "proofrun.comparison",
        "schema_version": COMPARISON_SCHEMA_VERSION,
        "proofrun_version": __version__,
        "baseline": {
            "run_id": baseline.get("run_id"),
            "content_digest": baseline.get("content_digest"),
            "verdict": baseline.get("verdict"),
            "plan_digest_sha256": baseline.get("plan", {}).get("digest_sha256"),
        },
        "candidate": {
            "run_id": candidate.get("run_id"),
            "content_digest": candidate.get("content_digest"),
            "verdict": candidate.get("verdict"),
            "plan_digest_sha256": candidate.get("plan", {}).get("digest_sha256"),
        },
        "comparability": comparability,
        "environment_differences": env_diffs,
        "summary": {
            "total_checks": len(entries),
            "newly_failing": sum(1 for e in entries if e["classification"] == CMP_NEWLY_FAILING),
            "newly_failing_required": sum(
                1 for e in entries if e["classification"] == CMP_NEWLY_FAILING and e["required"]
            ),
            "newly_passing": sum(1 for e in entries if e["classification"] == CMP_NEWLY_PASSING),
            "unchanged_passing": sum(1 for e in entries if e["classification"] == CMP_UNCHANGED_PASSING),
            "unchanged_failing": sum(1 for e in entries if e["classification"] == CMP_UNCHANGED_FAILING),
            "added": sum(1 for e in entries if e["classification"] == CMP_ADDED),
            "removed": sum(1 for e in entries if e["classification"] == CMP_REMOVED),
            "changed_definition": sum(1 for e in entries if e["classification"] == CMP_CHANGED_DEFINITION),
        },
        "checks": entries,
        "limitations": limitations,
    }
    report["content_digest"] = compute_content_digest(report)
    return report


def format_comparison_report(report: dict[str, Any]) -> str:
    """Render a readable comparison summary."""
    s = report["summary"]
    lines = [
        f"Comparison ({report['comparability']})",
        f"  Baseline:  {report['baseline']['run_id']} ({report['baseline']['verdict']})",
        f"  Candidate: {report['candidate']['run_id']} ({report['candidate']['verdict']})",
        (
            f"  Summary:   newly_failing={s['newly_failing']} "
            f"(required={s['newly_failing_required']}), "
            f"newly_passing={s['newly_passing']}, "
            f"added={s['added']}, removed={s['removed']}, "
            f"changed_def={s['changed_definition']}"
        ),
        "Checks:",
    ]
    for e in report["checks"]:
        req = "req" if e["required"] else "opt"
        lines.append(
            f"  [{e['classification']}] {e['id']} ({req}, "
            f"{e['baseline_status']} -> {e['candidate_status']})"
        )
    if report.get("environment_differences"):
        lines.append("Environment differences:")
        for d in report["environment_differences"]:
            lines.append(f"  - {d}")
    if report.get("limitations"):
        lines.append("Limitations:")
        for lim in report["limitations"]:
            lines.append(f"  - {lim}")
    lines.append(f"Content digest (SHA-256): {report['content_digest']}")
    return "\n".join(lines)
