#!/usr/bin/env python3
"""
Hook: report how far the documentation lags behind the code.

Specs, service Design Reviews and `patterns/*` memories are not written by the task flow; they are
written by a manual doc sync (`/sync-docs` -> doc-keeper). `ai-flow/docs/DOCS_SYNCED_AT` holds the
last commit the docs reflect; the sync documents `<marker>..HEAD` and then advances the marker.
Without a reminder the gap grows unnoticed, so this hook prints it.

This hook only reports; the fix is `/sync-docs`.

Designed as a Claude Code hook (registered in .claude/settings.json). Reads the hook event JSON from
stdin (for the project `cwd`); if absent, falls back to the current working directory. Stdlib only.

Configuration: ai-flow/hooks/hooks.config.json -> "docs_sync":
  enabled  true|false          master switch
  mode     "warn" | "off"      warn = print a non-blocking notice; off = do nothing

Exit code is always 0 (non-blocking).
"""

import json
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

DEFAULT_CONFIG = {"enabled": True, "mode": "warn"}

MARKER_REL = Path("ai-flow") / "docs" / "DOCS_SYNCED_AT"
# Conventional-commit scope: `feat(m25-xl-delivery): ...`, `fix(trainer,booster): ...`.
SCOPE_RE = re.compile(r"^[a-z]+\(([^)]+)\)!?:")


def load_config(project_dir: Path) -> dict:
    path = project_dir / "ai-flow" / "hooks" / "hooks.config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_CONFIG)
    section = raw.get("docs_sync")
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


def read_marker(project_dir: Path) -> str | None:
    """The last non-comment line of the marker file is the synced commit."""
    try:
        lines = (project_dir / MARKER_REL).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    shas = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    return shas[-1] if shas else None


def git(project_dir: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=project_dir, capture_output=True, check=False,
                                text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def docs_lag(project_dir: Path, sha: str) -> tuple[int, list[str]] | None:
    """(commits since the marker, their commit scopes) or None when the marker is unknown."""
    if git(project_dir, "cat-file", "-e", f"{sha}^{{commit}}") is None:
        return None
    subjects = (git(project_dir, "log", "--format=%s", f"{sha}..HEAD") or "").splitlines()
    scopes = set()
    for subject in subjects:
        match = SCOPE_RE.match(subject)
        if match:
            scopes.update(s.strip() for s in match.group(1).split(",") if s.strip())
    return len(subjects), sorted(scopes)


def main() -> None:
    project_dir = project_dir_from_stdin()
    config = load_config(project_dir)
    if not config.get("enabled", True) or config.get("mode") == "off":
        return

    sha = read_marker(project_dir)
    if sha is None:
        print(f"[ai-flow] {MARKER_REL.as_posix()} is missing or empty: the doc sync baseline is "
              "unknown. Run /sync-docs.")
        return
    lag = docs_lag(project_dir, sha)
    if lag is None:
        print(f"[ai-flow] docs marker {sha[:8]} is not a commit of this repository. Run /sync-docs.")
        return
    commits, scopes = lag
    if commits == 0:
        return
    print(f"[ai-flow] docs synced at {sha[:8]}: {commits} commit(s) since are not reflected in "
          "specs / service Design Reviews / memories.")
    if scopes:
        print(f"  Scopes: {', '.join(scopes)}")
    print("  Fix: /sync-docs (doc-keeper), when convenient.")


if __name__ == "__main__":
    main()
