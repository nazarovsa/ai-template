# PROMT_SERENA — Maintain persistent project knowledge (Serena memories)

You maintain the persistent knowledge base for AI coding agents on this codebase. Goal: keep
`.serena/memories/` accurate and wired into **AGENTS.md** (the source-of-truth rules file) through the
"Project knowledge" trigger table with direct `read_memory(...)` calls — not filename hints.

Start with `list_memories`. Preserve existing knowledge; on a new project discover real patterns
from its code before creating memories. Shipped generic memories stay at the root; project patterns
use `patterns/<name>`. The PRD is owned by `prd-author`; this sync does not rewrite it.

## Phase 0 — Scope the sync from the marker

The task flow writes only the code-bound docs (changelog, `patterns/domain-rules`, public command/interface READMEs
— `PROMT_AGENT.md`, "Documentation"). Everything else is written here, by a manual sync:

1. Read the synced commit: the last non-comment line of `ai-flow/docs/DOCS_SYNCED_AT`. Record
   `git rev-parse HEAD` now — that is the commit this sync documents up to. If the marker is missing,
   empty or not a commit of this repo, perform initial onboarding from the actual implementation
   and all existing notes. Establish the baseline only after a complete sync; a partial sync does not
   create or advance the marker. Never copy a marker SHA from another project.
2. Scope = `git log --oneline <marker>..<head>` and `git diff --stat <marker> <head>`, plus the
   `NOTES.md` of every feature folder (active or under `tasks/done/`) touched in that range — their
   `Docs to update` and `Conflicts` items are your work list. A user-named scope narrows this; it
   does not skip the marker.
3. The code is the truth: where a document disagrees with the implementation, fix the document.
4. After Phase 5 passes, replace the SHA line of `ai-flow/docs/DOCS_SYNCED_AT` with the recorded
   head (keep the comment lines). Advance it only after a complete sync of the whole range; a
   partial sync leaves the marker where it was and reports what is left.

## Memory layout in this repo

- Memories live under `.serena/memories/` as plain `.md` files — readable directly even without the
  Serena MCP.
- Project memories are **namespaced by folder**: `patterns/<name>.md`, addressed as
  `read_memory("patterns/handler-skeleton")`. Keep that prefix — the whole AGENTS.md table uses it.
- One memory = one *task trigger* ("when would the agent need this?"), not one topic.
- Inside a memory, reference a sibling as `mem:patterns/<name>` (the existing convention).

## Phase 1 — Discover

Use Serena's tools (`get_symbols_overview`, `find_symbol`, `search_for_pattern`, `list_dir`) — do not
read every file blindly. For each candidate pattern find ≥3 real examples before concluding. If
patterns conflict, record both and flag the inconsistency instead of silently picking one.

Categories worth checking: architecture & layering, handler/matcher shape, aggregates, EF
configuration & migrations, use-case structure, options & DI registration, jobs, reports, read-API
endpoints, CRM sync/write, testing conventions, build & verify commands.

## Phase 2 — Decide what becomes a memory

A pattern qualifies only if ALL hold:

- Non-obvious from a quick code read.
- Violating it causes real problems (broken build, regression, review rejection).
- Stable (won't change weekly).

Skip anything a linter enforces, anything C#/.NET conventions already imply, and one-off historical
decisions with no ongoing consequence. Prefer **extending an existing** `patterns/*` memory over
creating a near-duplicate.

Besides *technical patterns*, capture **key domain business rules** — the mechanics themselves:
formulas, coefficients, thresholds, entity lifecycles, invariants (the announced-payment coefficient,
the tariff derivation, what closes a learning process). They qualify the same way: non-obvious,
stable, real cost when violated. Their trigger differs from the existing shape memories: reach for
`patterns/aggregate` or `patterns/event-sourced-aggregate` to learn *how domain code is written*, and
for `patterns/domain-rules` to learn or change *the rule itself*. Keep the rule and its enforcing code
in sync — never change one without the other.

## Phase 3 — Write

New memories use this structure; save with `write_memory("patterns/<name>", "<content>")`:

```
# <Name>

## When to consult
<1–2 lines: which tasks trigger this read>

## Rules
- <concrete, enforceable statement, with a file reference where possible>

## Canonical examples in this codebase
- <path/to/File.cs> — <what makes it canonical>

## Anti-patterns
- <what NOT to do, and why>
```

For a **domain business-rule** memory (`patterns/domain-rules`) use this knowledge-shaped variant
instead — it captures the rule, not a coding convention, so `Rationale` + `Source of truth` replace
`Anti-patterns`:

```
# <Name>

## When to consult
<1–2 lines: which tasks need the rule itself>

## Rules & mechanics
- <rule in plain words> → <formula> → <concrete values/thresholds> → <invariants it upholds>

## Rationale / why
- <why the rule exists — the intent behind the number or formula>

## Source of truth
- <spec or task path> — where it is specified; <path/to/File.cs:line> — where the code enforces it
```

**Do not mass-rewrite the existing memories into this shape.** They are dense, code-template-driven and
working; reshape one only when you are already editing it for content reasons.

## Phase 4 — Wire AGENTS.md

Keep the "Project knowledge (Serena memories)" table in `AGENTS.md` in sync: one row per memory,
trigger → `read_memory("patterns/<name>")`. Never a row without a memory, never a memory without a row.

After establishing a new pattern or correcting an outdated one, update the memory with
`write_memory(...)`. Do not silently diverge from a memory — fix it or escalate the conflict.

## Phase 4b — Project overview in specs

Keep `ai-flow/docs/specs/README.md` current: fill **only** its Overview + Capabilities from what you
discovered, and maintain the "Feature index". Do NOT pre-create per-feature spec folders — those
appear as features are implemented: for every feature in the sync scope, create
`specs/<feature>/README.md` (target, from the DesignReview) if missing and write `IMPLEMENTED.md`
(as-built: behavior, key files, decisions, deviations) from its notes and the final code, then add it
to the index. The task flow no longer writes them.

Specs are not a second copy of the READMEs: the root `README.md` documents the bot for operators,
`ai-flow/docs/specs/` records per improvement what was intended and what was built. Conventions stay
in memories, never in specs.

On a docs sync, reconcile the factual Design Review in each affected service's own `README.md` (next
to its code) with its current code, contracts, migrations and deployment configuration — only the
parts whose facts changed in the sync range; create a review only for a service that has none. Use the
eight-part checklist in `PROMT_AGENT.md`, including business-readable purpose and use cases plus a
separate list of aggregate mutations. Keep the original planning DesignReview under `ai-flow/docs/tasks/<feature>/README.md`
(or its `done/` archive); do not replace it with the service's as-built review. Report a missing or
outdated review as documentation drift and distinguish implemented, enabled, deployed and planned
behavior.

## Phase 5 — Self-check before reporting done

1. Every memory written is referenced from AGENTS.md (no orphans).
2. Every AGENTS.md row points to a memory that exists — verify with `list_memories`.
3. Each memory contains ≥1 concrete codebase reference, not just abstract rules.
4. No memory duplicates another's content.
5. Any build/test command you documented was actually executed and confirmed.
6. `python ai-flow/hooks/check_memory_sync.py` reports no drift (it compares the AGENTS.md
   `read_memory(...)` rows against the files under `.serena/memories/`).
7. `ai-flow/docs/DOCS_SYNCED_AT` points at the head recorded in Phase 0 (complete sync only).


## Final report

- Sync range: `<marker>..<head>`, and whether the marker was advanced.
- Memories created/updated: list with one-line summaries.
- The AGENTS.md table diff.
- Pattern conflicts found in the codebase that the team should resolve.
