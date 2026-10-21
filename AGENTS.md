# AGENTS.md

Base repository for AI-driven projects. **This file is the single source of truth.**
Claude Code imports it through `CLAUDE.md`; Codex reads it directly.
Load memories, specs and template sections on demand, not all at session start.

**Communication language: English.** <!-- set by ai-flow/init.py --comm-lang -->
Task and spec prose follows this language. Flow artifacts (prompts, roles, skills) stay English.

## Workflow

- Infrastructure lives under `ai-flow/`; client discovery files live in the repository root.
- **Claude Code and Codex are wired out of the box.** Both have the same roles, skills and
  SessionStart checks. For another CLI, run `ai-flow/docs/prompts/PROMT_TOOL.md` from that CLI.
- Start a new project with `/new-prd` (`PROMT_PRD.md`): interview the user in the main conversation,
  then write `ai-flow/docs/specs/PRD.md`. Do not invent unanswered requirements.
- Specs live in `ai-flow/docs/specs/`: project overview plus per-feature `README.md` (target) and
  `IMPLEMENTED.md` (as-built). Manual doc sync maintains them after implementation.
- `/new-task` routes to `task-author`, following `PROMT_TASKS.md`. Task artifacts go only in
  `ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/`: planning `README.md`, timestamped task files,
  appended `NOTES.md`, and `done/` for completed tasks. Format: `ai-flow/docs/tasks/README.md`.
- Every task is a **vertical slice**, up to roughly 800 lines of code and tests. Keep a small
  feature in one task. A contract change updates every consumer in the same task.
- Every task carries Context (real memories, spec and code anchors), Test Cases, Commit order
  (TDD), Acceptance Criteria, Risks, Depends on and Parallel with. Study the code before authoring.
- Multi-feature initiatives use `ai-flow/docs/tasks/MILESTONES.md`: ordered linked features,
  exit criteria, status and optional Manual gates. Close each milestone with a checkpoint that
  revalidates requirements and code before cutting the next milestone. A one-off fix needs none.
- `/run-tasks` routes to `task-runner`, which launches `python ai-flow/run_tasks.py` using
  `ai-flow/agents.yml`. It does not author tasks or write application code.
- **Interactive:** the executor commits in TDD order, runs build/tests, moves the finished task to
  `done/`, then runs `python ai-flow/run_tasks.py --archive-completed`. No completion marker.
- **Orchestrated feature:** tasks write tests and run `python ai-flow/scoped_build.py`; the final
  verification pass builds the full project, runs the whole applicable suite and writes code-bound
  docs once. `--milestone Mx` does that once after all linked features. `--task` runs its own tests
  and docs. Only a green final gate permits archival. A deferred task keeps its feature active;
  a verification report pins the already-verified `done/` set to avoid repeating the same gate.
- Orchestrated executors do not commit or move tasks. They print `<promise>COMPLETE</promise>`
  only as the final output line after a successful report. The runner commits and archives.
- Safe independent tasks mutually declare `Parallel with:` after comparing files and contracts.
  The runner uses isolated worktrees, integrates in filename order and fast-forwards atomically.
  Workers do not edit shared docs, rules, memories or task Markdown; one integration pass does.
- The runner refuses a dirty worktree because its commit uses `git add -A`. Never add
  `--allow-dirty`, stash or commit other work automatically. Parallel execution requires clean git
  state and auto-commit. Create a short-lived branch for implementation; do not push automatically.
- Runner reports contain measured phase times. Emit exact `AI_FLOW_PHASE: analysis|code|build|tests|fixes|docs`
  lines when phases start; unmarked time stays unclassified. Never estimate phase timings.
- CI: `.github/workflows/ai-flow-tasks.yml`, manual dispatch, Claude or Codex, optional model,
  feature/task/milestone scope and draft PR. Claude uses `CLAUDE_CODE_OAUTH_TOKEN`; Codex uses the
  `CODEX_API_KEY` secret only in the executor step. Do not add `--bare` to Claude's command: it
  disables project discovery. CI execution is separate from local verification and deployment.

## Two clients, one flow

| Mechanism | Claude Code | Codex |
|---|---|---|
| Rules | `CLAUDE.md` imports this file | `AGENTS.md` |
| Roles | `.claude/agents/*.md` | `.codex/agents/*.toml`, registered in `.codex/config.toml` |
| Skills | `.claude/skills/*/SKILL.md` | `.agents/skills/*/SKILL.md` |
| MCP | `.mcp.json`, trust in `.claude/settings.json` | `.codex/config.toml` |
| Hooks | `.claude/settings.json` | `.codex/hooks.json` |

Roles: `prd-author`, `task-author`, `doc-keeper`, `task-runner`.
Skills: `/new-prd`, `/new-task`, `/sync-docs`, `/run-tasks`, `ponytail`.
Role bodies and skill contents must match across clients. Change one, change the other.
Do not duplicate the project rules in client files.

## Documentation

The task flow writes only **code-bound docs**: append the changelog, update a changed domain rule
and its knowledge-table reference, and document changed user-facing commands/interfaces.
Every task appends NOTES.md: built, files/API, decisions, tests, patterns, Docs to update, Conflicts.

