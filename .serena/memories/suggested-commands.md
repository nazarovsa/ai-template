# suggested-commands

## When to consult
Running, installing or adapting ai-flow.

## Commands
- `python ai-flow/init.py init --target <DIR> --lang python --comm-lang en` — install both clients
  (Python 3.11+); preserve existing files unless --force, merge client settings/hooks.
- `python ai-flow/init.py setup-mcp` — check MCP dependencies for Claude Code and Codex.
- `python ai-flow/run_tasks.py --feature <name>` — implement a feature with one final gate.
- `python ai-flow/run_tasks.py --milestone M1` — linked features, one final gate; Manual gates pause
  until explicitly authorized with --allow-manual-gate <exact-feature-folder>.
- `python ai-flow/run_tasks.py --task <stem>` — one task including its tests/docs.
- `python ai-flow/run_tasks.py --agent codex` / `--agent claude` — choose a bundled executor.
- `python ai-flow/run_tasks.py --dry-run` — inspect the plan without agents or commits.
- `python ai-flow/run_tasks.py --archive-completed` — sweep complete verified features.
- `python ai-flow/run_tasks.py --max-parallel 4` — cap mutual Parallel with batches; 0/1 disables.
- `python -m unittest discover -s ai-flow/tests` — local flow tests using fake agents.
- Hooks: `python ai-flow/hooks/check_memory_sync.py`, `check_task_archive.py`, `check_docs_sync.py`.
- Application build/test commands belong in AGENTS.md and task Context, not in this generic template.

## Layout
AGENTS.md owns the rules; CLAUDE.md imports it. Both clients share role/skill contents.
Prompts: ai-flow/docs/prompts/. Tasks: ai-flow/docs/tasks/<feature>/ plus NOTES.md and done/.
Specs: ai-flow/docs/specs/<feature>/README.md + IMPLEMENTED.md. Journal: ai-flow/docs/CHANGELOG.md.
Project knowledge: .serena/memories/patterns/. Other CLIs: PROMT_TOOL.md. Manual doc sync: /sync-docs.
