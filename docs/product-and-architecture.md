# Product Definition, Architecture, and Competitive Landscape

## Competitive Landscape & Naming Check

ProofRun does not claim that command execution, test reporting, or content hashing are new inventions. Prior art includes:

- **Task runners** (`just`, `make`, `task`): convenient command aliases, but they do not emit immutable verification artifacts or replay capsules.
- **Pre-commit** (`pre-commit`): automates hooks before commit, but does not produce portable verification evidence or failure replay capsules.
- **Build/supply-chain attestations** (`in-toto`, SLSA): strong signed provenance for CI/CD supply chains, heavier than a local developer verification workflow.
- **Existing name collisions**:
  - `yebiguo/ProofRun` on GitHub: a Go tool for HMAC-signed local verification receipts bound to Git HEAD + uncommitted diff.
  - `proofrun` on PyPI: an unrelated synthetic API/uptime monitoring package.

**Differentiation:** ProofRun (this project) is a zero-dependency Python 3.11+ CLI integrating declarative verification plans, honest verdict semantics, bounded evidence capture, portable failure capsules, and explicitly authorized replay with structured outcome comparison into a single local-first workflow.

## Architecture

- `constants.py` — schema versions, bounds, exit codes, and status enums.
- `models.py` — typed dataclasses for plans, checks, results, repository state, environment, and replay comparisons.
- `sanitize.py` — ANSI/control stripping, best-effort secret redaction, path traversal and symlink validation.
- `plan.py` — TOML v1.0 plan parser, strict validator, preview renderer, and SHA-256 plan digest.
- `repo.py` — Git-aware state inspection and bounded file-scope SHA-256 fingerprinting with disclosed omissions.
- `executor.py` — `shell=False` subprocess runner with threaded bounded draining and POSIX process-group cleanup.
- `artifact.py` — canonical JSON serialization, SHA-256 content digest, honest verdict calculation, verification, and failure capsule builder.
- `storage.py` — isolated per-project user-local storage with atomic writes and POSIX permission hardening.
- `replay.py` — untrusted-artifact preview and `--authorize`-gated replay with explicit comparison criteria.
- `cli.py` — `argparse` CLI interface with text and `--json` output modes.

## Roadmap

- Milestone 001 (complete): Vertical slice foundation, CLI, artifacts, failure capsules, replay, tests, CI, docs.
- Future (not yet implemented): optional cryptographic signing, richer diff/report formats, CI integrations.
