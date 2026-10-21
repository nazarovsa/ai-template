---
name: run-tasks
description: >
  Run ai-flow/run_tasks.py for a feature, linked milestone, or next task. Use when the user wants to
  execute tasks, run the next task, or start the orchestrator.
---

# run-tasks

Route execution of the task runner to the `task-runner` subagent.

1. Determine the scope: a **feature**, a **milestone** from `MILESTONES.md`, or the **next task**.
   If the target is unclear, inspect `ai-flow/docs/tasks/` and the roadmap.
2. Delegate to the **task-runner** subagent (using the current client's subagent mechanism), passing the feature and the mode
   (whole feature, milestone, or next task) plus any `--agent` / `--model` / `--max-parallel` override the user
   requested.
3. Report tasks, archive moves, verification, commits and blockers. Include each task's measured ASCII
   time chart from its `reports/<task>.md`; include the feature/milestone verification chart.
4. If a feature finished but its folder is still in the root of `tasks/` (it happens after interactive
   runs), sweep it: `python ai-flow/run_tasks.py --archive-completed`.

This skill is thin — all logic lives in the `task-runner` subagent. Do not invoke `run_tasks.py` inline
here.

The runner commits with `git add -A` and refuses to start on a dirty tree. Interactive execution
(pointing Claude at one task file, committing in TDD order) stays the default for day-to-day work —
`ai-flow/docs/prompts/PROMT_AGENT.md` covers both modes.
