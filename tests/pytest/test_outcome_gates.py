"""performance-simplification Stage 9 — gates check outcomes, plans stay simple (AGR-126, AGR-131).

Fixture banks and repositories only; the live plan of this repository is never touched.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
GATE_PROMPTS = [
    "plan-verifier.md",
    "mb-reviewer.md",
    "mb-reviewer-quality.md",
    "mb-reviewer-tests.md",
    "mb-reviewer-logic.md",
    "mb-reviewer-lead.md",
]
# Process checks a gate must not make: test/code order and a required Protocol/ABC.
ORDER_CHECKS = re.compile(
    r"RED evidence exists|tests? (were |was )?written (first|before)|defined before impl|"
    r"tests? BEFORE implementation|failing test first|Protocol / ABC / interface defined before",
    re.IGNORECASE,
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.mark.parametrize("name", GATE_PROMPTS)
def test_gate_prompts_check_no_test_order_or_required_protocol(name: str) -> None:
    text = (REPO_ROOT / "agents" / name).read_text(encoding="utf-8")
    assert not ORDER_CHECKS.search(text), ORDER_CHECKS.search(text).group(0)


def test_plan_verifier_judges_outcomes_and_notes_a_changed_route() -> None:
    text = (REPO_ROOT / "agents" / "plan-verifier.md").read_text(encoding="utf-8")
    assert "Outcomes, not process" in text
    assert "implementation deviates from the plan (different approach)" not in text
    assert "different route than the plan's steps, with the DoD met" in text


def test_verifier_gate_passes_when_the_test_was_written_after_the_code(tmp_path: Path) -> None:
    # The deterministic half of plan-verifier: code committed first, its test in a later commit,
    # DoD holds → the rules gate has no CRITICAL and exits 0.
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir()
    _git(tmp_path, "init", "-q", str(repo))
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-qm", "base")
    baseline = _git(repo, "rev-parse", "HEAD")
    (repo / "src" / "order.py").write_text(
        "def total(items):\n    return sum(items)\n", encoding="utf-8"
    )
    _git(repo, "add", "src/order.py")
    _git(repo, "commit", "-qm", "code first")
    (repo / "tests" / "test_order.py").write_text(
        "from src.order import total\n\n\ndef test_total_sums_items():\n    assert total([1, 2]) == 3\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_order.py")
    _git(repo, "commit", "-qm", "test after")
    files = "src/order.py,tests/test_order.py"

    proc = subprocess.run(
        [
            "bash",
            str(SCRIPTS / "mb-rules-check.sh"),
            "--files",
            files,
            "--diff-files",
            files,
            "--base",
            baseline,
            "--out",
            "json",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '"severity":"CRITICAL"' not in proc.stdout


def _bank(tmp_path: Path) -> Path:
    bank = tmp_path / ".memory-bank"
    (bank / "plans" / "done").mkdir(parents=True)
    (bank / "checklist.md").write_text("# Checklist\n", encoding="utf-8")
    (bank / "roadmap.md").write_text(
        "# Roadmap\n\n<!-- mb-active-plans -->\n<!-- /mb-active-plans -->\n", encoding="utf-8"
    )
    (bank / "status.md").write_text(
        "# Status\n\n## Active plans\n\n<!-- mb-active-plans -->\n<!-- /mb-active-plans -->\n",
        encoding="utf-8",
    )
    return bank


def _new_plan(tmp_path: Path, bank: Path, topic: str) -> Path:
    proc = subprocess.run(
        ["bash", str(SCRIPTS / "mb-plan.sh"), "fix", topic, str(bank)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return Path(proc.stdout.strip().splitlines()[-1])


def test_new_plan_scaffold_has_no_testing_code_rules_or_risks(tmp_path: Path) -> None:
    text = _new_plan(tmp_path, _bank(tmp_path), "simple").read_text(encoding="utf-8")

    for section in ("**Testing", "**Code rules", "## Risks", "SOLID, DRY, KISS, YAGNI"):
        assert section not in text, section
    for required in ("## Context", "**Files:**", "**DoD", "## Gate", "suggested route"):
        assert required in text, required


def test_plan_sync_after_deleting_a_plan_leaves_no_entry(tmp_path: Path) -> None:
    bank = _bank(tmp_path)
    keep = _new_plan(tmp_path, bank, "keep-me")
    gone = _new_plan(tmp_path, bank, "drop-me")
    for plan in (keep, gone):
        subprocess.run(
            ["bash", str(SCRIPTS / "mb-plan-sync.sh"), str(plan), str(bank)],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    assert gone.name in (bank / "checklist.md").read_text(encoding="utf-8")

    gone.unlink()
    proc = subprocess.run(
        ["bash", str(SCRIPTS / "mb-plan-sync.sh"), str(gone), str(bank)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert proc.returncode == 0, proc.stderr
    for name in ("checklist.md", "roadmap.md", "status.md"):
        text = (bank / name).read_text(encoding="utf-8")
        assert gone.name not in text, name
        assert keep.name in text, name


def test_plan_sync_of_another_plan_prunes_a_deleted_one(tmp_path: Path) -> None:
    bank = _bank(tmp_path)
    keep = _new_plan(tmp_path, bank, "keep-me")
    gone = _new_plan(tmp_path, bank, "drop-me")
    for plan in (gone, keep):
        subprocess.run(
            ["bash", str(SCRIPTS / "mb-plan-sync.sh"), str(plan), str(bank)],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    gone.unlink()

    subprocess.run(
        ["bash", str(SCRIPTS / "mb-plan-sync.sh"), str(keep), str(bank)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )

    for name in ("checklist.md", "roadmap.md", "status.md"):
        assert gone.name not in (bank / name).read_text(encoding="utf-8"), name
