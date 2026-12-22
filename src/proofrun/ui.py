"""Zero-dependency interactive terminal evidence explorer for ProofRun."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from .artifact import load_artifact_file, verify_artifact
from .baseline import list_baselines, resolve_baseline_artifact
from .compare import compare_artifacts, format_comparison_report
from .constants import (
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
)
from .gate import evaluate_gate, format_gate_report
from .sanitize import strip_terminal_controls
from .storage import get_project_storage_dir, list_runs, load_run_by_id

THEMES = ("dark", "light", "mono")

_PALETTE: dict[str, dict[str, str]] = {
    "dark": {
        "reset": "\x1b[0m",
        "title": "\x1b[1;38;5;252m",
        "muted": "\x1b[38;5;244m",
        "pass": "\x1b[1;38;5;78m",
        "fail": "\x1b[1;38;5;203m",
        "warn": "\x1b[1;38;5;214m",
        "info": "\x1b[38;5;110m",
    },
    "light": {
        "reset": "\x1b[0m",
        "title": "\x1b[1;30m",
        "muted": "\x1b[90m",
        "pass": "\x1b[1;32m",
        "fail": "\x1b[1;31m",
        "warn": "\x1b[1;33m",
        "info": "\x1b[34m",
    },
    "mono": {
        "reset": "",
        "title": "",
        "muted": "",
        "pass": "",
        "fail": "",
        "warn": "",
        "info": "",
    },
}


def _safe(text: Any) -> str:
    """Sanitize untrusted artifact text before rendering to the terminal."""
    return strip_terminal_controls(str(text)) if text is not None else ""


def _resolve_theme(requested: str | None) -> str:
    if os.environ.get("NO_COLOR") is not None:
        return "mono"
    if requested in THEMES:
        return requested
    return "dark"


def _style(text: str, role: str, theme: str) -> str:
    colors = _PALETTE.get(theme, _PALETTE["mono"])
    code = colors.get(role, "")
    reset = colors.get("reset", "")
    return f"{code}{text}{reset}" if code else text


def _scan_runs_with_errors(project_root: Path, limit: int = 100) -> tuple[list[dict[str, Any]], list[str]]:
    """Return valid run summaries plus explicit filenames of corrupted artifacts."""
    runs_dir = get_project_storage_dir(project_root)
    if not runs_dir.exists():
        return [], []
    summaries = list_runs(project_root, limit=limit)
    valid_names = {Path(s["path"]).name for s in summaries if "path" in s}
    corrupted: list[str] = []
    for path in sorted(runs_dir.glob("*.json"), reverse=True)[:limit]:
        if path.name not in valid_names:
            corrupted.append(path.name)
    return summaries, corrupted


def render_overview(project_root: Path, *, theme: str = "dark") -> str:
    runs, corrupted = _scan_runs_with_errors(project_root)
    baselines = list_baselines(project_root)
    lines = [
        _style(f"ProofRun Evidence Explorer — {_safe(project_root.name)}", "title", theme),
        _style("Read-only view. No commands are executed while browsing.", "muted", theme),
        "",
    ]
    if not runs:
        lines.append("No verification runs recorded yet. Run 'proofrun check' or 'proofrun run -- CMD'.")
    else:
        latest = runs[0]
        verdict = _safe(latest.get("verdict"))
        v_role = "pass" if verdict == "PASSED" else ("fail" if verdict == "FAILED" else "warn")
        lines.append(f"Latest run:  {_safe(latest.get('run_id'))}")
        lines.append(f"Plan:        {_safe(latest.get('plan_name'))}")
        lines.append(f"Verdict:     {_style(verdict, v_role, theme)}")
        lines.append(f"Counts:      passed={latest.get('passed', 0)} failed={latest.get('failed', 0)}")
        lines.append(f"Total runs:  {len(runs)}")
    if corrupted:
        lines.append(_style(f"Corrupted/unreadable artifacts ({len(corrupted)}): {', '.join(_safe(x) for x in corrupted)}", "warn", theme))
    if baselines:
        names = ", ".join(_safe(b["name"]) for b in baselines)
        lines.append(f"Baselines:   {names}")
    else:
        lines.append("Baselines:   none registered")
    lines.append("")
    lines.append("Views: [o] Overview  [h] History  [r] Run  [f] Failure  [b] Baselines  [c] Compare  [g] Gate  [t] Theme  [?] Help  [q] Quit")
    return "\n".join(lines)


def render_history(project_root: Path, *, status_filter: str | None = None, query: str = "", theme: str = "dark") -> str:
    runs, corrupted = _scan_runs_with_errors(project_root)
    lines = [_style("Verification History", "title", theme), ""]
    filtered = runs
    if status_filter:
        sf = status_filter.upper()
        filtered = [r for r in filtered if str(r.get("verdict", "")).upper() == sf]
    if query:
        q = query.lower()
        filtered = [
            r for r in filtered
            if q in str(r.get("run_id", "")).lower() or q in str(r.get("plan_name", "")).lower()
        ]
    if not filtered:
        lines.append("No matching verification runs.")
    else:
        for r in filtered:
            verdict = _safe(r.get("verdict"))
            v_role = "pass" if verdict == "PASSED" else ("fail" if verdict == "FAILED" else "warn")
            lines.append(
                f"  {_safe(r['run_id'])}  {_style(f'{verdict:<10}', v_role, theme)}  "
                f"plan={_safe(r.get('plan_name'))}  pass={r.get('passed', 0)} fail={r.get('failed', 0)}"
            )
    if corrupted:
        lines.append("")
        lines.append(_style(f"Unreadable artifacts ({len(corrupted)}): {', '.join(_safe(x) for x in corrupted)}", "warn", theme))
    return "\n".join(lines)


def render_run_inspector(artifact: dict[str, Any], *, theme: str = "dark") -> str:
    verdict = _safe(artifact.get("verdict"))
    v_role = "pass" if verdict == "PASSED" else ("fail" if verdict == "FAILED" else "warn")
    lines = [
        _style(f"Run Inspector — {_safe(artifact.get('run_id'))}", "title", theme),
        f"Verdict: {_style(verdict, v_role, theme)}",
        f"Plan:    {_safe(artifact.get('plan', {}).get('name'))}",
        f"Digest:  {_safe(artifact.get('content_digest'))}",
        "Checks:",
    ]
    for c in artifact.get("checks", []):
        st = _safe(c.get("status"))
        s_role = "pass" if st == "PASS" else ("fail" if st in (STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR) else "warn")
        req = "req" if c.get("required", True) else "opt"
        lines.append(
            f"  [{_style(st, s_role, theme)}] {_safe(c.get('id'))} ({req}, "
            f"exit={c.get('exit_code')}, {float(c.get('duration_seconds', 0.0)):.3f}s)"
        )
        if c.get("error_message"):
            lines.append(f"      error: {_safe(c['error_message'])}")
    if artifact.get("notices"):
        lines.append("Notices:")
        for n in artifact["notices"]:
            lines.append(f"  - {_safe(n)}")
    return "\n".join(lines)


def render_failure_inspector(artifact: dict[str, Any], *, theme: str = "dark") -> str:
    failed = [
        c for c in artifact.get("checks", [])
        if c.get("status") in (STATUS_FAIL, STATUS_TIMEOUT, STATUS_ERROR, STATUS_INTERRUPTED, STATUS_SKIPPED)
    ]
    lines = [_style("Failure Inspector", "title", theme), ""]
    if not failed:
        lines.append("No failed, timed-out, errored, interrupted, or skipped checks in this run.")
        return "\n".join(lines)
    c = failed[0]
    cmd_str = " ".join(_safe(part) for part in c.get("command", []))
    lines.append(f"Check:   {_safe(c.get('id'))} ({_style(_safe(c.get('status')), 'fail', theme)})")
    lines.append(f"Command: {cmd_str}")
    lines.append(f"CWD:     {_safe(c.get('cwd'))}")
    lines.append(f"Exit:    {c.get('exit_code')} (expected={c.get('expected_exit_codes')})")
    if c.get("stdout_truncated") or c.get("stderr_truncated"):
        lines.append(_style("Note: Captured output was truncated.", "warn", theme))
    if int(c.get("redactions_applied", 0)) > 0:
        lines.append(_style("Note: Best-effort redaction applied; replay may be incomplete.", "warn", theme))
    if c.get("stdout"):
        lines.append(_style("--- Captured stdout ---", "muted", theme))
        lines.append(_safe(c["stdout"])[:2000])
    if c.get("stderr"):
        lines.append(_style("--- Captured stderr ---", "muted", theme))
        lines.append(_safe(c["stderr"])[:2000])
    lines.append("")
    lines.append("Replay hint (not executed automatically): proofrun replay <ARTIFACT_PATH> --authorize")
    return "\n".join(lines)


def render_baselines(project_root: Path, *, theme: str = "dark") -> str:
    baselines = list_baselines(project_root)
    lines = [_style("Registered Baselines", "title", theme), ""]
    if not baselines:
        lines.append("No baselines registered. Use 'proofrun baseline set <NAME> <RUN_ID>'.")
        return "\n".join(lines)
    for b in baselines:
        lines.append(
            f"  {_safe(b['name'])}  run={_safe(b['run_id'])}  "
            f"verdict={_safe(b['verdict'])}  plan={_safe(b['plan_name'])}"
        )
    return "\n".join(lines)


def render_help(*, theme: str = "dark") -> str:
    return "\n".join(
        [
            _style("ProofRun UI — Keyboard Shortcuts", "title", theme),
            "  o  Overview",
            "  h  Verification history",
            "  r  Inspect latest run",
            "  f  Inspect first failed/incomplete check",
            "  b  Registered baselines",
            "  c  Compare latest run against first baseline",
            "  g  Evaluate default release gate on latest run",
            "  t  Cycle theme (dark / light / mono)",
            "  ?  Show this help",
            "  q  Quit",
        ]
    )


def run_ui(
    project_root: Path,
    *,
    snapshot: bool = False,
    theme: str | None = None,
    view: str = "overview",
) -> int:
    """Launch the interactive terminal explorer or print a non-interactive snapshot."""
    active_theme = _resolve_theme(theme)

    def _render_view(name: str) -> str:
        runs, _ = _scan_runs_with_errors(project_root)
        latest_art: dict[str, Any] | None = None
        if runs:
            try:
                latest_art = load_run_by_id(project_root, str(runs[0]["run_id"]))
            except Exception:
                latest_art = None

        if name == "history":
            return render_history(project_root, theme=active_theme)
        if name == "run":
            return render_run_inspector(latest_art, theme=active_theme) if latest_art else "No valid run to inspect."
        if name == "failure":
            return render_failure_inspector(latest_art, theme=active_theme) if latest_art else "No valid run to inspect."
        if name == "baselines":
            return render_baselines(project_root, theme=active_theme)
        if name == "compare":
            baselines = list_baselines(project_root)
            if not baselines or not latest_art:
                return "Need at least one registered baseline and one valid run to compare."
            try:
                base_art = resolve_baseline_artifact(project_root, str(baselines[0]["name"]))
                return _safe(format_comparison_report(compare_artifacts(base_art, latest_art)))
            except Exception as exc:
                return f"Comparison unavailable: {_safe(exc)}"
        if name == "gate":
            if not latest_art:
                return "No valid run available for gate evaluation."
            try:
                baselines = list_baselines(project_root)
                base_art = resolve_baseline_artifact(project_root, str(baselines[0]["name"])) if baselines else None
                return _safe(format_gate_report(evaluate_gate(latest_art, baseline=base_art)))
            except Exception as exc:
                return f"Gate evaluation unavailable: {_safe(exc)}"
        if name == "help":
            return render_help(theme=active_theme)
        return render_overview(project_root, theme=active_theme)

    if snapshot or not sys.stdin.isatty():
        print(_render_view(view))
        return 0

    current = view
    try:
        while True:
            print("\n" + _render_view(current))
            try:
                choice = input("\nproofrun-ui> ").strip().lower()
            except EOFError:
                break
            if choice in ("q", "quit", "exit"):
                break
            if choice in ("o", "overview"):
                current = "overview"
            elif choice in ("h", "history"):
                current = "history"
            elif choice in ("r", "run"):
                current = "run"
            elif choice in ("f", "failure", "fail"):
                current = "failure"
            elif choice in ("b", "baselines"):
                current = "baselines"
            elif choice in ("c", "compare"):
                current = "compare"
            elif choice in ("g", "gate"):
                current = "gate"
            elif choice in ("t", "theme"):
                idx = THEMES.index(active_theme) if active_theme in THEMES else 0
                active_theme = THEMES[(idx + 1) % len(THEMES)]
            elif choice in ("?", "help"):
                current = "help"
    except KeyboardInterrupt:
        print("\nExited ProofRun UI.")
    return 0
