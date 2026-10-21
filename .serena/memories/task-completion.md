# task-completion

## When to consult
Before declaring a task, feature or milestone complete.

## Gates
- Read AGENTS.md, the task Context map and relevant core template sections.
- Every Test Cases row is a real test. TDD order: contracts/red tests, implementation, wiring/docs.
- A deferred feature/milestone task compiles changed code with `python ai-flow/scoped_build.py`
  and appends NOTES.md. The final scope pass builds everything and runs the whole applicable suite.
- A standalone task builds and tests itself. Never weaken, skip or delete a test to get green.
- Only code-bound docs are required in the task flow: changelog, changed domain rules with the
  AGENTS.md table, and changed public commands/interfaces. Specs/as-built/service Design Reviews
  and other memories wait for manual `/sync-docs` from `ai-flow/docs/DOCS_SYNCED_AT`.
- Docs may lag. Rely on the code and requested task; record documentation drift in NOTES.md.
- Interactive executors commit in TDD order and move tasks to done/, then run --archive-completed.
  Orchestrated executors do neither: print the completion marker as the final line after the report.
- Archive only when all tasks are complete and the required final gate passed. Deferred tasks keep
  the feature active; a verification report records its checked done/ set to avoid repeated gates.
- Parallel workers touch no shared docs (including AGENTS.md, CLAUDE.md and task Markdown).
  One integration pass reconciles notes and commits before atomic integration.
- Local green checks do not establish remote CI or production behavior. Report the exact limits.
