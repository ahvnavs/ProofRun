"""Project-scoped named baseline management for ProofRun."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .artifact import compute_content_digest, load_artifact_file, verify_artifact
from .errors import ArtifactError, StorageError
from .storage import get_project_storage_dir, load_run_by_id, write_json_atomic

BASELINE_SCHEMA_VERSION = "1.0"
_BASELINE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _baselines_dir(project_root: Path) -> Path:
    return get_project_storage_dir(project_root).parent / "baselines"


def _validate_baseline_name(name: str) -> str:
    if not isinstance(name, str) or not _BASELINE_NAME_RE.match(name):
        raise StorageError(
            f"Invalid baseline name {name!r}. Use 1-64 characters matching [A-Za-z0-9._-]."
        )
    return name


def resolve_artifact_ref(project_root: Path, ref: str) -> tuple[dict[str, Any], Path | None]:
    """Resolve either an existing file path or a stored RUN_ID into a verified artifact."""
    candidate_path = Path(ref)
    if candidate_path.exists() and candidate_path.is_file():
        data = load_artifact_file(candidate_path)
        verify_artifact(data)
        return data, candidate_path.resolve()
    data = load_run_by_id(project_root, ref)
    verify_artifact(data)
    stored = get_project_storage_dir(project_root) / f"{ref}.json"
    return data, stored.resolve() if stored.exists() else None


def set_baseline(
    project_root: Path,
    name: str,
    run_ref: str,
    *,
    replace: bool = False,
) -> dict[str, Any]:
    """Register a verified artifact as a named baseline for this project."""
    _validate_baseline_name(name)
    bdir = _baselines_dir(project_root)
    bpath = bdir / f"{name}.json"
    if bpath.exists() and not replace:
        raise StorageError(
            f"Baseline {name!r} already exists. Use --replace to update it explicitly."
        )

    artifact, resolved_path = resolve_artifact_ref(project_root, run_ref)
    if artifact.get("artifact_type") != "proofrun.verification_artifact":
        raise ArtifactError("Only a verification artifact can be registered as a baseline.")

    project_id = hashlib.sha256(str(project_root.resolve()).encode("utf-8")).hexdigest()[:16]
    record: dict[str, Any] = {
        "artifact_type": "proofrun.baseline",
        "schema_version": BASELINE_SCHEMA_VERSION,
        "proofrun_version": __version__,
        "name": name,
        "project_id": project_id,
        "run_id": artifact.get("run_id"),
        "artifact_digest": artifact.get("content_digest"),
        "artifact_path": str(resolved_path) if resolved_path else None,
        "plan_name": artifact.get("plan", {}).get("name", ""),
        "plan_digest_sha256": artifact.get("plan", {}).get("digest_sha256", ""),
        "verdict": artifact.get("verdict"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    record["content_digest"] = compute_content_digest(record)
    write_json_atomic(bpath, record, allow_overwrite=replace)
    return record


def show_baseline(project_root: Path, name: str) -> dict[str, Any]:
    """Load and validate a registered baseline record."""
    _validate_baseline_name(name)
    bpath = _baselines_dir(project_root) / f"{name}.json"
    if not bpath.exists():
        raise StorageError(f"Baseline not found: {name!r}")
    if bpath.is_symlink():
        raise StorageError(f"Refusing to load baseline through symlink: {name!r}")
    record = load_artifact_file(bpath)
    if record.get("artifact_type") != "proofrun.baseline":
        raise ArtifactError(f"Corrupted baseline record for {name!r}.")
    expected = compute_content_digest(record)
    if record.get("content_digest") != expected:
        raise ArtifactError(f"Baseline record digest mismatch for {name!r}.")
    return record


def list_baselines(project_root: Path) -> list[dict[str, Any]]:
    """List all valid registered baselines for this project."""
    bdir = _baselines_dir(project_root)
    if not bdir.exists():
        return []
    records: list[dict[str, Any]] = []
    for path in sorted(bdir.glob("*.json")):
        try:
            records.append(show_baseline(project_root, path.stem))
        except Exception:
            continue
    return records


def resolve_baseline_artifact(project_root: Path, name: str) -> dict[str, Any]:
    """Load and verify the artifact referenced by a named baseline."""
    record = show_baseline(project_root, name)
    run_id = record.get("run_id")
    artifact_path = record.get("artifact_path")
    artifact: dict[str, Any] | None = None

    if isinstance(artifact_path, str) and Path(artifact_path).exists():
        artifact = load_artifact_file(Path(artifact_path))
    elif isinstance(run_id, str) and run_id:
        artifact = load_run_by_id(project_root, run_id)

    if artifact is None:
        raise StorageError(
            f"Referenced artifact for baseline {name!r} (run_id={run_id!r}) is missing."
        )
    verify_artifact(artifact)
    if artifact.get("content_digest") != record.get("artifact_digest"):
        raise ArtifactError(
            f"Referenced artifact digest changed for baseline {name!r}."
        )
    return artifact
