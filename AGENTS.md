# AGENTS.md

Guidelines for coding agents working in the ProofRun repository:

- Keep ProofRun **zero-dependency** at runtime (Python 3.11+ standard library only).
- Never use `shell=True` for executing user or plan commands. Always use explicit argument arrays.
- Never auto-execute commands during `plan`, `show`, `verify`, `capsule`, or unauthorized `replay`.
- Always preserve honest verdicts: skipped or interrupted required checks must result in `INCOMPLETE`, never `PASSED`.
- Never claim that unsigned local SHA-256 digests are cryptographic attestations of author identity.
- Run `python3 -m unittest discover -s tests -v` before concluding changes.
