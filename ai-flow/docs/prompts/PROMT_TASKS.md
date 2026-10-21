# Prompt: Decompose Requirements into AI-Executable Implementation Tasks

## System Prompt

```
You are a technical lead who decomposes feature requirements into self-contained
implementation tasks. Each task will be executed by an AI coding agent that has access
ONLY to the task text and the existing codebase. The agent has no access to
conversations, meetings, or context beyond what is written in the task.

Your goal: produce a set of tasks that are unambiguous, ordered by dependencies,
and contain enough detail for an agent to implement without asking questions.
```

## Input Template

```
Decompose the following requirements into implementation tasks.

### Context

1. **Requirements / Feature Description:**
   <what needs to be built>

2. **Current State:**
   <what already exists in the codebase that the new work builds on>
```

The tech stack, architecture and conventions are NOT pasted in — they live in `AGENTS.md` and the
Serena memories. Read them instead (§10).

## Task Generation Rules

### 0. Every Task Builds (overriding invariant)

**Each task must leave the whole solution compiling and its tests passing — a task is a COMPLETE
slice, not a fragment.** After a single agent finishes any one task in isolation,
the project build and test commands from `AGENTS.md` must both be green. This
invariant OVERRIDES pure layering (§1): if honoring it forces a bit more into one task, do that
rather than emit a task that ends on a red build.

Concretely, when decomposing:

- **A change and all its consumers ship together.** If a task changes a type, signature, interface,
  enum, DTO, EF configuration or a Refit contract, that SAME task updates every caller / implementer
  of it — nothing is left referencing the old shape. Never split "change the signature" and "fix its
  usages" into two tasks: the first would commit a non-compiling tree.
- **No forward references.** A task must not depend on a symbol, endpoint or option that a *later*
  task introduces. Either it already exists, or the task that creates it comes first via
  `Depends on:`, or this task includes a minimal real version of it.
- **Temporary seams must compile.** Staging work is fine, but the intermediate state still builds —
  a real default / adapter / feature toggle, not a `// TODO` leaving a dangling reference.
- **Tests ship inside the same task.** The `## Test Cases` rows are implemented in this task and pass
  at the end of it, not "once the next task lands".

The TDD commit order (§7) does not weaken this: the red-tests commit is an intermediate *commit*
inside the task, while the invariant is about the state of the tree when the **task** is finished.

**§0 is a decomposition invariant, not a promise of a per-task test run.** When a whole feature is run
by the orchestrator (no `--task`), the green-tests gate moves to the feature (`unit_of_work: feature`
in `ai-flow/agents.yml`, the default), or to all linked features when `--milestone Mx` is requested:
each task writes its tests and compiles changed projects/modules, and the whole suite runs once in
the final verification pass (`PROMT_VERIFY.md`). Interactive
execution and a single-task orchestrated run (`--task`) always run the suite per task, exactly as
before. Tasks are still cut so the suite *would* be green after every one of them — never plan "task 3
breaks it, task 5 fixes it". A sequence that relies on the deferred run turns the verification pass
into debugging and makes a single-task run fail.

State this expectation as the last Acceptance Criterion of every task (§7), and verify the whole set
respects it before emitting.

### 1. Vertical Slices, Not Layers

A task is a vertical slice of one behavior across all the layers it needs — domain, use-case,
persistence, transport, handler, wiring together. **Do not split a feature by layer**: every extra
task repeats the same fixed cost (context analysis, scoped build, NOTES entry — about 4–6 min of the
~13 min average task, measured over 198 task reports on 2026-10-20), and layer splits are the main
source of `Depends on:` chains that block parallel batches.

Split a feature into several tasks only when one of these holds:

- the slice would exceed the size bound of §2;
- the parts are independent and can run as a mutual `Parallel with:` batch (§3);
- a part is production-sensitive and needs its own Manual gate (§11) or separate operator evidence;
- the parts touch different services/stacks (e.g. a Go service and the .NET bot), each with its own
  build and tests.