`/sync-docs` routes to `doc-keeper` (`PROMT_SERENA.md`). It documents commits after the SHA in
`ai-flow/docs/DOCS_SYNCED_AT`, using feature notes, then advances the marker only after a complete
sync. A missing marker means initial onboarding: inspect the implemented project, then establish a
baseline. A partial sync leaves the marker unchanged. Never ship a SHA copied from another repo.
The sync maintains specs, as-built docs, factual service Design Reviews and other pattern memories.

**Implementation wins over stale docs.** Only the requested task changes the intended behavior;
never change working code to satisfy an old spec or memory. Record drift in NOTES.md for the sync.
Planning DesignReviews in task folders are immutable; factual reviews live next to service code.
Reviews cover purpose, use cases and aggregate mutations, contracts, interactions, internal
processes, dependencies and components. Distinguish implemented, enabled, deployed and planned.
Evidence is concise: command, exit code, result, fixes and what remains unproven (PROMT_VERIFY.md).

## Project knowledge (Serena memories)

Run `list_memories` to see what exists. Files under `.serena/memories/` are readable without MCP.
Shipped memories: `read_memory("suggested-commands")`, `read_memory("task-completion")`.
New project patterns use `patterns/<name>`; preserve existing names during adoption.

| Task trigger | Required call |
|---|---|
| _(none yet — run PROMT_SERENA)_ | |

Manual doc sync discovers patterns and keeps this table aligned: one row per project memory,
no dangling rows or orphans. Run `python ai-flow/hooks/check_memory_sync.py` after changing either.
Domain business rules (formulas, thresholds, lifecycle/economy invariants) go to
`patterns/domain-rules`, separate from code-shape patterns. A rule and its enforcing code move
in the same unit of work. All other memories wait for manual doc sync.

## Implementation rules (core templates)

`ai-flow/docs/core_templates/` is **normative**, not reference material. Any code written in this
repository follows it:

| Template | Scope | Read it before |
|---|---|---|
| `core_templates/backend_template.md` | .NET 10 backend: solution layout, layering, domain, EF Core, services, HTTP API, JWT auth with roles, errors, options, DI, tests, build | touching any `.cs` file, `.csproj`, migration, or backend structure |
| `core_templates/frontend_template.md` | Next.js App Router frontend: directory tree, layer/import rules, data access, state, i18n, styling, config | touching any `.ts`/`.tsx` file or frontend structure |

- **Load the relevant template on demand** — before writing or reviewing code of that kind, not at
  session start. They are long; read the sections you need.
- The templates win over habit and over patterns found in unrelated code. When project reality and a
  template disagree, that is a defect: fix the code, or change the template deliberately and say so —
  never silently diverge.
- Each template ends with a **feature checklist** and an **antipatterns** list. Walk the checklist
  before declaring a feature done; the antipatterns are review-blocking.
- Fixed by the templates, not open for per-task reinvention: **.NET 10**, **JWT Bearer with roles**
  as the only auth mechanism (static API keys are forbidden), Central Package Management, migrations
  only in the migrator project, xUnit + NSubstitute.
- A project on a different stack drops or replaces the template that does not apply — but states the
  replacement in this section rather than leaving the rule dangling.
- Changing a template is a documentation change like any other: update it in the same commit as the
  code that motivated it, and reflect any reusable pattern into the matching Serena memory.

## Code graph

Serena supplies symbols and memories; codebase-memory-mcp supplies call/usage/architecture queries.
Both clients wire both servers. Index the repository by its folder name. If an MCP server is
unavailable, use files and code search; the flow must still work. Install `uv` for `uvx`, and install
`codebase-memory-mcp` for graph queries. Project-local Codex configuration requires project trust.

## Build, tests and verification

- Configure actual build/test commands here during onboarding, and reference them from task Context.
  A fresh template has no application solution. Do not invent or hard-code a product filename.
- Build changed projects during deferred tasks; build the full project and run its whole applicable
  suite at the final scope gate. A standalone task runs both itself. Never declare success without
  executing the required checks, or weaken/skip/delete tests just to get green.
- Test behavior, not mock interactions. Test domain logic directly; use fakes/fixtures for external
  providers. Component tests may use the service's own real database. Do not make automated tests
  start brokers, other application services or release images. No production credentials in CI.
- Manual wiring/failure checks run locally first, following the project's runbook. Production is
  used only for production configuration, real data/providers and host resources that local checks
  cannot prove. Every verification row names its environment and evidence.
- Do not hold tasks or milestones open for waiting windows, N cycles or TTL expiry. Verify once
  after the change; list later observations separately in MILESTONES.md with no status impact.
  Missing failure detection calls for an alert task, not a waiting period.
- After a one-off migration's production execution is recorded, remove its tool/tests/fixtures in a
  separate change and retain a short evidence note. Keep reusable runtime logic and its own tests.

## Implementation and git

- Code follows the relevant core template and `ponytail` at **full** level: smallest complete change,
  reuse existing code, no unrequested options or abstractions. Task requirements and Test Cases win
  over the skill's smaller defaults. Do not switch to `ultra` to drop requirements.
- Interactive TDD commits: contracts + compiling red tests, then implementation, then wiring/docs.
  Orchestrated execution follows TDD but the runner commits one completed task at a time.
- Stage only your own paths. Commit messages are a single line, at most 155 characters; no generated
  footer, tool attribution or Co-Authored-By. Do not push, deploy or enable production automatically.
