"""Regression tests added during Prompt 002 independent security & correctness audit."""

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
    compute_content_digest,
    load_artifact_file,
    verify_artifact,
)
from proofrun.constants import EXIT_AUTHORIZATION_REQUIRED, EXIT_PASSED, MAX_PLAN_CHECKS, VERDICT_PASSED
from proofrun.errors import ArtifactError, PathSecurityError, PlanError
from proofrun.executor import execute_check
from proofrun.plan import parse_plan_dict
from proofrun.repo import inspect_environment, inspect_repository
from proofrun.sanitize import strip_terminal_controls, validate_relative_cwd


class TestAuditHardeningRegressions(unittest.TestCase):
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

    def test_rejects_duplicate_json_keys(self) -> None:
        p = self.root / "dup.json"
        p.write_text('{"a": 1, "a": 2}', encoding="utf-8")
        with self.assertRaises(ArtifactError):
            load_artifact_file(p)

    def test_rejects_non_finite_json_numbers(self) -> None:
        p = self.root / "nan.json"
        p.write_text('{"x": NaN}', encoding="utf-8")
        with self.assertRaises(ArtifactError):
            load_artifact_file(p)

    def test_rejects_excessive_json_nesting(self) -> None:
        nested = '{"a":' * 40 + '1' + '}' * 40
        p = self.root / "deep.json"
        p.write_text(nested, encoding="utf-8")
        with self.assertRaises(ArtifactError):
            load_artifact_file(p)

    def test_rejects_contradictory_verdict_even_with_valid_digest(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "contra",
                "checks": [
                    {
                        "id": "fail-me",
                        "description": "fails",
                        "command": [sys.executable, "-c", "import sys; sys.exit(1)"],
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
        # Forge verdict PASSED and recompute a matching SHA-256 digest.
        art["verdict"] = VERDICT_PASSED
        art["content_digest"] = compute_content_digest(art)
        with self.assertRaises(ArtifactError):
            verify_artifact(art)

    def test_rejects_excessive_plan_check_count(self) -> None:
        checks = [
            {"id": f"c-{i}", "description": "d", "command": [sys.executable, "--version"]}
            for i in range(MAX_PLAN_CHECKS + 1)
        ]
        with self.assertRaises(PlanError):
            parse_plan_dict(
                {"schema_version": "1.0", "name": "huge", "checks": checks},
                project_root=self.root,
            )

    def test_rejects_windows_absolute_and_unc_cwd(self) -> None:
        for bad in ("C:\\Windows", "D:/temp", "\\\\server\\share"):
            with self.assertRaises(PathSecurityError):
                validate_relative_cwd(self.root, bad)

    def test_strips_bidi_and_bare_carriage_return(self) -> None:
        raw = "PASS\rFAIL\u202espoof\r\nok"
        cleaned = strip_terminal_controls(raw)
        self.assertNotIn("\u202e", cleaned)
        self.assertNotIn("\r", cleaned)
        self.assertIn("\nok", cleaned)

    def test_plan_preview_and_unauthorized_replay_do_not_execute_marker(self) -> None:
        marker = self.root / "executed.marker"
        plan_file = self.root / "proofrun.toml"
        exe = sys.executable.replace("\\", "/")
        plan_file.write_text(
            f'schema_version = "1.0"\n'
            f'name = "marker"\n'
            f'[[checks]]\n'
            f'id = "touch"\n'
            f'description = "Create marker file"\n'
            f'command = ["{exe}", "-c", "import pathlib; pathlib.Path(\'{marker.name}\').write_text(\'ran\')"]\n',
            encoding="utf-8",
        )
        r_plan = subprocess.run(
            [sys.executable, "-m", "proofrun", "plan"],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_plan.returncode, EXIT_PASSED)
        self.assertFalse(marker.exists(), "proofrun plan must never execute commands")

        # Run once to produce an artifact, then remove marker and test unauthorized replay
        art_path = self.root / "art.json"
        subprocess.run(
            [sys.executable, "-m", "proofrun", "check", "--output", str(art_path)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertTrue(marker.exists())
        marker.unlink()

        r_rep = subprocess.run(
            [sys.executable, "-m", "proofrun", "replay", str(art_path)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_rep.returncode, EXIT_AUTHORIZATION_REQUIRED)
        self.assertFalse(marker.exists(), "unauthorized replay must never execute commands")


if __name__ == "__main__":
    unittest.main()
