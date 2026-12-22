"""Independent audit regression tests for baselines, comparison, and release gates."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrun.artifact import build_artifact
from proofrun.baseline import set_baseline, show_baseline
from proofrun.compare import compare_artifacts
from proofrun.constants import EXIT_PASSED, MAX_PLAN_INPUT_BYTES
from proofrun.errors import PlanError, StorageError
from proofrun.executor import execute_check
from proofrun.gate import GATE_FAIL, ReleasePolicy, evaluate_gate, load_policy
from proofrun.plan import parse_plan_dict
from proofrun.repo import inspect_environment, inspect_repository
from proofrun.storage import save_run_artifact


class TestRegressionAndGatesAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.storage_tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("PROOFRUN_HOME")
        os.environ["PROOFRUN_HOME"] = self.storage_tmp.name
        self.env = os.environ.copy()
        src_dir = str(Path(__file__).resolve().parent.parent / "src")
        existing = self.env.get("PYTHONPATH", "")
        self.env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing}" if existing else src_dir

    def tearDown(self) -> None:
        if self.old_home is None:
            os.environ.pop("PROOFRUN_HOME", None)
        else:
            os.environ["PROOFRUN_HOME"] = self.old_home
        self.storage_tmp.cleanup()
        self.tmp.cleanup()

    def test_policy_rejects_duplicate_required_ids(self) -> None:
        p = self.root / "dup.toml"
        p.write_text(
            'schema_version = "1.0"\nname = "dup"\nrequired_check_ids = ["a", "a"]\n',
            encoding="utf-8",
        )
        with self.assertRaises(PlanError):
            load_policy(p)

    def test_policy_rejects_non_hex_approved_plan_digest(self) -> None:
        p = self.root / "badhex.toml"
        p.write_text(
            'schema_version = "1.0"\nname = "hex"\napproved_plan_digest = "' + ("z" * 64) + '"\n',
            encoding="utf-8",
        )
        with self.assertRaises(PlanError):
            load_policy(p)

    def test_policy_rejects_oversized_file(self) -> None:
        p = self.root / "big.toml"
        p.write_text('schema_version = "1.0"\nname = "big"\n# ' + ("x" * (MAX_PLAN_INPUT_BYTES + 10)), encoding="utf-8")
        with self.assertRaises(PlanError):
            load_policy(p)

    def test_required_check_marked_optional_fails_gate(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "opt",
                "checks": [
                    {
                        "id": "security-scan",
                        "description": "downgraded to optional",
                        "command": [sys.executable, "-c", "pass"],
                        "required": False,
                    },
                    {
                        "id": "unit",
                        "description": "required unit",
                        "command": [sys.executable, "-c", "pass"],
                        "required": True,
                    },
                ],
            },
            project_root=self.root,
        )
        results = [execute_check(c, self.root) for c in plan.checks]
        repo = inspect_repository(self.root)
        art = build_artifact(
            plan=plan, results=results, repo_before=repo, repo_after=repo, environment=inspect_environment()
        )
        policy = ReleasePolicy(name="strict", required_check_ids=("security-scan",))
        record = evaluate_gate(art, policy=policy)
        self.assertEqual(record["verdict"], GATE_FAIL)

    def test_non_execution_during_baseline_compare_and_gate(self) -> None:
        marker = self.root / "audit.marker"
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "marker",
                "checks": [
                    {
                        "id": "touch",
                        "description": "creates marker",
                        "command": [
                            sys.executable,
                            "-c",
                            f"import pathlib; pathlib.Path('{marker.name}').write_text('ran')",
                        ],
                    }
                ],
            },
            project_root=self.root,
        )
        res = execute_check(plan.checks[0], self.root)
        repo = inspect_repository(self.root)
        art = build_artifact(
            plan=plan, results=[res], repo_before=repo, repo_after=repo, environment=inspect_environment()
        )
        save_run_artifact(self.root, art)
        self.assertTrue(marker.exists())
        marker.unlink()

        set_baseline(self.root, "stable", art["run_id"])
        self.assertFalse(marker.exists())
        show_baseline(self.root, "stable")
        self.assertFalse(marker.exists())
        compare_artifacts(art, art)
        self.assertFalse(marker.exists())
        evaluate_gate(art, baseline=art, policy=ReleasePolicy(require_no_regressions=True))
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
