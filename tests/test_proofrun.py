"""Comprehensive unit and subprocess integration tests for ProofRun."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrun.artifact import (
    build_artifact,
    build_failure_capsule,
    calculate_verdict,
    verify_artifact,
)
from proofrun.constants import (
    EXIT_AUTHORIZATION_REQUIRED,
    EXIT_FAILED,
    EXIT_INVALID_ARTIFACT,
    EXIT_PASSED,
    REPLAY_DIFFERENT_OUTCOME,
    REPLAY_MATCHING_OUTCOME,
    STATUS_ERROR,
    STATUS_FAIL,
    STATUS_INTERRUPTED,
    STATUS_PASS,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
    VERDICT_ERROR,
    VERDICT_FAILED,
    VERDICT_INCOMPLETE,
    VERDICT_PASSED,
)
from proofrun.errors import ArtifactError, PathSecurityError, PlanError, ReplayError
from proofrun.executor import execute_check
from proofrun.models import CheckResult, CheckSpec
from proofrun.plan import load_plan, parse_plan_dict
from proofrun.replay import execute_replay
from proofrun.repo import inspect_environment, inspect_repository
from proofrun.sanitize import sanitize_output, validate_relative_cwd
from proofrun.storage import list_runs, load_run_by_id, save_run_artifact, write_json_atomic


class TestPlanValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_valid_plan(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "demo",
                "checks": [
                    {
                        "id": "ok",
                        "description": "Pass check",
                        "command": [sys.executable, "-c", "print('hi')"],
                    }
                ],
            },
            project_root=self.root,
        )
        self.assertEqual(plan.name, "demo")
        self.assertEqual(len(plan.checks), 1)

    def test_rejects_duplicate_ids(self) -> None:
        with self.assertRaises(PlanError):
            parse_plan_dict(
                {
                    "schema_version": "1.0",
                    "name": "dup",
                    "checks": [
                        {"id": "a", "description": "1", "command": ["echo", "1"]},
                        {"id": "a", "description": "2", "command": ["echo", "2"]},
                    ],
                },
                project_root=self.root,
            )

    def test_rejects_unsupported_schema(self) -> None:
        with self.assertRaises(PlanError):
            parse_plan_dict(
                {
                    "schema_version": "9.9",
                    "name": "bad",
                    "checks": [{"id": "a", "description": "1", "command": ["echo", "1"]}],
                },
                project_root=self.root,
            )

    def test_rejects_path_traversal_cwd(self) -> None:
        with self.assertRaises(PlanError):
            parse_plan_dict(
                {
                    "schema_version": "1.0",
                    "name": "bad-cwd",
                    "checks": [
                        {"id": "a", "description": "1", "command": ["echo", "1"], "cwd": "../outside"}
                    ],
                },
                project_root=self.root,
            )

    def test_rejects_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            link = self.root / "escape"
            os.symlink(outside, link)
            with self.assertRaises(PathSecurityError):
                validate_relative_cwd(self.root, "escape")


class TestExecutorAndSanitization(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_pass_and_fail_execution(self) -> None:
        ok = execute_check(
            CheckSpec(id="ok", description="ok", command=(sys.executable, "-c", "print('ok')")),
            self.root,
        )
        self.assertEqual(ok.status, STATUS_PASS)
        self.assertEqual(ok.exit_code, 0)
        self.assertIn("ok", ok.stdout)

        bad = execute_check(
            CheckSpec(id="bad", description="bad", command=(sys.executable, "-c", "import sys; sys.exit(7)")),
            self.root,
        )
        self.assertEqual(bad.status, STATUS_FAIL)
        self.assertEqual(bad.exit_code, 7)

    def test_expected_nonzero_exit_code(self) -> None:
        res = execute_check(
            CheckSpec(
                id="nz",
                description="expected 3",
                command=(sys.executable, "-c", "import sys; sys.exit(3)"),
                expected_exit_codes=(3,),
            ),
            self.root,
        )
        self.assertEqual(res.status, STATUS_PASS)

    def test_missing_executable_is_error(self) -> None:
        res = execute_check(
            CheckSpec(id="missing", description="missing", command=("proofrun_nonexistent_bin_xyz",)),
            self.root,
        )
        self.assertEqual(res.status, STATUS_ERROR)
        self.assertIsNone(res.exit_code)
        self.assertIn("not found", res.error_message.lower())

    def test_timeout_behavior(self) -> None:
        res = execute_check(
            CheckSpec(
                id="slow",
                description="slow",
                command=(sys.executable, "-c", "import time; time.sleep(5)"),
                timeout_seconds=0.3,
            ),
            self.root,
        )
        self.assertEqual(res.status, STATUS_TIMEOUT)
        self.assertTrue(res.timed_out)

    def test_output_bounds_truncation(self) -> None:
        res = execute_check(
            CheckSpec(
                id="big",
                description="big",
                command=(sys.executable, "-c", "print('A' * 5000)"),
                max_output_bytes=512,
            ),
            self.root,
        )
        self.assertEqual(res.status, STATUS_PASS)
        self.assertTrue(res.stdout_truncated)
        self.assertLessEqual(len(res.stdout.encode("utf-8")), 512)
        self.assertGreater(res.stdout_bytes_seen, 512)

    def test_sanitization_and_secret_redaction(self) -> None:
        raw = "\x1b[31mError\x1b[0m API_KEY=sk-1234567890abcdefghijklmnop"
        cleaned, count = sanitize_output(raw, redact=True)
        self.assertNotIn("\x1b[", cleaned)
        self.assertNotIn("sk-1234567890", cleaned)
        self.assertGreaterEqual(count, 1)


class TestVerdictArtifactCapsuleReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.storage_tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("PROOFRUN_HOME")
        os.environ["PROOFRUN_HOME"] = self.storage_tmp.name

    def tearDown(self) -> None:
        if self.old_home is None:
            os.environ.pop("PROOFRUN_HOME", None)
        else:
            os.environ["PROOFRUN_HOME"] = self.old_home
        self.storage_tmp.cleanup()
        self.tmp.cleanup()

    def _make_result(self, status: str, required: bool = True) -> CheckResult:
        return CheckResult(
            id=f"c-{status}-{required}",
            description="d",
            command=("true",),
            cwd=".",
            required=required,
            expected_exit_codes=(0,),
            status=status,
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:00:00+00:00",
            duration_seconds=0.01,
            exit_code=0 if status == STATUS_PASS else 1,
            stdout="",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            stdout_bytes_seen=0,
            stderr_bytes_seen=0,
            timed_out=status == STATUS_TIMEOUT,
            interrupted=status == STATUS_INTERRUPTED,
            redactions_applied=0,
        )

    def test_verdict_semantics(self) -> None:
        self.assertEqual(calculate_verdict([self._make_result(STATUS_PASS)]), VERDICT_PASSED)
        self.assertEqual(
            calculate_verdict([self._make_result(STATUS_PASS), self._make_result(STATUS_FAIL, required=False)]),
            VERDICT_PASSED,
        )
        self.assertEqual(calculate_verdict([self._make_result(STATUS_FAIL)]), VERDICT_FAILED)
        self.assertEqual(calculate_verdict([self._make_result(STATUS_SKIPPED)]), VERDICT_INCOMPLETE)
        self.assertEqual(calculate_verdict([self._make_result(STATUS_INTERRUPTED)]), VERDICT_INCOMPLETE)
        self.assertEqual(calculate_verdict([self._make_result(STATUS_ERROR)]), VERDICT_ERROR)

    def test_artifact_digest_and_tamper_rejection(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "tamper-test",
                "checks": [
                    {"id": "ok", "description": "ok", "command": [sys.executable, "-c", "print('ok')"]}
                ],
            },
            project_root=self.root,
        )
        res = execute_check(plan.checks[0], self.root)
        repo = inspect_repository(self.root)
        art = build_artifact(
            plan=plan,
            results=[res],
            repo_before=repo,
            repo_after=repo,
            environment=inspect_environment(),
        )
        report = verify_artifact(art)
        self.assertTrue(report["valid"])

        art["verdict"] = VERDICT_FAILED
        with self.assertRaises(ArtifactError):
            verify_artifact(art)

    def test_capsule_replay_and_authorization(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "replay-test",
                "checks": [
                    {
                        "id": "fail-check",
                        "description": "Checks flag file exists",
                        "command": [
                            sys.executable,
                            "-c",
                            "import pathlib, sys; sys.exit(0 if pathlib.Path('fixed.txt').exists() else 1)",
                        ],
                    }
                ],
            },
            project_root=self.root,
        )
        res = execute_check(plan.checks[0], self.root)
        repo = inspect_repository(self.root)
        art = build_artifact(
            plan=plan,
            results=[res],
            repo_before=repo,
            repo_after=repo,
            environment=inspect_environment(),
        )
        capsule = build_failure_capsule(art)
        self.assertTrue(verify_artifact(capsule)["valid"])

        # Must require explicit authorization
        with self.assertRaises(ReplayError):
            execute_replay(capsule, self.root, authorized=False)

        # Matching failure outcome before fix
        cmp_fail = execute_replay(capsule, self.root, authorized=True)
        self.assertEqual(cmp_fail.classification, REPLAY_MATCHING_OUTCOME)

        # Apply fix -> different outcome (now passes)
        (self.root / "fixed.txt").write_text("fixed\n", encoding="utf-8")
        cmp_fixed = execute_replay(capsule, self.root, authorized=True)
        self.assertEqual(cmp_fixed.classification, REPLAY_DIFFERENT_OUTCOME)
        self.assertEqual(cmp_fixed.replay_status, STATUS_PASS)

    def test_storage_isolation_and_atomic_no_overwrite(self) -> None:
        dest = self.root / "out.json"
        write_json_atomic(dest, {"a": 1})
        self.assertTrue(dest.exists())
        with self.assertRaises(PathSecurityError):
            write_json_atomic(dest, {"a": 2}, allow_overwrite=False)

        other_tmp = tempfile.TemporaryDirectory()
        try:
            other_root = Path(other_tmp.name)
            plan = parse_plan_dict(
                {
                    "schema_version": "1.0",
                    "name": "iso",
                    "checks": [{"id": "c", "description": "c", "command": [sys.executable, "-c", "pass"]}],
                },
                project_root=self.root,
            )
            res = execute_check(plan.checks[0], self.root)
            repo = inspect_repository(self.root)
            art = build_artifact(
                plan=plan, results=[res], repo_before=repo, repo_after=repo, environment=inspect_environment()
            )
            save_run_artifact(self.root, art)
            self.assertEqual(len(list_runs(self.root)), 1)
            self.assertEqual(len(list_runs(other_root)), 0)
            loaded = load_run_by_id(self.root, art["run_id"])
            self.assertEqual(loaded["content_digest"], art["content_digest"])
        finally:
            other_tmp.cleanup()


class TestCLIAndDirtyRepo(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.storage_tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["PROOFRUN_HOME"] = self.storage_tmp.name
        src_dir = str(Path(__file__).resolve().parent.parent / "src")
        existing = self.env.get("PYTHONPATH", "")
        self.env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing}" if existing else src_dir

    def tearDown(self) -> None:
        self.storage_tmp.cleanup()
        self.tmp.cleanup()

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "proofrun", *args],
            cwd=str(self.root),
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15.0,
            check=False,
        )

    def test_dirty_git_repo_detection(self) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.root, check=True)
        f = self.root / "a.txt"
        f.write_text("v1\n", encoding="utf-8")
        subprocess.run(["git", "add", "a.txt"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.root, check=True, capture_output=True)
        clean = inspect_repository(self.root)
        self.assertFalse(clean.dirty)
        f.write_text("v2\n", encoding="utf-8")
        dirty = inspect_repository(self.root)
        self.assertTrue(dirty.dirty)
        self.assertNotEqual(clean.fingerprint_sha256, dirty.fingerprint_sha256)

    def test_cli_end_to_end_flow(self) -> None:
        self.assertEqual(self._run_cli("--version").returncode, EXIT_PASSED)
        self.assertEqual(self._run_cli("doctor", "--json").returncode, EXIT_PASSED)
        self.assertEqual(self._run_cli("init").returncode, EXIT_PASSED)
        self.assertEqual(self._run_cli("plan").returncode, EXIT_PASSED)

        # Write a failing check via proofrun run
        art_path = self.root / "fail_artifact.json"
        cap_path = self.root / "capsule.json"
        r_fail = self._run_cli(
            "run",
            "--output",
            str(art_path),
            "--",
            sys.executable,
            "-c",
            "import sys; print('boom'); sys.exit(2)",
        )
        self.assertEqual(r_fail.returncode, EXIT_FAILED)
        self.assertEqual(self._run_cli("verify", str(art_path)).returncode, EXIT_PASSED)
        self.assertEqual(
            self._run_cli("capsule", str(art_path), "--output", str(cap_path)).returncode,
            EXIT_PASSED,
        )
        # Replay without --authorize must refuse
        self.assertEqual(
            self._run_cli("replay", str(cap_path)).returncode,
            EXIT_AUTHORIZATION_REQUIRED,
        )
        # Replay with --authorize matches failure
        r_rep = self._run_cli("replay", str(cap_path), "--authorize", "--json")
        self.assertEqual(r_rep.returncode, EXIT_PASSED)
        data = json.loads(r_rep.stdout)
        self.assertEqual(data["classification"], REPLAY_MATCHING_OUTCOME)

        # Tampered artifact must fail verification
        raw = json.loads(art_path.read_text(encoding="utf-8"))
        raw["verdict"] = VERDICT_PASSED
        bad_path = self.root / "bad.json"
        bad_path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(self._run_cli("verify", str(bad_path)).returncode, EXIT_INVALID_ARTIFACT)


if __name__ == "__main__":
    unittest.main()
