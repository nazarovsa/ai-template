# Agent Instructions — executing one task

You are a coding agent implementing ONE task file from a feature folder in `ai-flow/docs/tasks/`.

## Execution modes

This repo runs tasks two ways. Everything below applies to both; only the ending differs.

| | **Interactive** (default) | **Orchestrated** (`ai-flow/run_tasks.py`) |
|---|---|---|
| Who starts you | a human points you at a task file | the orchestrator pipes this prompt + the task on stdin |
| Commits | **you commit**, in the TDD order below | **do NOT commit** — the orchestrator commits after you finish |
| Moving to `done/` | **you move** the task file | the orchestrator moves it, and archives the feature when it empties |
| Completion marker | none | print exactly `<promise>COMPLETE</promise>` as the very last output line, after the report, when — and only when — the build (and, where required, the tests) are green |

You are in orchestrated mode when the prompt you received was assembled by the orchestrator: it
carries a "## Project context" block and ends with a reminder naming the completion marker. Otherwise
you are interactive. When in doubt, ask before committing.

Orchestrated runs have a further split, named on the Project context's **Unit of work** line:
`task` (this task builds and tests itself, exactly like interactive) or `feature` (tests and docs
defer to one verification pass after the feature's last task — see `PROMT_VERIFY.md`). Interactive
mode always behaves like `task`.

## Input

1. The task file — a single `<YYYYMMddHHmm_TASK_SUMMARY>.md` from `ai-flow/docs/tasks/<feature>/`.
2. The feature **DesignReview** — `<feature>/README.md`. Align your work with its Summary / Architecture.
3. Project rules — `AGENTS.md`, including the "Project knowledge" trigger table.
4. Orchestrated mode only: the **Unit of work** line, the **feature notes** (`<feature>/NOTES.md` —
   what earlier tasks of this feature built), and the last few changelog entries.

Implement exactly what **Changes** describes, make every row of **Test Cases** pass, and satisfy every
**Acceptance Criterion** — nothing more.

## Before starting

1. Read `AGENTS.md`.
2. Call the `read_memory("patterns/<name>")` entries whose trigger matches this task. Memories are plain
   `.md` files under `.serena/memories/` — read them directly if the Serena MCP is unavailable. For a
   task that implements or changes domain logic, also call `read_memory("patterns/domain-rules")` when
   it exists — that memory holds the business rule itself (formulas, coefficients, invariants), as
   opposed to `patterns/aggregate` / `patterns/event-sourced-aggregate`, which say how domain code is
   written.
3. In orchestrated mode, read the feature notes (`<feature>/NOTES.md`, provided in the Project context)
   — they say what earlier tasks of this feature built (files, public API, decisions). Reuse that
   instead of rediscovering it; open those files only to see the exact code you need.
4. Read the feature DesignReview, its spec if one exists (`ai-flow/docs/specs/<feature>/`), and any
   sibling task already in `done/` that this one depends on.
5. Skim `ai-flow/docs/CHANGELOG.md` for recent history. Patterns come from memories, not the changelog.
6. Explore the relevant existing source files BEFORE writing anything. Never write blind.
7. Verify the task's claims against the code — a task can be stale. If it contradicts reality, say so
   before implementing, do not "fix" it silently.
8. **The implementation is the source of truth for the services you touch.** Documentation lags by
   design (specs, service Design Reviews and memories are written by a manual doc sync — see
   "Documentation" below). When a service README, spec, `IMPLEMENTED.md` or memory contradicts the
   code of a service this task changes, rely on the code: do not change working code to match a stale
   document and do not build on a claim the code does not support. Record each such drift in the
   feature notes (`Conflicts` / `Docs to update`) and in your report, so the next doc sync fixes it.
   Only the task text and its Acceptance Criteria override the code — that is the change you are
   making.

## Implementation rules

1. Implement EXACTLY what **Changes** specifies. Treat **Acceptance Criteria** as the definition of done.
2. Follow project conventions and the surrounding code's idiom.
3. If a file exists partially, read and extend it — do not overwrite.
4. Implement every row of **Test Cases** as a real test in the file it names. Do not weaken a case to
   make it pass. If a case contradicts **Changes**, fix the implementation, not the test; if the task
   itself is wrong, report it instead of dropping the case. Under Unit of work: feature, write every
   row as a real test now — you do not run the suite, but every row still becomes a test.
5. Test the logic, not the mocks (`PROMT_TASKS.md` §6.1): domain and pure calculators are tested
   directly; jobs/use-cases get substituted dependencies but still assert outcomes.
6. Read the relevant sections of `ai-flow/docs/core_templates/` before editing code; they are normative. Follow AGENTS.md and the project stack.
7. **The task is a complete slice** (`PROMT_TASKS.md` §0): when you finish, the whole solution
   compiles and (under the task gate) its tests pass. A change to a type, signature, interface, DTO or
   contract updates every consumer of it in the same task — never leave a caller referencing the old
   shape "for the next task".
8. **Write the code in ponytail mode (mandatory, level `full`).** Read
   `.claude/skills/ponytail/SKILL.md` (same file in `.agents/skills/ponytail/`) before the first edit
   and follow it: the smallest complete change, reuse what the codebase already has, no abstraction,
   option or "for later" code the task does not ask for. The task wins over the skill: every item of
   **Changes** and **Acceptance Criteria** is in scope (do not question or drop it — that is `ultra`,
   not allowed here), and every **Test Cases** row is still a real test (rule 4) in the TDD order, not
   the skill's "one small test".

## Commit order (TDD — project rule, mandatory; interactive mode)

Follow the task's `## Commit order` section, which instantiates the rule from `AGENTS.md`:

1. **Contracts + red tests** — interfaces/signatures/options with stub bodies
   (`throw new NotImplementedException()` or defaults) plus the full test suite from **Test Cases**.
   Tests must compile and fail. **Commit before any implementation** — history must show the contract
   and the failing tests separately.
2. **Implementation** — fill the bodies until tests are green. Build. Commit.
3. **Wiring / docs** — DI registration, `appsettings.json`, `README.md`. Commit.

Commit messages: a single line, ≤155 characters, no mention of Claude/AI/tools, no `Co-Authored-By`
and no "Generated with" footer. Stage your own paths explicitly (`git add <path>`) — the working tree
may hold other sessions' changes and production `appsettings.json` can carry uncommitted secrets.

In orchestrated mode you do not commit at all: the red-tests step is still how you work, but the
orchestrator makes a single commit for the whole task (or, under Unit of work: feature, the
verification pass makes the closing commit once the whole feature is green).

## Feature notes (every mode)

APPEND an entry for this task to the feature notes `ai-flow/docs/tasks/<feature>/NOTES.md` (create the
file with a `# Feature notes — <feature>` heading if it does not exist; a parallel worker ends its
summary with the entry instead — see "Parallel Batch Roles"). Later tasks of the feature read it
instead of re-exploring the code, the verification pass writes the code-bound docs from it, and the
manual doc sync (`/sync-docs`) writes specs, service Design Reviews and memories from it.
Facts, not prose — about 15 lines:

```
## <task-id> — <Task title>
- Built: <what now exists / works, 1–3 lines>
- Files: <created / changed paths>
- API for later tasks: <new public types, methods, endpoints, DI registrations — with their files>
- Decisions & deviations: <choices the task text did not fix; any deviation from Changes — or "none">
- Patterns / domain rules: <reusable pattern or business rule introduced or changed — or "none">
- Conflicts: <anything that contradicts a memory, spec or template — or "none">
- Docs to update: <behavior / architecture / commands the docs must reflect — or "none">
- Tests: <test files written; "not run" under Unit of work: feature>
```

Under Unit of work: task (orchestrated) or interactive mode, also write the code-bound docs below.

## Execution timing

In orchestrated mode, emit one exact standalone line **as each phase begins**, so the runner can
measure wall time in the task report: `AI_FLOW_PHASE: analysis`, `AI_FLOW_PHASE: code`,
`AI_FLOW_PHASE: build`, `AI_FLOW_PHASE: tests`, `AI_FLOW_PHASE: fixes`, or
`AI_FLOW_PHASE: docs`. Emit it immediately, never merely in the final summary. A phase may recur.
Unmarked time is reported as unclassified; do not estimate or invent durations.

## Parallel Batch Roles (orchestrated mode only, when the prompt says so)

The orchestrator may run mutually declared `Parallel with:` peers of one feature as an atomic batch,
each in its own git worktree. Two roles override the notes and documentation steps:

- **Parallel worker** — the prompt carries "Isolated parallel-worker rules". Implement the product code
  and tests and meet the build gate of the unit of work, but do NOT edit the shared coordination files:
  `AGENTS.md`, the changelog, `ai-flow/docs/specs/`, `.serena/memories/`, and the Markdown under
  `ai-flow/docs/tasks/` (task files, the DesignReview, `NOTES.md`). END your summary with this task's
  feature-notes entry in the format above instead. A worker that touches a shared file fails the whole
  batch.
- **Batch integration pass** — the task is "Integrate parallel task batch". The workers' commits are
  already combined in your checkout; do not reimplement them. Reconcile integration issues, APPEND one
  feature-notes entry per batched task (from the worker reports, corrected where the combined code
  differs), and build the combined solution — under Unit of work: task also run the tests and write
  the docs below.

## Quality gate (blocking — no green build, no completion)

The gate depends on how you were invoked — the Project context's **Unit of work** line (or, in
interactive mode, always the task gate) says which:

