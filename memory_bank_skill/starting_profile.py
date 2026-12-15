"""Starting rules profile of a new bank (AGR-138): `/mb init` picks the architecture from the repo.

A repository without source files gets the full base set; one with code gets `existing` (match
the conventions already in the code; SOLID/DRY/KISS/YAGNI stay on). A saved architecture in the
user or the project profile always wins and is left as it is.

CLI (invoked by scripts/mb-init-bank.sh):
    python3 -m memory_bank_skill.starting_profile <project_root> <project_profile> <user_profile>
    → writes the project profile when needed and prints one line: the choice and how to change it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from memory_bank_skill.key_rules import load_catalog
from memory_bank_skill.key_rules_edit import Selection, save
from memory_bank_skill.quality import DEFAULT_ARCHITECTURE

# A fresh scaffold has a file or two; this many source files means an existing codebase.
CODE_THRESHOLD = 3
SOURCE_SUFFIXES = frozenset(
    {
        ".py",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".vue",
        ".svelte",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".kts",
        ".scala",
        ".swift",
        ".m",
        ".mm",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".ex",
        ".exs",
        ".erl",
        ".dart",
        ".lua",
        ".clj",
        ".hs",
        ".ml",
        ".fs",
        ".sh",
        ".sql",
    }
)
# Not the project's own code: docs, the bank, dependencies and build output.
SKIP_DIRS = frozenset(
    {
        "docs",
        "doc",
        "node_modules",
        "vendor",
        "third_party",
        "dist",
        "build",
        "target",
        "out",
        "venv",
        "__pycache__",
    }
)
GIT_TIMEOUT_S = 10
WALK_LIMIT = 20000
CHANGE = "change: /mb rules set architecture <name[,name]>"


def _is_source(rel: str) -> bool:
    parts = Path(rel).parts
    if any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1]):
        return False
    return Path(rel).suffix.lower() in SOURCE_SUFFIXES


def _git_files(root: Path) -> list[str] | None:
    """Files git tracks or would track under `root`; None outside a work tree."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.splitlines() if proc.returncode == 0 else None


def _walk_files(root: Path) -> list[str]:
    found: list[str] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        found += [os.path.relpath(os.path.join(current, f), root) for f in files]
        if len(found) >= WALK_LIMIT:
            break
    return found


def source_file_count(root: Path) -> int:
    files = _git_files(root)
    return sum(1 for f in (_walk_files(root) if files is None else files) if _is_source(f))


def _profile(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def apply(root: Path, project_profile: Path, user_profile: Path) -> str:
    """Write the starting architecture unless one is saved; return the line for the user."""
    project, user = _profile(project_profile), _profile(user_profile)
    if "architecture" in project or "architecture" in user:
        return f"Rules profile: your saved architecture is kept; {CHANGE}"
    count = source_file_count(root)
    existing = count >= CODE_THRESHOLD
    sel = Selection(load_catalog(), project, user)
    sel.set("architecture", ["existing" if existing else ",".join(DEFAULT_ARCHITECTURE)])
    save(str(project_profile), "project", sel)
    if existing:
        return (
            f"Rules profile: existing code ({count} source files) — architecture `existing`: match the "
            f"conventions already in the code, SOLID/DRY/KISS/YAGNI on top; {CHANGE}"
        )
    return (
        "Rules profile: new project — full base set (modular monolith, Clean Architecture, FSD, DDD, "
        f"Testing Trophy); {CHANGE}"
    )


def _cli_main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(
            "usage: starting_profile <project_root> <project_profile> <user_profile>",
            file=sys.stderr,
        )
        return 1
    print(apply(*(Path(a) for a in argv)))
    return 0


if __name__ == "__main__":
    sys.exit(_cli_main(sys.argv[1:]))
