# ProofRun Case Study

AI coding assistants frequently claim that tests passed or bugs are fixed without providing reproducible execution evidence. ProofRun replaces assurances with local, zero-dependency, digest-verified records of what actually ran.

## Key Engineering Decisions
- **Zero runtime dependencies:** Python 3.11+ standard library only (`argparse`, `subprocess`, `tomllib`, `hashlib`, `json`, `threading`).
- **Explicit execution (`shell=False`):** Verification plans use argument arrays with bounded stdout/stderr readers, monotonic timing, and POSIX process-group timeout cleanup.
- **Honest verdicts:** Skipped or interrupted required checks yield `INCOMPLETE`, never `PASSED`. Artifact verification recalculates verdicts from check results so forged `PASSED` claims are rejected even with a recomputed digest.
- **Explicit replay authorization:** Imported artifacts and failure capsules never execute automatically; `proofrun replay --authorize` is required.
- **Release gates & regression intelligence:** Named baselines, deterministic check-definition SHA-256 IDs, and strict TOML release policies ensure changed or removed checks cannot silently pass.

## Honest Limitations
ProofRun does not authenticate authorship (unsigned local SHA-256 digests confirm content consistency only), is not an OS sandbox, excludes environment variables from capture, and provides best-effort secret redaction only.
