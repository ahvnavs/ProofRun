"""Git-aware repository and minimal environment inspection."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .constants import IGNORED_DIRS, MAX_FINGERPRINT_FILE_BYTES, MAX_FINGERPRINT_FILES
from .models import EnvironmentInfo, RepositoryState


def _run_git(project_root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    if shutil.which("git") is None:
        return None
    try:
        return subprocess.run(
            ["git", *args],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def compute_repository_fingerprint(project_root: Path) -> tuple[str, int, int, tuple[str, ...]]:
    """Compute a bounded SHA-256 fingerprint over eligible files in project_root.

    Returns (hex_digest, file_count, omitted_count, omission_reasons).
    """
    hasher = hashlib.sha256()
    file_count = 0
    omitted_count = 0
    reasons: set[str] = set()
    root_resolved = project_root.resolve()

    collected: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        # Prune ignored directories in place.
        pruned = []
        for d in sorted(dirnames):
            if d in IGNORED_DIRS:
                reasons.add(f"ignored_dir:{d}")
                continue
            full_d = Path(dirpath) / d
            if full_d.is_symlink():
                omitted_count += 1
                reasons.add("symlink_directory")
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fname in sorted(filenames):
            full_p = Path(dirpath) / fname
            if full_p.is_symlink():
                omitted_count += 1
                reasons.add("symlink_file")
                continue
            collected.append(full_p)

    collected.sort(key=lambda p: p.relative_to(root_resolved).as_posix())

    for path in collected:
        if file_count >= MAX_FINGERPRINT_FILES:
            omitted_count += len(collected) - file_count
            reasons.add(f"max_files_limit:{MAX_FINGERPRINT_FILES}")
            break
        try:
            size = path.stat().st_size
        except OSError:
            omitted_count += 1
            reasons.add("unreadable_file")
            continue
        if size > MAX_FINGERPRINT_FILE_BYTES:
            omitted_count += 1
            reasons.add(f"max_file_bytes:{MAX_FINGERPRINT_FILE_BYTES}")
            continue
        try:
            data = path.read_bytes()
        except OSError:
            omitted_count += 1
            reasons.add("unreadable_file")
            continue
        rel = path.relative_to(root_resolved).as_posix()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(hashlib.sha256(data).digest())
        hasher.update(b"\n")
        file_count += 1

    return hasher.hexdigest(), file_count, omitted_count, tuple(sorted(reasons))


def inspect_repository(project_root: Path) -> RepositoryState:
    """Capture repository metadata and bounded content fingerprint."""
    project_name = project_root.resolve().name
    fp_hex, fp_count, fp_omitted, fp_reasons = compute_repository_fingerprint(project_root)

    rev_proc = _run_git(project_root, "rev-parse", "HEAD")
    is_git = rev_proc is not None and rev_proc.returncode == 0
    git_revision: str | None = rev_proc.stdout.strip() if is_git else None
    git_branch: str | None = None
    detached_head = False
    dirty: bool | None = None
    changed_count = 0
    untracked_count = 0

    if is_git:
        branch_proc = _run_git(project_root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if branch_proc is not None and branch_proc.returncode == 0:
            git_branch = branch_proc.stdout.strip() or None
        else:
            detached_head = True
        status_proc = _run_git(project_root, "status", "--porcelain=v1")
        if status_proc is not None and status_proc.returncode == 0:
            lines = [ln for ln in status_proc.stdout.splitlines() if ln]
            dirty = len(lines) > 0
            for ln in lines:
                if ln.startswith("?? "):
                    untracked_count += 1
                else:
                    changed_count += 1

    return RepositoryState(
        project_name=project_name,
        is_git_repo=is_git,
        git_revision=git_revision,
        git_branch=git_branch,
        detached_head=detached_head,
        dirty=dirty,
        changed_paths_count=changed_count,
        untracked_paths_count=untracked_count,
        fingerprint_sha256=fp_hex,
        fingerprint_scope=(
            f"Regular non-symlink files <= {MAX_FINGERPRINT_FILE_BYTES} bytes, "
            f"up to {MAX_FINGERPRINT_FILES} files, excluding standard VCS/cache/venv dirs."
        ),
        fingerprint_file_count=fp_count,
        fingerprint_omitted_count=fp_omitted,
        fingerprint_omission_reasons=fp_reasons,
    )


def _probe_tool_version(cmd: list[str]) -> str | None:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0, check=False)
        if proc.returncode == 0:
            first = (proc.stdout or proc.stderr).strip().splitlines()
            return first[0][:120] if first else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def inspect_environment() -> EnvironmentInfo:
    """Capture minimal non-secret environment info (no environment variable dump)."""
    tools: dict[str, str] = {}
    git_v = _probe_tool_version(["git", "--version"])
    if git_v:
        tools["git"] = git_v
    tools["python"] = sys.version.split()[0]

    return EnvironmentInfo(
        proofrun_version=__version__,
        python_version=sys.version.split()[0],
        platform_system=platform.system(),
        platform_release=platform.release(),
        architecture=platform.machine(),
        tool_versions=tools,
    )
