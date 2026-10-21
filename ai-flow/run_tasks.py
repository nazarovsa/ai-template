#!/usr/bin/env python3
"""
Automated task executor (multi-agent).

Layout:
    Flow infrastructure lives in `ai-flow/`. The project root is its parent
    (REPO_ROOT). Task/spec artifacts live under `ai-flow/docs/`, Serena memory
    lives in `<REPO_ROOT>/.serena/memories/`. The agent runs with cwd = REPO_ROOT
    so it sees and edits the whole project, not just `ai-flow/`.

Tasks are grouped by feature. Each feature is a folder; each task is a file inside it:
    ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/README.md              # DesignReview of the feature
    ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/<YYYYMMddHHmm_TASK>.md  # a task
On completion a task file is MOVED to the feature's done/ subfolder:
    ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/done/<...>.md
When ALL tasks of a feature are done, the whole feature folder is MOVED into the
global done/ catalog (archive of fully completed features):
    ai-flow/docs/tasks/done/<YYYYMMddHHmm_FEATURE>/
Pending tasks run in filename order (timestamp prefix => chronological); explicit
`Depends on:` lines gate ordering. `README.md` (the DesignReview) and `NOTES.md` (the
feature notes) inside a feature folder are not tasks.

Parallel batches (`parallel` in agents.yml, `--max-parallel`) — declared safe peers of ONE
feature that name each other in `Parallel with:` (mutually and completely) run as one atomic batch.
Each worker runs in its own detached git worktree from the same base commit and does not touch shared
docs (rules file, changelog, specs, memories, task Markdown incl. NOTES.md); the successful worker
commits are cherry-picked in task-filename order into an integration worktree, one integration pass
reconciles them and writes the shared docs, and only then is the main branch fast-forwarded. Any
failure leaves the main worktree untouched. Parallel mode requires git auto-commit and a clean main
worktree; `--task` runs are always sequential.

Unit of work (`unit_of_work` in agents.yml; legacy name `test_gate`) — the green-tests gate and the
documentation both apply to the requested scope:
    feature (default) — a feature run (no --task) tells each task agent to write its tests (TDD) and
        compile changed projects/modules, but NOT run the tests, and record what it built only in the
        feature notes (<feature>/NOTES.md, fed to every later task). Once a feature has no pending
        tasks, a verification pass (PROMT_VERIFY.md) builds the solution, runs the whole test suite,
        fixes failures, then records the code-bound docs (changelog, domain-rules memory, bot
        command READMEs) from the notes; only a green pass archives the feature. A feature whose tasks are all in done/
        but which is not archived yet is unverified, and is verified first on the next run. A --task
        run is a single-task unit: that task runs its tests and writes the code-bound docs itself.
    milestone (--milestone Mx) — linked features run in roadmap order; a single final verification
        pass builds/tests all code, then writes code-bound docs. Production exit criteria remain separate.
    task — every task builds, runs the tests and writes the code-bound docs; features are archived
        right after their last task.

Documentation split: specs (target/as-built), service Design Reviews and the other patterns/*
memories are NOT written by this flow. They are written by a manual doc sync (/sync-docs ->
doc-keeper) over the commits after ai-flow/docs/DOCS_SYNCED_AT, which the sync then advances.

Prompt size: an agent with `loads_rules: true` (a CLI that auto-loads the project rules file,
`context.rules_file`, default AGENTS.md) does not get it embedded again, and only the last
`context.changelog_entries` changelog entries are sent.

Agents are configured in `ai-flow/agents.yml` (this repo ships `claude` and `codex`; onboard another
agentic CLI with ai-flow/docs/prompts/PROMT_TOOL.md). The prompt is piped via stdin, unless the agent
command contains the `{prompt_file}` placeholder — then the prompt is written to a temp file whose
path is substituted into the command (paths with spaces must be quoted in the command template
itself). The completion marker (default <promise>COMPLETE</promise>) and per-task timeout come from
the config.

Usage:
    python ai-flow/run_tasks.py                      # default agent from agents.yml
    python ai-flow/run_tasks.py --agent codex --model gpt-5.6-sol   # override agent / model
    python ai-flow/run_tasks.py --feature user-login # only tasks in matching feature folders
    python ai-flow/run_tasks.py --milestone M4      # linked features then one verification/docs pass
    python ai-flow/run_tasks.py --milestone M4 --allow-manual-gate <feature-folder>
    python ai-flow/run_tasks.py --task add-login     # only tasks whose name matches
    python ai-flow/run_tasks.py --max-parallel 4     # explicit parallel batches, up to 4 workers
    python ai-flow/run_tasks.py --dry-run            # show the plan without executing
    python ai-flow/run_tasks.py --allow-dirty        # run with a dirty tree (it commits `git add -A`)
    python ai-flow/run_tasks.py --archive-completed  # sweep fully done+verified features into done/
    python ai-flow/run_tasks.py --config path.yml    # custom config
"""

import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import signal
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from timing import RunTiming, ascii_chart

# Ensure UTF-8 output
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML is required. Install it with:  pip install pyyaml")
    sys.exit(1)

FLOW_DIR = Path(__file__).resolve().parent
REPO_ROOT = FLOW_DIR.parent
DEFAULT_CONFIG = FLOW_DIR / "agents.yml"
DEFAULT_RULES_FILE = "AGENTS.md"  # the project rules file (override: context.rules_file)

