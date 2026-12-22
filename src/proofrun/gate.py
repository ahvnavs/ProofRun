"""Declarative release policies and evidence-based release-gate evaluation."""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .artifact import compute_content_digest, verify_artifact
from .compare import CMP_CHANGED_DEFINITION, CMP_NEWLY_FAILING, compare_artifacts
from .constants import MAX_PLAN_INPUT_BYTES, STATUS_INTERRUPTED, STATUS_PASS, STATUS_SKIPPED, VERDICT_PASSED
from .errors import PlanError

POLICY_SCHEMA_VERSION = "1.0"
GATE_SCHEMA_VERSION = "1.0"

GATE_PASS = "PASS"
GATE_FAIL = "FAIL"
GATE_INCONCLUSIVE = "INCONCLUSIVE"
GATE_ERROR = "ERROR"

_ALLOWED_POLICY_KEYS = frozenset(
    {
        "schema_version",
        "name",
        "require_all_required_pass",
        "require_no_skipped_required",
        "require_no_interrupted_required",
        "require_no_regressions",
        "require_baseline",
        "require_comparable_required",
        "required_check_ids",
        "approved_plan_digest",
    }
)


@dataclass(frozen=True)
class ReleasePolicy:
    """Strict, declarative release-gate policy."""

    name: str = "default"
    schema_version: str = POLICY_SCHEMA_VERSION
    require_all_required_pass: bool = True
    require_no_skipped_required: bool = True
    require_no_interrupted_required: bool = True
    require_no_regressions: bool = False
    require_baseline: bool = False
    require_comparable_required: bool = False
    required_check_ids: tuple[str, ...] = ()
    approved_plan_digest: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["required_check_ids"] = list(self.required_check_ids)
        return data

    def digest_sha256(self) -> str:
        raw = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


def load_policy(policy_path: Path) -> ReleasePolicy:
    """Load and strictly validate a TOML release policy."""
    if not policy_path.exists() or not policy_path.is_file():
        raise PlanError(f"Release policy file not found: {policy_path}")
    if policy_path.is_symlink():
        raise PlanError(f"Refusing to load release policy through symlink: {policy_path}")
    if policy_path.stat().st_size > MAX_PLAN_INPUT_BYTES:
        raise PlanError(f"Release policy exceeds maximum allowed size ({MAX_PLAN_INPUT_BYTES} bytes).")
    try:
        data = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PlanError(f"Malformed TOML release policy: {exc}") from exc
    if not isinstance(data, dict):
        raise PlanError("Release policy root must be a table.")

    unknown = set(data.keys()) - _ALLOWED_POLICY_KEYS
    if unknown:
        raise PlanError(f"Unknown release policy fields: {', '.join(sorted(unknown))}")

    schema_version = data.get("schema_version")
    if schema_version != POLICY_SCHEMA_VERSION:
        raise PlanError(f"Unsupported policy schema_version {schema_version!r}.")

    name = data.get("name", "policy")
    if not isinstance(name, str) or not name.strip():
        raise PlanError("Policy 'name' must be a non-empty string.")

    bool_fields = (
        "require_all_required_pass",
        "require_no_skipped_required",
        "require_no_interrupted_required",
        "require_no_regressions",
        "require_baseline",
        "require_comparable_required",
    )
    for bf in bool_fields:
        if bf in data and not isinstance(data[bf], bool):
            raise PlanError(f"Policy field {bf!r} must be a boolean.")

    req_ids = data.get("required_check_ids", [])
    if not isinstance(req_ids, list) or not all(isinstance(x, str) and x.strip() for x in req_ids):
        raise PlanError("Policy 'required_check_ids' must be a list of non-empty strings.")
    if len(set(req_ids)) != len(req_ids):
        raise PlanError("Policy 'required_check_ids' contains duplicate check IDs.")

    approved_digest = data.get("approved_plan_digest")
    if approved_digest is not None and (
        not isinstance(approved_digest, str)
        or len(approved_digest) != 64
        or not all(ch in "0123456789abcdefABCDEF" for ch in approved_digest)
    ):
        raise PlanError("Policy 'approved_plan_digest' must be a 64-character SHA-256 hex string.")

    return ReleasePolicy(
        name=name.strip(),
        schema_version=schema_version,
        require_all_required_pass=data.get("require_all_required_pass", True),
        require_no_skipped_required=data.get("require_no_skipped_required", True),
        require_no_interrupted_required=data.get("require_no_interrupted_required", True),
        require_no_regressions=data.get("require_no_regressions", False),
        require_baseline=data.get("require_baseline", False),
        require_comparable_required=data.get("require_comparable_required", False),
        required_check_ids=tuple(req_ids),
        approved_plan_digest=approved_digest,
    )


