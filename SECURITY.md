# Security Policy

## Threat model summary

ProofRun treats verification plans, repository contents, process output, and imported artifacts as untrusted input. It defends against:

- Implicit shell interpretation (`shell=False` always).
- Path traversal and symlink escapes for working directories and output paths.
- Unbounded process output (streaming bounded readers).
- Terminal escape-sequence injection (ANSI/control stripping).
- Accidental artifact overwrites and unsafe permissions (`0o700` dirs, `0o600` files on POSIX).
- Modified or malformed artifacts (strict schema validation + canonical SHA-256 digest check).
- Unauthorized replay execution (`--authorize` required).

## Explicitly out of scope

ProofRun is **not** an OS sandbox. Executing an untrusted project's verification command runs that command with the caller's OS privileges. Secret redaction is best-effort only.

## Reporting vulnerabilities

Please report security issues privately through GitHub Security Advisories for `https://github.com/ahvnavs/ProofRun`.
