#!/usr/bin/env python3
"""
Hook: report feature folders whose tasks are all done but which were never archived.

`ai-flow/docs/tasks/<feature>/` holds a feature in flight; once every task of it has moved into the
feature's `done/` subfolder, the whole folder belongs in the global archive
`ai-flow/docs/tasks/done/<feature>/`. The orchestrator (`run_tasks.py`) does that automatically, but a
task executed interactively leaves the archive step to the agent — and it gets forgotten, so finished
features pile up next to the active ones and the folder becomes hard to read.

This hook only reports; the fix is one command:
    python ai-flow/run_tasks.py --archive-completed

Designed as a Claude Code hook (registered in .claude/settings.json). Reads the hook event JSON from
stdin (for the project `cwd`); if absent, falls back to the current working directory. Stdlib only.

Configuration: ai-flow/hooks/hooks.config.json -> "task_archive":
  enabled  true|false          master switch
  mode     "warn" | "off"      warn = print a non-blocking notice; off = do nothing

Exit code is always 0 (non-blocking).
"""

import json
import sys
from pathlib import Path

# Some Windows consoles default to a non-UTF-8 code page; keep output ASCII-safe anyway.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

DEFAULT_CONFIG = {"enabled": True, "mode": "warn"}

TASKS_REL = Path("ai-flow") / "docs" / "tasks"
DONE_DIR = "done"


def load_config(project_dir: Path) -> dict:
    path = project_dir / "ai-flow" / "hooks" / "hooks.config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_CONFIG)
    section = raw.get("task_archive")
    if not isinstance(section, dict):
        return dict(DEFAULT_CONFIG)
    config = dict(DEFAULT_CONFIG)
    config.update(section)
    return config


def project_dir_from_stdin() -> Path:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        cwd = payload.get("cwd") or payload.get("project_dir")
        if cwd:
            return Path(cwd)
    except Exception:
        pass
    return Path.cwd()


def has_deferred_tasks(feature_dir: Path) -> bool:
    """Task files parked outside `done/` (e.g. `after-prod/`) — hidden from the runner on purpose,
    but still unfinished work, so the feature is NOT ready for the archive."""
    for path in feature_dir.rglob("*.md"):
        if path.parent == feature_dir or path.stem.lower() in {"readme", "notes"}:
            continue
        if path.relative_to(feature_dir).parts[0] in {"reports", "superseded"}:
            continue
        if DONE_DIR not in path.relative_to(feature_dir).parts:
            return True
    return False


def completed_but_unarchived(tasks_dir: Path) -> list[tuple[str, int]]:
    """[(feature, finished task count)] for folders that are done yet still sit outside done/."""
    stale = []
    for feature_dir in sorted(p for p in tasks_dir.iterdir() if p.is_dir() and p.name != DONE_DIR):
        # A task file at the top level (README excluded) means the feature is still in flight.
        if any(p.stem.lower() not in {"readme", "notes"} for p in feature_dir.glob("*.md")):
            continue
        if has_deferred_tasks(feature_dir):
            continue
        finished = list((feature_dir / DONE_DIR).glob("*.md"))
        if finished:
            stale.append((feature_dir.name, len(finished)))
    return stale


def main() -> None:
    project_dir = project_dir_from_stdin()
    config = load_config(project_dir)
    if not config.get("enabled", True) or config.get("mode") == "off":
        return

    tasks_dir = project_dir / TASKS_REL
    if not tasks_dir.is_dir():
        return

    stale = completed_but_unarchived(tasks_dir)
    if not stale:
        return

    print(f"[ai-flow] {len(stale)} completed feature folder(s) not archived into tasks/{DONE_DIR}/:")
    for feature, count in stale:
        print(f"  {feature}  ({count} task(s) finished)")
    print("  Fix: python ai-flow/run_tasks.py --archive-completed")


if __name__ == "__main__":
    main()
