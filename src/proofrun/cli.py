"""Command-line interface for ProofRun."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .artifact import (
    build_artifact,
    build_failure_capsule,
    load_artifact_file,
    verify_artifact,
)
from .baseline import (
    list_baselines,
    resolve_artifact_ref,
    resolve_baseline_artifact,
    set_baseline,
    show_baseline,
)
from .compare import compare_artifacts, format_comparison_report
from .gate import (
    GATE_ERROR,
    GATE_FAIL,
    GATE_INCONCLUSIVE,
    GATE_PASS,
    evaluate_gate,
    format_gate_report,
    load_policy,
)
from .ui import THEMES, run_ui
from .constants import (
    DEFAULT_MAX_OUTPUT_BYTES,
    DEFAULT_PLAN_FILENAME,
    DEFAULT_TIMEOUT_SECONDS,
    EXIT_AUTHORIZATION_REQUIRED,
    EXIT_ERROR,
    EXIT_FAILED,
    EXIT_INCOMPLETE,
    EXIT_INVALID_ARTIFACT,
    EXIT_PASSED,
    EXIT_USAGE,
    PLAN_SCHEMA_VERSION,
    VERDICT_ERROR,
    VERDICT_FAILED,
    VERDICT_INCOMPLETE,
    VERDICT_PASSED,
)
from .errors import ArtifactError, PathSecurityError, PlanError, ProofRunError, ReplayError, StorageError
from .executor import execute_check
from .models import CheckSpec, VerificationPlan
from .plan import default_plan_path, format_plan_preview, load_plan, render_starter_plan
from .replay import execute_replay, prepare_replay_preview
from .repo import inspect_environment, inspect_repository
from .storage import (
    get_storage_root,
    list_runs,
    load_run_by_id,
    save_run_artifact,
    write_json_atomic,
)


def _verdict_exit_code(verdict: str) -> int:
    if verdict == VERDICT_PASSED:
        return EXIT_PASSED
    if verdict == VERDICT_FAILED:
        return EXIT_FAILED
    if verdict == VERDICT_INCOMPLETE:
        return EXIT_INCOMPLETE
    if verdict == VERDICT_ERROR:
        return EXIT_ERROR
    return EXIT_ERROR


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=True))


def _print_artifact_summary(artifact: dict) -> None:
    print(f"Run ID:  {artifact['run_id']}")
    print(f"Plan:    {artifact['plan']['name']} (digest {artifact['plan']['digest_sha256'][:12]}...)")
    print(f"Verdict: {artifact['verdict']}")
    s = artifact["summary"]
    print(
        f"Checks:  total={s['total']} required={s['required_total']} "
        f"passed={s['passed']} failed={s['failed']} errors={s['errors']} "
        f"skipped={s['skipped']} interrupted={s['interrupted']}"
    )
    for c in artifact["checks"]:
        req = "req" if c["required"] else "opt"
        print(
            f"  [{c['status']}] {c['id']} ({req}, exit={c['exit_code']}, "
            f"{c['duration_seconds']:.3f}s)"
        )
        if c.get("error_message"):
            print(f"      error: {c['error_message']}")
    if artifact.get("notices"):
        print("Notices:")
        for n in artifact["notices"]:
            print(f"  - {n}")
    print(f"Content digest (SHA-256): {artifact['content_digest']}")


def _cmd_doctor(args: argparse.Namespace) -> int:
    info = {
        "proofrun_version": __version__,
        "python_version": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "git_available": shutil.which("git") is not None,
        "storage_root": str(get_storage_root()),
        "cwd": str(Path.cwd()),
    }
    if args.json:
        _print_json(info)
    else:
        print(f"ProofRun {info['proofrun_version']}")
        print(f"Python:   {info['python_version']}")
        print(f"Platform: {info['platform']}")
        print(f"Git:      {'available' if info['git_available'] else 'not found'}")
        print(f"Storage:  {info['storage_root']}")
    return EXIT_PASSED


def _cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    dest = root / (args.plan or DEFAULT_PLAN_FILENAME)
    if dest.exists() and not args.force:
        raise PlanError(f"Plan file already exists: {dest} (use --force to overwrite).")
    content = render_starter_plan(args.name or root.name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    if args.json:
        _print_json({"initialized": True, "plan_path": str(dest)})
    else:
        print(f"Initialized verification plan: {dest}")
        print("Next step: edit proofrun.toml, then run 'proofrun plan' to preview checks.")
    return EXIT_PASSED


def _cmd_plan(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    plan_path = Path(args.plan) if args.plan else default_plan_path(root)
    plan = load_plan(plan_path, root)
    if args.json:
        _print_json(plan.to_dict())
    else:
        print(format_plan_preview(plan))
    return EXIT_PASSED


def _cmd_run(args: argparse.Namespace) -> int:
    raw_cmd = list(args.command)
    if raw_cmd and raw_cmd[0] == "--":
        raw_cmd = raw_cmd[1:]
    if not raw_cmd:
        raise PlanError("No command provided. Usage: proofrun run -- <COMMAND> [ARGS...]")

    root = Path(args.root).resolve()
    spec = CheckSpec(
        id=args.id,
        description=args.name or "Ad-hoc verification command",
        command=tuple(raw_cmd),
        cwd=args.cwd,
        timeout_seconds=args.timeout,
        required=True,
        expected_exit_codes=(args.expect_exit,),
        max_output_bytes=args.max_output_bytes,
    )
    plan = VerificationPlan(
        name=args.name or "ad-hoc",
        schema_version=PLAN_SCHEMA_VERSION,
        checks=(spec,),
        description="Ad-hoc command executed via 'proofrun run'.",
    )

    repo_before = inspect_repository(root)
    env_info = inspect_environment()
    result = execute_check(spec, root, redact=not args.no_redact)
    repo_after = inspect_repository(root)

    artifact = build_artifact(
        plan=plan,
        results=[result],
        repo_before=repo_before,
        repo_after=repo_after,
        environment=env_info,
    )
    stored_path = save_run_artifact(root, artifact)
    if args.output:
        write_json_atomic(Path(args.output), artifact, allow_overwrite=False)

    if args.json:
        _print_json(artifact)
    else:
        _print_artifact_summary(artifact)
        print(f"Saved:   {stored_path}")
        if args.output:
            print(f"Export:  {args.output}")
    return _verdict_exit_code(artifact["verdict"])


def _cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    plan_path = Path(args.plan) if args.plan else default_plan_path(root)
    plan = load_plan(plan_path, root)

    repo_before = inspect_repository(root)
    env_info = inspect_environment()
    results = [execute_check(spec, root, redact=not args.no_redact) for spec in plan.checks]
    repo_after = inspect_repository(root)

    artifact = build_artifact(
        plan=plan,
        results=results,
        repo_before=repo_before,
        repo_after=repo_after,
        environment=env_info,
    )
    stored_path = save_run_artifact(root, artifact)
    if args.output:
        write_json_atomic(Path(args.output), artifact, allow_overwrite=False)
    if args.capsule:
        capsule = build_failure_capsule(artifact)
        write_json_atomic(Path(args.capsule), capsule, allow_overwrite=False)

    if args.json:
        _print_json(artifact)
    else:
        _print_artifact_summary(artifact)
        print(f"Saved:   {stored_path}")
        if args.output:
            print(f"Export:  {args.output}")
        if args.capsule:
            print(f"Capsule: {args.capsule}")
    return _verdict_exit_code(artifact["verdict"])


def _cmd_history(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    runs = list_runs(root, limit=args.limit)
    if args.json:
        _print_json({"runs": runs})
    elif not runs:
        print("No verification runs recorded for this project yet.")
    else:
        for r in runs:
            print(
                f"{r['run_id']}  {r['verdict']:<10}  plan={r['plan_name']}  "
                f"pass={r['passed']} fail={r['failed']}"
            )
    return EXIT_PASSED


def _cmd_show(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    artifact = load_run_by_id(root, args.run_id)
    if args.json:
        _print_json(artifact)
    else:
        _print_artifact_summary(artifact)
    return EXIT_PASSED


def _cmd_verify(args: argparse.Namespace) -> int:
    data = load_artifact_file(Path(args.artifact))
    report = verify_artifact(data)
    if args.json:
        _print_json(report)
    else:
        print(f"VALID ({report['artifact_type']}, schema {report['schema_version']})")
        print(f"Digest: {report['content_digest']}")
        print(f"Note:   {report['note']}")
    return EXIT_PASSED


def _cmd_capsule(args: argparse.Namespace) -> int:
    data = load_artifact_file(Path(args.artifact))
    capsule = build_failure_capsule(data, check_id=args.check)
    write_json_atomic(Path(args.output), capsule, allow_overwrite=False)
    if args.json:
        _print_json(capsule)
    else:
        print(f"Exported failure capsule: {args.output}")
        print(f"Check:    {capsule['check']['id']} ({capsule['check']['status']})")
        print(f"Replayable: {capsule['replayable']}")
        print(f"Digest:   {capsule['content_digest']}")
    return EXIT_PASSED


def _cmd_replay(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    data = load_artifact_file(Path(args.artifact))
    if not args.authorize:
        preview = prepare_replay_preview(
            data,
            root,
            check_id=args.check,
            cwd_override=args.cwd,
        )
        if args.json:
            _print_json({"authorized": False, "preview": preview})
        else:
            print("Replay preview (NOT executed; pass --authorize to run):")
            print(f"  Check:    {preview['check_id']}")
            print(f"  Command:  {' '.join(preview['command'])}")
            print(f"  CWD:      {preview['cwd']}")
            print(f"  Original: {preview['original_status']} (exit={preview['original_exit_code']})")
            print(f"  Repo fingerprint changed: {preview['repository_fingerprint_changed']}")
            print(f"  Environment changed:      {preview['environment_changed']}")
            print("Re-run with --authorize to execute this command.")
        return EXIT_AUTHORIZATION_REQUIRED

    comparison = execute_replay(
        data,
        root,
        check_id=args.check,
        cwd_override=args.cwd,
        authorized=True,
    )
    if args.json:
        _print_json(comparison.to_dict())
    else:
        print(f"Replay classification: {comparison.classification}")
        print(f"Check:    {comparison.check_id}")
        print(f"Original: {comparison.original_status} (exit={comparison.original_exit_code})")
        print(f"Replay:   {comparison.replay_status} (exit={comparison.replay_exit_code})")
        print(f"Repo changed: {comparison.repository_fingerprint_changed}")
        print(f"Env changed:  {comparison.environment_changed}")
        for note in comparison.notes:
            print(f"  - {note}")
    return EXIT_PASSED


def _cmd_baseline(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    action = args.baseline_action
    if action == "set":
        rec = set_baseline(root, args.name, args.run_ref, replace=args.replace)
        if args.json:
            _print_json(rec)
        else:
            print(f"Baseline {rec['name']!r} set to run {rec['run_id']} ({rec['verdict']})")
            print(f"Artifact digest: {rec['artifact_digest']}")
        return EXIT_PASSED
    if action == "list":
        recs = list_baselines(root)
        if args.json:
            _print_json({"baselines": recs})
        elif not recs:
            print("No baselines registered for this project.")
        else:
            for r in recs:
                print(f"{r['name']}  run={r['run_id']}  verdict={r['verdict']}  plan={r['plan_name']}")
        return EXIT_PASSED
    rec = show_baseline(root, args.name)
    if args.json:
        _print_json(rec)
    else:
        print(f"Baseline: {rec['name']}")
        print(f"  Run ID:   {rec['run_id']}")
        print(f"  Verdict:  {rec['verdict']}")
        print(f"  Plan:     {rec['plan_name']}")
        print(f"  Digest:   {rec['artifact_digest']}")
    return EXIT_PASSED


def _cmd_compare(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if args.baseline:
        base_art = resolve_baseline_artifact(root, args.baseline)
        cand_ref = args.candidate or args.original
        if not cand_ref:
            raise PlanError("Candidate run ID or artifact path is required.")
        cand_art, _ = resolve_artifact_ref(root, cand_ref)
    else:
        if not args.original or not args.candidate:
            raise PlanError("Provide two artifacts/run IDs, or use --baseline NAME --candidate RUN.")
        base_art, _ = resolve_artifact_ref(root, args.original)
        cand_art, _ = resolve_artifact_ref(root, args.candidate)

    report = compare_artifacts(base_art, cand_art)
    if args.output:
        write_json_atomic(Path(args.output), report, allow_overwrite=False)
    if args.json:
        _print_json(report)
    else:
        print(format_comparison_report(report))
    return EXIT_PASSED


def _cmd_gate(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    cand_art, _ = resolve_artifact_ref(root, args.candidate)
    base_art = resolve_baseline_artifact(root, args.baseline) if args.baseline else None
    policy = load_policy(Path(args.policy)) if args.policy else None

    record = evaluate_gate(cand_art, baseline=base_art, policy=policy)
    if args.output:
        write_json_atomic(Path(args.output), record, allow_overwrite=False)
    if args.json:
        _print_json(record)
    else:
        print(format_gate_report(record))

    verdict = record["verdict"]
    if verdict == GATE_PASS:
        return EXIT_PASSED
    if verdict == GATE_FAIL:
        return EXIT_FAILED
    if verdict == GATE_INCONCLUSIVE:
        return EXIT_INCOMPLETE
    return EXIT_ERROR


def _cmd_ui(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    return run_ui(root, snapshot=args.snapshot, theme=args.theme, view=args.view)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="proofrun",
        description="Don't just say it works. Show the evidence.",
    )
    parser.add_argument("--version", action="version", version=f"proofrun {__version__}")

    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_doc = sub.add_parser("doctor", help="Check local environment readiness.")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_init = sub.add_parser("init", help="Create a starter proofrun.toml verification plan.")
    p_init.add_argument("--root", default=".")
    p_init.add_argument("--plan", default=None)
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--json", action="store_true")
    p_init.set_defaults(func=_cmd_init)

    p_plan = sub.add_parser("plan", help="Validate and preview a verification plan without running it.")
    p_plan.add_argument("--root", default=".")
    p_plan.add_argument("--plan", default=None)
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=_cmd_plan)

    p_run = sub.add_parser("run", help="Execute a single ad-hoc verification command.")
    p_run.add_argument("--root", default=".")
    p_run.add_argument("--cwd", default=".")
    p_run.add_argument("--id", default="adhoc-check")
    p_run.add_argument("--name", default="ad-hoc")
    p_run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    p_run.add_argument("--expect-exit", type=int, default=0)
    p_run.add_argument("--max-output-bytes", type=int, default=DEFAULT_MAX_OUTPUT_BYTES)
    p_run.add_argument("--no-redact", action="store_true")
    p_run.add_argument("--output", default=None)
    p_run.add_argument("--json", action="store_true")
    p_run.add_argument("command", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=_cmd_run)

    p_check = sub.add_parser("check", help="Execute all checks in a verification plan.")
    p_check.add_argument("--root", default=".")
    p_check.add_argument("--plan", default=None)
    p_check.add_argument("--output", default=None)
    p_check.add_argument("--capsule", default=None)
    p_check.add_argument("--no-redact", action="store_true")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=_cmd_check)

    p_hist = sub.add_parser("history", help="List saved verification runs for this project.")
    p_hist.add_argument("--root", default=".")
    p_hist.add_argument("--limit", type=int, default=20)
    p_hist.add_argument("--json", action="store_true")
    p_hist.set_defaults(func=_cmd_history)

    p_show = sub.add_parser("show", help="Inspect a saved verification run by RUN_ID.")
    p_show.add_argument("--root", default=".")
    p_show.add_argument("run_id")
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(func=_cmd_show)

    p_ver = sub.add_parser("verify", help="Validate structure and SHA-256 digest of an artifact.")
    p_ver.add_argument("artifact")
    p_ver.add_argument("--json", action="store_true")
    p_ver.set_defaults(func=_cmd_verify)

    p_cap = sub.add_parser("capsule", help="Export a portable failure capsule from an artifact.")
    p_cap.add_argument("artifact")
    p_cap.add_argument("--output", required=True)
    p_cap.add_argument("--check", default=None)
    p_cap.add_argument("--json", action="store_true")
    p_cap.set_defaults(func=_cmd_capsule)

    p_rep = sub.add_parser("replay", help="Preview or replay a recorded check with explicit authorization.")
    p_rep.add_argument("artifact")
    p_rep.add_argument("--root", default=".")
    p_rep.add_argument("--check", default=None)
    p_rep.add_argument("--cwd", default=None)
    p_rep.add_argument("--authorize", action="store_true")
    p_rep.add_argument("--json", action="store_true")
    p_rep.set_defaults(func=_cmd_replay)

    p_base = sub.add_parser("baseline", help="Manage named verification baselines.")
    base_sub = p_base.add_subparsers(dest="baseline_action", required=True)
    pb_set = base_sub.add_parser("set", help="Register a run or artifact as a named baseline.")
    pb_set.add_argument("name")
    pb_set.add_argument("run_ref")
    pb_set.add_argument("--root", default=".")
    pb_set.add_argument("--replace", action="store_true")
    pb_set.add_argument("--json", action="store_true")
    pb_set.set_defaults(func=_cmd_baseline)
    pb_list = base_sub.add_parser("list", help="List registered baselines.")
    pb_list.add_argument("--root", default=".")
    pb_list.add_argument("--json", action="store_true")
    pb_list.set_defaults(func=_cmd_baseline)
    pb_show = base_sub.add_parser("show", help="Show details of a registered baseline.")
    pb_show.add_argument("name")
    pb_show.add_argument("--root", default=".")
    pb_show.add_argument("--json", action="store_true")
    pb_show.set_defaults(func=_cmd_baseline)

    p_cmp = sub.add_parser("compare", help="Compare two verification artifacts or a baseline and candidate.")
    p_cmp.add_argument("original", nargs="?")
    p_cmp.add_argument("candidate", nargs="?")
    p_cmp.add_argument("--baseline", default=None)
    p_cmp.add_argument("--root", default=".")
    p_cmp.add_argument("--output", default=None)
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.set_defaults(func=_cmd_compare)

    p_gate = sub.add_parser("gate", help="Evaluate a candidate artifact against a declarative release policy.")
    p_gate.add_argument("candidate")
    p_gate.add_argument("--baseline", default=None)
    p_gate.add_argument("--policy", default=None)
    p_gate.add_argument("--root", default=".")
    p_gate.add_argument("--output", default=None)
    p_gate.add_argument("--json", action="store_true")
    p_gate.set_defaults(func=_cmd_gate)

    p_ui = sub.add_parser("ui", help="Launch the read-only interactive terminal evidence explorer.")
    p_ui.add_argument("--root", default=".")
    p_ui.add_argument("--snapshot", action="store_true", help="Print a non-interactive snapshot and exit.")
    p_ui.add_argument("--theme", choices=THEMES, default=None)
    p_ui.add_argument(
        "--view",
        choices=("overview", "history", "run", "failure", "baselines", "compare", "gate", "help"),
        default="overview",
    )
    p_ui.set_defaults(func=_cmd_ui)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return int(args.func(args))
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else EXIT_USAGE
    except ArtifactError as exc:
        print(f"Artifact error: {exc}", file=sys.stderr)
        return EXIT_INVALID_ARTIFACT
    except ReplayError as exc:
        print(f"Replay error: {exc}", file=sys.stderr)
        return EXIT_AUTHORIZATION_REQUIRED
    except (PlanError, PathSecurityError, StorageError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except ProofRunError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_INCOMPLETE


if __name__ == "__main__":
    raise SystemExit(main())
