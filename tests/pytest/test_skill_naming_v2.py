"""Guard: skill source code must use v2 lowercase filenames.

Exclusions:
- scripts/mb-migrate-v2.sh (migration logic references both names by design)
- scripts/mb-migrate-structure.sh (historical v3.0 → v3.1 migrator)
- CHANGELOG.md (release history)
- docs/MIGRATION-*.md (migration documentation)
- tests/pytest/fixtures/** (test fixtures intentionally use v1 names)
- tests/pytest/test_migrate_v2.py (tests migration logic on v1 fixture)
- tests/pytest/test_migrate_v2_e2e.py (e2e contract test; references v1 names by design)
- .memory-bank/** (may contain user data during dogfood migration)
- .pre-migrate*/** (pre-migration backups)
- dist/, site/, .git/, .pytest_cache/, .ruff_cache/, __pycache__/
- docs/security/** (archived historical audits quote v1 names verbatim)
- commands/start.md (contains v1 detection patterns for Pre-flight check)
- commands/mb.md (delegates to v1 detection; may reference legacy names)
- agents/mb-doctor.md (contains v1 detection patterns in "Check: v2 naming migration")
"""

from __future__ import annotations

import functools
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@functools.lru_cache(maxsize=1)
def _gitignored() -> tuple[str, ...]:
    """Everything git ignores — asked, not enumerated.

    Adapters generate their host's files into the working tree (`.opencode/`,
    and whatever the next adapter adds); those are output, not skill source, and
    a developer who installs one must not see this guard go red. The list below
    used to grow one gitignored directory at a time, which is a list that is
    always one adapter behind. Do NOT add gitignored paths to EXCLUDED_PATHS.
    """
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:  # not a git checkout (tarball install) — fall back to the list
        return ()
    return tuple(p for p in proc.stdout.split("\0") if p)


EXCLUDED_PATHS = (
    "scripts/mb-migrate-v2.sh",
    "scripts/mb-migrate-structure.sh",
    "CHANGELOG.md",
    "docs/MIGRATION-v3-v3.1.md",
    "docs/MIGRATION-v1-v2.md",
    "docs/MIGRATION-install-v1-v2.md",
    "tests/pytest/fixtures/",
    # Same reason as tests/pytest/fixtures/: fixture corpora are INPUT data, not
    # skill source. roadmap_sync_legacy/real_corpus/ is a verbatim snapshot of
    # real v1-era plans — rewriting the names in it would destroy the very drift
    # the roadmap-sync tests replay against.
    "tests/fixtures/",
    "tests/pytest/test_migrate_v2.py",
    "tests/pytest/test_migrate_v2_e2e.py",
    "tests/pytest/test_skill_naming_v2.py",
    ".memory-bank/",
    ".memsearch/",  # local memsearch-plugin session memory (gitignored)
    ".pre-migrate",
    "docs/security/",  # archived historical audits quote v1 names verbatim
    "dist/",
    "site/",
    ".git/",
    ".venv/",  # installed skill copy/symlink (migration & detection files use v1 names by design)
    ".pytest_cache/",
    ".ruff_cache/",
    "__pycache__/",
    # v1-layout autodetection docs: contain legacy names as detection patterns
    "commands/start.md",
    "commands/mb.md",
    "agents/mb-doctor.md",
)

OLD_NAMES = re.compile(r"\b(STATUS|BACKLOG|RESEARCH)\.md\b")
# plan.md (file-ref) — but NOT `commands/plan.md` or `references/mb/plan.md`
# (the /plan and /mb plan command definitions, which we keep; renaming would
# break the user-facing commands), nor `rules/phases/plan.md` (the plan-phase
# rules hooks/mb-phase-context.sh delivers; a phase name, not the v1 bank file).
OLD_PLAN = re.compile(r"(?<![A-Za-z0-9_\-])(?<!commands/)(?<!/mb/)(?<!phases/)plan\.md\b")


def _is_excluded(path: Path) -> bool:
    rel = path.relative_to(REPO_ROOT).as_posix()
    return any(rel.startswith(p) for p in EXCLUDED_PATHS) or any(
        rel.startswith(p) for p in _gitignored()
    )


@pytest.mark.parametrize("suffix", ["*.md", "*.sh", "*.py"])
def test_no_v1_uppercase_names(suffix: str) -> None:
    offenders: list[str] = []
    for f in REPO_ROOT.rglob(suffix):
        if _is_excluded(f):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError):
            continue
        if OLD_NAMES.search(text):
            offenders.append(f.relative_to(REPO_ROOT).as_posix())
    assert not offenders, (
        "Files still reference STATUS.md/BACKLOG.md/RESEARCH.md:\n  " + "\n  ".join(offenders)
    )


@pytest.mark.parametrize("suffix", ["*.md", "*.sh", "*.py"])
def test_no_v1_plan_md(suffix: str) -> None:
    offenders: list[str] = []
    for f in REPO_ROOT.rglob(suffix):
        if _is_excluded(f):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError):
            continue
        if OLD_PLAN.search(text):
            offenders.append(f.relative_to(REPO_ROOT).as_posix())
    assert not offenders, "Files still reference plan.md (expected roadmap.md):\n  " + "\n  ".join(
        offenders
    )
