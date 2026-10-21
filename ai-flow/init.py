#!/usr/bin/env python3
"""
ai-flow installer.

Deploys the flow into a new or existing repository for Claude Code and Codex.
AGENTS.md owns the rules; CLAUDE.md imports it. Existing client settings are merged,
not replaced. Other CLIs can adapt the flow with PROMT_TOOL.md.
Requires Python 3.11 or newer (stdlib tomllib).

Usage:
    python ai-flow/init.py init [--target DIR] [--lang LANG] [--comm-lang LANG] [--force] [--no-serena]
    python ai-flow/init.py setup-mcp [--target DIR]   (alias: setup-serena)
"""

import argparse
import json
import shutil
import sys
import re
import tomllib
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

FLOW_DIR = Path(__file__).resolve().parent
SOURCE_ROOT = FLOW_DIR.parent

SERENA_REPO = "git+https://github.com/oraios/serena"
HOOK_COMMANDS = [f"python ai-flow/hooks/{name}.py" for name in
                 ("check_memory_sync", "check_task_archive", "check_docs_sync")]
# MCP servers declared in the committed .mcp.json — Claude Code must trust them non-interactively
# (under --dangerously-skip-permissions) via .claude/settings.json's enabledMcpjsonServers.
MCPJSON_SERVERS = ["serena", "codebase-memory-mcp"]
GRAPH_BIN = "codebase-memory-mcp"

# Template files copied on `init` (relative to the repo root).
MANIFEST = [
    "README.md", "AGENTS.md", "CLAUDE.md", ".gitignore", ".mcp.json",
    "ai-flow/init.py", "ai-flow/run_tasks.py", "ai-flow/scoped_build.py", "ai-flow/timing.py",
    "ai-flow/run_feature_with_fallback.py", "ai-flow/agents.yml",
    "ai-flow/docs/specs/README.md", "ai-flow/docs/tasks/README.md", "ai-flow/docs/CHANGELOG.md",
    ".serena/project.yml", ".serena/memories/suggested-commands.md",
    ".serena/memories/task-completion.md", ".github/workflows/ai-flow-tasks.yml",
]
# Install the complete maintained flow, including both clients and normative core templates.
for pattern in ("ai-flow/docs/prompts/*.md", "ai-flow/docs/core_templates/*.md",
                "ai-flow/hooks/*.py", "ai-flow/hooks/*.json", "ai-flow/tests/test_*.py",
                ".claude/agents/*.md", ".claude/skills/*/SKILL.md",
                ".codex/agents/*.toml", ".agents/skills/*/SKILL.md"):
    MANIFEST.extend(sorted(p.relative_to(SOURCE_ROOT).as_posix()
                           for p in SOURCE_ROOT.glob(pattern)))