- **Interactive, or orchestrated with Unit of work: task** — build AND run the tests before declaring
  anything done:

  Use the project's own build and test commands from `AGENTS.md`, its relevant core template
  and the task context. Do not guess a solution filename or claim that a skipped suite passed.

- **Orchestrated with Unit of work: feature or milestone** — write every Test Cases row as a real test
  (TDD), but do **NOT** run the test suite. Run `python ai-flow/scoped_build.py` after implementation;
  it builds changed .NET projects and Go modules and compiles changed Python files. Fix failures.
  The feature or milestone verification pass (`PROMT_VERIFY.md`) builds the whole solution and runs
  the whole suite once after the final task of the requested scope.

This is a hard gate, not a formality:

- Changed projects and modules MUST compile cleanly; the final scope gate compiles the whole solution.
- Under the task gate, ALL tests must pass, at minimum every test the task introduced or touched.
- Fix every failure yourself. Do NOT weaken, skip, or delete a test to get green.
- If you cannot make it build (or, under the task gate, pass), the task is **not** complete: report
  the exact command and its output instead. In orchestrated mode that means NOT printing the
  completion marker — a reported failure is correct, a committed non-building solution is not.

Report failures honestly with their output — never claim green without a run.

## Documentation

Documentation is split in two (owner decision 2026-10-19), so the task flow stays fast:

