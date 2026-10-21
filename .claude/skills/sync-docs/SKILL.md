---
name: sync-docs
description: >
  Refresh Serena memories, the AGENTS.md knowledge table, ai-flow/docs/specs/ and the README docs to
  match the current codebase. Use after code/behavior changes, when a reusable pattern appears, or when
  docs have drifted.
---

# sync-docs

Route documentation and knowledge maintenance to the `doc-keeper` subagent.

1. Determine the scope: the commits after `ai-flow/docs/DOCS_SYNCED_AT` (the task flow writes only
   the changelog, `patterns/domain-rules` and public command/interface READMEs; specs, service Design Reviews and
   other memories are written here). A change the user names narrows it. List existing memories before writing;
   if there is no valid marker, perform initial onboarding and establish a baseline only after a
   complete sync. Follow `ai-flow/docs/prompts/PROMT_SERENA.md` (Phase 0).
2. Delegate to the **doc-keeper** subagent (using the current client's subagent mechanism).
3. Report the sync range and whether the marker advanced, updated memories, specs
   (`ai-flow/docs/specs/`), docs, and the "Project knowledge" table diff in `AGENTS.md`. `python ai-flow/hooks/check_memory_sync.py` must report no drift afterwards.

This skill is thin — all logic lives in the `doc-keeper` subagent. Do not edit docs/memories inline here.
