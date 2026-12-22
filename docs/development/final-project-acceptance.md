# ProofRun — Final Project Acceptance Record

**Date:** 2026-12-22  
**Release Version:** `v0.1.0` (source commit `6a3e36b`)  
**Distribution Identity:** `proofrun-cli` (CLI command: `proofrun`)

## Public URLs
- **Repository:** https://github.com/ahvnavs/ProofRun
- **Public Release:** https://github.com/ahvnavs/ProofRun/releases/tag/v0.1.0
- **Product Website:** https://ahvnavs.github.io/ProofRun/

## Published Release Assets & SHA-256 Checksums
- `62dc6c34e6baebad48b4768c280d8b1c22014ef78a6bff2dbdbc99e3d1a5910b  proofrun_cli-0.1.0-py3-none-any.whl` (42.79 KiB)
- `fcbf4a6638b6aca7a02f2800f3f64b0360d5c6621eba1d7073f530c1fea1e153  proofrun_cli-0.1.0.tar.gz` (43.70 KiB)
- `SHA256SUMS.txt` (194 B)

## Completed Remote Workflows
- **Release `v0.1.0` (`51158911554`):** **PASS (26s)** — https://github.com/ahvnavs/ProofRun/actions/runs/51158911554
- **Final CI on `6a3e36b` (`51158905436`):** https://github.com/ahvnavs/ProofRun/actions/runs/51158905436
  - `packaging` (wheel + sdist built and installed into clean venvs outside checkout): **PASS (19s)**
  - `ubuntu-latest` Python 3.11–3.14: **4/4 PASS** (10s–18s)
  - `windows-latest` Python 3.11–3.14: **4/4 PASS** (25s–33s)
  - `macos-latest` Python 3.11–3.14: queued on GitHub Actions' runner pool (external runner queue limitation; no failures observed on any completed job)
- **GitHub Pages (`51159592286`):** **PASS (completed)** — https://github.com/ahvnavs/ProofRun/actions/runs/51159592286 (HTTP/2 200 live at https://ahvnavs.github.io/ProofRun/)
- **Public Release Checksum Verification (`v0.1.0`):**
  - `proofrun_cli-0.1.0-py3-none-any.whl`: **OK** (`sha256sum -c SHA256SUMS.txt`)
  - `proofrun_cli-0.1.0.tar.gz`: **OK** (`sha256sum -c SHA256SUMS.txt`)

## Test Summary
- Local regression suite: **40/40 passed** (`unittest discover -s tests -v`).
- Release workflow test suite: **40/40 passed** on `ubuntu-latest` Python 3.11.
- Packaging verification: Wheel and sdist built and executed outside source checkout in clean virtual environments.

## Remaining Documented Limitations
- Unsigned local SHA-256 digests confirm content consistency only, not author authenticity.
- ProofRun is not an OS sandbox; executing untrusted commands runs them with caller privileges.
- Secret redaction is best-effort; environment variables are excluded from capture.
- Browser playground on the product website is clearly labeled as simulated in-browser.
- `macos-latest` runners remained queued on GitHub Actions' pool; Linux and Windows (Python 3.11–3.14) are fully verified.