A small feature is one task. A contract change plus every consumer it breaks is always one task (§0).

Within a task, implement the layers in the typical order of this codebase — adapt to the actual change:

```
Domain (aggregates, value objects, pure calculators/derivers)
  → AppServices (use-cases, options, mappers)
  → Persistence (EF configuration, migration)
  → API / transport (XlCrm.Host endpoints, Refit client contracts)
  → Bot (handler + matcher, jobs)
  → Wiring (DI registration, appsettings, README)
```

### 2. Atomicity

Each task should produce up to roughly 800 lines of new code and tests — completable in a single agent
session within `task_timeout` (`ai-flow/agents.yml`). There is no lower bound: do not split a slice
just because it is small. When a feature is larger, split it by behavior (one use case or scenario
per task), never by layer (§1).

### 3. Dependency Graph

Every task declares, referencing other task files **in the same feature folder** by file name (or a
substring):

- **Depends on:** a hard gate — must complete before this task, or `none`.
- **Parallel with:** the complete list of independent peer task filenames in the same feature, or
  `none`. Every declaration MUST be mutual: all members of a parallel group list all other members —
  a one-way declaration is invalid and stops the run rather than falling back to sequential order.

The graph must be a DAG. Present it as ASCII before the task list.

Order the tasks so that executing them one by one NEVER passes through a red build (§0): each task,
on top of all the ones before it, compiles and its tests pass. When the last task is done the feature
builds and runs as a whole — the last task must not be the one that "finally makes it compile".

**For every pair of ready tasks, check their write sets and contracts.** Mark all safe independent
pairs with mutual `Parallel with:` references. If no pair is safe, state the concrete shared file,
contract, or dependency in the DesignReview; do not default all tasks to `none` without checking.
Parallel peers MUST NOT:

- edit the same implementation or test files (the feature notes, changelog, spec and memory updates
  are left to the orchestrator's post-batch integration pass and the feature verification pass, and
  are not part of this write-set comparison);
- change/read one another's symbols, EF configuration, migrations, generated artifacts, or shared
  `appsettings.json` sections;
- require a particular integration order for correctness;
- rely on another peer's uncommitted result.

Each peer must remain a complete, independently buildable slice (§0). When safety is uncertain, omit
parallelism and express the relationship with `Depends on:` instead. The orchestrator runs parallel
peers in isolated git worktrees from the same base commit and integrates successful results
deterministically in task-filename order before atomically fast-forwarding the main branch; task
design must remain valid under that model. Parallel execution requires a clean git worktree and
enabled git auto-commits; these runtime prerequisites do not make an unsafe task split safe. A
declared group is atomic and is not split to fit the configured worker limit, so keep the group within
`parallel.max_workers` (`ai-flow/agents.yml`, currently 2) or explicitly plan the required operator
override (`--max-parallel`).

### 4. Detail Level

The agent cannot guess — be explicit. Every task type has mandatory content.

Design the smallest change that meets the requirement (the ponytail rules,
`.claude/skills/ponytail/SKILL.md`): reuse existing code and patterns, and put no option, config,
abstraction or "for later" extension into **Changes** that the requirement does not need. This trims
the design, never the requirement — everything the owner asked for stays in scope.

**Domain / pure logic:** full method signatures (`Select(IReadOnlyList<X> rows, DateTimeOffset utcNow) → IReadOnlyList<Y>`),
step-by-step algorithm with formulas, concrete numeric values (never "configurable" — state the value),
edge cases, invariants.

**Use-cases / services:** interface with complete signatures, injected dependencies, processing steps
in order, result shape (result-wrapper enum vs exception).

**Persistence:** entity/table structure with column types, snake_case table/column names, index names
(`ix_{table}_{columns}`), `HasMaxLength()` on strings, `DeleteBehavior.NoAction` on FKs, whether a
migration is required (`AddMigration.sh` in `.Persistence`) or explicitly not.

**API / endpoints:** HTTP method + route, request/response record shapes with all fields, auth
(`X-Api-Key`), status codes and their conditions.

