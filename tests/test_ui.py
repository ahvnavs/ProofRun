"""Tests for ProofRun's zero-dependency terminal evidence explorer (`proofrun ui`)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrun.artifact import build_artifact
from proofrun.baseline import set_baseline
from proofrun.constants import EXIT_PASSED
from proofrun.executor import execute_check
from proofrun.plan import parse_plan_dict
from proofrun.repo import inspect_environment, inspect_repository
from proofrun.storage import get_project_storage_dir, save_run_artifact
from proofrun.ui import (
    _resolve_theme,
    render_baselines,
    render_failure_inspector,
    render_history,
    render_overview,
    render_run_inspector,
)


class TestTerminalExplorer(unittest.TestCase):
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

    def test_empty_state_overview(self) -> None:
        out = render_overview(self.root, theme="mono")
        self.assertIn("No verification runs recorded yet", out)

    def test_corrupted_artifact_is_disclosed_not_hidden(self) -> None:
        runs_dir = get_project_storage_dir(self.root)
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "corrupt.json").write_text("{not-json", encoding="utf-8")
        out = render_history(self.root, theme="mono")
        self.assertIn("corrupt.json", out)

    def test_failure_inspector_sanitizes_terminal_controls(self) -> None:
        plan = parse_plan_dict(
            {
                "schema_version": "1.0",
                "name": "ui-fail",
                "checks": [
                    {
                        "id": "bad",
                        "description": "prints ANSI and bidi",
                        "command": [
                            sys.executable,
                            "-c",
                            "import sys; print('\\x1b[31mRED\\x1b[0m\\u202espoof'); sys.exit(1)",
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
        set_baseline(self.root, "stable", art["run_id"])

        out = render_failure_inspector(art, theme="mono")
        self.assertNotIn("\x1b[", out)
        self.assertNotIn("\u202e", out)
        self.assertIn("RED", out)
        self.assertIn("stable", render_baselines(self.root, theme="mono"))
        self.assertIn("FAILED", render_run_inspector(art, theme="mono"))

    def test_no_color_env_forces_mono_theme(self) -> None:
        old = os.environ.get("NO_COLOR")
        os.environ["NO_COLOR"] = "1"
        try:
            self.assertEqual(_resolve_theme("dark"), "mono")
        finally:
            if old is None:
                os.environ.pop("NO_COLOR", None)
            else:
                os.environ["NO_COLOR"] = old

    def test_cli_ui_snapshot_non_interactive(self) -> None:
        r = subprocess.run(
            [sys.executable, "-m", "proofrun", "ui", "--snapshot", "--theme", "mono", "--view", "overview"],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(r.returncode, EXIT_PASSED)
        self.assertIn("ProofRun Evidence Explorer", r.stdout)


if __name__ == "__main__":
    unittest.main()
