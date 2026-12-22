"""TOML verification plan loading, validation, preview, and initialization."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path
from typing import Any

from .constants import (
    DEFAULT_MAX_OUTPUT_BYTES,
    DEFAULT_PLAN_FILENAME,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_MAX_OUTPUT_BYTES,
    MAX_PLAN_CHECKS,
    MAX_PLAN_INPUT_BYTES,
    MAX_TIMEOUT_SECONDS,
    MIN_MAX_OUTPUT_BYTES,
    MIN_TIMEOUT_SECONDS,
    PLAN_SCHEMA_VERSION,
    SUPPORTED_PLAN_SCHEMAS,
)
from .errors import PathSecurityError, PlanError
from .models import CheckSpec, VerificationPlan
from .sanitize import validate_relative_cwd

_CHECK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

STARTER_PLAN_TEMPLATE = """# ProofRun verification plan
# Docs: https://github.com/ahvnavs/ProofRun
schema_version = "1.0"
name = "{name}"
description = "Local verification plan for {name}."

[[checks]]
id = "python-version"
description = "Verify Python interpreter is available"
command = ["python3", "--version"]
cwd = "."
timeout_seconds = 10
required = true
expected_exit_codes = [0]
"""


def render_starter_plan(project_name: str) -> str:
    safe_name = project_name.replace('"', "").replace("\n", " ").strip() or "project"
    return STARTER_PLAN_TEMPLATE.format(name=safe_name)


def compute_plan_digest(plan: VerificationPlan) -> str:
    canonical = json.dumps(plan.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_plan(plan_path: Path, project_root: Path) -> VerificationPlan:
    """Load and strictly validate a TOML verification plan."""
    if not plan_path.exists() or not plan_path.is_file():
        raise PlanError(f"Plan file not found: {plan_path}")
    if plan_path.is_symlink():
        raise PlanError(f"Refusing to load plan through symlink: {plan_path}")

    size = plan_path.stat().st_size
    if size > MAX_PLAN_INPUT_BYTES:
        raise PlanError(f"Plan file exceeds maximum allowed size ({MAX_PLAN_INPUT_BYTES} bytes).")

    raw = plan_path.read_bytes()
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PlanError(f"Malformed TOML plan: {exc}") from exc

    return parse_plan_dict(data, project_root=project_root, source_path=str(plan_path.name))


def parse_plan_dict(
    data: dict[str, Any],
    *,
    project_root: Path,
    source_path: str = "",
) -> VerificationPlan:
    """Validate a parsed plan dictionary against schema v1.0."""
    if not isinstance(data, dict):
        raise PlanError("Plan root must be a table/object.")

    allowed_root = {"schema_version", "name", "description", "checks"}
    unknown_root = set(data.keys()) - allowed_root
    if unknown_root:
        raise PlanError(f"Unknown top-level plan fields: {', '.join(sorted(unknown_root))}")

    schema_version = data.get("schema_version")
    if schema_version not in SUPPORTED_PLAN_SCHEMAS:
        raise PlanError(
            f"Unsupported plan schema_version {schema_version!r}. "
            f"Supported: {', '.join(sorted(SUPPORTED_PLAN_SCHEMAS))}."
        )

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise PlanError("Plan 'name' must be a non-empty string.")

    description = data.get("description", "")
    if not isinstance(description, str):
        raise PlanError("Plan 'description' must be a string.")

    raw_checks = data.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise PlanError("Plan must define at least one check in [[checks]].")
    if len(raw_checks) > MAX_PLAN_CHECKS:
        raise PlanError(f"Plan exceeds maximum allowed check count ({MAX_PLAN_CHECKS}).")

    seen_ids: set[str] = set()
    checks: list[CheckSpec] = []
    allowed_check_keys = {
        "id",
        "description",
        "command",
        "cwd",
        "timeout_seconds",
        "required",
        "expected_exit_codes",
        "max_output_bytes",
        "skip",
        "skip_reason",
    }

    for idx, item in enumerate(raw_checks):
        if not isinstance(item, dict):
            raise PlanError(f"Check #{idx + 1} must be a table.")
        unknown = set(item.keys()) - allowed_check_keys
        if unknown:
            raise PlanError(f"Check #{idx + 1} has unknown fields: {', '.join(sorted(unknown))}")

        cid = item.get("id")
        if not isinstance(cid, str) or not _CHECK_ID_RE.match(cid):
            raise PlanError(
                f"Check #{idx + 1} has invalid id {cid!r}. "
                "Use 1-64 characters matching [A-Za-z0-9._-]."
            )
        if cid in seen_ids:
            raise PlanError(f"Duplicate check id: {cid!r}")
        seen_ids.add(cid)

        cdesc = item.get("description", "")
        if not isinstance(cdesc, str) or not cdesc.strip():
            raise PlanError(f"Check {cid!r} must have a non-empty description.")

        cmd = item.get("command")
        if (
            not isinstance(cmd, list)
            or not cmd
            or not all(isinstance(part, str) and part != "" and "\x00" not in part for part in cmd)
        ):
            raise PlanError(
                f"Check {cid!r} 'command' must be a non-empty list of non-empty strings (no shell string)."
            )

        cwd = item.get("cwd", ".")
        try:
            validate_relative_cwd(project_root, cwd)
        except PathSecurityError as exc:
            raise PlanError(f"Check {cid!r} has invalid cwd: {exc}") from exc

        timeout = item.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise PlanError(f"Check {cid!r} 'timeout_seconds' must be a number.")
        timeout_f = float(timeout)
        if timeout_f < MIN_TIMEOUT_SECONDS or timeout_f > MAX_TIMEOUT_SECONDS:
            raise PlanError(
                f"Check {cid!r} 'timeout_seconds' must be between "
                f"{MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS}."
            )

        required = item.get("required", True)
        if not isinstance(required, bool):
            raise PlanError(f"Check {cid!r} 'required' must be a boolean.")

        expected_raw = item.get("expected_exit_codes", [0])
        if (
            not isinstance(expected_raw, list)
            or not expected_raw
            or not all(isinstance(code, int) and not isinstance(code, bool) for code in expected_raw)
        ):
            raise PlanError(f"Check {cid!r} 'expected_exit_codes' must be a non-empty list of integers.")

        max_out = item.get("max_output_bytes", DEFAULT_MAX_OUTPUT_BYTES)
        if isinstance(max_out, bool) or not isinstance(max_out, int):
            raise PlanError(f"Check {cid!r} 'max_output_bytes' must be an integer.")
        if max_out < MIN_MAX_OUTPUT_BYTES or max_out > MAX_MAX_OUTPUT_BYTES:
            raise PlanError(
                f"Check {cid!r} 'max_output_bytes' must be between "
                f"{MIN_MAX_OUTPUT_BYTES} and {MAX_MAX_OUTPUT_BYTES}."
            )

        skip = item.get("skip", False)
        if not isinstance(skip, bool):
            raise PlanError(f"Check {cid!r} 'skip' must be a boolean.")
        skip_reason = item.get("skip_reason", "")
        if not isinstance(skip_reason, str):
            raise PlanError(f"Check {cid!r} 'skip_reason' must be a string.")

        checks.append(
            CheckSpec(
                id=cid,
                description=cdesc.strip(),
                command=tuple(cmd),
                cwd=cwd,
                timeout_seconds=timeout_f,
                required=required,
                expected_exit_codes=tuple(expected_raw),
                max_output_bytes=max_out,
                skip=skip,
                skip_reason=skip_reason.strip(),
            )
        )

    return VerificationPlan(
        name=name.strip(),
        schema_version=schema_version,
        checks=tuple(checks),
        description=description.strip(),
        source_path=source_path,
    )


def default_plan_path(project_root: Path) -> Path:
    return project_root / DEFAULT_PLAN_FILENAME


def format_plan_preview(plan: VerificationPlan) -> str:
    """Render a human-readable preview of checks without executing them."""
    lines = [
        f"Plan: {plan.name} (schema {plan.schema_version})",
    ]
    if plan.description:
        lines.append(f"Description: {plan.description}")
    lines.append(f"Plan digest (SHA-256): {compute_plan_digest(plan)}")
    lines.append(f"Checks ({len(plan.checks)}):")
    for check in plan.checks:
        req = "required" if check.required else "optional"
        skip_note = f" [SKIPPED: {check.skip_reason or 'configured skip'}]" if check.skip else ""
        cmd_str = " ".join(check.command)
        lines.append(
            f"  - {check.id} ({req}, cwd={check.cwd}, timeout={check.timeout_seconds}s, "
            f"expected={list(check.expected_exit_codes)}){skip_note}"
        )
        lines.append(f"      description: {check.description}")
        lines.append(f"      command:     {cmd_str}")
    lines.append("Note: Preview only. No commands were executed.")
    return "\n".join(lines)
