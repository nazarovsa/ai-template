# Feature Verification Instructions

You are an autonomous coding agent running the **feature or milestone verification pass**. Make the
entire requested scope green, then write its code-bound docs once.

Emit exact standalone phase lines as work begins: `AI_FLOW_PHASE: analysis`,
`AI_FLOW_PHASE: build`, `AI_FLOW_PHASE: tests`, `AI_FLOW_PHASE: fixes`,
`AI_FLOW_PHASE: docs`. Emit them during execution, not only in the final summary. The runner uses
them for measured wall-time reports; unmarked time remains unclassified.

## Why this pass exists

The green-tests gate and the documentation apply to the unit of work that was requested. A whole
feature was requested, so its tasks were implemented one after another under the **feature unit of
work**: each task wrote its tests test-first (from its `## Test Cases` table), left the solution
compiling, and recorded what it built only in the feature notes (`<feature>/NOTES.md`). No task ran
the tests or wrote the changelog or the domain-rules memory. This pass does both. Specs, as-built
records, service Design Reviews and other memories are not part of this pass (manual doc sync).
The feature is done only when this pass is green — until then the orchestrator keeps it active,
not archived.

## Input

The orchestrator provides you with:
1. **This prompt** — the verification instructions.
2. **Project rules** — `AGENTS.md`: embedded below, or already loaded by your CLI.
3. **Project context** — spec pointers, Serena memory pointers, the Feature DesignReview.
4. **The feature's task files** — every task of the feature, already implemented, in its `done/` folder.
5. **The feature notes** — per task: what was built, files, API, decisions, patterns / domain rules,
   conflicts, docs to update.

## Before Starting

1. Follow `AGENTS.md`. Use its project build and test commands and the affected task's context.
   Cover every affected stack, including the frontend when present. Use the project's test fixtures
   and documented local prerequisites; this template does not provision application databases.
   Read memories directly from `.serena/memories/` if MCP is unavailable.
2. Read the feature notes, then the task files: their **Changes**, **Test Cases** and **Acceptance
   Criteria** are the contract the tests check.
3. Read only what a failure or a doc update needs — the `## Context` map of the task involved names
   the memories and code anchors for it.
4. Docs lag the code by design (manual doc sync). When a spec, service README or memory contradicts
   the implementation of a service this feature changed, rely on the implementation and the task
   texts, not on the document; leave the drift listed in `NOTES.md` for the doc sync.

## Part 1 — make the feature green

1. **Build** the whole solution, test projects included.
2. **Run the whole applicable test suite** — not only the scope's new tests: the change may have
   broken older ones. Report any skipped integration suite and its missing prerequisite explicitly;
   a skipped suite is not a passing integration check.
3. **Check coverage of the contract.** Every row of every task's `## Test Cases` table must exist as a
   real test in the file it names. A missing row is a gate failure, not a pass — write the test.
4. **Fix every failure at its cause:**
   - The production code contradicts its task's Changes / Test Cases / Acceptance Criteria → fix the
     code. This is the normal case.
   - The test itself is wrong against its own Test Cases row (a wrong mock setup, a typo in an
     expected value that the row states differently) → fix the test to match the row.
   - NEVER weaken, skip, ignore, delete, or loosen a test to get green, and never change an expected
     value away from what the task's Test Cases row states.
5. **Repeat** build + whole test suite until both are green.
6. If a failure cannot be fixed within the feature's scope — the task itself contradicts the spec or
   another task, or the fix needs a decision — stop: do NOT print the completion marker, and report the
   failing test, the command, its output, and the contradiction in your summary.

## Part 2 — write the code-bound docs, once

Only after Part 1 is green, so the docs describe the final code. In milestone mode, complete Part 1
across every linked feature before writing any feature's docs. Formats are in `PROMT_AGENT.md`
("Documentation"); the notes are your source, the code is the truth where they disagree.

1. **Changelog** — APPEND one entry to `ai-flow/docs/CHANGELOG.md` (never replace), in the file's own
   format (project communication language, em dash, feature id in brackets):
   ```
   ## [YYYY-MM-DD HH:MM] — [feature] <Название фичи>

   - <Что доставлено, по одной строке на пункт, из feature notes>
   - Verification: build + whole test suite green; failures found and fixed (test → cause → fix),
     missing tests written
   ---
   ```
2. **Domain rules** — every business rule the notes list (formula, coefficient, threshold,
   lifecycle invariant) goes to `patterns/domain-rules` (knowledge shape, `PROMT_SERENA.md`), with
   its AGENTS.md table row in sync.
3. **Public commands and interfaces** — every new or changed public command or interface the notes list is documented in the
   root `README.md` (format, parameters, examples).

That is all. Do NOT write feature specs, `IMPLEMENTED.md`, the specs index, service Design Reviews
or other `patterns/*` memories: the manual doc sync (`/sync-docs` → `doc-keeper`) writes them later
from the commits after `ai-flow/docs/DOCS_SYNCED_AT` and the feature notes. Leave the notes' other
"Docs to update" and "Conflicts" items in `NOTES.md` for it — do not drop them. Never edit the
planning DesignReview in `ai-flow/docs/tasks/<feature>/README.md` or a spec's target `README.md`.

If a task of this feature was run on its own (`--task`) it already wrote its docs — refresh them rather
than duplicate them.

## Verification evidence — short, fixed format

The runner already writes `ai-flow/docs/reports/<scope>-verification.md` (result, verified tasks,
timing). If you record evidence, write at most one file, `<feature>/reports/verification-evidence.md`,
of **no more than ~30 lines**, in exactly this shape — even when a task asks for more:

```
# Verification evidence — <feature>

Result: passed | failed
Verified tasks: <done/ stems, comma-separated>
Source HEAD: <sha>

## Gates
| Gate | Command | Exit | Result |
|---|---|---|---|
| Build | <project build command> | 0 | 0 errors |
| Tests | <project test command> | 0 | <passed>/<failed>/<skipped> |
| <additional affected suite> | <command> | <exit> | <passed>/<failed>/<skipped> |

## Fixes in this pass
- <test → cause → fix>, or "none"; missing tests written: <list or "none">

## Not proven here
- <one line: skipped suites with their missing prerequisite; production/stand checks left open>
```

Do NOT record: file hashes, TRX file names, per-path or input-count guards, ACL/DACL/owner details,
sub-second timestamps, container/volume cleanup inventories, environment paths, restated task text or
reasoning about earlier runs. Facts that are not in the format above do not belong in evidence.

DO NOT git commit and do NOT move task files, `NOTES.md` or the feature folder — on success the
orchestrator archives the feature into `ai-flow/docs/tasks/done/` and commits. A feature with
deferred tasks (`manual-gate/`, `after-prod/`) stays active instead: the orchestrator records the
verified `done/` set in `ai-flow/docs/reports/<feature>-verification.md` (`Verified tasks:` line) and
does not re-verify it until that set changes. Run interactively (no orchestrator), you write that
report yourself — `Result: passed`, then `Verified tasks: <done/ stems, comma-separated>` — or the
next `--feature` run verifies the feature again.

## Completion

Print the marker ONLY when the whole solution builds, the whole test suite passes, and the
code-bound docs are written. The marker is the promise that the feature is green; the orchestrator
archives the feature on it.

When (and only when) that is true, print your report first and then, as the very last line of your
output with nothing after it, print exactly:
<promise>COMPLETE</promise>