COMMIT_MAX_LEN = 155  # commit message limit (see the rules file)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(path: Path) -> dict:
    if not path.exists():
        print(f"ERROR: config not found: {path}")
        sys.exit(1)
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def resolve(rel: str, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve a config-relative path against a repository checkout."""
    return (repo_root / rel).resolve()


def display_rel(path: Path, repo_root: Path) -> Path:
    """Path relative to the checkout for prompt text; absolute fallback if unrelated."""
    try:
        return path.relative_to(repo_root)
    except ValueError:
        return path


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

@dataclass
class Task:
    id: str          # filename stem, e.g. "202607121430_add-login-endpoint"
    feature: str     # feature folder name, e.g. "202607121430_user-login"
    title: str
    content: str
    deps: list[str] = field(default_factory=list)
    parallel_with: list[str] = field(default_factory=list)
    file: Path | None = None


# ---------------------------------------------------------------------------
# Task discovery — tasks live in feature folders; completed tasks move to done/
#   ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/<YYYYMMddHHmm_TASK>.md
#   ai-flow/docs/tasks/<YYYYMMddHHmm_FEATURE>/done/<...>.md   (completed task)
#   ai-flow/docs/tasks/done/<YYYYMMddHHmm_FEATURE>/           (fully completed feature)
# ---------------------------------------------------------------------------

DONE_DIR = "done"  # both the per-feature done/ subfolder and the global done/ catalog
NOTES_FILE = "NOTES.md"  # feature notes: each task appends what it built, later tasks read it
NON_TASK_STEMS = {"readme", "notes"}  # feature-folder files that are not tasks


def milestone_features(tasks_dir: Path, milestone: str) -> list[str]:
    """Read the ordered, linked feature list from a milestone's Features line."""
    roadmap = tasks_dir / "MILESTONES.md"
    content = roadmap.read_text(encoding="utf-8") if roadmap.exists() else ""
    match = re.search(rf"^##\s+{re.escape(milestone)}\b[^\n]*\n(.*?)(?=^##\s+M\d+\b|\Z)",
                      content, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    if not match:
        raise ValueError(f"milestone {milestone} was not found in {roadmap}")
    features_line = next((line for line in match.group(1).splitlines()
                          if re.match(r"^- Features(?:\s|:|\()", line)), "")
    features = [Path(link).parent.name for link in
                re.findall(r"\]\(([^)]+/README\.md)\)", features_line)]
    if not features or len(features) != len(set(features)):
        raise ValueError(f"milestone {milestone} needs a unique linked Features list")
    missing = [name for name in features if not (tasks_dir / name).is_dir()
               and not (tasks_dir / DONE_DIR / name).is_dir()]
    if missing:
        raise ValueError(f"milestone {milestone} has missing feature folders: {missing}")
    return features


def milestone_manual_gates(tasks_dir: Path, milestone: str) -> list[str]:
    """Features that require a separate operator decision before their tasks run."""
    content = (tasks_dir / "MILESTONES.md").read_text(encoding="utf-8")
    match = re.search(rf"^##\s+{re.escape(milestone)}\b[^\n]*\n(.*?)(?=^##\s+M\d+\b|\Z)",
                      content, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    if not match:
        return []
    line = next((line for line in match.group(1).splitlines()
                 if line.startswith("- Manual gates:")), "")
    return [Path(link).parent.name for link in
            re.findall(r"\]\(([^)]+/README\.md)\)", line)]


def _is_task_file(path: Path) -> bool:
    return path.stem.lower() not in NON_TASK_STEMS


def _feature_dirs(tasks_dir: Path) -> list[Path]:
    """Active (not fully completed) feature folders. Excludes the global done/ catalog."""
    if not tasks_dir.exists():
        return []
    return [d for d in sorted(tasks_dir.iterdir())
            if d.is_dir() and not d.name.startswith(".") and d.name != DONE_DIR]


def _archived_feature_dirs(tasks_dir: Path) -> list[Path]:
    """Feature folders archived into the global done/ catalog (fully completed features)."""
    catalog = tasks_dir / DONE_DIR
    if not catalog.exists():
        return []
    return [d for d in sorted(catalog.iterdir()) if d.is_dir() and not d.name.startswith(".")]


# A task reference is the ASCII slug of a task file name: `202601010000_slug-with-dashes`. Requiring
# a `_` or `-` filters out the ordinary words of an explanation ("must", "complete", "before"), which
# are otherwise indistinguishable from a task name. A substring reference such as
# `terminal-connection` still passes — it has a dash.
_TASK_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*[_-][A-Za-z0-9._-]*$")

_NONE_TOKENS = ("none", "нет", "-", "—", "n/a")


def _parse_refs(content: str, labels: str) -> list[str]:
    """Task references from a labelled metadata line (`Depends on:`, `Parallel with:`).

    The line is written by people and agents, so parsing must survive four things — each of which
    used to break the queue silently:

    1. **Parenthetical explanations.** `PROMT_TASKS.md` itself suggests `#X (what artifact it
       needs)`, and the words of the explanation became non-existent dependencies — the task was
       blocked forever with `waiting on ['(the', 'field']`.
    2. **Backticks.** Task names are written as `` `202601010000_task` ``; without stripping the
       backticks a dependency matched nothing and blocked the queue too.
    3. **Line wraps.** A long dependency list wraps onto the next line, and reading only the first
       line dropped the tail SILENTLY — the task started too early. That is worse than a block: the
       queue does not fail, it runs in the wrong order.
    4. **A `.md` suffix.** Authors refer to a task the way they see it on disk —
       `202601010000_task.md`. Completed tasks are compared by stem (`completed_stems`), so a name
       with the extension matched nothing and blocked the whole feature forever, including tasks
       whose dependency had long been done.
    """
    m = re.search(rf"(?:\*\*)?(?:{labels}):(?:\*\*)?[ \t]*(.*)", content)
    if not m:
        return []

    # Continuations are indented lines that do not start a new list item, heading, or table row.
    # `[1:]` drops the rest of the current line: m.end() sits right before its newline.
    parts = [m.group(1)]
    for line in content[m.end():].split("\n")[1:]:
        if not line.strip() or not line[:1].isspace() or line.lstrip()[:1] in "-*#|>":
            break
        parts.append(line)

    raw = " ".join(parts)
    raw = re.sub(r"\([^()]*\)", " ", raw)   # parenthetical explanations are not references
    raw = raw.replace("`", " ")             # names are formatted as `code`
    # The tail after a dash is a human remark from the PROMT_TASKS format
    # ("`#X (artifact)` — must complete before this task"), not part of the list.
    raw = re.split(r"\s[—–]\s|\s--\s", raw)[0]

    if raw.strip().lower() in _NONE_TOKENS or not raw.strip():
        return []

    refs: list[str] = []
    for tok in re.split(r"[,\s]+", raw):
        tok = tok.strip().lstrip("#").strip(".,;:")
        if tok.lower().endswith(".md"):
            tok = tok[: -len(".md")]     # the author wrote the file name, not the task name
        if not tok or tok.lower() in _NONE_TOKENS:
            continue
        if not _TASK_REF_RE.match(tok):
            continue  # prose, punctuation, a fragment of a parenthesis
        refs.append(tok)
    return refs


def _parse_deps(content: str) -> list[str]:
    """Dependencies from `Depends on:` / `Зависит от:`."""
    return _parse_refs(content, r"Depends on|Зависит от")


def _parse_parallel_with(content: str) -> list[str]:
    """Explicit peers from `Parallel with:` / `Параллельно с:`."""
    return _parse_refs(content, r"Parallel with|Параллельно с")


def completed_stems(tasks_dir: Path) -> set[str]:
    done: set[str] = set()
    for feat in _feature_dirs(tasks_dir) + _archived_feature_dirs(tasks_dir):
        dd = feat / DONE_DIR
        if dd.exists():
            done |= {p.stem for p in dd.glob("*.md")}
    return done


def _dep_satisfied(dep: str, completed: set[str]) -> bool:
    dep = dep.lower()
    return any(dep == c.lower() or dep in c.lower() for c in completed)


def pending_tasks(tasks_dir: Path) -> list[Task]:
    tasks = []
    for feat in _feature_dirs(tasks_dir):
        for path in sorted(feat.glob("*.md")):
            if not _is_task_file(path):
                continue
            content = path.read_text(encoding="utf-8")
            tasks.append(Task(
                id=path.stem, feature=feat.name,
                title=_first_heading(content) or path.stem,
                content=content, deps=_parse_deps(content),
                parallel_with=_parse_parallel_with(content), file=path,
            ))
    tasks.sort(key=lambda t: (t.feature, t.id))  # timestamp prefixes sort chronologically
    return tasks


def _task_matches_ref(task: Task, ref: str) -> bool:
    ref = ref.lower()
    task_id = task.id.lower()
    return ref == task_id or ref in task_id


def _resolve_parallel_ref(owner: Task, ref: str, pending: list[Task]) -> Task:
    matches = [t for t in pending if t.feature == owner.feature and _task_matches_ref(t, ref)]
    if not matches:
        raise ValueError(f"{owner.id}: parallel peer '{ref}' is not a pending task in {owner.feature}")
    if len(matches) > 1:
        raise ValueError(
            f"{owner.id}: parallel peer '{ref}' is ambiguous: {[t.id for t in matches]}"
        )
    return matches[0]


def select_parallel_batch(ready: list[Task], pending: list[Task], max_workers: int) -> list[Task]:
    """Prefer a declared independent parallel clique among ready tasks, else the first task.

    Parallelism is opt-in and symmetric: every pair in a batch must name each other. Declared peers
    must also be simultaneously ready, otherwise the dependency graph and the parallel declaration
    contradict one another and execution stops instead of silently degrading to sequential order.
    """
    if not ready:
        return []
    first = next((task for task in ready if task.parallel_with), ready[0]) if max_workers >= 2 else ready[0]
    if max_workers < 2 or not first.parallel_with:
        return [ready[0]]

    resolved = [_resolve_parallel_ref(first, ref, pending) for ref in first.parallel_with]
    peers = sorted({t.id: t for t in resolved}.values(), key=lambda t: t.id)
    if any(t.id == first.id for t in peers):
        raise ValueError(f"{first.id}: a task cannot declare itself as a parallel peer")
    ready_ids = {t.id for t in ready}
    not_ready = [t.id for t in peers if t.id not in ready_ids]
    if not_ready:
        raise ValueError(
            f"{first.id}: declared parallel peers are not ready: {not_ready}; "
            "parallel peers must have compatible dependencies"
        )

    full_group = [first, *peers]
    if len(full_group) > max_workers:
        raise ValueError(
            f"parallel batch {[t.id for t in full_group]} needs {len(full_group)} workers, "
            f"but max_parallel is {max_workers}"
        )
    group_ids = {task.id for task in full_group}
    for member in full_group:
        member_peers = {
            _resolve_parallel_ref(member, ref, pending).id for ref in member.parallel_with
        }
        expected = group_ids - {member.id}
        if member_peers != expected:
            raise ValueError(
                f"parallel declarations must be mutual and complete: {member.id} names "
                f"{sorted(member_peers)}, expected {sorted(expected)}"
            )
    return sorted(full_group, key=lambda t: t.id)


def feature_readme(tasks_dir: Path, feature: str) -> str:
    for name in ("README.md", "readme.md"):
        p = tasks_dir / feature / name
        if p.exists():
            return p.read_text(encoding="utf-8")
    return ""


def feature_notes(tasks_dir: Path, feature: str) -> str:
    p = tasks_dir / feature / NOTES_FILE
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def mark_done(task: Task) -> None:
    assert task.file is not None
    dest = task.file.parent / DONE_DIR
    dest.mkdir(exist_ok=True)
    new_path = dest / task.file.name
    task.file.rename(new_path)
    task.file = new_path
    print(f"  -> {task.feature}/{DONE_DIR}/{new_path.name}")


def _has_pending_tasks(feature_dir: Path) -> bool:
    """A feature is still active while any task file remains at its top level (README/NOTES excluded)."""
    return any(_is_task_file(p) for p in feature_dir.glob("*.md"))


def _has_deferred_tasks(feature_dir: Path) -> bool:
    """Task files parked in a subfolder other than `done/` — e.g. `after-prod/`.

    Such a task is hidden from the runner on purpose (task discovery globs only the feature's top
    level) because it must be run by hand at a certain moment. It is still UNFINISHED work, so the
    feature must not be archived: inside `tasks/done/` nobody would ever look at it again.
    """
    for path in feature_dir.rglob("*.md"):
        if path.parent == feature_dir or path.stem.lower() in NON_TASK_STEMS:
            continue
        # reports/ holds run charts; superseded/ keeps replaced tasks for history, not parked work.
        if path.relative_to(feature_dir).parts[0] in {"reports", "superseded"}:
            continue
        if DONE_DIR not in path.relative_to(feature_dir).parts:
            return True
    return False


def archive_feature_if_complete(tasks_dir: Path, feature: str) -> None:
    """Once every task of a feature is done, move the whole feature folder into done/."""
    feature_dir = tasks_dir / feature
    if not feature_dir.exists() or _has_pending_tasks(feature_dir):
        return
    if _has_deferred_tasks(feature_dir):
        print(f"  [skip archive] {feature}/ has deferred tasks outside {DONE_DIR}/ "
              f"(e.g. after-prod/) — still unfinished")
        return
    catalog = tasks_dir / DONE_DIR
    catalog.mkdir(exist_ok=True)
    feature_dir.rename(catalog / feature)
    print(f"  ==> feature complete: {feature}/ -> {DONE_DIR}/{feature}/")


def archive_completed_features(tasks_dir: Path, *, feature_mode: bool) -> list[str]:
    """Archive every feature whose tasks are all done — and, under `unit_of_work: feature`, verified.

    The per-task/verification path already archives automatically; a task finished interactively
    (PROMT_AGENT.md, not this runner) or a verification pass finished interactively (PROMT_VERIFY.md)
    leaves the folder behind — this sweep is a command: `python ai-flow/run_tasks.py --archive-completed`.
    """
    unverified = set(unverified_features(tasks_dir)) if feature_mode else set()
    archived: list[str] = []
    for feature_dir in _feature_dirs(tasks_dir):
        if _has_pending_tasks(feature_dir) or _has_deferred_tasks(feature_dir):
            continue
        if feature_dir.name in unverified:
            continue  # feature mode: tests were deferred — the verification pass must go green first
        done_dir = feature_dir / DONE_DIR
        if not done_dir.exists() or not any(done_dir.glob("*.md")):
            continue  # empty feature folder: nothing was ever finished here, leave it alone
        archive_feature_if_complete(tasks_dir, feature_dir.name)
        archived.append(feature_dir.name)
    return archived


VERIFIED_TASKS_PREFIX = "Verified tasks: "


def verification_report_path(tasks_dir: Path, name: str) -> Path:
    return tasks_dir.parent / "reports" / f"{name}-verification.md"


def write_verification_report(tasks_dir: Path, name: str, ok: bool, chart: str,
                              *, verified_tasks: list[str] | None = None) -> Path:
    """`Verified tasks:` pins the done/ set the pass covered: a feature kept active by deferred tasks
    (manual-gate/, after-prod/) is not re-verified until that set changes."""
    report = verification_report_path(tasks_dir, name)
    report.parent.mkdir(parents=True, exist_ok=True)
    tasks_line = (f"{VERIFIED_TASKS_PREFIX}{', '.join(sorted(verified_tasks))}\n\n"
                  if verified_tasks is not None else "")
    report.write_text(f"# Verification report: {name}\n\n"
                      f"Result: {'passed' if ok else 'failed'}\n\n{tasks_line}"
                      "```text\n" + chart + "\n```\n", encoding="utf-8")
    return report


def _is_verified(tasks_dir: Path, feature: str) -> bool:
    report = verification_report_path(tasks_dir, feature)
    if not report.exists():
        return False
    lines = report.read_text(encoding="utf-8").splitlines()
    if "Result: passed" not in lines:
        return False
    listed = next((line[len(VERIFIED_TASKS_PREFIX):] for line in lines
                   if line.startswith(VERIFIED_TASKS_PREFIX)), None)
    if listed is None:
        return False
    done = {path.stem for path in feature_done_tasks(tasks_dir, feature)}
    return {stem.strip() for stem in listed.split(",") if stem.strip()} == done


def unverified_features(tasks_dir: Path) -> list[str]:
    """Active features whose tasks are all in done/ and whose current done/ set has no passed
    verification report — they still await the verification pass."""
    return [d.name for d in _feature_dirs(tasks_dir)
            if not _has_pending_tasks(d) and any((d / DONE_DIR).glob("*.md"))
            and not _is_verified(tasks_dir, d.name)]


def feature_done_tasks(tasks_dir: Path, feature: str) -> list[Path]:
    return sorted((tasks_dir / feature / DONE_DIR).glob("*.md"))


def write_task_report(task: Task, timing: RunTiming, success: bool,
                      tasks_dir: Path) -> Path:
    """Append measured agent wall time; retries remain visible in the task report."""
    report_dir = tasks_dir / task.feature / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report = report_dir / f"{task.id}.md"
    if not report.exists():
        report.write_text(f"# Execution report: {task.id}\n\n", encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with report.open("a", encoding="utf-8") as stream:
        stream.write(f"## Attempt — {stamp} — {'passed' if success else 'failed'}\n\n")
        stream.write("Agent wall time. Phases are measured from exact `AI_FLOW_PHASE` output markers; "
                     "unmarked time stays unclassified. Parallel batch integration is shared and "
                     "excluded from this task total.\n\n```text\n")
        stream.write(ascii_chart(timing.seconds))
        stream.write("\n```\n\n")
    return report


# ---------------------------------------------------------------------------
# Context loaders
# ---------------------------------------------------------------------------

def _load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _rules_file(ctx: dict) -> str:
    return ctx.get("rules_file") or DEFAULT_RULES_FILE


def _load_rules(ctx: dict, repo_root: Path = REPO_ROOT) -> str:
    name = _rules_file(ctx)
    if not ctx.get("embed_rules", True):
        # The agent CLI auto-loads the rules file (agents.yml `loads_rules`) — do not pay twice.
        return (f"## Project Rules ({name})\n\n"
                f"Your CLI has already loaded `{name}` — follow it; it is not repeated here.")
    content = _load_text(repo_root / name)
    return f"## Project Rules ({name})\n\n{content}" if content else ""


def _recent_changelog(changelog: str, entries: int) -> str:
    """The last `entries` `## ` entries of the changelog — the whole journal is not worth resending."""
    if entries <= 0:
        return ""
    blocks: list[list[str]] = []
    for line in changelog.splitlines():
        if line.startswith("## "):
            blocks.append([])
        if blocks:
            blocks[-1].append(line)
    return "\n".join("\n".join(b).strip() for b in blocks[-entries:])


def _load_specs_summary(specs_dir: Path, repo_root: Path = REPO_ROOT) -> str:
    if not specs_dir.exists():
        return ""
    rel = display_rel(specs_dir, repo_root)
    files = [s for s in sorted(specs_dir.glob("*.md")) if s.name.lower() != "readme.md"]
    feature_dirs = [d for d in sorted(specs_dir.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    if not files and not feature_dirs:
        return ""
    lines = [f"## Specs (in {rel.as_posix()}/) — read the relevant ones", ""]
    lines += [f"- `{(rel / s.name).as_posix()}`" for s in files]
    lines += [f"- `{(rel / d.name).as_posix()}/` (README target + IMPLEMENTED as-built)" for d in feature_dirs]
    return "\n".join(lines)


def _first_heading(md: str) -> str:
    for line in md.splitlines():
        line = line.strip()
        if line.startswith("#"):
            return line.lstrip("# ").strip()
    return ""


def _load_memories(memories_dir: Path, *, inline: bool, repo_root: Path = REPO_ROOT) -> str:
    if not memories_dir.exists():
        return ""
    files = sorted(memories_dir.glob("*.md"))
    if not files:
        return ""
    rel = display_rel(memories_dir, repo_root)
    if inline:
        sections = ["## Serena memories (full content)", ""]
        for f in files:
            sections.append(f"### {f.stem}")
            sections.append(_load_text(f).strip())
            sections.append("")
        return "\n".join(sections)
    # pointers only — the agent reads the ones it needs
    lines = [
        "## Serena memories (read the relevant ones before implementing)",
        f"Location: `{rel.as_posix()}/` — plain `.md` files, readable directly.",
        "",
    ]
    for f in files:
        lines.append(f"- `{f.stem}` — {_first_heading(_load_text(f)) or f.stem}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------

def _is_git_repo(repo_root: Path = REPO_ROOT) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=repo_root, capture_output=True, text=True,
    )
    return r.returncode == 0 and r.stdout.strip() == "true"


def _has_changes(repo_root: Path = REPO_ROOT) -> bool:
    r = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_root, capture_output=True, text=True, check=True,
    )
    return bool(r.stdout.strip())


def _scope(feature: str) -> str:
    """Commit scope from a feature folder: 202608262209_manual-traffic-source -> manual-traffic-source."""
    return re.sub(r"^\d{8,14}_", "", feature)


def commit_task(task: Task, git_cfg: dict, repo_root: Path = REPO_ROOT) -> bool:
    template = git_cfg.get("message_template", "feat: task #{id} - {title}")
    msg = template.format(
        id=task.id, title=task.title, feature=task.feature, scope=_scope(task.feature),
    )
    return _commit(msg, f"#{task.id}", git_cfg, repo_root)


def commit_verification(feature: str, git_cfg: dict, repo_root: Path = REPO_ROOT) -> bool:
    template = git_cfg.get("verify_message_template", "test: feature #{feature} - tests green")
    msg = template.format(feature=feature, scope=_scope(feature))
    return _commit(msg, f"feature {feature}", git_cfg, repo_root)


def _commit(message: str, label: str, git_cfg: dict, repo_root: Path = REPO_ROOT) -> bool:
    if not git_cfg.get("enabled", True) or not git_cfg.get("auto_commit", True):
        return True
    if not _is_git_repo(repo_root):
        print("  [!] Not a git repository — skipping commit")
        return True
    subprocess.run(["git", "add", "-A"], cwd=repo_root, check=True)
    if not _has_changes(repo_root):
        print(f"  [!] Nothing to commit for {label}")
        return True
    # Single line, <= COMMIT_MAX_LEN chars, no tool/AI mentions (see the rules file).
    msg = message.splitlines()[0][:COMMIT_MAX_LEN]
    result = subprocess.run(
        ["git", "commit", "-m", msg], cwd=repo_root, capture_output=True, text=True,
    )
    if result.returncode == 0:
        print(f"  [ok] {msg}")
        return True
    print(f"  [fail] Commit failed:\n{result.stderr}")
    return False


# ---------------------------------------------------------------------------
# Prompt + agent
# ---------------------------------------------------------------------------

def _ensure_changelog_file(changelog_file: Path, rules_file: str = DEFAULT_RULES_FILE) -> None:
    changelog_file.parent.mkdir(parents=True, exist_ok=True)
    if not changelog_file.exists():
        changelog_file.write_text(
            "# Changelog\n\n"
            "Chronological journal of completed work — each feature verification pass (or a "
            "single-task run) APPENDS an entry below.\n"
            "Reusable patterns are NOT recorded here: they live in Serena memory "
            f"(`.serena/memories/*`) and are indexed in the {rules_file} \"Project knowledge\" table.\n\n"
            "---\n",
            encoding="utf-8",
        )


def _design_block(tasks_dir: Path, feature: str) -> str:
    design = feature_readme(tasks_dir, feature)
    return f"## Feature DesignReview ({feature}/README.md)\n\n{design}" if design else ""


def _notes_rel(ctx: dict, feature: str) -> str:
    return f"{ctx['tasks_dir']}/{feature}/{NOTES_FILE}"


def _notes_block(ctx: dict, feature: str, *, empty: str, repo_root: Path = REPO_ROOT) -> str:
    notes = feature_notes(resolve(ctx["tasks_dir"], repo_root), feature)
    return f"## Feature notes (`{_notes_rel(ctx, feature)}`)\n\n{notes or empty}"


def _shared_docs(ctx: dict) -> str:
    """The coordination files a parallel worker must leave to the batch integration pass."""
    return (f"`{_rules_file(ctx)}`, `{ctx['changelog_file']}`, `{ctx['specs_dir']}/`, "
            f"`{ctx['memories_dir']}/`, and the Markdown under `{ctx['tasks_dir']}/` "
            f"(task files, the DesignReview, `{NOTES_FILE}`)")


# _has_completion_marker accepts the marker only as the final output line, so a report printed
# after it fails an otherwise green run.
MARKER_LAST_LINE = ("as the very last line of your output, after your report — nothing may follow it "
                    "or the run counts as failed")


def build_prompt(task: Task, ctx: dict, marker: str, *, deferred: bool,
                 repo_root: Path = REPO_ROOT, parallel_worker: bool = False,
                 integration: bool = False) -> str:
    rules_name = _rules_file(ctx)
    agent_prompt = _load_text(resolve(ctx["agent_prompt"], repo_root))
    rules = _load_rules(ctx, repo_root)
    specs = _load_specs_summary(resolve(ctx["specs_dir"], repo_root), repo_root)
    memories = _load_memories(resolve(ctx["memories_dir"], repo_root),
                              inline=ctx.get("inline_memories", False), repo_root=repo_root)
    entries = int(ctx.get("changelog_entries", 3))
    changelog = _recent_changelog(_load_text(resolve(ctx["changelog_file"], repo_root)), entries)
    changelog_block = (
        f"## Changelog (last {entries} entries — the full journal is `{ctx['changelog_file']}`)\n\n"
        f"{changelog or '(No previous entries)'}"
        if entries > 0 else ""
    )
    design_block = _design_block(resolve(ctx["tasks_dir"], repo_root), task.feature)
    notes_block = _notes_block(ctx, task.feature, repo_root=repo_root,
                               empty="(No entries yet — this is the first task of the feature.)")
    notes_rel = _notes_rel(ctx, task.feature)
    notes_line = (
        f"- APPEND one feature-notes entry PER BATCHED TASK to `{notes_rel}` (from the worker reports) —\n"
        f"  not an entry for this integration pass."
        if integration else
        f"- APPEND this task's entry to the feature notes `{notes_rel}`."
    )

    if deferred:
        scope = ctx.get("defer_scope", "feature")
        unit = (f"{scope} — write this task's tests but do NOT run them, and record what you built "
                f"only in the feature notes; the {scope} verification pass runs the whole suite "
                "and writes the docs after its last task")
        gate_reminder = f"""- BLOCKING: run `python ai-flow/scoped_build.py` and fix failures. Write every
  Test Cases row as a real test (TDD) but do NOT run the suite: the {scope} verification pass runs it
  once after the final task. The task must leave its changed projects compiling; the complete solution
  is built at the {scope} gate. If the scoped build fails, do NOT print the completion marker."""
        docs_reminder = f"""{notes_line}
- Do NOT edit the changelog, specs, service Design Reviews, memories or the {rules_name} table — the
  verification pass writes the code-bound docs once for the {scope}; the rest is the manual doc sync."""
    else:
        unit = "task — build the solution, run its tests and update the docs before finishing this task"
        gate_reminder = """- BLOCKING: run `python ai-flow/scoped_build.py` and run the affected tests.
  In a standalone --task run also run the whole suite before declaring success. If it does not build,
  the task is NOT done — do NOT print the
  completion marker; report the failing command and its output instead."""
        docs_reminder = f"""{notes_line}
- Code-bound docs only: APPEND a factual changelog entry (what changed + files) to
  `{ctx["changelog_file"]}`; a changed business rule → `patterns/domain-rules`; a new or changed bot
  command → its README section.
- Do NOT write specs, IMPLEMENTED.md, service Design Reviews or other memories — the manual doc sync
  (/sync-docs) does that from the feature notes."""

    parallel_note = ""
    if parallel_worker:
        unit += "; you are an isolated parallel worker (see the rules below the task)"
        parallel_note = f"""
## Isolated parallel-worker rules (override the documentation steps above)

This task is one member of an atomic parallel batch and runs in its own git worktree. Implement its
product code and tests and meet the build gate of the unit of work, but DO NOT edit the shared
coordination files: {_shared_docs(ctx)}. Instead of appending to `{NOTES_FILE}`, END your final
summary with this task's feature-notes entry (the format from the agent instructions): the batch
integration pass writes it, together with any other shared doc. Do not git commit and do not move
the task file.
"""
        docs_reminder = (f"- Parallel worker: do NOT edit {_shared_docs(ctx)} — end your summary with "
                         f"this task's feature-notes entry; the batch integration pass records it.")
    elif integration:
        unit += "; this is the integration pass of a parallel batch"

    return f"""{agent_prompt}

---

{rules}

## Project context

Working directory: {repo_root}
Feature: {task.feature}
Unit of work: {unit}

{specs}

{memories}

{design_block}

{notes_block}

{changelog_block}

---

## Task to implement

{task.content}

{parallel_note}

---

Remember:
- Start from the task's `## Context` map and the feature notes — read the template sections, memories
  and code anchors they name; widen the search only when they are not enough.
- Read existing code before writing.
- Follow project rules ({rules_name}), the Feature DesignReview, and Serena memories.
{gate_reminder}
{docs_reminder}
- DO NOT git commit — the orchestrator handles commits.
- When done, print exactly {marker} {MARKER_LAST_LINE}.
"""


def build_verify_prompt(feature: str, ctx: dict, marker: str) -> str:
    rules_name = _rules_file(ctx)
    verify_prompt = _load_text(resolve(ctx["verify_prompt"]))
    rules = _load_rules(ctx)
    specs = _load_specs_summary(resolve(ctx["specs_dir"]))
    memories = _load_memories(resolve(ctx["memories_dir"]), inline=ctx.get("inline_memories", False))
    tasks_dir = resolve(ctx["tasks_dir"])
    design_block = _design_block(tasks_dir, feature)
    notes_block = _notes_block(ctx, feature,
                               empty="(No feature notes — reconstruct what was built from the task "
                                     "files and `git log`.)")
    task_list = "\n".join(
        f"- `{p.relative_to(REPO_ROOT).as_posix()}` — {_first_heading(_load_text(p)) or p.stem}"
        for p in feature_done_tasks(tasks_dir, feature)
    )

    return f"""{verify_prompt}

---

{rules}

## Project context

Working directory: {REPO_ROOT}
Feature: {feature}
Unit of work: feature — this is the verification pass that closes it

{specs}

{memories}

{design_block}

## Tasks of this feature (implemented; tests written but not yet run)

{task_list}

{notes_block}

---

Remember:
- BLOCKING: build the whole solution and run the WHOLE test suite —
  use the project build/test commands in AGENTS.md and the task context (PROMT_VERIFY.md).
  Fix every failure and re-run until green. Never weaken, skip, or delete a test to get green.
- Every Test Cases row of every task above must exist as a real test — write any that is missing.
- Then write the code-bound docs ONCE, from the notes and the final code: APPEND one changelog entry to
  `{ctx["changelog_file"]}`; a business rule the notes list → `patterns/domain-rules` (+ the
  {rules_name} table); a new or changed bot command → its README section. Do NOT write specs,
  IMPLEMENTED.md, service Design Reviews or other memories — that is the manual doc sync (/sync-docs).
- DO NOT git commit and do NOT move task files — the orchestrator archives the feature and commits.
- Print exactly {marker} ONLY when the build and the whole test suite are green and the docs are recorded,
  {MARKER_LAST_LINE}.
"""


def build_milestone_verify_prompt(milestone: str, features: list[str], ctx: dict,
                                  marker: str) -> str:
    tasks_dir = resolve(ctx["tasks_dir"])
    sections = []
    for feature in features:
        files = feature_done_tasks(tasks_dir, feature)
        if not files:
            files = sorted((tasks_dir / DONE_DIR / feature / DONE_DIR).glob("*.md"))
        notes = feature_notes(tasks_dir, feature)
        if not notes:
            notes = _load_text(tasks_dir / DONE_DIR / feature / NOTES_FILE)
        sections.append(
            f"## {feature}\n\nDesignReview:\n{feature_readme(tasks_dir, feature) or _load_text(tasks_dir / DONE_DIR / feature / 'README.md')}\n\n"
            f"Task files:\n" + "\n".join(f"- `{display_rel(p, REPO_ROOT)}`" for p in files) +
            f"\n\nFeature notes:\n{notes or '(read code and task files)'}"
        )
    return f"""{_load_text(resolve(ctx['verify_prompt']))}

---

{_load_rules(ctx)}

{_load_specs_summary(resolve(ctx['specs_dir']))}

{_load_memories(resolve(ctx['memories_dir']), inline=ctx.get('inline_memories', False))}

Working directory: {REPO_ROOT}
Unit of work: milestone {milestone}; member features in execution order: {', '.join(features)}.
This is ONE verification pass for the entire milestone. Build the whole solution and run every
relevant suite once after all member tasks. Fix failures and repeat until green. Only then write
the code-bound docs once from the final code and notes: changelog, `patterns/domain-rules` for
changed business rules, README sections of new or changed bot commands. Specs, IMPLEMENTED.md,
service Design Reviews and other memories belong to the manual doc sync (/sync-docs).
Review all Test Cases rows in all linked tasks. The roadmap's production exit criteria require
separate real-world evidence: do not mark a milestone done merely because local tests pass.
Do not move task folders or commit; the runner handles that. Print {marker} only after the local
verification and documentation are complete, {MARKER_LAST_LINE}.

{chr(10).join(sections)}
"""


def run_agent(task: Task, agent: dict, model: str, marker: str, timeout: int,
              *, dry_run: bool, ctx: dict, deferred: bool, repo_root: Path = REPO_ROOT,
              parallel_worker: bool = False, integration: bool = False,
              output_sink: list[str] | None = None,
              timing: RunTiming | None = None) -> bool:
    unit = ("feature — tests and docs deferred to the verification pass" if deferred
            else "task — runs its tests and updates the docs")
    if deferred:
        unit = f"{ctx.get('defer_scope', 'feature')} — tests and docs deferred to the verification pass"
    if parallel_worker:
        unit += " (parallel worker)"
    elif integration:
        unit += " (parallel batch integration)"
    return _invoke(
        f"  >>  [{task.feature}] {task.id}: {task.title}",
        [f"deps : {task.deps or 'none'}", f"unit : {unit}"],
        lambda: build_prompt(task, ctx, marker, deferred=deferred, repo_root=repo_root,
                             parallel_worker=parallel_worker, integration=integration),
        agent, model, marker, timeout, dry_run=dry_run, ctx=ctx, strict=False,
        repo_root=repo_root, output_sink=output_sink, ensure_changelog=not parallel_worker,
        timing=timing,
    )


def verification_agent(agent: dict) -> dict:
    """The verification pass may use a cheaper command (e.g. lower reasoning) via `verify_command`."""
    return {**agent, "command": agent.get("verify_command") or agent["command"]}


def run_verification(feature: str, agent: dict, model: str, marker: str, timeout: int,
                     *, dry_run: bool, ctx: dict, extra_env: dict[str, str] | None = None,
                     timing: RunTiming | None = None) -> bool:
    # Strict: the pass IS the green-tests gate, so a missing marker is a failure even on exit 0.
    return _invoke(
        f"  ##  [{feature}] feature verification pass (build + whole test suite)",
        [],
        lambda: build_verify_prompt(feature, ctx, marker),
        agent, model, marker, timeout, dry_run=dry_run, ctx=ctx, strict=True,
        extra_env=extra_env, timing=timing,
    )


def run_milestone_verification(milestone: str, features: list[str], agent: dict,
                               model: str, marker: str, timeout: int, *, dry_run: bool,
                               ctx: dict, extra_env: dict[str, str] | None = None,
                               timing: RunTiming | None = None) -> bool:
    return _invoke(
        f"  ##  [{milestone}] milestone verification pass (all member features)", [],
        lambda: build_milestone_verify_prompt(milestone, features, ctx, marker),
        agent, model, marker, timeout, dry_run=dry_run, ctx=ctx, strict=True,
        extra_env=extra_env, timing=timing,
    )


class _AgentProcessTree:
    """Every process the agent starts (a dev server, a watcher) belongs to one group that the runner
    stops when the agent exits or times out. Otherwise a leftover child holding the output pipe keeps
    the task open forever (hung run 2026-10-20, decision log D30). Windows: a kill-on-close Job Object
    assigned while the shell is still suspended; POSIX: a new session killed by process group."""

    _CREATE_SUSPENDED = 0x00000004
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

    def __init__(self):
        self._job = None

    def popen_kwargs(self) -> dict:
        if os.name == "nt":
            return {"creationflags": self._CREATE_SUSPENDED}
        return {"start_new_session": True}

    def attach(self, proc: subprocess.Popen) -> None:
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        class _BasicLimit(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", _BasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
        try:
            job = kernel32.CreateJobObjectW(None, None)
            if job:
                info = _ExtendedLimit()
                info.BasicLimitInformation.LimitFlags = self._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                kernel32.SetInformationJobObject(job, self._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                                 ctypes.byref(info), ctypes.sizeof(info))
                if kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
                    self._job = job
                else:
                    kernel32.CloseHandle(job)
                    print("  [warn] Could not put the agent into a Job Object; its children are not reaped")
        finally:
            # Resume even when the job failed: the agent must run either way.
            ntdll.NtResumeProcess(wintypes.HANDLE(int(proc._handle)))

    def stop(self, proc: subprocess.Popen) -> None:
        if os.name == "nt":
            if self._job is not None:
                import ctypes
                kernel32 = ctypes.WinDLL("kernel32")
                kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.TerminateJobObject(self._job, 1)
                kernel32.CloseHandle(self._job)
                self._job = None
            elif proc.poll() is None:
                proc.kill()
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _has_completion_marker(output: str, marker: str) -> bool:
    """Accept only a standalone final signal, not a prompt echoed by an agent CLI."""
    lines = output.rstrip().splitlines()
    return bool(lines) and lines[-1].strip() == marker


def _invoke(header: str, details: list[str], make_prompt, agent: dict, model: str, marker: str,
            timeout: int, *, dry_run: bool, ctx: dict, strict: bool, repo_root: Path = REPO_ROOT,
            output_sink: list[str] | None = None, ensure_changelog: bool = True,
            timing: RunTiming | None = None, extra_env: dict[str, str] | None = None) -> bool:
    command = agent["command"].replace("{model}", model)
    print(f"\n{'=' * 72}")
    print(header)
    for line in details:
        print(f"  {line}")
    print(f"  model: {model}")
    print(f"  cmd  : {command}")
    print(f"{'=' * 72}")

    if dry_run:
        print(f"  [dry-run] {command} < <prompt>  (cwd={repo_root})")
        return True

    if ensure_changelog:
        _ensure_changelog_file(resolve(ctx["changelog_file"], repo_root), _rules_file(ctx))
    prompt = make_prompt()

    env = os.environ.copy()
    for k, v in (agent.get("env") or {}).items():
        env[k] = os.path.expandvars(str(v))
    env.update(extra_env or {})

    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", delete=False)
    proc = None
    tree = _AgentProcessTree()
    reader = None
    try:
        tmp.write(prompt)
        tmp.close()

        if "{prompt_file}" in command:
            # Prompt is delivered as a file (a CLI that cannot read stdin): substitute the raw path —
            # the command template is responsible for quoting it.
            cmd = command.replace("{prompt_file}", tmp.name)
        else:
            cmd = f'{command} < "{tmp.name}"'
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            shell=True, text=True, encoding="utf-8", errors="replace",
            cwd=repo_root, env=env, **tree.popen_kwargs(),
        )
        tree.attach(proc)
        print("  ... agent started, streaming output...", flush=True)

        output_lines: list[str] = []
        assert proc.stdout is not None

        def _stream() -> None:
            for line in proc.stdout:
                print(line, end="", flush=True)
                output_lines.append(line)
                if timing is not None:
                    timing.observe(line)

        # The pipe reaches EOF only when every holder exits, so the task ends on the agent's own exit:
        # wait for it, stop what it left running, then drain what it already wrote.
        reader = threading.Thread(target=_stream, daemon=True)
        reader.start()
        proc.wait(timeout=timeout)
        tree.stop(proc)
        reader.join(timeout=30)
        output = "".join(output_lines)
        if output_sink is not None:
            output_sink.append(output[-8000:])

        if proc.returncode == 0 and _has_completion_marker(output, marker):
            return True
        print(f"  [fail] No standalone completion marker with exit 0 "
              f"(exit code {proc.returncode}) — the gate is not green")
        return False

    except subprocess.TimeoutExpired:
        if proc:
            tree.stop(proc)
        print(f"  [fail] Timed out after {timeout}s")
        return False
    except KeyboardInterrupt:
        if proc:
            tree.stop(proc)
        print("\n  [!] Interrupted by user")
        raise
    finally:
        if proc:
            tree.stop(proc)
        if reader is not None:
            reader.join(timeout=30)
        if timing is not None:
            timing.finish()
        if proc and proc.stdout:
            proc.stdout.close()
        os.unlink(tmp.name)


# ---------------------------------------------------------------------------
# Explicit parallel batches — isolated worktrees, atomic integration
# ---------------------------------------------------------------------------

def _git(args: list[str], repo_root: Path, *, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=repo_root, capture_output=capture, text=True, check=False,
    )


def _git_head(repo_root: Path) -> str:
    result = _git(["rev-parse", "HEAD"], repo_root)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "cannot resolve Git HEAD")
    return result.stdout.strip()


def _changed_paths(repo_root: Path) -> list[str]:
    result = _git(["status", "--porcelain"], repo_root)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "cannot inspect worktree changes")
    paths = []
    for line in result.stdout.splitlines():
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(path)
    return paths


def _parallel_worker_shared_changes(repo_root: Path, ctx: dict) -> list[str]:
    exact = {"CLAUDE.md", "AGENTS.md", _rules_file(ctx), ctx["changelog_file"]}
    prefixes = (
        f"{ctx['specs_dir'].rstrip('/')}/",
        f"{ctx['memories_dir'].rstrip('/')}/",
        f"{ctx['tasks_dir'].rstrip('/')}/",
    )
    return [
        path for path in _changed_paths(repo_root)
        if path in exact or any(path.startswith(prefix) for prefix in prefixes)
    ]


def _worktree_task(task: Task, worktree_root: Path) -> Task:
    assert task.file is not None
    relative_file = task.file.relative_to(REPO_ROOT)
    return replace(task, file=worktree_root / relative_file)


def _integration_task(batch: list[Task], worker_reports: dict[str, str], *, deferred: bool,
                      ctx: dict) -> Task:
    task_details = "\n\n---\n\n".join(task.content for task in batch)
    reports = "\n\n".join(
        f"### {task.id}\n\n{worker_reports.get(task.id) or '(no worker report)'}"
        for task in batch
    )
    ids = ", ".join(task.id for task in batch)
    notes_rel = _notes_rel(ctx, batch[0].feature)
    if deferred:
        scope = ctx.get("defer_scope", "feature")
        docs_change = (
            f"2. Do NOT write the changelog, specs or memories — under the {scope} unit of work the "
            f"final verification pass writes the code-bound docs once, from `{notes_rel}`."
        )
        gate_change = (
            "4. Run `python ai-flow/scoped_build.py` on the combined changes. Do NOT run the test "
            f"suite: the {scope} verification pass runs it at the end of the scope."
        )
        gate_acceptance = "3. Changed projects/modules compile (full build/tests run in the scope gate)."
    else:
        docs_change = (
            f"2. Append a factual changelog entry for each completed task ({ids}); a changed business "
            f"rule → `patterns/domain-rules`; a new or changed bot command → its README section. "
            f"Specs and other memories are left to the manual doc sync."
        )
        gate_change = ("4. Build the combined solution and run its tests; fix every failure in the "
                       "combined tree.")
        gate_acceptance = "3. The combined solution builds and its tests pass."
    return Task(
        id=f"parallel-batch-{batch[0].id}", feature=batch[0].feature,
        title=f"Integrate parallel batch: {', '.join(task.title for task in batch)}",
        content=f"""# Integrate parallel task batch

## Overview
The product-code commits for this parallel batch are already combined in this checkout.
Do not reimplement the tasks. Inspect the combined diff and reconcile only what is needed for the
batch to be complete as one coherent change.

## Changes
1. APPEND one feature-notes entry per batched task ({ids}) to `{notes_rel}`, taken from the worker
   reports below (correct it where the combined code differs). Do not add an entry for this
   integration pass itself.
{docs_change}
3. Resolve integration issues between the task implementations if any are discovered.
{gate_change}

## Batched task texts

{task_details}

## Worker reports

{reports}

## Acceptance Criteria
1. [ ] Every batched task's acceptance criteria remain satisfied in the combined tree.
2. [ ] The feature notes (and, under the task unit of work, the shared docs) cover the whole batch.
{gate_acceptance}
""",
    )


def run_parallel_batch(batch: list[Task], agent: dict, model: str, marker: str, timeout: int,
                       *, dry_run: bool, ctx: dict, git_cfg: dict, deferred: bool,
                       archive: bool) -> bool:
    """Run an explicit parallel batch atomically: workers → deterministic integration → fast-forward.

    `archive` — archive the feature once the batch closes it (the task unit of work). Under the feature
    unit of work the feature stays active: the verification pass archives it.
    """
    ids = [task.id for task in batch]
    print(f"\n[parallel] Atomic batch: {ids}")
    if dry_run:
        for task in batch:
            run_agent(task, agent, model, marker, timeout, dry_run=True, ctx=ctx,
                      deferred=deferred, parallel_worker=True)
        print("  [dry-run] workers -> deterministic integration -> atomic fast-forward")
        return True

    if not git_cfg.get("enabled", True) or not git_cfg.get("auto_commit", True):
        print("  [fail] Parallel batches require git.enabled=true and git.auto_commit=true")
        return False
    if not _is_git_repo(REPO_ROOT):
        print("  [fail] Parallel batches require a Git repository")
        return False
    if _has_changes(REPO_ROOT):
        print("  [fail] Parallel batches require a clean main worktree")
        return False

    batch_dir = Path(tempfile.mkdtemp(prefix="ai-flow-parallel-")).resolve()
    worktrees: list[Path] = []
    try:
        worker_roots: dict[str, Path] = {}
        for index, task in enumerate(batch):
            root = batch_dir / f"worker-{index + 1}-{task.id}"
            result = _git(["worktree", "add", "--detach", str(root), "HEAD"], REPO_ROOT)
            if result.returncode != 0:
                print(f"  [fail] Cannot create worktree for {task.id}: {result.stderr.strip()}")
                return False
            worktrees.append(root)
            worker_roots[task.id] = root

        def execute(task: Task) -> tuple[str, bool, str, str]:
            root = worker_roots[task.id]
            worker_task = _worktree_task(task, root)
            output: list[str] = []
            timing = RunTiming()
            success = run_agent(
                worker_task, agent, model, marker, timeout, dry_run=False, ctx=ctx,
                deferred=deferred, repo_root=root, parallel_worker=True, output_sink=output,
                timing=timing,
            )
            if not success:
                print(f"  [timing] {task.id}\n{ascii_chart(timing.seconds)}")
                return task.id, False, "", "".join(output)
            shared_changes = _parallel_worker_shared_changes(root, ctx)
            if shared_changes:
                print(
                    f"  [fail] {task.id} changed integration-owned files: {shared_changes}"
                )
                return task.id, False, "", "".join(output)
            write_task_report(worker_task, timing, True, resolve(ctx["tasks_dir"], root))
            mark_done(worker_task)
            if not commit_task(worker_task, git_cfg, root):
                return task.id, False, "", "".join(output)
            return task.id, True, _git_head(root), "".join(output)

        results: dict[str, tuple[bool, str, str]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = {pool.submit(execute, task): task for task in batch}
            for future in concurrent.futures.as_completed(futures):
                task = futures[future]
                try:
                    task_id, success, commit, report = future.result()
                except Exception as exc:
                    print(f"  [fail] Parallel worker {task.id} crashed: {exc}")
                    task_id, success, commit, report = task.id, False, "", ""
                results[task_id] = (success, commit, report)

        failed = [task.id for task in batch if not results.get(task.id, (False, ""))[0]]
        if failed:
            print(f"  [fail] Parallel workers failed: {failed}; main worktree was not changed")
            return False

        integration_root = batch_dir / "integration"
        result = _git(["worktree", "add", "--detach", str(integration_root), "HEAD"], REPO_ROOT)
        if result.returncode != 0:
            print(f"  [fail] Cannot create integration worktree: {result.stderr.strip()}")
            return False
        worktrees.append(integration_root)

        for task in sorted(batch, key=lambda item: item.id):
            commit = results[task.id][1]
            result = _git(["cherry-pick", commit], integration_root)
            if result.returncode != 0:
                print(
                    f"  [fail] Parallel tasks overlap while integrating {task.id}:\n"
                    f"{result.stdout}{result.stderr}"
                )
                return False

        worker_reports = {
            task.id: results[task.id][2].replace(marker, "[worker completion marker]")
            for task in batch
        }
        integration_task = _integration_task(batch, worker_reports, deferred=deferred, ctx=ctx)
        if not run_agent(
            integration_task, agent, model, marker, timeout, dry_run=False, ctx=ctx,
            deferred=deferred, repo_root=integration_root, integration=True,
        ):
            print("  [fail] Batch integration pass failed; main worktree was not changed")
            return False

        if archive:
            archive_feature_if_complete(resolve(ctx["tasks_dir"], integration_root), batch[0].feature)
        if not commit_task(integration_task, git_cfg, integration_root):
            return False
        integrated_head = _git_head(integration_root)

        if _has_changes(REPO_ROOT):
            recovery_branch = f"ai-flow/recover-{batch[0].id}"
            _git(["branch", "-f", recovery_branch, integrated_head], REPO_ROOT)
            print(
                "  [fail] Main worktree changed while the batch was running; refusing to integrate. "
                f"Completed batch is preserved as {recovery_branch} ({integrated_head})."
            )
            return False
        result = _git(["merge", "--ff-only", integrated_head], REPO_ROOT)
        if result.returncode != 0:
            recovery_branch = f"ai-flow/recover-{batch[0].id}"
            _git(["branch", "-f", recovery_branch, integrated_head], REPO_ROOT)
            print(
                f"  [fail] Atomic fast-forward failed; batch preserved as {recovery_branch}:\n"
                f"{result.stdout}{result.stderr}"
            )
            return False
        print(f"  [ok] Parallel batch integrated atomically at {integrated_head[:12]}")
        return True
    finally:
        for root in reversed(worktrees):
            _git(["worktree", "remove", "--force", str(root)], REPO_ROOT)
        shutil.rmtree(batch_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Automated multi-agent task executor.")
    parser.add_argument("--agent", help="agent name from agents.yml (default: config default_agent)")
    parser.add_argument("--model", help="override the agent model")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="path to agents.yml")
    parser.add_argument("--feature", help="run only tasks in this feature folder (name or substring)")
    parser.add_argument("--milestone", help="run linked features of MILESTONES.md, then verify/docs once")
    parser.add_argument("--allow-manual-gate", metavar="FEATURE",
                        help="execute one named manual-gate feature of a milestone, then pause again")
    parser.add_argument("--task", help="run only this task (stem or substring)")
    parser.add_argument(
        "--max-parallel", type=int,
        help="maximum workers for explicit parallel batches (0 or 1 disables parallel execution)",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-dirty", action="store_true",
                        help="run even though the working tree has uncommitted changes")
    parser.add_argument("--archive-completed", action="store_true",
                        help="move every fully completed (and, under unit_of_work: feature, verified) "
                             "feature folder into done/ and exit (no agent is started; use after "
                             "interactive task/verification runs)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    ctx = {
        "tasks_dir": "ai-flow/docs/tasks",
        "specs_dir": "ai-flow/docs/specs",
        "memories_dir": ".serena/memories",
        "changelog_file": "ai-flow/docs/CHANGELOG.md",
        "agent_prompt": "ai-flow/docs/prompts/PROMT_AGENT.md",
        "verify_prompt": "ai-flow/docs/prompts/PROMT_VERIFY.md",
        "rules_file": DEFAULT_RULES_FILE,
        "inline_memories": False,
        **(cfg.get("context") or {}),
    }
    tasks_dir = resolve(ctx["tasks_dir"])
    if args.milestone and (args.feature or args.task or args.archive_completed):
        parser.error("--milestone cannot be combined with --feature, --task or --archive-completed")
    try:
        milestone_names = milestone_features(tasks_dir, args.milestone) if args.milestone else []
    except ValueError as exc:
        parser.error(str(exc))
    if milestone_names:
        ctx["defer_scope"] = f"milestone {args.milestone}"
    manual_gates = milestone_manual_gates(tasks_dir, args.milestone) if milestone_names else []
    if args.allow_manual_gate:
        if not milestone_names or args.allow_manual_gate not in manual_gates:
            parser.error("--allow-manual-gate requires --milestone and an exact listed manual-gate feature")

    unit_of_work = str(cfg.get("unit_of_work", cfg.get("test_gate", "feature"))).lower()
    if unit_of_work not in ("feature", "task"):
        print(f"ERROR: unit_of_work must be 'feature' or 'task', got '{unit_of_work}' in {args.config}")
        sys.exit(1)
    feature_mode = unit_of_work == "feature"

    if args.archive_completed:
        archived = archive_completed_features(tasks_dir, feature_mode=feature_mode)
        if archived:
            print(f"Archived {len(archived)} completed feature(s) into {DONE_DIR}/:")
            for feature in archived:
                print(f"  {feature}")
            print("Review `git status` and commit the moves.")
        else:
            print("Nothing to archive: no feature is both fully done and verified.")
        return

    marker = cfg.get("completion_marker", "<promise>COMPLETE</promise>")
    timeout = int(cfg.get("task_timeout", 1200))
    verify_timeout = int(cfg.get("verify_timeout", 2 * timeout))
    git_cfg = cfg.get("git") or {}
    parallel_cfg = cfg.get("parallel") or {}
    configured_parallel = int(parallel_cfg.get("max_workers", 2))
    max_parallel = args.max_parallel if args.max_parallel is not None else configured_parallel
    if max_parallel < 0:
        parser.error("--max-parallel must be zero or greater")
    if not parallel_cfg.get("enabled", True) or args.task:
        max_parallel = 1

    # Tests and docs follow the requested unit of work: a --task run is one task and does both itself;
    # any other run executes whole features, which get both once, in the verification pass.
    deferred = (feature_mode or bool(args.milestone)) and not args.task

    agents = cfg.get("agents") or {}
    agent_name = args.agent or cfg.get("default_agent")
    if agent_name not in agents:
        print(f"ERROR: agent '{agent_name}' not found in {args.config}. "
              f"Available: {', '.join(agents) or '(none)'}")
        sys.exit(1)
    agent = agents[agent_name]
    model = args.model or agent.get("model", "")
    ctx["embed_rules"] = not agent.get("loads_rules", agent.get("loads_claude_md", False))

    if not pending_tasks(tasks_dir) and not completed_stems(tasks_dir):
        print(f"No tasks in {ctx['tasks_dir']}. Create a feature folder "
              f"YYYYMMddHHmm_FEATURE with task files (see ai-flow/docs/tasks/README.md).")
        sys.exit(1)

    # The runner commits with `git add -A`. A dirty tree here would sweep another session's work
    # (and any uncommitted secret in appsettings.json) into a task commit — see AGENTS.md / Git.
    auto_commit = git_cfg.get("enabled", True) and git_cfg.get("auto_commit", True)
    if (auto_commit and not args.dry_run and not args.allow_dirty
            and _is_git_repo() and _has_changes()):
        print("ERROR: the working tree has uncommitted changes and the runner commits "
              "with `git add -A`. Commit or stash them first, or pass --allow-dirty "
              "if you accept that they will land in the task commit.")
        sys.exit(1)

    print(f"Agent: {agent_name}  |  model: {model or '(default)'}  |  unit of work: {unit_of_work}  |  "
          f"max parallel: {max_parallel}  |  root: {REPO_ROOT}")
    if milestone_names:
        print(f"Milestone {args.milestone}: {' -> '.join(milestone_names)}")

    def verify_scope(name: str, features: list[str] | None = None) -> bool:
        scope_started = time.perf_counter()
        timing = RunTiming()
        verifier = verification_agent(agent)
        if features is None:
            ok = run_verification(name, verifier, model, marker, verify_timeout,
                                  dry_run=args.dry_run, ctx=ctx, timing=timing)
        else:
            ok = run_milestone_verification(name, features, verifier, model, marker,
                                            verify_timeout, dry_run=args.dry_run,
                                            ctx=ctx, timing=timing)
        timing.seconds["runner"] = max(0.0, time.perf_counter() - scope_started
                                       - sum(timing.seconds.values()))
        if not args.dry_run and ok:
            verified = ([path.stem for path in feature_done_tasks(tasks_dir, name)]
                        if features is None else None)
            write_verification_report(tasks_dir, name, ok, ascii_chart(timing.seconds),
                                      verified_tasks=verified)
        elif not args.dry_run:
            print(f"  [timing] Failed verification attempt\n{ascii_chart(timing.seconds)}")
        return ok

    def verify_and_archive(feature: str) -> bool:
        ok = verify_scope(feature)
        if ok and not args.dry_run:
            archive_feature_if_complete(tasks_dir, feature)
            if not commit_verification(feature, git_cfg):
                sys.exit(1)
        if not ok:
            print(f"  [fail] Feature {feature} is not verified — it stays active with its tasks in "
                  f"{DONE_DIR}/; the next feature run retries the verification pass.")
        return ok

    failures = 0
    while True:
        done = completed_stems(tasks_dir)
        pending = pending_tasks(tasks_dir)

        if args.feature:
            pending = [t for t in pending if args.feature.lower() in t.feature.lower()]
        if milestone_names:
            selected = set(milestone_names)
            pending = [t for t in pending if t.feature in selected]
            pending.sort(key=lambda t: (milestone_names.index(t.feature), t.id))
            if pending and pending[0].feature in manual_gates:
                gate = pending[0].feature
                if gate != args.allow_manual_gate:
                    print(f"\n[pause] {args.milestone} reached manual gate {gate}. Review its production "
                          f"prerequisites; resume only with --allow-manual-gate {gate} after authorization.")
                    break
            elif args.allow_manual_gate and pending and milestone_names.index(pending[0].feature) > \
                    milestone_names.index(args.allow_manual_gate):
                print(f"\n[pause] Manual gate {args.allow_manual_gate} completed. Resume the milestone "
                      "without the override for the next scope.")
                break
        if args.task:
            target = args.task.lower()
            pending = [t for t in pending if target in t.id.lower()]
            if not pending:
                print(f"Task '{args.task}' not found among pending tasks.")
                return

        # Feature mode: a feature whose tasks are all done is verified before any further work.
        unverified = [] if (args.task or not feature_mode or milestone_names) else [
            f for f in unverified_features(tasks_dir)
            if not args.feature or args.feature.lower() in f.lower()
        ]
        if unverified:
            if verify_and_archive(unverified[0]):
                failures = 0
            else:
                failures += 1
                print(f"  [fail] Failure {failures}/3")
                if failures >= 3:
                    print("Stopping after 3 consecutive failures.")
                    sys.exit(1)
            if args.dry_run:
                break
            time.sleep(2)
            continue

        if not pending:
            if milestone_names:
                active = [name for name in milestone_names if (tasks_dir / name).is_dir()
                          and any((tasks_dir / name / DONE_DIR).glob("*.md"))]
                if active:
                    ok = verify_scope(args.milestone, milestone_names)
                    if ok and not args.dry_run:
                        for name in active:
                            archive_feature_if_complete(tasks_dir, name)
                        if not commit_verification(args.milestone, git_cfg):
                            sys.exit(1)
                    if not ok:
                        print(f"  [fail] Milestone {args.milestone} remains active; retry the gate")
                        sys.exit(1)
            print("\n[ok] All tasks completed!")
            break

        ready = [t for t in pending if all(_dep_satisfied(d, done) for d in t.deps)]
        if milestone_names and pending:
            # Keep roadmap order even if later features have tasks with no explicit cross-feature deps.
            first_feature = pending[0].feature
            ready = [task for task in ready if task.feature == first_feature]
        if not ready:
            print("\n[!] No tasks ready (unmet dependencies):")
            for t in pending:
                unmet = [d for d in t.deps if not _dep_satisfied(d, done)]
                if unmet:
                    print(f"   {t.feature}/{t.id}: waiting on {unmet}")
            sys.exit(1)

        print(f"\nDone: {len(done)}  |  Pending: {len(pending)}  |  Ready: {[t.id for t in ready]}")

        try:
            batch = select_parallel_batch(ready, pending, max_parallel)
        except ValueError as exc:
            print(f"\n[!] Invalid parallel declaration: {exc}")
            sys.exit(1)

        task = batch[0]
        if len(batch) > 1:
            # The batch commits and archives itself atomically (see run_parallel_batch).
            success = run_parallel_batch(batch, agent, model, marker, timeout,
                                         dry_run=args.dry_run, ctx=ctx, git_cfg=git_cfg,
                                         deferred=deferred, archive=not deferred)
        else:
            timing = RunTiming()
            success = run_agent(task, agent, model, marker, timeout,
                                dry_run=args.dry_run, ctx=ctx, deferred=deferred,
                                timing=timing)
            if not args.dry_run and success:
                report = write_task_report(task, timing, success, tasks_dir)
                print(f"  [timing] {report.relative_to(REPO_ROOT)}")
            elif not args.dry_run:
                print(f"  [timing] Failed task attempt\n{ascii_chart(timing.seconds)}")
            if success and not args.dry_run:
                mark_done(task)
                if not deferred:
                    archive_feature_if_complete(tasks_dir, task.feature)
                if not commit_task(task, git_cfg):
                    sys.exit(1)
                # A single task that closes its feature still owes the feature pass before archiving
                # (in a feature run the loop picks the feature up as unverified on its next pass).
                if (args.task and feature_mode and task.feature in unverified_features(tasks_dir)
                        and not verify_and_archive(task.feature)):
                    sys.exit(1)

        if success:
            failures = 0
        else:
            failures += 1
            print(f"  [fail] Failure {failures}/3")
            if failures >= 3:
                print("Stopping after 3 consecutive failures.")
                sys.exit(1)

        if args.dry_run or args.task:
            break
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(1)