def evaluate_gate(
    candidate: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
    policy: ReleasePolicy | None = None,
) -> dict[str, Any]:
    """Evaluate a candidate artifact against a declarative release policy."""
    active_policy = policy or ReleasePolicy()
    verify_artifact(candidate)

    conditions: list[dict[str, Any]] = []
    checks = candidate.get("checks", [])
    by_id = {str(c.get("id")): c for c in checks}
    required_checks = [c for c in checks if c.get("required", True)]

    def _add(name: str, outcome: str, detail: str) -> None:
        conditions.append({"condition": name, "outcome": outcome, "detail": detail})

    # 1. Artifact integrity (already verified above)
    _add("artifact_integrity", GATE_PASS, "Candidate artifact structure and SHA-256 digest validated.")

    # 2. All required checks pass
    if active_policy.require_all_required_pass:
        if not required_checks:
            _add("all_required_pass", GATE_INCONCLUSIVE, "No required checks present in candidate artifact.")
        elif candidate.get("verdict") == VERDICT_PASSED and all(
            c.get("status") == STATUS_PASS for c in required_checks
        ):
            _add("all_required_pass", GATE_PASS, f"All {len(required_checks)} required checks passed.")
        else:
            _add("all_required_pass", GATE_FAIL, f"Candidate verdict is {candidate.get('verdict')!r}.")

    # 3. No skipped required checks
    if active_policy.require_no_skipped_required:
        skipped = [c["id"] for c in required_checks if c.get("status") == STATUS_SKIPPED]
        if skipped:
            _add("no_skipped_required", GATE_INCONCLUSIVE, f"Skipped required checks: {', '.join(skipped)}.")
        else:
            _add("no_skipped_required", GATE_PASS, "No required checks were skipped.")

    # 4. No interrupted required checks
    if active_policy.require_no_interrupted_required:
        interrupted = [c["id"] for c in required_checks if c.get("status") == STATUS_INTERRUPTED]
        if interrupted:
            _add("no_interrupted_required", GATE_INCONCLUSIVE, f"Interrupted required checks: {', '.join(interrupted)}.")
        else:
            _add("no_interrupted_required", GATE_PASS, "No required checks were interrupted.")

    # 5. Required named check IDs exist and are required
    for cid in active_policy.required_check_ids:
        c = by_id.get(cid)
        if c is None:
            _add(f"required_check_present:{cid}", GATE_FAIL, f"Required check {cid!r} is missing.")
        elif not c.get("required", True):
            _add(f"required_check_present:{cid}", GATE_FAIL, f"Check {cid!r} is marked optional, not required.")
        else:
            _add(f"required_check_present:{cid}", GATE_PASS, f"Required check {cid!r} is present.")

    # 6. Approved plan digest
    if active_policy.approved_plan_digest is not None:
        actual = candidate.get("plan", {}).get("digest_sha256")
        if actual == active_policy.approved_plan_digest:
            _add("approved_plan_digest", GATE_PASS, "Candidate plan digest matches approved policy digest.")
        else:
            _add(
                "approved_plan_digest",
                GATE_FAIL,
                f"Plan digest mismatch: candidate={actual!r}, approved={active_policy.approved_plan_digest!r}.",
            )

    # 7. Baseline & comparison checks
    comparison: dict[str, Any] | None = None
    if baseline is not None:
        comparison = compare_artifacts(baseline, candidate)
        if active_policy.require_no_regressions:
            nf_req = comparison["summary"]["newly_failing_required"]
            if nf_req > 0:
                _add("no_regressions", GATE_FAIL, f"{nf_req} newly failing comparable required check(s).")
            else:
                _add("no_regressions", GATE_PASS, "No newly failing comparable required checks.")
        if active_policy.require_comparable_required:
            changed_req = [
                e["id"]
                for e in comparison["checks"]
                if e["required"] and e["classification"] == CMP_CHANGED_DEFINITION
            ]
            if changed_req:
                _add(
                    "comparable_required",
                    GATE_INCONCLUSIVE,
                    f"Required check definitions changed: {', '.join(changed_req)}.",
                )
            else:
                _add("comparable_required", GATE_PASS, "No required check definitions changed.")
    elif active_policy.require_baseline or active_policy.require_no_regressions or active_policy.require_comparable_required:
        _add("baseline_available", GATE_INCONCLUSIVE, "Policy requires a baseline, but none was provided.")

    outcomes = {c["outcome"] for c in conditions}
    if GATE_ERROR in outcomes:
        verdict = GATE_ERROR
    elif GATE_FAIL in outcomes:
        verdict = GATE_FAIL
    elif GATE_INCONCLUSIVE in outcomes:
        verdict = GATE_INCONCLUSIVE
    else:
        verdict = GATE_PASS

    record: dict[str, Any] = {
        "artifact_type": "proofrun.gate_record",
        "schema_version": GATE_SCHEMA_VERSION,
        "proofrun_version": __version__,
        "policy": {
            "name": active_policy.name,
            "schema_version": active_policy.schema_version,
            "digest_sha256": active_policy.digest_sha256(),
        },
        "candidate_run_id": candidate.get("run_id"),
        "candidate_artifact_digest": candidate.get("content_digest"),
        "baseline_run_id": baseline.get("run_id") if baseline else None,
        "baseline_artifact_digest": baseline.get("content_digest") if baseline else None,
        "verdict": verdict,
        "conditions": conditions,
        "comparison_digest": comparison.get("content_digest") if comparison else None,
        "limitations": [
            "A PASS gate verdict means declared policy conditions were satisfied by available evidence.",
            "It does not prove the software is bug-free, secure, or ready for every production environment.",
            "Unsigned gate records are not cryptographically authenticated attestations.",
        ],
    }
    record["content_digest"] = compute_content_digest(record)
    return record


def format_gate_report(record: dict[str, Any]) -> str:
    """Render a readable release-gate report."""
    lines = [
        f"Gate verdict: {record['verdict']}",
        f"  Policy:    {record['policy']['name']} (digest {record['policy']['digest_sha256'][:12]}...)",
        f"  Candidate: {record['candidate_run_id']}",
    ]
    if record.get("baseline_run_id"):
        lines.append(f"  Baseline:  {record['baseline_run_id']}")
    lines.append("Conditions:")
    for cond in record["conditions"]:
        lines.append(f"  [{cond['outcome']}] {cond['condition']}: {cond['detail']}")
    lines.append(f"Content digest (SHA-256): {record['content_digest']}")
    return "\n".join(lines)