**Bot commands:** handler + matcher pair (same folder, matched names), guard order, localization keys,
and the README section to update — every new command must be documented in `README.md`.

**Service changes:** when the task changes a service's use cases, aggregate mutations, contracts,
interactions, internal processes, dependencies or components, name that service's own `README.md`
(next to its code) as the target for its factual Design Review and say which of those facts change.
A refactoring, test-only or internal fix names no Design Review target. Neither the executor nor the
verification pass writes it: the executor lists it under `Docs to update` in the feature notes, and
the manual doc sync (`/sync-docs`) writes it. Do not put Design Review, spec or `IMPLEMENTED.md`
updates into Changes or Acceptance Criteria. The original feature DesignReview stays in
`ai-flow/docs/tasks/` and is never edited.

**Evidence:** do not ask for extended verification evidence (hashes, TRX files, input guards, ACL
proofs, cleanup inventories, precise timestamps). Evidence follows the short format in
`PROMT_VERIFY.md`; a task that needs a specific extra fact names that one fact.

**Options:** class named by domain area, fields prefixed by sub-feature, defaults, and the
`appsettings.json` section.

### 5. Concrete Values, Not Prose

State the actual threshold, cron expression, field name, default. `MaxAnnouncedPaymentCoefficient = 5m`,
not "a plausibility limit". Cite the precedent when one exists ("mirror of `InterviewAlertsOptions`").

### 6. Test Cases (mandatory — written before the implementation)

Every task file MUST contain a `## Test Cases` section, placed **before** `## Acceptance Criteria`.
The cases are derived from the task text alone, before any code exists: they are the contract the
implementation must satisfy. A task without test cases is incomplete — do not emit it.

**6.1. Test the logic, not the mocks** — the load-bearing rule of this repo

Do NOT use mock-interaction assertions as a substitute for testing behavior. A test here asserts real behavior — serialization, algorithms,
domain rules, formatting — never "was this interface called".

Design for it in the task itself: push the logic into a **pure static calculator / deriver / planner**
that takes plain data and returns plain data, and leave the I/O shell thin. Then:

| Subject | Test doubles |
|---|---|
| Domain aggregates | **none** — construct and assert directly |
| Pure calculators / derivers / planners / presenters | **none** — feed input records, assert output |
| Jobs, use-cases, handlers | dependencies substituted (NSubstitute, or a hand-written fake when the fake is clearer) — but assert the *outcome*, not the interaction |

If a task's logic can only be tested through mocks, that is a design smell: restructure the task so the
logic is extractable. Say so explicitly in the task.

**6.2. Minimum coverage**

- **Hot paths** — the main success scenario of every public method the task introduces.
- **Corner cases** — boundaries (0, 1, max, off-by-one, empty collection, `null`), invalid input,
  error branches, and — for a pure calculator — every distinct branch of the rule it encodes.

**6.3. Out of scope for this section**

Anything needing a real database, real CRM, a container or the network. List it under
`### Not covered by unit tests` with a one-line reason, or as a verification table when it must
be checked by hand before a flag is switched on.

Manual checks run locally first. Every verification row names `Where` (local environment or
production) and its expected evidence. Production checks cover only what cannot be demonstrated
locally: production configuration, real data, providers and host resources. Use the project's
existing runbook; do not assume that a `stand/` directory exists.

**6.4. Format**

Name the test project and file, then one row per case with concrete values — no "valid input", no
"some error". Test names follow `Method_Condition_Expectation`.

```markdown
## Test Cases

**Test file**: `tests/Finance/DealFinancialsDeriverTests.cs`
**Test doubles**: none — pure deriver over a deal graph

| # | Test name | Arrange | Act | Assert |
|---|-----------|---------|-----|--------|
| 1 | `Derive_ListOption150_YieldsCoefficient` | Deal with `ValueList="dus36"`, definition options `{uaysa:100%,dus36:150%,hzbba:200%}` | `Derive(deal, defs, stages, options)` | `AnnouncedPaymentPercent == 1.5m`, `RequiresReview == false` |
| 2 | `Derive_OptionMissingInDefinition_YieldsNull` | `ValueList="unknown"` | same | `AnnouncedPaymentPercent == null`, no throw |

### Not covered by unit tests
- Re-sync filling historical rows → manual staging check after deploy.
```

