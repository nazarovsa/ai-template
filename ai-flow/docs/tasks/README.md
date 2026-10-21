# Tasks (grouped by feature)

Tasks are grouped per improvement (feature or fix — same thing here). One folder = one improvement:

```
ai-flow/docs/tasks/
├── MILESTONES.md                       # roadmap above the features — only for multi-feature initiatives
├── YYYYMMddHHmm_FEATURE_NAME/          # FEATURE_NAME — kebab-case name of the improvement
│   ├── README.md                       # DesignReview of the improvement (template below)
│   ├── YYYYMMddHHmm_TASK_SUMMARY.md    # one task per file; TASK_SUMMARY — ≤5 English words, kebab-case
│   ├── NOTES.md                        # feature notes — executing agents append (do not pre-create)
│   ├── reports/                        # measured ASCII time chart for each completed task
│   └── done/                           # completed task files are MOVED here
└── done/                               # archive of FULLY completed features
    └── YYYYMMddHHmm_FEATURE_NAME/
```

- `YYYYMMddHHmm` — timestamp. Get it with `date +%Y%m%d%H%M` (Git Bash) or
  `Get-Date -Format yyyyMMddHHmm` (PowerShell).
- Execution order = filename order (timestamp prefix ⇒ chronological); `Depends on:` refines it.
- `README.md` and `NOTES.md` inside a feature folder are **not** tasks — the former is the
  DesignReview, the latter is the feature notes (below).
- Task title = the first `#` heading in the file.
- `done/` at the root of `tasks/` is the **archive**, not a feature: once all of a feature's tasks have
  moved into its own `done/` (and, under `unit_of_work: feature`, the verification pass is green), the
  whole feature folder moves into `tasks/done/<feature>/`. Task discovery ignores the archive, but
  dependencies on archived tasks are still resolved. Never name a feature `done`.
- **A feature with deferred tasks is NOT archived.** A task parked in a subfolder other than `done/`
  (e.g. `after-prod/202609012227_config-cleanup.md`) is hidden from the runner on purpose — task
  discovery globs only the feature's top level — but it is still unfinished work. Both the sweep and
  the hook skip such a feature, so it stays visible in the root of `tasks/` until that task is done.
  Its passed verification is pinned by `Verified tasks:` in `ai-flow/docs/reports/<feature>-verification.md`:
  the runner does not re-verify the feature until its `done/` set changes (a deferred task finished by
  hand triggers one more pass, then the archive).
- **Archiving is a command, not a chore:** `python ai-flow/run_tasks.py --archive-completed` sweeps
  every fully finished (and, under `unit_of_work: feature`, verified) feature into the archive and
  exits (no agent is started). The orchestrator does it automatically per feature; after an
  *interactive* run it is on the executor, so run the sweep at the end of a task. The `SessionStart`
  hook `ai-flow/hooks/check_task_archive.py` reports features that are finished but still sitting in
  the root (config: `ai-flow/hooks/hooks.config.json` → `task_archive`).
- `MILESTONES.md` — key milestones of a **multi-feature initiative**: goal, coverage, member features,
  exit criteria, status, and the checkpoint task that closes each one. Planning lives here rather than
  in a feature folder, because a completed feature folder ends up in the archive. Format and rules:
  `../prompts/PROMT_TASKS.md` §11. A one-off feature or fix does not need this file.
- Author improvements with the `/new-task` skill (`task-author` subagent) or
  `../prompts/PROMT_TASKS.md` directly.
- After a feature ships, its functionality is documented in `../specs/<feature>/` — `README.md`
  (target) and `IMPLEMENTED.md` (as-built), written by the manual doc sync (`/sync-docs`) over the
  commits after `../DOCS_SYNCED_AT`. The task flow writes only the code-bound docs: changelog,
  `patterns/domain-rules`, bot command READMEs.
- The feature `README.md` here remains the original **planning DesignReview**, including when its
  folder moves to `done/`, and is never edited. The separate **factual service Design Review** lives
  in each service's own `README.md` next to its code; the doc sync updates only the parts whose facts
  changed. Its required contents are in `../prompts/PROMT_AGENT.md`, the sync in `PROMT_SERENA.md`.

## Execution

Two modes, both driven by `../prompts/PROMT_AGENT.md`:

**Interactive (default)** — you point Claude at a single task file.

- The executor commits, following the TDD commit order in `AGENTS.md` (red tests first, then the
  implementation, then docs). No `<promise>COMPLETE</promise>` marker. Build AND tests are green
  before the task is done, exactly like a single-task orchestrated run.
- The executor moves the task file into the feature's `done/` subfolder after the final commit, then
  runs `python ai-flow/run_tasks.py --archive-completed` to sweep the feature into `tasks/done/` once
  it was the last task.

**Orchestrated** — `ai-flow/run_tasks.py` runs pending tasks unattended (config: `ai-flow/agents.yml`).

```bash
python ai-flow/run_tasks.py                             # every pending task
python ai-flow/run_tasks.py --feature manual-traffic    # only matching feature folders
python ai-flow/run_tasks.py --milestone M4              # linked features, one final verification
python ai-flow/run_tasks.py --task manual-source-job    # a single task, then stop
python ai-flow/run_tasks.py --max-parallel 4            # explicit parallel batches, up to 4 workers
python ai-flow/run_tasks.py --dry-run                   # show the plan, execute nothing
```

