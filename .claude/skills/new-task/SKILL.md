---
name: new-task
description: >
  Author a new feature/fix folder of tasks under ai-flow/docs/tasks/ from a requirement or a spec.
  Use when the user wants to create, write up, or decompose a task/feature/fix into executable tasks.
---

# new-task

Route task authoring to the `task-author` subagent.

1. Read `ai-flow/docs/prompts/PROMT_TASKS.md` for the decomposition rules, folder layout, and formats.
2. Delegate to the **task-author** subagent (using the current client's subagent mechanism), passing the user's requirement and any
   referenced spec (`ai-flow/docs/specs/...`).
3. Report the created feature folder `ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/` — its DesignReview
   `README.md` and the task files inside (each with its `## Context` map and `## Test Cases`), with the
   dependency order — plus, for a multi-feature initiative, the milestone it belongs to and the state
   of `ai-flow/docs/tasks/MILESTONES.md` (`PROMT_TASKS.md` §11).

This skill is thin — all logic lives in the `task-author` subagent. Do not author tasks inline here.

Tasks are executed afterwards either interactively — the executor commits in TDD order and moves the
finished file into `done/` — or unattended via `/run-tasks`. Both follow
`ai-flow/docs/prompts/PROMT_AGENT.md`.