### 6a. Context Map (mandatory — what the executor reads first)

Every task file MUST contain a `## Context` section, placed after `## Motivation`/`## Decisions` and
before `## Changes`. It is the executing agent's reading list. Every task runs in a fresh agent
session: without a map it sweeps the codebase and the memory store to find what you already found
while decomposing. Write down what you found, so it is not rediscovered.

List only what THIS task needs:

- **Memories** — the `read_memory("patterns/<name>")` entries from the AGENTS.md "Project knowledge"
  table that apply (always `patterns/domain-rules` for a task that implements or changes domain
  logic).
- **Specs** — the spec file and section the task implements, if `ai-flow/docs/specs/<feature>/`
  already exists.
- **Code anchors** — 3–7 existing files or symbols with the reason to open each: the pattern to copy,
  the type to extend, the registration point to touch. A symbol an earlier task of this feature
  creates is named with that task (`ICurriculumPlanner.Plan` — from `<task-file-name>`).

Rules: concrete paths and memory names only — no "see the relevant docs"; a memory or file that does
not exist is a defect; about 10 lines at most. The map is a starting point, not a fence — the executor
may read more when it is not enough.

```markdown
## Context
- Memories: `patterns/quartz-job`, `patterns/domain-rules`
- Specs: `ai-flow/docs/specs/<feature>/README.md`
- Code: `src/App/Jobs/ReminderJob.cs` (job to mirror) ·
  `src/App/DependencyInjection.cs` (register the new job)
```

### 7. What Every Task Must Contain

```markdown
# <Task title>

## Overview
<1–2 sentences: what is being done and why. State related work inline: **Связано с** #NN / the
sibling task file.>

## Motivation
<what problem this solves; cite real numbers from the DB/prod when they justify the change>

## Decisions (fixed <YYYY-MM-DD>)     <!-- optional but valuable: an ADR log inside the task -->
- <decision> — <rejected alternative + why>

## Context
- Memories: <patterns/<name> the task needs>
- Specs: <spec file § section, if one exists>
- Code: <3–7 files/symbols to follow or extend, each with why>

## Changes

**Path**: `src/Project/Area/File.cs`
- <signatures / structures / schemas — enough to implement without ambiguity, not full bodies>

**Path**: `src/Project/Area/Other.cs`
- <...>

**Path**: migration — not required (<why>)

## Dependencies
- Depends on: <task file name in this folder | none>
- Parallel with: <mutually declared peer task filenames in this folder | none>
- Blocks: <task this one unblocks> (optional)

## Test Cases
<per §6>

## Commit order (TDD, project rule)
1. <contracts/signatures/options + red tests (stubs throw `NotImplementedException` / return defaults)> — **commit before implementation**
2. <implementation → tests green> — build, commit
3. <wiring: DI, appsettings, README section of a new/changed bot command> — commit

## Acceptance Criteria
1. [ ] <specific, verifiable criterion — checkable by reading code or running a test>
N. [ ] the project build and test commands from `AGENTS.md` are green — the last
       criterion of EVERY task (§0), never omitted. The build is checked by the task itself; the tests
       run in the task when it is executed alone (interactive, or orchestrated `--task`), or once in
       the feature verification pass when the whole feature is executed.

## Risks
- **<risk>**: <consequence> — <mitigation / verdict on acceptability>
```

### 8. What to Include vs Exclude

**ALWAYS include:** complete signatures of public interfaces; algorithms step by step; concrete values;
exact file paths under `**Path**:`; schema details; routes and status codes; a `## Context` map per §6a
(memories, specs, code anchors this task needs); the `## Test Cases` table per §6; the TDD commit
order; a README line when a bot command changes; the services whose Design Review the doc sync must
refresh (named, not written by the task).

