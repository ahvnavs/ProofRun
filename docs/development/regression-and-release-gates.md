# Milestone Report — Regression Intelligence, Baseline Comparison, and Release Gates

**Date:** 2026-12-22  
**Repository:** `https://github.com/ahvnavs/ProofRun`  
**Distribution identity:** `proofrun-cli` (CLI command: `proofrun`)  
**Status:** Ready for independent review

## Implemented Functionality

1. **Named Baseline Management (`src/proofrun/baseline.py`):**
   - `proofrun baseline set <NAME> <RUN_ID_OR_PATH> [--replace] [--json]`
   - `proofrun baseline list [--json]`
   - `proofrun baseline show <NAME> [--json]`
   - Stores immutable, digest-verified references per project; rejects silent overwrites unless `--replace` is given.
2. **Deterministic Comparison Engine (`src/proofrun/compare.py`):**
   - `proofrun compare <ORIGINAL> <CANDIDATE> [--baseline NAME] [--output PATH] [--json]`
   - Computes deterministic check-definition SHA-256 IDs (`id`, `command`, `cwd`, `required`, `expected_exit_codes`).
   - Classifies changes (`NEWLY_PASSING`, `NEWLY_FAILING`, `UNCHANGED_PASSING`, `UNCHANGED_FAILING`, `ADDED`, `REMOVED`, `CHANGED_DEFINITION`, `TIMEOUT_CHANGE`, `EXECUTION_ERROR`, `INTERRUPTED`, `SKIPPED`, `INCONCLUSIVE`).
   - Reports comparability (`COMPARABLE`, `PARTIALLY_COMPARABLE`, `MATERIAL_LIMITATIONS`, `INSUFFICIENT_EVIDENCE`), environment differences, exact vs normalized output match, truncation/redaction disclosures, and observational duration deltas.
3. **Declarative Release Policies & Gate Engine (`src/proofrun/gate.py`):**
   - `proofrun gate <CANDIDATE> [--baseline NAME] [--policy PATH] [--output PATH] [--json]`
   - Strict TOML v1.0 policy parser rejecting unknown fields and invalid types.
   - Honest gate verdicts (`PASS`, `FAIL`, `INCONCLUSIVE`, `ERROR`) mapped to CI-friendly exit codes (`0`, `1`, `2`, `3`).
   - Emits versioned `proofrun.gate_record` JSON artifacts with SHA-256 content digests.

## Foundation CI Status

- Run `51155249784` on `84f2a1d`:
  - `ubuntu-latest` Python 3.11–3.14: all 4 PASSED
  - `windows-latest` Python 3.11–3.14: all 4 PASSED
  - `macos-latest` Python 3.11–3.14: queued on GitHub Actions runners at time of report

## Limitations

- Unsigned local artifacts, comparisons, and gate records confirm content consistency only, not author authenticity.
- A `PASS` gate verdict confirms declared policy conditions were satisfied by available evidence; it does not prove total correctness or production readiness.
- Duration deltas are observational only and are not performance regression verdicts.