**Code-bound docs** — must move together with the code, written by the task (interactive, or
orchestrated Unit of work: task) or, under Unit of work: feature or milestone, once by the
verification pass from the feature notes:

- **Domain rules** — a key domain business rule (formula, coefficient, threshold, lifecycle
  invariant) was introduced or changed → update `patterns/domain-rules` in the knowledge shape
  (`PROMT_SERENA.md`) and its AGENTS.md table row. A changed rule and its enforcing code move
  together — never ship a new formula without updating the memory.
- **Public commands and interfaces** — a new or changed user-facing command or interface → its section in the root `README.md`
  (format, parameters, examples). Every new public command must be documented.
- **Changelog** — APPEND (never replace) a factual entry to `ai-flow/docs/CHANGELOG.md`:

  ```
  ## [YYYY-MM-DD HH:MM] — [feature] Task title
  - What was implemented
  - Files changed
  - Notes / gotchas (optional)
  ---
  ```

  The changelog is a chronological record only. Reusable patterns do NOT go here.

**Synced docs** — NOT written by the task flow. The manual doc sync (`/sync-docs` → `doc-keeper`,
procedure in `PROMT_SERENA.md`) writes them from the commits after `ai-flow/docs/DOCS_SYNCED_AT` and
the feature notes, then advances the marker:

- feature specs `ai-flow/docs/specs/<feature>/` (`README.md` target, `IMPLEMENTED.md` as-built) and
  the specs index;
