"""Milestone selection, scoped compilation, timing, and shared test-stack lifecycle."""

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

FLOW = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_tasks_scope", FLOW / "run_tasks.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

from scoped_build import build_commands
from timing import RunTiming, ascii_chart


class ScopeExecutionTests(unittest.TestCase):
    def test_milestone_runs_two_features_then_one_final_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            flow = root / "ai-flow"
            flow.mkdir()
            for name in ("run_tasks.py", "timing.py"):
                shutil.copy2(FLOW / name, flow / name)
            tasks = flow / "docs" / "tasks"
            tasks.mkdir(parents=True)
            (tasks / "MILESTONES.md").write_text(
                "## M1 — test\n- Features: [A](001_first/README.md) → "
                "[B](002_second/README.md)\n"
                "- Manual gates: [B](002_second/README.md)\n", encoding="utf-8")
            for feature in ("001_first", "002_second"):
                folder = tasks / feature
                folder.mkdir()
                (folder / "README.md").write_text(f"# {feature}\n", encoding="utf-8")
                (folder / f"{feature}_task.md").write_text(
                    f"# {feature} task\nDepends on: none\n", encoding="utf-8")
            prompts = flow / "docs" / "prompts"
            prompts.mkdir()
            (prompts / "PROMT_AGENT.md").write_text("# Agent\n", encoding="utf-8")
            (prompts / "PROMT_VERIFY.md").write_text("# Verify\n", encoding="utf-8")
            (root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
            (root / "fake_agent.py").write_text(
                "from pathlib import Path\nimport sys\n"
                "prompt = sys.stdin.read()\n"
                "root = Path.cwd()\n"
                "if 'This is ONE verification pass' in prompt:\n"
                "    (root / 'verified.txt').write_text('once', encoding='utf-8')\n"
                "else:\n"
                "    feature = prompt.split('Feature: ')[1].splitlines()[0]\n"
                "    (root / 'ai-flow' / 'docs' / 'tasks' / feature / 'NOTES.md').write_text('built', encoding='utf-8')\n"
                "print('<promise>COMPLETE</promise>')\n", encoding="utf-8")
            (flow / "agents.yml").write_text(
                "default_agent: fake\nunit_of_work: feature\n"
                "test_environment: {enabled: false}\n"
                "git: {enabled: false, auto_commit: false}\n"
                "agents: {fake: {command: 'python fake_agent.py', model: ''}}\n",
                encoding="utf-8")
            paused = subprocess.run(
                [sys.executable, str(flow / "run_tasks.py"), "--milestone", "M1"],
                cwd=root, capture_output=True, text=True, timeout=30)
            self.assertEqual(paused.returncode, 0, paused.stdout + paused.stderr)
            self.assertIn("[pause]", paused.stdout)
            self.assertFalse((root / "verified.txt").exists())
            result = subprocess.run(
                [sys.executable, str(flow / "run_tasks.py"), "--milestone", "M1",
                 "--allow-manual-gate", "002_second"],
                cwd=root, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((root / "verified.txt").read_text(encoding="utf-8"), "once")
            for feature in ("001_first", "002_second"):
                archived = tasks / "done" / feature
                self.assertTrue((archived / "done" / f"{feature}_task.md").exists())
                self.assertTrue((archived / "reports" / f"{feature}_task.md").exists())
            self.assertTrue((flow / "docs" / "reports" / "M1-verification.md").exists())

    def test_milestone_preserves_link_order_and_rejects_missing_feature(self):
        with tempfile.TemporaryDirectory() as temp:
            tasks = Path(temp)
            (tasks / "beta").mkdir()
            (tasks / "alpha").mkdir()
            (tasks / "MILESTONES.md").write_text(
                "## M4 — sample\n- Features: [B](beta/README.md) → [A](alpha/README.md)\n"
                "## M5 — later\n- Features: [C](charlie/README.md)\n", encoding="utf-8")
            self.assertEqual(runner.milestone_features(tasks, "M4"), ["beta", "alpha"])
            with self.assertRaisesRegex(ValueError, "missing feature"):
                runner.milestone_features(tasks, "M5")

    def test_verification_uses_verify_command_when_configured(self):
        agent = {"command": "codex effort=xhigh", "verify_command": "codex effort=high",
                 "model": "m"}
        self.assertEqual(runner.verification_agent(agent)["command"], "codex effort=high")
        self.assertEqual(agent["command"], "codex effort=xhigh")
        self.assertEqual(runner.verification_agent({"command": "claude"})["command"], "claude")

    def test_ready_parallel_group_is_selected_before_unpaired_task(self):
        solo = runner.Task("001_solo", "feature", "solo", "")
        left = runner.Task("002_left", "feature", "left", "",
                           parallel_with=["003_right"])
        right = runner.Task("003_right", "feature", "right", "",
                            parallel_with=["002_left"])
        self.assertEqual([t.id for t in runner.select_parallel_batch(
            [solo, left, right], [solo, left, right], 2)], ["002_left", "003_right"])

    def test_task_report_keeps_unclassified_time_visible(self):
        with tempfile.TemporaryDirectory() as temp:
            tasks = Path(temp)
            timing = RunTiming()
            timing.seconds = {"code": 90, "tests": 30, "unclassified": 15}
            task = runner.Task("001_task", "feature", "task", "")
            report = runner.write_task_report(task, timing, True, tasks)
            self.assertIn("Написание кода", report.read_text(encoding="utf-8"))
            self.assertIn("Без детализации", report.read_text(encoding="utf-8"))
            self.assertIn("2.2 мин", ascii_chart(timing.seconds))

    def test_scoped_build_targets_changed_projects_and_go_module(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "src" / "bot" / "bot.csproj"
            project.parent.mkdir(parents=True)
            project.write_text("", encoding="utf-8")
            module = root / "src" / "service" / "go.mod"
            module.parent.mkdir(parents=True)
            module.write_text("", encoding="utf-8")
            commands = build_commands(root, [Path("src/bot/Foo.cs"),
                                             Path("src/service/app/Foo.go")])
            self.assertEqual(commands[0][0], ["dotnet", "build", str(project)])
            self.assertEqual(commands[1], (["go", "build", "./..."], module.parent))
            self.assertEqual(build_commands(root, [Path("Directory.Build.props")])[0][0],
                             ["dotnet", "build"])



if __name__ == "__main__":
    unittest.main()