**NEVER include:** full implementation bodies; framework tutorials; external links; vague instructions
("handle errors appropriately", "add tests"); test cases requiring real infrastructure other than the
service's own database (Testcontainers) — no broker, other service, external binary or release-image tests
(`AGENTS.md`, «CI tests and external resources»).

**Waiting checks** (observation windows, «N cycles in a row», TTL expiry, «on the first real alert»): never a
task, an Acceptance Criterion, a precondition or a Manual-gate condition. Verify a production switch once, right
after it; later breakage is caught by an alert and fixed forward. A failure no alert would show → plan the alert.
Checks that arrive with time go to the milestone's «Проверки без задач (доедут со временем)» list in
`MILESTONES.md` (`AGENTS.md`, «No waiting checks»).

**One-off tools** (backfill/import/cutover/handoff): the feature plans their removal — a follow-up task deletes
the tool with its tests once the production run is recorded (`AGENTS.md`, «One-off migration tools»).

### 9. Folders and Naming

All tasks for one improvement (feature OR fix) live in a single **feature folder**:

```
ai-flow/docs/tasks/
├── MILESTONES.md                      # roadmap above the features (§11) — only for multi-feature work
├── <YYYYMMddHHmm_FEATURE_NAME>/
│   ├── README.md                      # DesignReview of the whole improvement
│   ├── <YYYYMMddHHmm_TASK_SUMMARY>.md # one task per file
│   ├── NOTES.md                       # feature notes — executing agents append (do not pre-create)
│   └── done/                          # completed tasks are MOVED here (do not pre-create)
└── done/                              # archive of FULLY completed features (do not pre-create)
    └── <YYYYMMddHHmm_FEATURE_NAME>/
```

Once every task of a feature has moved into its own `done/` (and, under `unit_of_work: feature`, the
verification pass is green), the whole feature folder is MOVED into the global archive
`ai-flow/docs/tasks/done/<feature>/` — by `run_tasks.py` when the feature is run by the orchestrator,
by hand (`--archive-completed`) when it is run interactively. Never author a feature named `done`, and
never author a task named `NOTES` or `README` — those names are reserved.

- `YYYYMMddHHmm` — timestamp: `date +%Y%m%d%H%M` (Git Bash) or `Get-Date -Format yyyyMMddHHmm` (PowerShell).
- `FEATURE_NAME` / `TASK_SUMMARY` — kebab-case; summary ≤5 English words.
- Execution order = filename order; refine with `Depends on:`. Independent ready tasks may form an
  explicit parallel batch via reciprocal `Parallel with:` declarations (§3) — use `Parallel with: none`
  for sequential tasks.
- Task title = the first `#` heading. Use timestamped task filenames rather than a second numbering scheme.
- The feature `README.md` is the DesignReview — see `ai-flow/docs/tasks/README.md` for its template.
  Its `## Acceptance` MUST state that after every task, and after the whole feature, the solution
  builds and its tests pass (§0). A DesignReview that plans a sequence with a red intermediate state
  is not a valid output. It remains the original planning document under `ai-flow/docs/tasks/`
  (including its `done/` archive). After implementation, the factual service Design Review belongs
  in the affected service's own README; see `PROMT_AGENT.md`.


**9.2. Language.** Task and spec prose follows the communication language in AGENTS.md; flow artifacts remain English.

## M1 — <name>
- Status: planned | in-progress | done
- Goal: <the capability this milestone delivers>
- Covers: <requirements / spec files>
- Features: <feature folder names, in execution order>
- Manual gates: <linked feature folders that can change production; omit if none>
- Exit criteria: <what must be true and verifiable when the milestone ends>
- Checkpoint: <the checkpoint task file that closes this milestone>

