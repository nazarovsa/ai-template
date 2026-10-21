#!/usr/bin/env python3
"""Run one feature with an isolated Claude subscription profile and a guarded fallback."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Mapping, TextIO


FLOW_DIR = Path(__file__).resolve().parent
REPO_ROOT = FLOW_DIR.parent
RUN_TASKS = FLOW_DIR / "run_tasks.py"
OUTPUT_TAIL_LIMIT = 16_384

_REQUIRED_SECRETS = ("CLAUDE_CODE_OAUTH_TOKEN", "OPENROUTER_API_KEY")
_SUBSCRIPTION_ONLY_REMOVALS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "OPENROUTER_API_KEY",
)
_ACCESS_FAILURE_PATTERNS = (
    re.compile(r"account is on hold", re.IGNORECASE),
    re.compile(r"(?:inactive subscription|subscription (?:is )?inactive)", re.IGNORECASE),
    re.compile(r"(?:invalid oauth token|oauth token (?:is )?invalid)", re.IGNORECASE),
    re.compile(
        r"(?:expired oauth token|oauth token (?:(?:has|is) )?expired)",
        re.IGNORECASE,
    ),
)


def build_subscription_environment(parent: Mapping[str, str]) -> dict[str, str]:
    environment = dict(parent)
    for name in _SUBSCRIPTION_ONLY_REMOVALS:
        environment.pop(name, None)
    return environment


def build_openrouter_environment(parent: Mapping[str, str]) -> dict[str, str]:
    openrouter_key = parent["OPENROUTER_API_KEY"]
    environment = dict(parent)
    environment.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    environment.pop("OPENROUTER_API_KEY", None)
    environment["ANTHROPIC_BASE_URL"] = "https://openrouter.ai/api"
    environment["ANTHROPIC_AUTH_TOKEN"] = openrouter_key
    environment["ANTHROPIC_API_KEY"] = ""
    environment["ANTHROPIC_DEFAULT_SONNET_MODEL"] = "~anthropic/claude-sonnet-latest"
    return environment


def _runner_argv(
    feature: str,
    agent: str,
    *,
    model: str | None,
    max_parallel: int | None,
    dry_run: bool,
    allow_dirty: bool,
) -> list[str]:
    argv = [
        sys.executable,
        str(RUN_TASKS),
        "--feature",
        feature,
        "--agent",
        agent,
    ]
    if model is not None:
        argv.extend(("--model", model))
    if max_parallel is not None:
        argv.extend(("--max-parallel", str(max_parallel)))
    if dry_run:
        argv.append("--dry-run")
    if allow_dirty:
        argv.append("--allow-dirty")
    return argv


def _redact(text: str, secrets: tuple[str, ...]) -> str:
    for secret in sorted((value for value in secrets if value), key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    return text


def _run_child(
    argv: list[str],
    environment: Mapping[str, str],
    output: TextIO,
    secrets: tuple[str, ...],
) -> tuple[int, str]:
    process = subprocess.Popen(
        argv,
        cwd=REPO_ROOT,
        env=dict(environment),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    tail = ""
    try:
        if process.stdout is None:
            raise RuntimeError("child process output stream is unavailable")
        for line in process.stdout:
            safe_line = _redact(line, secrets)
            output.write(safe_line)
            output.flush()
            tail = (tail + safe_line)[-OUTPUT_TAIL_LIMIT:]
        return process.wait(), tail
    finally:
        if process.stdout is not None:
            process.stdout.close()


def _is_subscription_access_failure(output_tail: str) -> bool:
    return any(pattern.search(output_tail) is not None for pattern in _ACCESS_FAILURE_PATTERNS)


def run(
    feature: str,
    *,
    model: str | None = None,
    max_parallel: int | None = None,
    dry_run: bool = False,
    allow_dirty: bool = False,
    environ: Mapping[str, str] | None = None,
    output: TextIO | None = None,
) -> int:
    parent = os.environ if environ is None else environ
    destination = sys.stdout if output is None else output
    missing = [
        name
        for name in _REQUIRED_SECRETS
        if not str(parent.get(name, "")).strip()
    ]
    if missing:
        for name in missing:
            destination.write(f"{name}\n")
        destination.flush()
        return 2

    oauth_token = parent["CLAUDE_CODE_OAUTH_TOKEN"]
    openrouter_key = parent["OPENROUTER_API_KEY"]
    secrets = (oauth_token, openrouter_key)
    common_options = {
        "model": model,
        "max_parallel": max_parallel,
        "dry_run": dry_run,
        "allow_dirty": allow_dirty,
    }

    primary_code, primary_tail = _run_child(
        _runner_argv(feature, "claude-subscription", **common_options),
        build_subscription_environment(parent),
        destination,
        secrets,
    )
    if primary_code == 0 or not _is_subscription_access_failure(primary_tail):
        return primary_code

    destination.write("Profile transition: claude-subscription -> claude-openrouter\n")
    destination.flush()
    fallback_code, _ = _run_child(
        _runner_argv(feature, "claude-openrouter", **common_options),
        build_openrouter_environment(parent),
        destination,
        secrets,
    )
    return fallback_code


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run a feature with Claude subscription auth and a guarded OpenRouter fallback."
    )
    parser.add_argument("--feature", required=True)
    parser.add_argument("--model")
    parser.add_argument("--max-parallel", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args()
    raise SystemExit(
        run(
            args.feature,
            model=args.model,
            max_parallel=args.max_parallel,
            dry_run=args.dry_run,
            allow_dirty=args.allow_dirty,
        )
    )


if __name__ == "__main__":
    main()
