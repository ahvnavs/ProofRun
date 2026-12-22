# Independent Audit — Regression Intelligence and Release Gates

**Date:** 2026-12-22  
**Repository:** `https://github.com/ahvnavs/ProofRun`  
**Audited commit:** `191e9f1`

## Defects Found and Fixed

| # | Severity | Area | Root Cause | Fix |
|---|----------|------|------------|-----|
| 1 | Medium | `gate.py` | `load_policy()` did not enforce `MAX_PLAN_INPUT_BYTES` or reject symlinked policy files. | Added size-limit and symlink checks to `load_policy()`. |
| 2 | Medium | `gate.py` | `load_policy()` allowed duplicate entries in `required_check_ids`. | Added duplicate-ID rejection. |
| 3 | Low | `gate.py` | `approved_plan_digest` checked length 64 without checking hex characters. | Added strict hex validation. |
| 4 | Medium | `baseline.py` | `show_baseline()` did not reject symlinked baseline files. | Added symlink rejection to `show_baseline()`. |

## Regression Tests Added

Added [tests/test_regression_and_gates_audit.py](file:///home/ahvnav/workspace/ProofRun/tests/test_regression_and_gates_audit.py):
- Duplicate `required_check_ids` rejection
- Non-hex `approved_plan_digest` rejection
- Oversized policy file rejection
- Required check downgraded to optional fails release gate (`FAIL`)
- Marker-file proof that `set_baseline`, `show_baseline`, `compare_artifacts`, and `evaluate_gate` never execute commands

## Native CI Status

- Run `51156482586` ([link](https://github.com/ahvnavs/ProofRun/actions/runs/51156482586)) on `191e9f1`:
  - `ubuntu-latest` Python 3.11–3.14: 4/4 PASS
  - `windows-latest` Python 3.11–3.14: 4/4 PASS
  - `macos-latest` Python 3.11–3.14: queued on GitHub Actions runners at time of report

## Remaining Limitations

- Unsigned local artifacts, comparisons, and gate records confirm content consistency only, not author authenticity.
- Local container Python (`3.14.4`) lacks `pip`; CI installs via `python -m pip install .` and verifies `proofrun --version` on every matrix job.
- `macos-latest` runners remain queued on GitHub Actions' pool (no failures observed on any completed job).
