# ProofRun

> **Don't just say it works. Show the evidence.**

ProofRun is a local-first Python developer tool that turns software verification claims into inspectable, reproducible execution evidence.

It helps developers independently verify work produced by AI coding assistants (or any contributor) through actual command execution, structured JSON artifacts, portable failure capsules, and explicitly authorized replay—without requiring an AI API, hosted service, or internet connection.

## The problem

AI coding assistants frequently report:

- "All tests passed."
- "The bug is fixed."
- "The application works and is ready to ship."

Those claims can be outdated, incomplete, or unsupported by actual execution. ProofRun replaces assurances with structured, digest-verified evidence of what actually ran and what happened.

## What ProofRun is (and is not)

ProofRun **is**:
- A declarative, versioned verification plan runner (`proofrun.toml`).
- A bounded subprocess execution engine with explicit argument arrays (`shell=False`).
- A producer of self-contained, canonical JSON verification artifacts with SHA-256 content digests.
- A portable failure-capsule exporter and explicitly authorized replay tool.

ProofRun **is not**:
- A replacement for comprehensive software testing or CI/CD.
- A mathematical proof of correctness.
- An operating-system sandbox.
- A cryptographically authenticated attestation (unsigned local artifacts prove content consistency only, not author authenticity).
- An AI model or hosted monitoring platform.

## Requirements

- Python 3.11 or newer
- Zero third-party runtime dependencies (standard library only)

## Installation

```bash
python3 -m pip install .
```

For editable development:

```bash
python3 -m pip install -e .
```

## Quick start

```bash
# Check local environment readiness
proofrun doctor

# Create a starter verification plan (proofrun.toml)
proofrun init

# Preview planned checks without executing anything
proofrun plan

# Execute all checks in the verification plan
proofrun check

# Execute a single ad-hoc command
proofrun run -- python3 -m unittest discover -s tests

# List saved verification runs for the current project
proofrun history

# Inspect a saved run by ID
proofrun show <RUN_ID>

# Validate structure and SHA-256 content digest of an artifact
proofrun verify <ARTIFACT_PATH>

# Export a portable failure capsule from a failed run
proofrun capsule <ARTIFACT_PATH> --output failure-capsule.json

# Preview a replay (does NOT execute anything)
proofrun replay failure-capsule.json

# Explicitly authorize and replay the recorded check
proofrun replay failure-capsule.json --authorize
```

## Known limitations

- **Unsigned local digests:** SHA-256 content digests confirm internal consistency only; they do not prove who created an artifact or that its claims are truthful.
- **Not a sandbox:** Running untrusted commands via `proofrun run`, `proofrun check`, or `proofrun replay --authorize` executes those commands directly on your system.
- **Best-effort secret redaction:** Common credential-shaped strings are redacted, but command arguments and output may still contain sensitive data. Review artifacts before sharing.
- **Partial environment capture:** Environment variables are intentionally excluded, so ProofRun does not guarantee full environment reproducibility.
- **Name collisions:** The name "ProofRun" is also used by an unrelated Go repository (`yebiguo/ProofRun`) and an unrelated PyPI uptime monitoring package (`proofrun`).

## License

MIT — see [LICENSE](LICENSE).
