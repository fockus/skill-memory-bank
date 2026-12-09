"""Contract: every plugin reference in the skill tree names one full commit.

The agents-board plugin is vendored in ``fockus/hermes-workbench`` and consumed by
the ``plugin-contract`` CI job, which greps ``references/coordination.md`` for the
repo name, an ``@`` and a 40-character commit, then clones exactly that commit. A
branch, a tag, ``latest`` or a short sha in the docs would move under that job and
under a reader, so every reference has to carry the same immutable commit.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = "bef871fc8f1acfef80320cbf03b82fe8c0998712"
REPO = "fockus/hermes-workbench"
SKIP_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "build",
    "dist",
    "site",
    ".mypy_cache",
    ".pytest_cache",
}
MAX_BYTES = 2_000_000

# The canonical pin form used by the docs: repo name, ` @ `, then the ref.
REF = re.compile(r"fockus/hermes-workbench @ ([0-9a-f]{7,40}|main|master|latest|HEAD|v?\d[\w.-]*)")
# Any standalone token that starts like the pin; anything shorter than 40 chars is a short sha.
SHORT = re.compile(r"(?<![0-9a-f])" + PIN[:7] + r"[0-9a-f]*(?![0-9a-f])")
# A branch, tag or `latest` attached to the plugin repo (URL path, install ref or pin).
FLOATING = re.compile(
    r"fockus/hermes-workbench(?:\.git)?"
    r"(?:/(?:tree|blob)/|/archive/refs/(?:heads|tags)/|/releases/tag/| @ )"
    r"(?:main|master|latest|HEAD|v?\d[\w.-]*)"
)

SHA40 = re.compile(r"^[0-9a-f]{40}$")


def _texts() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            continue
        try:
            found.append((str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")))
        except (UnicodeDecodeError, OSError):
            continue
    return found


def test_every_plugin_reference_is_the_same_full_sha() -> None:
    refs: list[tuple[str, str]] = []
    for name, text in _texts():
        refs.extend((name, ref) for ref in REF.findall(text))

    assert refs, f"the tree no longer references {REPO} — the pin check would be vacuous"
    wrong = [(name, ref) for name, ref in refs if not SHA40.match(ref) or ref != PIN]
    assert not wrong, (
        f"plugin refs must all be {REPO} @ {PIN}; found floating ones: {wrong}"
    )


def test_no_short_or_floating_plugin_refs() -> None:
    offenders: list[str] = []
    for name, text in _texts():
        for token in SHORT.findall(text):
            if len(token) < 40:
                offenders.append(f"{name}: short sha {token}")
        for match in FLOATING.finditer(text):
            offenders.append(f"{name}: floating ref {match.group(0)}")

    assert not offenders, f"floating plugin refs in the tree: {offenders}"