## M2 — <name>
...
```

Only the milestone being worked on needs its feature list filled in detail; later milestones carry
goal, coverage and exit criteria and are refined at the preceding checkpoint (§11.3) — planning them
task-by-task upfront produces tasks that go stale before anyone reaches them.

List features that can deploy, migrate live data, switch an owner, or enable production behavior
under `Manual gates:` using the same `(<feature>/README.md)` links as `Features:`. The milestone runner
pauses before each listed feature; `--allow-manual-gate <feature-folder>` resumes one exact feature
after the operator authorizes it. A green local gate is not that approval.

**11.3. Mandatory checkpoint at the end of every milestone**

The LAST task of the LAST feature folder of a milestone is a **checkpoint task** —
`<YYYYMMddHHmm>_revalidate-specs-and-plan-next.md`. It changes documents and plans, not product code,
and it MUST:

1. **Verify the specs against the implementation.** Compare every table, signature and limit in the
   relevant `ai-flow/docs/specs/` files with what the code actually does (routes, options, schema,
   error paths).
2. **Verify the docs against the implementation.** Root `README.md` (bot commands, jobs, toggles)
   and the factual Design Review in every affected service's own README — business processes,
   aggregate mutations, contracts, interactions, internal processes, dependencies and components.
   Check every command, endpoint and event the milestone touched against code and configuration;
   leave the original feature DesignReview in `ai-flow/docs/tasks/` as the plan.
3. **Record documentation drift** in feature notes (`Docs to update` / `Conflicts`). The
   task/final gate writes only code-bound docs, never specs/as-built/service reviews/other memories.
4. **After the scope gate is green, a manual `/sync-docs`** follows PROMT_SERENA.md over commits
   after DOCS_SYNCED_AT. Only a complete sync advances the marker. The checkpoint records what
   needs that sync; it must not invoke it during deferred execution or advance the marker itself.
5. **Update `MILESTONES.md` at the scope gate**. Mark a milestone `done` only when its production
   exit criteria have actual evidence; a green local suite does not close them. Criteria that need
   waiting (observation windows, N cycles, TTL expiry, first real alert) are not exit criteria: move
   them to the milestone's «Проверки без задач (доедут со временем)» list and do not hold the
   milestone for them (`AGENTS.md`, «No waiting checks»).
6. **Cut the next milestone only after that manual sync**, from the corrected specs. Record the
   next planning step if the sync has not happened; do not create tasks from stale documents.

Its `## Test Cases` section states plainly that the task changes no production code, and carries the
checks that still apply: `dotnet build` and the existing suite stay green (under `unit_of_work:
feature` or `--milestone` the suite runs in the final verification pass), and the documents match
what the code registers, with no divergence left.

**11.4. Why this is a task and not a note**

Task authoring reads spec text. If the specs keep describing a contour or a contract the milestone
changed, every subsequent task inherits the error and an executing agent implements it literally. One
checkpoint task per milestone is cheaper than re-cutting a dozen.

## Output Format

**Part 0 — `ai-flow/docs/tasks/MILESTONES.md`** (§11) — only for a multi-feature initiative: created
on the first decomposition, updated on every later run. State which milestone the features being cut
now belong to. Omit for a one-off feature or fix.

**Part 1 — Dependency graph (ASCII)** of the tasks in this feature (a DAG), ordered so no
intermediate step leaves a red build (§0, §3). Also show explicit parallel groups (if any) and confirm
that each group is same-feature, mutually declared, ready after the same dependency frontier, and
write-set independent (§3).

**Part 2 — Feature `README.md`** at `ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE_NAME>/README.md`
(DesignReview template in `ai-flow/docs/tasks/README.md`), with the task checklist.

**Part 3 — Task files**, one per file at
`ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE_NAME>/<YYYYMMddHHmm_TASK_SUMMARY>.md`, in the §7 format.
Each MUST carry a filled-in `## Context` map per §6a, a `## Test Cases` section per §6, a
`## Commit order (TDD)` section, and the build/test Acceptance Criterion from §0. A task file without
them is not a valid output. When the feature closes a milestone, its last task MUST be the §11.3
checkpoint — a milestone without its checkpoint is not a valid output either.