COMM_LANG = {
    "en": "English", "ru": "Russian", "de": "German", "fr": "French",
    "es": "Spanish", "pt": "Portuguese", "uk": "Ukrainian", "zh": "Chinese",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def info(msg: str) -> None:
    print(f"  {msg}")


def copy_manifest(target: Path, *, force: bool) -> tuple[int, int]:
    copied = skipped = 0
    for rel in MANIFEST:
        src = SOURCE_ROOT / rel
        if not src.exists():
            continue
        dst = target / rel
        if dst.exists() and not force:
            info(f"skip (exists): {rel}")
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    return copied, skipped


def _replace_line(path: Path, contains: str, new_line: str) -> None:
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    out = [new_line if contains in ln else ln for ln in lines]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def apply_lang(target: Path, lang: str) -> None:
    """Set the Serena project language."""
    pyml = target / ".serena" / "project.yml"
    if not pyml.exists():
        return
    lines = pyml.read_text(encoding="utf-8").splitlines()
    out, i = [], 0
    while i < len(lines):
        out.append(lines[i])
        if lines[i].strip() == "languages:":
            out.append(f"  - {lang}")
            # skip existing list items
            i += 1
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                i += 1
            continue
        i += 1
    pyml.write_text("\n".join(out) + "\n", encoding="utf-8")
    info(f"serena language: {lang}")


def apply_comm_lang(target: Path, comm_lang: str) -> None:
    name = COMM_LANG.get(comm_lang.lower(), comm_lang.capitalize())
    _replace_line(
        target / "AGENTS.md",
        "Communication language:",
        f"**Communication language: {name}.** <!-- set by ai-flow/init.py --comm-lang -->",
    )
    info(f"communication language: {name}")


def merge_gitignore(target: Path) -> None:
    gi = target / ".gitignore"
    marker = "# --- ai-flow ---"
    block = (
        f"\n{marker}\n.serena/cache/\n.claude/cache/\n.claude/tsc-cache/\n"
        "__pycache__/\n*.pyc\nBUILD_PROMPT.md\n"
    )
    existing = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if marker in existing:
        return
    gi.write_text(existing + block, encoding="utf-8")
    info("updated .gitignore")


def _merge_hooks(data: dict) -> bool:
    session = data.setdefault("hooks", {}).setdefault("SessionStart", [])
    existing = {hook.get("command") for group in session if isinstance(group, dict)
                for hook in group.get("hooks", []) if isinstance(hook, dict)}
    missing = [{"type": "command", "command": command}
               for command in HOOK_COMMANDS if command not in existing]
    if missing:
        session.append({"hooks": missing})
    return bool(missing)


def merge_settings(target: Path) -> None:
    """Preserve client settings and custom hooks; register all three checks idempotently."""
    for client, filename in ((".claude", "settings.json"), (".codex", "hooks.json")):
        path = target / client / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        changed = _merge_hooks(data)
        if client == ".claude":
            trusted = data.setdefault("enabledMcpjsonServers", [])
            for name in MCPJSON_SERVERS:
                if name not in trusted:
                    trusted.append(name)
                    changed = True
        if changed:
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            info(f"merged hooks/settings: {client}/{filename}")
    merge_codex_config(target)


def merge_codex_config(target: Path) -> None:
    """Add missing bundled MCP/role keys without changing user-defined values or comments."""
    path = target / ".codex" / "config.toml"
    template = (SOURCE_ROOT / ".codex" / "config.toml").read_text(encoding="utf-8")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    current = tomllib.loads(text)  # fail before writing malformed existing config
    wanted = tomllib.loads(template)
    for category in ("mcp_servers", "agents"):
        for name, values in wanted.get(category, {}).items():
            present = current.get(category, {}).get(name, {})
            missing = {key: value for key, value in values.items() if key not in present}
            if not missing:
                continue
            section = f"{category}.{name}"
            content = "".join(f"{key} = {json.dumps(value)}\n" for key, value in missing.items())
            match = re.search(r"^\[" + re.escape(section) + r"\][^\n]*\n", text, re.M)
            if match:
                following = re.search(r"^\[", text[match.end():], re.M)
                end = match.end() + following.start() if following else len(text)
                text = text[:end].rstrip() + "\n" + content + "\n" + text[end:]
            else:
                text = text.rstrip() + f"\n\n[{section}]\n" + content
    tomllib.loads(text)  # validate the merged result before touching the file
    if not path.exists() or text != path.read_text(encoding="utf-8"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.lstrip(), encoding="utf-8")
        info("merged .codex/config.toml")


# ---------------------------------------------------------------------------
# MCP setup (Serena + codebase-memory-mcp code graph)
# ---------------------------------------------------------------------------

def setup_mcp(target: Path) -> None:
    # The committed project-level .mcp.json is the single source of truth (local + CI): it declares
    # both Serena and codebase-memory-mcp. Do NOT `claude mcp add serena` — that registers a second
    # copy at user scope and double-registers the server. Just verify the file and the runtime
    # dependencies, then remind about the trust list.
    if shutil.which("uvx") is None:
        info("uvx not found — install `uv` (https://astral.sh/uv), then re-run setup-mcp.")

    mcp = target / ".mcp.json"
    if mcp.exists():
        info(".mcp.json present — project-level source for serena + codebase-memory-mcp")
    else:
        info("WARNING: .mcp.json is missing — re-run `init` (or copy it from the template).")
    if shutil.which(GRAPH_BIN) is None:
        info(f"{GRAPH_BIN} not found on PATH — install it (README: 'Запуск задач в GitHub "
             "Actions') so the code graph is available.")
    info("Claude Code trusts both servers via .claude/settings.json → enabledMcpjsonServers "
         "(merged by init).")
    info("Codex reads the same servers from .codex/config.toml. Trust the project in Codex. "
         "Other CLIs can adapt the flow with PROMT_TOOL.md.")
    info("Next: run ai-flow/docs/prompts/PROMT_SERENA.md (or the /sync-docs skill) to populate memory.")


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_init(args) -> None:
    target = Path(args.target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    print(f"Deploying ai-flow into: {target}  (tools: Claude Code + Codex)")

    copied, skipped = copy_manifest(target, force=args.force)
    info(f"files: {copied} copied, {skipped} skipped")
    apply_lang(target, args.lang)
    apply_comm_lang(target, args.comm_lang)
    merge_gitignore(target)
    merge_settings(target)
    if not args.no_serena:
        setup_mcp(target)

    print("\nDone. Next steps:")
    print("  1) Verify .serena/project.yml language and ai-flow/agents.yml agent flags.")
    print("  2) Populate memory: run ai-flow/docs/prompts/PROMT_SERENA.md (or /sync-docs).")
    print("  3) Author tasks (/new-task) and run:  python ai-flow/run_tasks.py")
    print("  For a CLI other than Claude Code or Codex, give it")
    print("  ai-flow/docs/prompts/PROMT_TOOL.md to adapt the flow to that tool.")


def cmd_setup_mcp(args) -> None:
    setup_mcp(Path(args.target).resolve())


def main() -> None:
    p = argparse.ArgumentParser(description="ai-flow installer (Claude Code + Codex, Python 3.11+).")
    sub = p.add_subparsers(dest="command", required=True)

    pi = sub.add_parser("init", help="deploy the flow into a new or existing repo")
    pi.add_argument("--target", default=".")
    pi.add_argument("--lang", default="python")
    pi.add_argument("--comm-lang", default="en")
    pi.add_argument("--force", action="store_true")
    pi.add_argument("--no-serena", action="store_true")
    pi.set_defaults(func=cmd_init)

    ps = sub.add_parser("setup-mcp", aliases=["setup-serena"],
                        help="verify the MCP servers (Serena + code graph) for Claude Code and Codex")
    ps.add_argument("--target", default=".")
    ps.set_defaults(func=cmd_setup_mcp)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
