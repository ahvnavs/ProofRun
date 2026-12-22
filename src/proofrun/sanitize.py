"""Sanitization, best-effort secret redaction, and path/symlink security helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .errors import PathSecurityError

# Strip ANSI escape sequences, OSC sequences, bidi controls, and dangerous control chars.
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069\u200e\u200f]")
_WIN_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")

# Best-effort credential-shaped patterns.
# Redaction is explicitly documented as best-effort, never a guarantee.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|secret|token|password|passwd|pwd)\s*[:=]\s*[\"']?)[^\s\"',;]{6,}"), r"\1[REDACTED]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{20,})\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{20,})\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(AKIA[0-9A-Z]{16})\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----.*?-----END (?:[A-Z ]+ )?PRIVATE KEY-----", re.DOTALL), "[REDACTED_PRIVATE_KEY]"),
)


def strip_terminal_controls(text: str) -> str:
    """Remove ANSI escape codes, bidi override controls, bare CR, and control characters."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "")
    cleaned = _ANSI_RE.sub("", cleaned)
    return _CONTROL_RE.sub("", cleaned)


def redact_secrets(text: str) -> tuple[str, int]:
    """Apply best-effort secret redaction. Returns (redacted_text, replacement_count)."""
    total = 0
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result, count = pattern.subn(replacement, result)
        total += count
    return result, total


def sanitize_output(text: str, *, redact: bool = True) -> tuple[str, int]:
    """Sanitize process output for safe display and storage."""
    cleaned = strip_terminal_controls(text)
    if redact:
        return redact_secrets(cleaned)
    return cleaned, 0


def validate_relative_cwd(project_root: Path, rel_cwd: str) -> Path:
    """Validate that rel_cwd stays inside project_root without symlink escape."""
    if not isinstance(rel_cwd, str) or not rel_cwd.strip():
        raise PathSecurityError("Working directory must be a non-empty relative path.")
    if os.path.isabs(rel_cwd) or _WIN_ABS_RE.match(rel_cwd):
        raise PathSecurityError(f"Absolute working directory is not allowed: {rel_cwd!r}")
    if "\x00" in rel_cwd:
        raise PathSecurityError("Working directory contains a NUL byte.")

    root_resolved = project_root.resolve()
    candidate = root_resolved / rel_cwd

    # Check intermediate symlink components to avoid escaping via symlinks.
    parts = Path(rel_cwd).parts
    current = root_resolved
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise PathSecurityError(f"Path traversal in working directory is not allowed: {rel_cwd!r}")
        current = current / part
        if current.is_symlink():
            target = current.resolve()
            try:
                target.relative_to(root_resolved)
            except ValueError as exc:
                raise PathSecurityError(
                    f"Symlink escape detected in working directory {rel_cwd!r}."
                ) from exc

    resolved = candidate.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise PathSecurityError(
            f"Working directory {rel_cwd!r} escapes project root."
        ) from exc

    if not resolved.exists() or not resolved.is_dir():
        raise PathSecurityError(f"Working directory does not exist or is not a directory: {rel_cwd!r}")
    return resolved


def validate_safe_output_path(dest: Path, *, allow_overwrite: bool = False) -> Path:
    """Validate artifact destination path to prevent accidental overwrite or symlink attacks."""
    if "\x00" in str(dest):
        raise PathSecurityError("Output path contains a NUL byte.")
    if dest.is_symlink():
        raise PathSecurityError(f"Refusing to write through symlink: {dest}")
    if dest.exists() and dest.is_dir():
        raise PathSecurityError(f"Output path is a directory: {dest}")
    if dest.exists() and not allow_overwrite:
        raise PathSecurityError(f"Output file already exists (refusing to overwrite): {dest}")
    return dest
