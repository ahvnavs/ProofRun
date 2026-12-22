"""Tests for baseline management, artifact comparison, and declarative release gates."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrun.artifact import build_artifact
from proofrun.baseline import (
    list_baselines,
    resolve_baseline_artifact,
    set_baseline,
    show_baseline,
)
from proofrun.compare import (
    CMP_ADDED,
    CMP_CHANGED_DEFINITION,
    CMP_NEWLY_FAILING,
    CMP_NEWLY_PASSING,
    CMP_REMOVED,
    CMP_UNCHANGED_PASSING,
    compare_artifacts,
)
from proofrun.constants import EXIT_FAILED, EXIT_INCOMPLETE, EXIT_PASSED
from proofrun.errors import ArtifactError, PlanError, StorageError
from proofrun.executor import execute_check
from proofrun.gate import (
    GATE_FAIL,
    GATE_INCONCLUSIVE,
    GATE_PASS,
    ReleasePolicy,
    evaluate_gate,
    load_policy,
)
from proofrun.plan import parse_plan_dict
from proofrun.repo import inspect_environment, inspect_repository
from proofrun.storage import save_run_artifact


class TestBaselinesCompareAndGates(unittest.TestCase):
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

    def _run_plan(self, name: str, checks: list[dict]) -> dict:
        plan = parse_plan_dict(
            {"schema_version": "1.0", "name": name, "checks": checks},
            project_root=self.root,
        )
        results = [execute_check(spec, self.root) for spec in plan.checks]
        repo = inspect_repository(self.root)
        art = build_artifact(
            plan=plan,
            results=results,
            repo_before=repo,
            repo_after=repo,
            environment=inspect_environment(),
        )
        save_run_artifact(self.root, art)
        return art

    def test_baseline_lifecycle_and_no_silent_overwrite(self) -> None:
        art = self._run_plan(
            "demo",
            [{"id": "ok", "description": "pass", "command": [sys.executable, "-c", "pass"]}],
        )
        rec = set_baseline(self.root, "stable", art["run_id"])
        self.assertEqual(rec["name"], "stable")
        self.assertEqual(len(list_baselines(self.root)), 1)
        self.assertEqual(show_baseline(self.root, "stable")["artifact_digest"], art["content_digest"])

        with self.assertRaises(StorageError):
            set_baseline(self.root, "stable", art["run_id"], replace=False)

        art2 = self._run_plan(
            "demo",
            [{"id": "ok", "description": "pass", "command": [sys.executable, "-c", "pass"]}],
        )
        rec2 = set_baseline(self.root, "stable", art2["run_id"], replace=True)
        self.assertEqual(rec2["run_id"], art2["run_id"])
        resolved = resolve_baseline_artifact(self.root, "stable")
        self.assertEqual(resolved["run_id"], art2["run_id"])

    def test_compare_classifications_and_changed_definition(self) -> None:
        flag = self.root / "bug.flag"
        base_checks = [
            {"id": "always-ok", "description": "ok", "command": [sys.executable, "-c", "pass"]},
            {
                "id": "regresses",
                "description": "checks flag",
                "command": [sys.executable, "-c", "import pathlib, sys; sys.exit(1 if pathlib.Path('bug.flag').exists() else 0)"],
            },
            {"id": "removed-check", "description": "removed", "command": [sys.executable, "-c", "pass"]},
            {"id": "def-change", "description": "orig", "command": [sys.executable, "-c", "pass"]},
        ]
        base = self._run_plan("p", base_checks)

        flag.write_text("bug\n", encoding="utf-8")
        cand_checks = [
            {"id": "always-ok", "description": "ok", "command": [sys.executable, "-c", "pass"]},
            {
                "id": "regresses",
                "description": "checks flag",
                "command": [sys.executable, "-c", "import pathlib, sys; sys.exit(1 if pathlib.Path('bug.flag').exists() else 0)"],
            },
            {"id": "added-check", "description": "added", "command": [sys.executable, "-c", "pass"]},
            {"id": "def-change", "description": "changed", "command": [sys.executable, "-c", "print('x')"]},
        ]
        cand = self._run_plan("p", cand_checks)

        report = compare_artifacts(base, cand)
        by_id = {e["id"]: e["classification"] for e in report["checks"]}
        self.assertEqual(by_id["always-ok"], CMP_UNCHANGED_PASSING)
        self.assertEqual(by_id["regresses"], CMP_NEWLY_FAILING)
        self.assertEqual(by_id["removed-check"], CMP_REMOVED)
        self.assertEqual(by_id["added-check"], CMP_ADDED)
        self.assertEqual(by_id["def-change"], CMP_CHANGED_DEFINITION)

        # Reverse comparison shows improvement (NEWLY_PASSING)
        rev = compare_artifacts(cand, base)
        rev_by_id = {e["id"]: e["classification"] for e in rev["checks"]}
        self.assertEqual(rev_by_id["regresses"], CMP_NEWLY_PASSING)

    def test_strict_policy_validation_rejects_unknown_fields(self) -> None:
        p = self.root / "bad-policy.toml"
        p.write_text('schema_version = "1.0"\nname = "bad"\nunknown_flag = true\n', encoding="utf-8")
        with self.assertRaises(PlanError):
            load_policy(p)

    def test_gate_verdicts_pass_fail_inconclusive(self) -> None:
        flag = self.root / "bug.flag"
        checks = [
            {
                "id": "core",
                "description": "core check",
                "command": [sys.executable, "-c", "import pathlib, sys; sys.exit(1 if pathlib.Path('bug.flag').exists() else 0)"],
            }
        ]
        base = self._run_plan("g", checks)
        policy = ReleasePolicy(
            name="strict",
            require_all_required_pass=True,
            require_no_regressions=True,
            require_baseline=True,
            require_comparable_required=True,
            required_check_ids=("core",),
        )
        # Missing baseline -> INCONCLUSIVE
        g_inc = evaluate_gate(base, baseline=None, policy=policy)
        self.assertEqual(g_inc["verdict"], GATE_INCONCLUSIVE)

        # Passing baseline -> PASS
        g_pass = evaluate_gate(base, baseline=base, policy=policy)
        self.assertEqual(g_pass["verdict"], GATE_PASS)

        # Introduced regression -> FAIL
        flag.write_text("boom\n", encoding="utf-8")
        reg = self._run_plan("g", checks)
        g_fail = evaluate_gate(reg, baseline=base, policy=policy)
        self.assertEqual(g_fail["verdict"], GATE_FAIL)

        # Changed definition of required check -> INCONCLUSIVE
        flag.unlink()
        changed = self._run_plan(
            "g",
            [{"id": "core", "description": "changed", "command": [sys.executable, "-c", "print('changed')"]}],
        )
        g_chg = evaluate_gate(changed, baseline=base, policy=policy)
        self.assertEqual(g_chg["verdict"], GATE_INCONCLUSIVE)

    def test_cli_baseline_compare_and_gate_flow(self) -> None:
        base = self._run_plan(
            "cli-g",
            [{"id": "unit", "description": "unit", "command": [sys.executable, "-c", "pass"]}],
        )
        r_set = subprocess.run(
            [sys.executable, "-m", "proofrun", "baseline", "set", "stable", base["run_id"]],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(r_set.returncode, EXIT_PASSED)

        r_cmp = subprocess.run(
            [sys.executable, "-m", "proofrun", "compare", "--baseline", "stable", base["run_id"], "--json"],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(r_cmp.returncode, EXIT_PASSED)
        self.assertEqual(json.loads(r_cmp.stdout)["comparability"], "COMPARABLE")

        r_gate = subprocess.run(
            [sys.executable, "-m", "proofrun", "gate", base["run_id"], "--baseline", "stable", "--json"],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(r_gate.returncode, EXIT_PASSED)
        self.assertEqual(json.loads(r_gate.stdout)["verdict"], GATE_PASS)

        # Failing candidate -> gate returns EXIT_FAILED
        fail_art = self._run_plan(
            "cli-g",
            [{"id": "unit", "description": "unit", "command": [sys.executable, "-c", "import sys; sys.exit(1)"]}],
        )
        r_gfail = subprocess.run(
            [sys.executable, "-m", "proofrun", "gate", fail_art["run_id"], "--baseline", "stable"],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(r_gfail.returncode, EXIT_FAILED)


if __name__ == "__main__":
    unittest.main()
