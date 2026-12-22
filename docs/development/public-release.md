# ProofRun v0.1.0 Public Release Record

**Date:** 2026-12-22  
**Repository:** `https://github.com/ahvnavs/ProofRun`  
**Release:** `https://github.com/ahvnavs/ProofRun/releases/tag/v0.1.0`  
**Website:** `https://ahvnavs.github.io/ProofRun/`  
**Distribution identity:** `proofrun-cli` (CLI command: `proofrun`)

## Verification Summary
- Local test suite: **40/40 passed**.
- Native CI (`51158205775` on `4cfedc3`):
  - `packaging` (wheel + sdist built and installed into clean venvs outside checkout): **PASS (14s)**
  - `ubuntu-latest` Python 3.11–3.14: **4/4 PASS** (7s–15s)
  - `windows-latest` Python 3.11–3.14: **4/4 PASS** (31s–32s)
  - `macos-latest` Python 3.11–3.14: queued on GitHub Actions' runner pool (no failures observed on any completed job)
- Static product website deployed via GitHub Actions Pages workflow (`.github/workflows/pages.yml`).
- Public release artifacts built and published via `.github/workflows/release.yml` (`*.whl`, `*.tar.gz`, `SHA256SUMS.txt`).

## Remaining Limitations
- Unsigned local SHA-256 digests confirm internal consistency only, not author authenticity.
- ProofRun is not an OS sandbox; executing untrusted commands runs them with caller privileges.
- Secret redaction is best-effort; environment variables are excluded from capture.
- Browser playground actions are clearly labeled as simulated in-browser demonstrations.
