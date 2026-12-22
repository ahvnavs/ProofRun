"""Project-scoped private local storage with atomic artifact publication."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .artifact import load_artifact_file
from .constants import MAX_HISTORY_DISPLAY
from .errors import StorageError
from .sanitize import validate_safe_output_path


def get_storage_root() -> Path:
    """Return private user-local storage root (overridable via PROOFRUN_HOME)."""
    override = os.environ.get("PROOFRUN_HOME")
    if override:
        base = Path(override)
    elif os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        base = Path(local_app) / "proofrun" if local_app else Path.home() / ".proofrun"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) / "proofrun" if xdg else Path.home() / ".local" / "share" / "proofrun"
    return base


def get_project_storage_dir(project_root: Path) -> Path:
    """Return isolated storage directory for a specific project root."""
    resolved = str(project_root.resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]
    return get_storage_root() / "projects" / digest / "runs"


def _harden_permissions(path: Path, is_dir: bool) -> None:
    if os.name == "posix":
        try:
            os.chmod(path, 0o700 if is_dir else 0o600)
        except OSError:
            pass


def write_json_atomic(dest: Path, payload: dict[str, Any], *, allow_overwrite: bool = False) -> Path:
    """Atomically write JSON to dest with private permissions and no accidental overwrite."""
    validate_safe_output_path(dest, allow_overwrite=allow_overwrite)
    dest.parent.mkdir(parents=True, exist_ok=True)
    _harden_permissions(dest.parent, is_dir=True)

    data = json.dumps(payload, indent=2, sort_keys=False, ensure_ascii=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".proofrun-", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _harden_permissions(tmp_path, is_dir=False)
        if not allow_overwrite and dest.exists():
            raise StorageError(f"Destination already exists: {dest}")
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest


def save_run_artifact(project_root: Path, artifact: dict[str, Any]) -> Path:
    """Save an immutable run artifact inside project-scoped local storage."""
    run_id = artifact.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise StorageError("Artifact missing valid run_id.")
    runs_dir = get_project_storage_dir(project_root)
    runs_dir.mkdir(parents=True, exist_ok=True)
    _harden_permissions(runs_dir, is_dir=True)
    dest = runs_dir / f"{run_id}.json"
    return write_json_atomic(dest, artifact, allow_overwrite=False)


def list_runs(project_root: Path, limit: int = MAX_HISTORY_DISPLAY) -> list[dict[str, Any]]:
    """List saved verification runs for the given project, newest first."""
    runs_dir = get_project_storage_dir(project_root)
    if not runs_dir.exists():
        return []
    files = sorted(runs_dir.glob("*.json"), reverse=True)[:limit]
    summaries: list[dict[str, Any]] = []
    for path in files:
        try:
            data = load_artifact_file(path)
        except Exception:
            continue
        summaries.append(
            {
                "run_id": data.get("run_id", path.stem),
                "started_at": data.get("started_at", ""),
                "plan_name": data.get("plan", {}).get("name", ""),
                "verdict": data.get("verdict", ""),
                "passed": data.get("summary", {}).get("passed", 0),
                "failed": data.get("summary", {}).get("failed", 0),
                "path": str(path),
            }
        )
    return summaries


def load_run_by_id(project_root: Path, run_id: str) -> dict[str, Any]:
    """Load a specific saved run artifact by run_id (rejecting path traversal)."""
    if "/" in run_id or "\\" in run_id or ".." in run_id:
        raise StorageError(f"Invalid run_id: {run_id!r}")
    runs_dir = get_project_storage_dir(project_root)
    path = runs_dir / f"{run_id}.json"
    if not path.exists():
        raise StorageError(f"Run not found: {run_id}")
    return load_artifact_file(path)
