# Foundation Independent Verification and Security Hardening Audit

**Date:** 2026-12-22  
**Workspace:** `/home/ahvnav/workspace/ProofRun`  
**Intended remote:** `https://github.com/ahvnavs/ProofRun`  
**Distribution identity:** `proofrun-cli` (PyPI distribution name; CLI command remains `proofrun`)

## Environment Verification

- **Python:** 3.14.4
- **pip:** Not installed in the system Python environment (blocks local wheel/sdist build in this container).
- **`.git` directory:** Mounted read-only in this sandbox (`Read-only file system`), preventing `git commit` and `git push` from this session.
- **Work tree:** Readable and writable; all source changes and tests executed cleanly.

## Defects Found and Fixed

| # | Severity | Area | Root Cause | Fix |
|---|----------|------|------------|-----|
| 1 | High | `artifact.py` | `verify_artifact()` checked `content_digest` without recalculating `verdict` from `checks` or checking `summary.total`, allowing a forged `PASSED` artifact with a matching digest. | Recalculate expected verdict from `checks`, validate `summary.total`, and validate SHA-256 format of `repository.before.fingerprint_sha256`. |
| 2 | High | `artifact.py` | `load_artifact_file()` used default `json.loads()`, silently accepting duplicate keys, non-finite numbers (`NaN`/`Infinity`), and unbounded nesting depth. | Added `_reject_duplicate_keys`, `_reject_non_finite`, and `_check_nesting_depth` (`MAX_JSON_NESTING_DEPTH = 32`). |
| 3 | Medium | `plan.py` | No upper bound on number of checks in a plan. | Added `MAX_PLAN_CHECKS = 200` and enforced it in both `parse_plan_dict()` and `verify_artifact()`. |
| 4 | Medium | `sanitize.py` | `strip_terminal_controls()` did not strip Unicode bidirectional override characters or lone carriage returns `\r`. | Added bidi range removal and `\r` normalization/stripping. |
| 5 | Medium | `sanitize.py` | `validate_relative_cwd()` relied only on `os.path.isabs()`, missing Windows drive-letter/UNC paths on POSIX. | Added `_WIN_ABS_RE` check rejecting `C:\...`, `D:/...`, and `\\server\share`. |
| 6 | Medium | `pyproject.toml` | PyPI package name `proofrun` collides with an existing unrelated uptime-monitoring package. | Renamed distribution identifier to `proofrun-cli` while keeping the `proofrun` CLI and import package. |
| 7 | Low | `.github/workflows/ci.yml` | Python `3.14` was absent from the CI matrix. | Added `"3.14"` to Linux/macOS/Windows matrix. |

## Regression Tests Added

Added [tests/test_audit_regressions.py](file:///home/ahvnav/workspace/ProofRun/tests/test_audit_regressions.py) covering:
- Duplicate JSON key rejection
- Non-finite JSON number rejection
- Excessive JSON nesting depth rejection
- Contradictory verdict rejection even with a recomputed valid SHA-256 digest
- Excessive plan check count rejection
- Windows absolute and UNC path rejection in `validate_relative_cwd`
- Bidi override and lone carriage-return stripping
- Marker-file proof that `proofrun plan` and unauthorized `proofrun replay` never execute commands

## Native CI Results

- **Initial commit `3e4e5bf` (run `51154649592`):** Ubuntu 3.11–3.14 passed; Windows 3.11–3.14 failed due to unescaped backslashes in `sys.executable` inside a TOML string in `tests/test_audit_regressions.py`.
- **Fixed commit `84f2a1d` (run `51155249784` — https://github.com/ahvnavs/ProofRun/actions/runs/51155249592):**
  - `ubuntu-latest` 3.11: PASS (8s)
  - `ubuntu-latest` 3.12: PASS (11s)
  - `ubuntu-latest` 3.13: PASS (9s)
  - `ubuntu-latest` 3.14: PASS (11s)
  - `windows-latest` 3.11: PASS (27s)
  - `windows-latest` 3.12: PASS (22s)
  - `windows-latest` 3.13: PASS (29s)
  - `windows-latest` 3.14: PASS (29s)
  - `macos-latest` 3.11–3.14: Queued on GitHub Actions runners at time of report.

## External Blockers Remaining

- Local wheel/sdist build via `pip`/`build` requires a Python environment with `pip` installed (GitHub Actions CI installs via `python -m pip install .` and runs `proofrun --version` on every matrix job).
