"""Compact spec: one `specs/<topic>/tasks.md` an ordinary feature uses instead of the triple.

The file declares `format: compact` in its frontmatter and carries goal, behavior,
constraints, EARS acceptance criteria, checks and `<!-- mb-task:N -->` changes.
`mb-spec-validate.sh` validates it as requirements and tasks at once, and
`/mb work <topic>` resolves it without a wrapper plan. A spec without the marker
keeps today's triple contract.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VALIDATE = REPO / "scripts" / "mb-spec-validate.sh"
RESOLVE = REPO / "scripts" / "mb-work-resolve.sh"
FIXTURE = REPO / "tests" / "fixtures" / "compact_spec" / "product-search" / "tasks.md"
TEMPLATES = REPO / "references" / "templates.md"


def _bank_with(tmp_path: Path, text: str) -> Path:
    bank = tmp_path / ".memory-bank"
    spec = bank / "specs" / "product-search"
    spec.mkdir(parents=True)
    (spec / "tasks.md").write_text(text, encoding="utf-8")
    return bank


def _validate(bank: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(VALIDATE), "product-search", str(bank)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_compact_spec_fixture_passes_validation(tmp_path: Path) -> None:
    bank = _bank_with(tmp_path, FIXTURE.read_text(encoding="utf-8"))

    result = _validate(bank)

    assert result.returncode == 0, result.stderr


def test_compact_spec_template_example_passes_validation(tmp_path: Path) -> None:
    section = TEMPLATES.read_text(encoding="utf-8").split("## Compact spec (", 1)[1]
    example = section.split("```markdown\n", 1)[1].split("\n```", 1)[0]
    bank = _bank_with(tmp_path, example.replace("status: draft | ready", "status: draft"))

    result = _validate(bank)

    assert result.returncode == 0, result.stderr


def test_compact_spec_uncovered_criterion_is_a_violation(tmp_path: Path) -> None:
    text = FIXTURE.read_text(encoding="utf-8").replace(
        "**Covers:** REQ-001, REQ-002, REQ-003", "**Covers:** REQ-001, REQ-002"
    )
    bank = _bank_with(tmp_path, text)

    result = _validate(bank)

    assert result.returncode == 1
    assert "REQ-003 orphan" in result.stderr


def test_compact_spec_non_ears_criterion_is_a_violation(tmp_path: Path) -> None:
    text = FIXTURE.read_text(encoding="utf-8").replace(
        "IF no product matches, THEN THE SYSTEM SHALL", "Empty results should"
    )
    bank = _bank_with(tmp_path, text)

    result = _validate(bank)

    assert result.returncode == 1
    assert "REQ-003 does not match any EARS pattern" in result.stderr


def test_tasks_without_compact_marker_still_needs_requirements(tmp_path: Path) -> None:
    text = FIXTURE.read_text(encoding="utf-8").replace("format: compact\n", "")
    bank = _bank_with(tmp_path, text)

    result = _validate(bank)

    assert result.returncode == 1
    assert "requirements.md missing" in result.stderr


def test_work_resolves_compact_spec_topic_without_wrapper_plan(tmp_path: Path) -> None:
    bank = _bank_with(tmp_path, FIXTURE.read_text(encoding="utf-8"))
    sys.path.insert(0, str(REPO / "scripts"))
    from mb_work_items import parse_work_items

    result = subprocess.run(
        ["bash", str(RESOLVE), "product-search", "--mb", str(bank)],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )

    assert result.returncode == 0, result.stderr
    resolved = Path(result.stdout.strip())
    assert resolved == (bank / "specs" / "product-search" / "tasks.md").resolve()
    (item,) = parse_work_items(resolved)
    assert list(item.covers) == ["REQ-001", "REQ-002", "REQ-003"]
    assert item.dod_lines
