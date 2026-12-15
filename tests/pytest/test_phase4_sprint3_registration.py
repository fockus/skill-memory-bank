"""Phase 4 Sprint 3 — release-prep registration."""

from __future__ import annotations

import os
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))


def test_version_matches_latest_changelog_release() -> None:
    # A literal pin here reds main on every release. The real invariant is that
    # VERSION and the newest released CHANGELOG section never drift apart.
    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.findall(r"^##\s+\[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert released, "CHANGELOG.md has no released version section"
    assert version == released[0], (
        f"VERSION = {version!r} but the newest CHANGELOG release is {released[0]!r}"
    )


def test_changelog_has_4_0_0_section() -> None:
    text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [4.0.0]" in text


def test_changelog_4_0_0_mentions_phase3_phase4_and_i033() -> None:
    text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # Slice the [4.0.0] section.
    start = text.index("## [4.0.0]")
    end = text.find("\n## [", start + 1)
    section = text[start : end if end != -1 else len(text)]
    assert "Phase 3" in section
    assert "Phase 4" in section
    assert "I-033" in section or "checklist-prune" in section


def test_changelog_unreleased_section_is_empty_or_present_above() -> None:
    text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if "## [Unreleased]" not in text:
        return
    # Unreleased must come above [4.0.0]
    u = text.index("## [Unreleased]")
    r = text.index("## [4.0.0]")
    assert u < r


def test_reviewer_resolve_script_exists_and_executable() -> None:
    p = REPO_ROOT / "scripts" / "mb-reviewer-resolve.sh"
    assert p.exists()

    assert os.access(p, os.X_OK), "mb-reviewer-resolve.sh must be executable"


def test_commands_work_md_references_resolver() -> None:
    # Stage 7: the review step body (5d) moved verbatim to the loop reference.
    text = (REPO_ROOT / "references" / "work-loop-reference.md").read_text(encoding="utf-8")
    assert "mb-reviewer-resolve.sh" in text


def test_install_sh_probes_superpowers_skill() -> None:
    text = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
    assert "superpowers" in text.lower()


def test_version_matches_package_init() -> None:
    from memory_bank_skill import __version__

    text = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert __version__ == text, f"VERSION={text!r} != __version__={__version__!r}"


def test_hatch_version_metadata_uses_version_file() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    hatch_version = pyproject["tool"]["hatch"]["version"]
    assert hatch_version["path"] == "VERSION"
    assert "version" in hatch_version["pattern"]
