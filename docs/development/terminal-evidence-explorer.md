# Milestone Report — Terminal Evidence Explorer (`proofrun ui`)

**Date:** 2026-12-22  
**Repository:** `https://github.com/ahvnavs/ProofRun`  
**Status:** Ready for independent review

## Implemented Functionality

Added a **zero-dependency** read-only interactive terminal evidence explorer in [src/proofrun/ui.py](file:///home/ahvnav/workspace/ProofRun/src/proofrun/ui.py), wired as `proofrun ui` in [src/proofrun/cli.py](file:///home/ahvnav/workspace/ProofRun/src/proofrun/cli.py).

### Views & Shortcuts
- `o` — **Overview**: project name, latest run, verdict, required/optional counts, corrupted artifact notice, registered baselines.
- `h` — **History**: searchable/filterable list of recorded runs; explicitly discloses corrupted/unreadable artifacts.
- `r` — **Run Inspector**: checks, required/optional tags, status, exit codes, durations, notices, digest.
- `f` — **Failure Inspector**: sanitized stdout/stderr, command, cwd, exit status, truncation/redaction notes, replay hint.
- `b` — **Baselines**: registered baselines and metadata.
- `c` — **Compare**: compares latest run against first registered baseline via `compare_artifacts()`.
- `g` — **Gate**: evaluates default release gate on latest run via `evaluate_gate()`.
- `t` — **Theme cycle**: `dark`, `light`, `mono` (honors `NO_COLOR`).
- `?` — **Help**, `q` — **Quit**.

### Non-Interactive & Security Guarantees
- Supports `--snapshot`, `--theme`, and `--view` for non-interactive/piped use.
- Every untrusted artifact field and captured output passes through `strip_terminal_controls()` before rendering (ANSI, OSC, bidi overrides, bare CR removed).
- Strictly read-only: never executes recorded commands while browsing or inspecting.

## Tests Added
- [tests/test_ui.py](file:///home/ahvnav/workspace/ProofRun/tests/test_ui.py): empty state, corrupted artifact disclosure, ANSI/bidi sanitization in failure inspector, `NO_COLOR` enforcement, and `proofrun ui --snapshot` CLI test.

## Remaining Limitations
- Full-screen curses/alternate-screen rendering and screenshot capture are not included in this zero-dependency slice; `proofrun ui` uses a clean line-oriented interactive console and `--snapshot` mode.
