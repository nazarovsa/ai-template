"""Unit tests for run_tasks.py: the `Depends on:` / `Parallel with:` parser, parallel batch selection,
the unit-of-work prompts, and feature bookkeeping (NOTES.md, unverified features).

Why a dedicated suite for one parser: it reads text written by people and agents, and every break
costs a derailed queue run. Two real failures it guards against:

* a parenthetical explanation (a format `PROMT_TASKS.md` itself suggests) turned into non-existent
  dependencies — the task was blocked forever;
* a long list wrapped onto the next line lost its tail SILENTLY — the queue did not fail, it ran in
  the wrong order, which is worse than a block.

Run without dependencies beyond PyYAML: `python -m unittest discover -s ai-flow/tests`
"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_RUN_TASKS = Path(__file__).resolve().parents[1] / "run_tasks.py"
_spec = importlib.util.spec_from_file_location("run_tasks", _RUN_TASKS)
_run_tasks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_run_tasks)

parse_deps = _run_tasks._parse_deps
parse_parallel_with = _run_tasks._parse_parallel_with
select_parallel_batch = _run_tasks.select_parallel_batch
Task = _run_tasks.Task

MARKER = "<promise>COMPLETE</promise>"


def _ctx(**extra):
    return {
        "tasks_dir": "ai-flow/docs/tasks",
        "specs_dir": "ai-flow/docs/specs",
        "memories_dir": ".serena/memories",
        "changelog_file": "ai-flow/docs/CHANGELOG.md",
        "agent_prompt": "ai-flow/docs/prompts/PROMT_AGENT.md",
        "verify_prompt": "ai-flow/docs/prompts/PROMT_VERIFY.md",
        "rules_file": "CLAUDE.md",
        "inline_memories": False,
        **extra,
    }


def _scaffold(root: Path, feature: str) -> Path:
    task_dir = root / "ai-flow" / "docs" / "tasks" / feature
    task_dir.mkdir(parents=True)
    (root / ".serena" / "memories").mkdir(parents=True)
    (root / "ai-flow" / "docs" / "specs").mkdir(parents=True)
    (root / "ai-flow" / "docs" / "prompts").mkdir(parents=True)
    (root / "CLAUDE.md").write_text("# Rules\nRULES-BODY\n", encoding="utf-8")
    (root / "ai-flow" / "docs" / "prompts" / "PROMT_AGENT.md").write_text("# Agent\n", encoding="utf-8")
    (root / "ai-flow" / "docs" / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    (task_dir / "README.md").write_text("# Feature\n", encoding="utf-8")
    return task_dir


class CompletionGateTests(unittest.TestCase):
    def test_echoed_prompt_does_not_complete_a_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            agent_script = root / "fake_agent.py"
            prompt = f"When done, print exactly:\n{MARKER}\nOnly after tests pass.\n"
            agent = {"command": f'"{sys.executable}" fake_agent.py'}

            for response, exit_code, expected in (
                ("print(sys.stdin.read())", 0, False),
                (f"print(sys.stdin.read()); print({MARKER!r})", 0, True),
                (f"print({MARKER!r}); print('Verification blocked: 2 failed')", 0, False),
                (f"print({MARKER!r}); print()", 0, True),
                (f"print({MARKER!r})", 1, False),
            ):
                with self.subTest(response=response, exit_code=exit_code):
                    agent_script.write_text(
                        f"import sys\n{response}\nsys.exit({exit_code})\n", encoding="utf-8"
                    )
                    self.assertEqual(
                        _run_tasks._invoke(
                            "test gate", [], lambda: prompt, agent, "", MARKER, 10,
                            dry_run=False, ctx={}, strict=True, repo_root=root,
                            ensure_changelog=False,
                        ),
                        expected,
                    )


class FeatureBookkeepingTests(unittest.TestCase):
    def test_readme_and_notes_are_not_tasks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir)
            feature = tasks_dir / "202601010000_feature"
            feature.mkdir()
            (feature / "README.md").write_text("# Feature\n", encoding="utf-8")
            (feature / "NOTES.md").write_text("# Feature notes\n", encoding="utf-8")
            (feature / "202601010001_run.md").write_text("# Run\n", encoding="utf-8")

            self.assertEqual(
                [task.id for task in _run_tasks.pending_tasks(tasks_dir)], ["202601010001_run"]
            )

    def test_feature_with_every_task_done_is_unverified(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir)
            closed = tasks_dir / "202601010000_closed"
            open_ = tasks_dir / "202601010010_open"
            (closed / "done").mkdir(parents=True)
            (open_ / "done").mkdir(parents=True)
            (closed / "NOTES.md").write_text("# notes\n", encoding="utf-8")
            (closed / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            (open_ / "done" / "202601010011_b.md").write_text("# B\n", encoding="utf-8")
            (open_ / "202601010012_c.md").write_text("# C\n", encoding="utf-8")

            self.assertEqual(_run_tasks.unverified_features(tasks_dir), ["202601010000_closed"])

    def test_recent_changelog_keeps_only_the_last_entries(self):
        changelog = "# Changelog\n\n## one\n- a\n---\n## two\n- b\n---\n## three\n- c\n---\n"
        recent = _run_tasks._recent_changelog(changelog, 2)
        self.assertNotIn("## one", recent)
        self.assertIn("## two", recent)
        self.assertIn("## three", recent)
        self.assertEqual(_run_tasks._recent_changelog(changelog, 0), "")


class PromptTests(unittest.TestCase):
    @staticmethod
    def task(task_id="202601010001_task", feature="202601010000_feature"):
        return Task(id=task_id, feature=feature, title=task_id, content="# Task\n", deps=[],
                    parallel_with=[])

    def build(self, root, **kwargs):
        return _run_tasks.build_prompt(self.task(), _ctx(**kwargs.pop("ctx", {})), MARKER,
                                       repo_root=root, **kwargs)

    def test_feature_unit_defers_tests_and_docs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")
            prompt = self.build(root, deferred=True)

            self.assertIn("Unit of work: feature", prompt)
            self.assertIn("do NOT run the suite", prompt)
            self.assertIn("python ai-flow/scoped_build.py", prompt)
            self.assertIn("Do NOT edit the changelog", prompt)
            self.assertIn("APPEND this task's entry to the feature notes", prompt)

    def test_task_unit_runs_tests_and_docs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")
            prompt = self.build(root, deferred=False)

            self.assertIn("Unit of work: task", prompt)
            self.assertIn("run the affected tests", prompt)
            self.assertIn("run the whole suite", prompt)
            self.assertIn("APPEND a factual changelog entry", prompt)
            self.assertIn("Do NOT write specs, IMPLEMENTED.md, service Design Reviews", prompt)

    def test_rules_file_is_embedded_unless_the_cli_loads_it(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")

            embedded = self.build(root, deferred=True)
            skipped = self.build(root, deferred=True, ctx={"embed_rules": False})

            self.assertIn("RULES-BODY", embedded)
            self.assertNotIn("RULES-BODY", skipped)
            self.assertIn("already loaded `CLAUDE.md`", skipped)

    def test_parallel_worker_leaves_shared_docs_to_integration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")
            prompt = self.build(root, deferred=True, parallel_worker=True)

            self.assertIn("## Isolated parallel-worker rules", prompt)
            self.assertIn("Instead of appending to `NOTES.md`", prompt)
            self.assertNotIn("APPEND this task's entry to the feature notes", prompt)

    def test_integration_pass_writes_one_note_per_batched_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")
            prompt = self.build(root, deferred=True, integration=True)

            self.assertIn("PER BATCHED TASK", prompt)
            self.assertNotIn("APPEND this task's entry to the feature notes", prompt)

    def test_marker_is_demanded_as_the_last_line_after_the_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _scaffold(root, "202601010000_feature")
            prompts = {
                "task": self.build(root, deferred=True),
                "milestone": _run_tasks.build_milestone_verify_prompt("M1", [], _ctx(), MARKER),
            }

            for name, prompt in prompts.items():
                with self.subTest(prompt=name):
                    self.assertIn("very last line of your output", prompt)
                    self.assertIn("after your report", prompt)

    def test_integration_task_follows_the_unit_of_work(self):
        task = self.task()
        feature_unit = _run_tasks._integration_task([task], {}, deferred=True, ctx=_ctx())
        task_unit = _run_tasks._integration_task([task], {}, deferred=False, ctx=_ctx())

        self.assertIn("Do NOT run the test suite", feature_unit.content)
        self.assertIn("verification pass writes the code-bound docs", feature_unit.content)
        self.assertIn("run its tests", task_unit.content)
        self.assertIn("changelog entry for each completed task", task_unit.content)


class ParseDepsTests(unittest.TestCase):
    def test_plain_reference(self):
        self.assertEqual(parse_deps("- Depends on: 202601010000_a\n"), ["202601010000_a"])

    def test_backticked_reference(self):
        self.assertEqual(parse_deps("- Depends on: `202601010000_a`\n"), ["202601010000_a"])

    def test_comma_separated(self):
        self.assertEqual(
            parse_deps("- Depends on: 202601010000_a, 202601010001_b\n"),
            ["202601010000_a", "202601010001_b"],
        )

    def test_parenthetical_comment_is_not_a_dependency(self):
        """Regression: `waiting on ['(the', 'IsRefundPending', 'field']` — the queue froze."""
        self.assertEqual(
            parse_deps(
                "- Depends on: `202601010000_a` (the `IsRefundPending` field in\n"
                "  `OrderSummaryData` on the backend)\n"
            ),
            ["202601010000_a"],
        )

    def test_wrapped_list_keeps_every_reference(self):
        """Regression: the tail wrapped onto the second line and was lost SILENTLY."""
        self.assertEqual(
            parse_deps(
                "- Depends on: `202601010000_a`, `202601010001_b`,\n"
                "  `202601010002_c`\n"
            ),
            ["202601010000_a", "202601010001_b", "202601010002_c"],
        )

    def test_prompt_template_format_with_trailing_prose(self):
        """The PROMT_TASKS format: `#X (artifact)` — must complete before this task."""
        self.assertEqual(
            parse_deps(
                "- **Depends on:** `#202601010000_a (the DbContext it creates)` "
                "— must complete before this task\n"
            ),
            ["202601010000_a"],
        )

    def test_next_bullet_is_not_swallowed(self):
        self.assertEqual(
            parse_deps("- Depends on: `202601010000_a`\n- Why: needs its aggregate.\n"),
            ["202601010000_a"],
        )

    def test_blank_line_ends_the_continuation(self):
        self.assertEqual(
            parse_deps("- Depends on: `202601010000_a`,\n\n  `202601010001_b`\n"),
            ["202601010000_a"],
        )

    def test_file_name_reference_drops_the_md_suffix(self):
        """Regression: a file name (`…_a.md`) never matched a stem and blocked the feature forever."""
        self.assertEqual(parse_deps("- Depends on: `202601010000_a.md`\n"), ["202601010000_a"])

    def test_file_name_reference_in_a_list_with_a_comment(self):
        self.assertEqual(
            parse_deps(
                "- Depends on: `202601010000_a.md`, `202601010001_b.md` (both change the contract)\n"
            ),
            ["202601010000_a", "202601010001_b"],
        )

    def test_substring_reference_with_dash(self):
        self.assertEqual(parse_deps("- Depends on: terminal-connection\n"), ["terminal-connection"])

    def test_none_variants(self):
        for text in ("none", "нет", "-", "N/A"):
            with self.subTest(text=text):
                self.assertEqual(parse_deps(f"- Depends on: {text}\n"), [])

    def test_russian_heading(self):
        self.assertEqual(parse_deps("- Зависит от: `202601010000_a`\n"), ["202601010000_a"])

    def test_missing_heading(self):
        self.assertEqual(parse_deps("# Task\n\n## Overview\ntext\n"), [])

    def test_blocks_line_is_not_a_dependency(self):
        self.assertEqual(
            parse_deps("- Depends on: none\n- Blocks: `202601010001_b`\n"),
            [],
        )


class ParseParallelWithTests(unittest.TestCase):
    def test_comma_separated_peers(self):
        self.assertEqual(
            parse_parallel_with(
                "- Parallel with: `202601010001_add-api`, `202601010002_add-ui`\n"
            ),
            ["202601010001_add-api", "202601010002_add-ui"],
        )

    def test_none(self):
        self.assertEqual(parse_parallel_with("- Parallel with: none\n"), [])

    def test_russian_heading(self):
        self.assertEqual(
            parse_parallel_with("- Параллельно с: `202601010001_add-api`\n"),
            ["202601010001_add-api"],
        )


class ParallelBatchTests(unittest.TestCase):
    @staticmethod
    def task(task_id, peers=(), deps=()):
        return Task(
            id=task_id, feature="202601010000_feature", title=task_id, content="",
            deps=list(deps), parallel_with=list(peers),
        )

    def test_mutual_ready_tasks_form_batch(self):
        left = self.task("202601010001_add-api", ["add-ui"])
        right = self.task("202601010002_add-ui", ["add-api"])
        self.assertEqual(
            [task.id for task in select_parallel_batch([left, right], [left, right], 2)],
            [left.id, right.id],
        )

    def test_without_declarations_the_first_ready_task_runs_alone(self):
        left = self.task("202601010001_add-api")
        right = self.task("202601010002_add-ui")
        self.assertEqual(select_parallel_batch([left, right], [left, right], 2), [left])

    def test_single_worker_limit_disables_batching(self):
        left = self.task("202601010001_add-api", ["add-ui"])
        right = self.task("202601010002_add-ui", ["add-api"])
        self.assertEqual(select_parallel_batch([left, right], [left, right], 1), [left])

    def test_asymmetric_declaration_is_rejected(self):
        left = self.task("202601010001_add-api", ["add-ui"])
        right = self.task("202601010002_add-ui")
        with self.assertRaisesRegex(ValueError, "must be mutual"):
            select_parallel_batch([left, right], [left, right], 2)

    def test_declared_peer_must_be_ready(self):
        left = self.task("202601010001_add-api", ["add-ui"])
        right = self.task("202601010002_add-ui", ["add-api"], ["foundation-task"])
        with self.assertRaisesRegex(ValueError, "not ready"):
            select_parallel_batch([left], [left, right], 2)

    def test_batch_must_fit_worker_limit(self):
        ids = ["202601010001_a-task", "202601010002_b-task", "202601010003_c-task"]
        tasks = [
            self.task(task_id, [other for other in ids if other != task_id])
            for task_id in ids
        ]
        with self.assertRaisesRegex(ValueError, "needs 3 workers"):
            select_parallel_batch(tasks, tasks, 2)


class ProjectPatchTests(unittest.TestCase):
    """Project-specific patches on top of the template's run_tasks.py — see ai-flow/agents.yml's
    `{scope}` commit placeholder, `--archive-completed` and the `after-prod/`-style deferred-task
    convention (ai-flow/docs/tasks/README.md)."""

    def test_scope_strips_the_timestamp_prefix(self):
        self.assertEqual(_run_tasks._scope("202608262209_manual-traffic-source"), "manual-traffic-source")
        self.assertEqual(_run_tasks._scope("20260826_short-ts"), "short-ts")

    def test_commit_task_formats_scope_without_keyerror(self):
        task = Task(id="202601010001_task", feature="202601010000_a-feature", title="Title",
                    content="", deps=[], parallel_with=[])
        git_cfg = {"message_template": "feat({scope}): {title}"}
        messages = []

        def record_message(message, *_):
            messages.append(message)
            return True

        # Runner TEMP can be inside the worktree; message formatting must never invoke real Git.
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
                _run_tasks, "_commit", side_effect=record_message):
            root = Path(temp_dir)
            self.assertTrue(_run_tasks.commit_task(task, git_cfg, repo_root=root))
        self.assertEqual(messages, ["feat(a-feature): Title"])

    def test_has_deferred_tasks_detects_a_parked_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            feature = Path(temp_dir)
            (feature / "after-prod").mkdir()
            (feature / "after-prod" / "202601020000_later.md").write_text("# Later\n", encoding="utf-8")
            self.assertTrue(_run_tasks._has_deferred_tasks(feature))

    def test_has_deferred_tasks_ignores_done_and_top_level_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            feature = Path(temp_dir)
            (feature / "done").mkdir()
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            (feature / "README.md").write_text("# Feature\n", encoding="utf-8")
            (feature / "NOTES.md").write_text("# Notes\n", encoding="utf-8")
            self.assertFalse(_run_tasks._has_deferred_tasks(feature))

    def test_has_deferred_tasks_ignores_superseded_tasks(self):
        # A superseded task is kept for history, not parked work: it must not block archival.
        with tempfile.TemporaryDirectory() as temp_dir:
            feature = Path(temp_dir) / "feature"
            (feature / "superseded").mkdir(parents=True)
            (feature / "superseded" / "202601010002_old.md").write_text("# Old\n", encoding="utf-8")
            self.assertFalse(_run_tasks._has_deferred_tasks(feature))
            self.assertEqual([], [t.id for t in _run_tasks.pending_tasks(feature.parent)
                                  if t.id == "202601010002_old"])

    def test_archive_completed_features_skips_unverified_under_feature_mode(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir)
            unverified = tasks_dir / "202601010000_unverified"
            (unverified / "done").mkdir(parents=True)
            (unverified / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")

            self.assertEqual(
                _run_tasks.archive_completed_features(tasks_dir, feature_mode=True), []
            )
            self.assertTrue(unverified.exists())
            self.assertFalse((tasks_dir / _run_tasks.DONE_DIR / unverified.name).exists())

    def test_archive_completed_features_archives_under_task_mode(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir)
            done_feature = tasks_dir / "202601010000_finished"
            (done_feature / "done").mkdir(parents=True)
            (done_feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")

            archived = _run_tasks.archive_completed_features(tasks_dir, feature_mode=False)

            self.assertEqual(archived, ["202601010000_finished"])
            self.assertFalse(done_feature.exists())
            self.assertTrue((tasks_dir / _run_tasks.DONE_DIR / "202601010000_finished").exists())

    def test_archive_completed_features_skips_deferred_tasks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir)
            feature = tasks_dir / "202601010000_has-deferred"
            (feature / "done").mkdir(parents=True)
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            (feature / "after-prod").mkdir()
            (feature / "after-prod" / "202601020000_later.md").write_text("# Later\n", encoding="utf-8")

            self.assertEqual(
                _run_tasks.archive_completed_features(tasks_dir, feature_mode=False), []
            )
            self.assertTrue(feature.exists())

    def test_verified_feature_with_deferred_tasks_is_not_reverified(self):
        # A feature parked behind manual-gate/ cannot be archived after its verification pass; the
        # passed report must take it off the unverified list, or a --feature run re-verifies forever.
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir) / "tasks"
            feature = tasks_dir / "202601010000_gated"
            (feature / "done").mkdir(parents=True)
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            (feature / "manual-gate").mkdir()
            (feature / "manual-gate" / "202601010002_enable.md").write_text("# Enable\n", encoding="utf-8")
            self.assertEqual(_run_tasks.unverified_features(tasks_dir), [feature.name])

            _run_tasks.write_verification_report(tasks_dir, feature.name, True, "chart",
                                                 verified_tasks=["202601010001_a"])

            self.assertEqual(_run_tasks.unverified_features(tasks_dir), [])
            self.assertTrue(feature.exists())

    def test_task_finished_after_verification_requires_a_new_pass(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir) / "tasks"
            feature = tasks_dir / "202601010000_gated"
            (feature / "done").mkdir(parents=True)
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            _run_tasks.write_verification_report(tasks_dir, feature.name, True, "chart",
                                                 verified_tasks=["202601010001_a"])

            (feature / "done" / "202601010002_enable.md").write_text("# Enable\n", encoding="utf-8")

            self.assertEqual(_run_tasks.unverified_features(tasks_dir), [feature.name])

    def test_report_without_verified_task_list_does_not_count(self):
        # Reports written before the task list existed prove nothing about the current done/ set.
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir) / "tasks"
            feature = tasks_dir / "202601010000_legacy"
            (feature / "done").mkdir(parents=True)
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            reports = tasks_dir.parent / "reports"
            reports.mkdir()
            (reports / f"{feature.name}-verification.md").write_text(
                f"# Verification report: {feature.name}\n\nResult: passed\n", encoding="utf-8")

            self.assertEqual(_run_tasks.unverified_features(tasks_dir), [feature.name])

    def test_archive_completed_sweeps_a_verified_feature_once_its_deferred_task_is_done(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tasks_dir = Path(temp_dir) / "tasks"
            feature = tasks_dir / "202601010000_gated"
            (feature / "done").mkdir(parents=True)
            (feature / "done" / "202601010001_a.md").write_text("# A\n", encoding="utf-8")
            _run_tasks.write_verification_report(tasks_dir, feature.name, True, "chart",
                                                 verified_tasks=["202601010001_a"])

            self.assertEqual(_run_tasks.archive_completed_features(tasks_dir, feature_mode=True),
                             [feature.name])


if __name__ == "__main__":
    unittest.main()
