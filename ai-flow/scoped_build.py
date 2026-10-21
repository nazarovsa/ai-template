"""Compile only code changed by the current task; final verification builds everything."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def changed_paths(root: Path) -> list[Path]:
    tracked = subprocess.run(["git", "diff", "--name-only", "HEAD", "--"], cwd=root,
                             capture_output=True, text=True, check=True).stdout.splitlines()
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root,
                               capture_output=True, text=True, check=True).stdout.splitlines()
    return sorted({Path(name) for name in [*tracked, *untracked]})


def _nearest(path: Path, root: Path, pattern: str) -> Path | None:
    for folder in (path.parent, *path.parents):
        if folder == root.parent:
            break
        matches = sorted(folder.glob(pattern)) if folder.is_dir() else []
        if matches:
            return matches[0]
        if folder == root:
            break
    return None


def build_commands(root: Path, paths: list[Path]) -> list[tuple[list[str], Path]]:
    commands: list[tuple[list[str], Path]] = []
    dotnet_projects: set[Path] = set()
    go_modules: set[Path] = set()
    python_files: set[Path] = set()
    full_solution = False
    for rel in paths:
        path = root / rel
        name = rel.name.lower()
        if name.endswith((".sln", ".slnx", ".props", ".targets")) or name == "global.json":
            full_solution = True
        elif path.suffix.lower() in (".cs", ".csproj"):
            project = path if path.suffix.lower() == ".csproj" else _nearest(path, root, "*.csproj")
            if project is None:
                full_solution = True
            else:
                dotnet_projects.add(project)
        elif path.suffix.lower() == ".go" or name in ("go.mod", "go.sum"):
            module = _nearest(path, root, "go.mod")
            if module is None:
                raise ValueError(f"Go source without go.mod: {rel}")
            go_modules.add(module.parent)
        elif path.suffix.lower() == ".py" and path.exists():
            python_files.add(path)
    if full_solution:
        commands.append((["dotnet", "build"], root))
    else:
        commands.extend((["dotnet", "build", str(project)], root)
                        for project in sorted(dotnet_projects))
    commands.extend((["go", "build", "./..."], module) for module in sorted(go_modules))
    if python_files:
        commands.append(([sys.executable, "-m", "compileall", "-q",
                          *[str(path) for path in sorted(python_files)]], root))
    return commands


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        commands = build_commands(root, changed_paths(root))
        if not commands:
            print("No changed compilable files; final scope gate still builds the full solution.")
        for command, cwd in commands:
            print(f"[scoped build] {cwd}: {' '.join(command)}", flush=True)
            if subprocess.run(command, cwd=cwd, check=False).returncode:
                return 1
        return 0
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"[scoped build] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
