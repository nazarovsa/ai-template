"""Portable installation and consistency of the two bundled clients."""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("flow_init", ROOT / "ai-flow/init.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def install(target, *args):
    result = subprocess.run([sys.executable, str(ROOT / "ai-flow/init.py"), "init",
                             "--target", str(target), "--no-serena", *args],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return result


class TemplateInstallationTests(unittest.TestCase):
    def test_fresh_install_has_both_clients_core_templates_and_no_foreign_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            install(target, "--comm-lang", "ru")
            self.assertIn("Communication language: Russian", (target / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIn("@AGENTS.md", (target / "CLAUDE.md").read_text(encoding="utf-8"))
            for rel in installer.MANIFEST:
                self.assertTrue((target / rel).is_file(), rel)
            for rel in (".codex/config.toml", ".codex/hooks.json", ".claude/settings.json",
                        "ai-flow/docs/core_templates/backend_template.md",
                        "ai-flow/docs/core_templates/frontend_template.md"):
                self.assertTrue((target / rel).is_file(), rel)
            self.assertFalse((target / "ai-flow/docs/core_templates/go_backend_template.md").exists())
            self.assertFalse((target / "ai-flow/docs/DOCS_SYNCED_AT").exists())
            result = subprocess.run([sys.executable, "ai-flow/run_tasks.py", "--help"],
                                    cwd=target, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--milestone", result.stdout)
            hook = subprocess.run([sys.executable, "ai-flow/hooks/check_memory_sync.py"],
                                  input="{}", cwd=target, capture_output=True, text=True, timeout=15)
            self.assertEqual(hook.returncode, 0, hook.stderr)
            self.assertNotIn("drift", hook.stdout)

    def test_reinstall_preserves_rules_custom_configs_and_does_not_duplicate_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / ".codex").mkdir()
            (target / ".claude").mkdir()
            rules = "# Existing project rules\nKeep this content.\n"
            (target / "AGENTS.md").write_text(rules, encoding="utf-8")
            (target / ".codex/config.toml").write_text(
                '# user comment\nmodel = "custom"\n[mcp_servers.serena]\ncommand = "custom-serena"\n', encoding="utf-8")
            settings = {"permissions": {"deny": ["Bash(custom)"]}, "hooks": {"SessionStart": [
                {"hooks": [{"type": "command", "command": "echo user-hook"}]}]}}
            (target / ".claude/settings.json").write_text(json.dumps(settings), encoding="utf-8")
            install(target)
            before = (target / ".codex/config.toml").read_text(encoding="utf-8")
            install(target)
            self.assertEqual(before, (target / ".codex/config.toml").read_text(encoding="utf-8"))
            self.assertEqual(rules, (target / "AGENTS.md").read_text(encoding="utf-8"))
            config = tomllib.loads(before)
            self.assertEqual(config["model"], "custom")
            self.assertEqual(config["mcp_servers"]["serena"]["command"], "custom-serena")
            self.assertEqual(set(config["agents"]), {"prd-author", "task-author", "doc-keeper", "task-runner"})
            for rel in (".claude/settings.json", ".codex/hooks.json"):
                data = json.loads((target / rel).read_text(encoding="utf-8"))
                commands = [h["command"] for g in data["hooks"]["SessionStart"] for h in g["hooks"]]
                for command in installer.HOOK_COMMANDS:
                    self.assertEqual(commands.count(command), 1, (rel, command))
                if rel.startswith(".claude"):
                    self.assertIn("echo user-hook", commands)
                    self.assertEqual(data["permissions"], settings["permissions"])

    def test_role_and_skill_parity_and_all_registrations(self):
        config = tomllib.loads((ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
        claude_roles = {p.stem for p in (ROOT / ".claude/agents").glob("*.md")}
        self.assertEqual(set(config["agents"]), claude_roles)
        for name, role in config["agents"].items():
            claude = (ROOT / f".claude/agents/{name}.md").read_text(encoding="utf-8")
            body = re.split(r"^---\s*$", claude, flags=re.M)[2].strip()
            codex = tomllib.loads((ROOT / ".codex" / role["config_file"]).read_text(encoding="utf-8"))
            self.assertEqual(codex["developer_instructions"].strip(), body, name)
        for p in (ROOT / ".claude/skills").glob("*/SKILL.md"):
            self.assertEqual(p.read_bytes(), (ROOT / ".agents/skills" / p.parent.name / "SKILL.md").read_bytes())
        self.assertEqual(json.loads((ROOT / ".claude/settings.json").read_text())["hooks"],
                         json.loads((ROOT / ".codex/hooks.json").read_text())["hooks"])

    def test_archive_hook_ignores_notes_reports_superseded_but_keeps_deferred_work(self):
        spec = importlib.util.spec_from_file_location("archive_hook", ROOT / "ai-flow/hooks/check_task_archive.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp)
            feature = tasks / "feature"
            for folder in ("done", "reports", "superseded"):
                (feature / folder).mkdir(parents=True)
                (feature / folder / "a.md").write_text("# Report or task", encoding="utf-8")
            (feature / "NOTES.md").write_text("# Notes", encoding="utf-8")
            self.assertEqual(hook.completed_but_unarchived(tasks), [("feature", 1)])
            (feature / "after-prod").mkdir()
            (feature / "after-prod/later.md").write_text("# Later", encoding="utf-8")
            self.assertEqual(hook.completed_but_unarchived(tasks), [])


if __name__ == "__main__":
    unittest.main()
