"""Typed exception hierarchy for ProofRun."""

from __future__ import annotations


class ProofRunError(Exception):
    """Base error for ProofRun."""


class PlanError(ProofRunError):
    """Raised when a verification plan is malformed, invalid, or unsafe."""


class PathSecurityError(ProofRunError):
    """Raised when a path escapes an authorized boundary or uses unsafe symlinks."""


class ArtifactError(ProofRunError):
    """Raised when an artifact cannot be parsed, validated, or verified."""


class StorageError(ProofRunError):
    """Raised when local storage operations fail."""


class ReplayError(ProofRunError):
    """Raised when replay cannot proceed safely or lacks authorization."""
