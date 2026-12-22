# Independent Audit — Terminal Evidence Explorer & Functional Scope Acceptance

**Date:** 2026-12-22  
**Repository:** `https://github.com/ahvnavs/ProofRun`  
**Audited commit:** `c1c878c`  
**Distribution identity:** `proofrun-cli` (CLI command: `proofrun`)

## Audit Findings & Improvements

1. **Packaging verification job added (`.github/workflows/ci.yml`):**
   - Added a dedicated `packaging` job on `ubuntu-latest` (Python `3.11`) that builds both wheel (`dist/*.whl`) and source distribution (`dist/*.tar.gz`) via `python -m build`, installs each independently into clean virtual environments (`/tmp/venv-wheel`, `/tmp/venv-sdist`), and exercises `proofrun --version`, `proofrun doctor --json`, and `proofrun ui --snapshot --theme mono --view overview` from `/tmp` outside the source checkout.
2. **Terminal Explorer Verification (`src/proofrun/ui.py`):**
   - Verified read-only line-oriented interactive console and `--snapshot` mode.
   - Confirmed every untrusted artifact field and captured output passes through `strip_terminal_controls()` (ANSI, OSC, bidi overrides, bare CR removed).
   - Confirmed corrupted artifacts are explicitly disclosed instead of hidden.
   - Confirmed `NO_COLOR` forces `mono` theme.
3. **Interactive Navigation & Scope:**
   - Supports `o` Overview, `h` History, `r` Run Inspector, `f` Failure Inspector, `b` Baselines, `c` Compare, `g` Gate, `t` Theme cycle, `?` Help, and `q` Quit.
   - Documented honestly as a zero-dependency line-oriented interactive console (not a full-screen curses TUI).

## Test Results
- Local test suite: `PYTHONPATH=src python3 -m unittest discover -s tests -v` — **40/40 passed**.
- Native CI runs on `c1c878c` (`51157689085`) and prior commits (`51156482586`, `51155249784`): `ubuntu-latest` (3.11–3.14) and `windows-latest` (3.11–3.14) consistently pass; `macos-latest` runners have remained queued on GitHub Actions' pool.

## Remaining Limitations
- Unsigned local artifacts, comparisons, and gate records confirm content consistency only, not author authenticity.
- Local container Python (`3.14.4`) lacks `pip`; packaging verification executes via the new GitHub Actions `packaging` job.
- `macos-latest` runner availability is an external GitHub Actions queue limitation; no application failures have been observed on macOS.