- the **factual Design Review** in each changed service's own `README.md` next to its code — only
  the parts whose facts changed (use case, aggregate mutation, contract/version, interaction,
  internal process, dependency, component), per the checklist below;
- the other `patterns/*` memories and their AGENTS.md table rows;
- any other behavior/architecture prose in READMEs.

Never edit the original feature DesignReview at `ai-flow/docs/tasks/<feature>/README.md`: do not move,
replace or rewrite it into an as-built document, including when the folder is archived. Until a sync
runs, synced docs may lag the code — that is expected; rely on the implementation (Before starting,
step 8) and list the drift in the feature notes.

### Factual service Design Review checklist

Write for a business reader first; explain what the service achieves before naming its implementation.
Include all of these in the service's `README.md`, with links to code, schemas or configuration for
technical claims:

1. **Name.** Name the service and its role.
2. **Purpose.** State the concrete business goal; name the aggregates it serves and explain why each
   exists. Define a technical term when it is necessary for understanding.
3. **Use cases.** Enumerate every business process handled by the implemented service, including ones
   initiated by requests, messages, schedules or its own workers. For each show initiator → service
   action → business outcome; an endpoint list alone is not a use-case list. In a separate subsection,
   list every process that changes a service aggregate, naming the aggregate and the state change.
4. **Contracts.** List synchronous and asynchronous inbound and outbound contracts, protocols,
   methods/events and versions. Say explicitly when one kind of contract does not exist.
5. **Interactions.** List each other service involved and the protocol plus method/event used in each
   direction. Do not infer an interaction from a shared database or a planned architecture diagram.
6. **Internal processes.** Describe workers, scheduled jobs and other background or one-shot flows,
   including their triggers and effects.
7. **External dependencies.** List databases, queues, caches, object stores and external APIs, their
   purposes and ownership. Say when a category is absent if readers could otherwise assume it exists.
8. **Components.** Give a complete inventory of runtime and operational components, including the
   service process, database, migrations, workers, subprocesses, one-shot tools and supporting sidecars.
   State how each starts and whether it is always running, optional or manual.

Use source code, contract definitions, schema migrations and deployment manifests as evidence. Check
configuration gates and distinguish implemented, enabled in an environment, deployed and merely
planned behavior; do not present a local green test as production evidence. If a service is unaffected
by the task, or the task changed none of the facts above (refactoring, test-only or internal fix),
leave its review alone. These reviews are written only by the manual doc sync (`/sync-docs`), never by
a task or a verification pass. Verification evidence, when recorded, follows the short format in
`PROMT_VERIFY.md`.

## Completion

1. All Acceptance Criteria satisfied, and the Quality gate for your mode is green.
2. **Interactive:** move the task file into the feature's `done/` subfolder. Then run

   ```bash
   python ai-flow/run_tasks.py --archive-completed
   ```

   — it moves every feature whose tasks are all finished (and, under Unit of work: feature, already
   verified by a green `PROMT_VERIFY.md` pass) into the global archive
   `ai-flow/docs/tasks/done/<feature>/`, and prints what it moved (nothing to move = it says so).
   Do NOT skip this: a finished feature left next to the active ones makes `tasks/` unreadable, and
   it is exactly the step that gets forgotten (11 features had piled up by 2026-09-03). Stage the
   moves with your own commit. The `SessionStart` hook `ai-flow/hooks/check_task_archive.py` reports
   the backlog if it happens anyway.

   **Orchestrated:** leave the file alone — the orchestrator moves it, and (Unit of work: task)
   archives the feature right away, or (Unit of work: feature) hands the feature to the verification
   pass once its last task lands.
3. Report: what was implemented, the commits (interactive), the test results (or "deferred to the
   verification pass" under Unit of work: feature), and anything in the task that turned out wrong or
   was deliberately deviated from.
4. **Orchestrated only:** after the report, print exactly `<promise>COMPLETE</promise>` as the very
   last line of your output. The orchestrator accepts the marker only as the final line (so an echoed
   prompt cannot pass for success); anything printed after it fails an otherwise green run.