- The agent does NOT commit; the orchestrator commits each finished task. The agent signals success
  with `<promise>COMPLETE</promise>` — printed only when its gate is green.
- **Unit of work** (`unit_of_work: feature` by default): each task writes tests, runs
  `python ai-flow/scoped_build.py` on changed projects/modules and appends feature notes, without
  running the suite or writing docs. `--feature` runs full build/tests once at the end; a green
  pass then writes the code-bound docs and archives it. `--milestone Mx` executes its linked features
  in order and runs the full gate and code-bound docs once after all member tasks. `Manual gates:` pause before production work;
  `--allow-manual-gate <folder>` resumes one exact feature after separate authorization. The gate starts one isolated
  PostgreSQL/MariaDB/RabbitMQ stack and removes it afterward. Production exit criteria still need
  separate evidence. A `--task` run tests its task and writes its code-bound docs. The runner writes measured time
  charts in `reports/<task>.md`; unmarked agent time stays unclassified.
- The runner commits with `git add -A`, so it refuses to start on a dirty tree unless you pass
  `--allow-dirty`. Commit or stash your own work first.
- Drive it through the `/run-tasks` skill (`task-runner` subagent) rather than by hand when you want
  scope resolution and a report.
- In CI: `.github/workflows/ai-flow-tasks.yml` runs the same orchestrator on manual dispatch and opens
  a PR against `main`.

### Parallel batches

Ready tasks of ONE feature that mutually declare each other in `Parallel with:` run as one atomic
batch: each worker gets its own detached git worktree from the same base commit, does not touch the
shared docs (`AGENTS.md`, the changelog, `ai-flow/docs/specs/`, `.serena/memories/`, and the task
Markdown incl. `NOTES.md`), and the successful workers' commits are cherry-picked in task-filename
order into an integration worktree; one integration pass reconciles them and writes the shared docs,
then the main branch is fast-forwarded atomically. A failed batch leaves the main worktree untouched —
a finished-but-unmerged batch survives as branch `ai-flow/recover-<task>`.

Requires a clean git worktree and `git.auto_commit: true`; declare `Parallel with:` only after
checking write-set safety (`../prompts/PROMT_TASKS.md` §3). Configure the batch size cap in
`ai-flow/agents.yml` → `parallel.max_workers` (default 2) or override per run with `--max-parallel`
(`0`/`1` disables parallel execution); `--task` runs are always sequential.


## Feature `README.md` template (DesignReview)

A quick-glance overview of the improvement: essence, value, architecture.

```markdown
# <Feature Name>

- Type: feature | fix
- Created: YYYY-MM-DD HH:MM
- Status: planned | in-progress | done

## Summary
<the global point: what and why, 2–4 sentences>

## Value
<user / business / system value>

## Architecture
<affected components, approach, data flow, key decisions>

## Scope
- In scope: <what is included>
- Out of scope: <what is not>

## Tasks
- [ ] YYYYMMddHHmm_task-summary — <one line>

## Acceptance
<how we know the improvement is done — MUST include: after every task `dotnet build DevDadBot.sln` is
 green, and after the whole feature `dotnet test DevDadBot.sln --no-build` is green too (checked by
 the feature verification pass under `unit_of_work: feature`, or by each task itself otherwise);
 for service changes, the services whose Design Review the doc sync must refresh are named>
```

## Task file template

```markdown
# <Task title>

## Overview
<what and why>

## Context
- Memories: <patterns/<name> the task needs>
- Specs: <spec file § section, if one exists>
- Code: <3–7 files/symbols to follow or extend, each with why>

## Changes
### 1. <action>
**File**: `path/to/File.cs`
<signatures / structures / schemas — enough to implement without guessing>

## Dependencies
- Depends on: <other task file name in this folder | none>
- Parallel with: <mutually declared peer task filenames in this folder | none>

## Test Cases
**Test file**: `tests/DevDadBot.UnitTests/<Area>/<Subject>Tests.cs`
**Test doubles**: <every mocked dependency and what it returns — or "none (pure logic)">

| # | Case | Arrange | Act | Assert |
|---|------|---------|-----|--------|
| 1 | <hot path> | <concrete values> | <call> | <concrete expected result> |
| 2 | <corner case> | ... | ... | ... |

## Commit order (TDD)
1. <contracts/options/docs + red tests> — commit
2. <implementation → green> — build, commit
3. <README/docs> — commit

## Acceptance Criteria
1. [ ] <verifiable criterion>
N. [ ] `dotnet build DevDadBot.sln` is green; `dotnet test DevDadBot.sln --no-build` too, when this
       task runs on its own (interactive, or orchestrated `--task`) rather than inside a feature run

## Risks
- <risk> — <mitigation>
```

The `## Context` map is mandatory (`../prompts/PROMT_TASKS.md` §6a) — it is the executing agent's
reading list, written down by whoever authored the task so it is not rediscovered from scratch.

The `## Test Cases` section is mandatory and written **before** the implementation. What gets mocked
follows this repo's convention, not a blanket "mock everything" rule — see `../prompts/PROMT_TASKS.md`
§6: domain aggregates and pure calculators/derivers are tested directly with no doubles; jobs,
use-cases and handlers get their dependencies substituted with NSubstitute. Anything needing a real
database, CRM or network is out of scope for this section.
