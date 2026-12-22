# Changelog

## 0.1.0 (2026-12-22)

- Initial local-first foundation and reproducible verification vertical slice.
- Versioned TOML verification plan format (`schema_version = "1.0"`) with strict validation and preview.
- Subprocess execution engine with `shell=False`, monotonic timing, bounded output capture, timeout process-group cleanup, terminal sanitization, and best-effort secret redaction.
- Honest verdict calculation (`PASSED`, `FAILED`, `INCOMPLETE`, `ERROR`).
- Canonical JSON verification artifacts with SHA-256 content digests and tamper detection.
- Portable failure capsule export and explicitly authorized replay with outcome comparison.
- Project-scoped private local storage with atomic writes.
- Complete CLI (`doctor`, `init`, `plan`, `run`, `check`, `history`, `show`, `verify`, `capsule`, `replay`).
