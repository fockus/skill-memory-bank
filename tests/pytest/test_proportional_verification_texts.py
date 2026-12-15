"""Tests run once (AGR-134, replaces the testing half of AGR-071).

The implementer records the affected tests of its change; the plan-end verifier reuses those records
and reruns only what has none for the current tree; the full suite runs once, before the first push
or PR as the project's `publish_gate` decides (AGR-142; in `/mb done` only without a remote). A
commit is not a publication.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _section(text: str, start: str, end_pattern: str) -> str:
    begin = text.index(start)
    tail = text[begin + len(start):]
    match = re.search(end_pattern, tail)
    return tail[: match.start()] if match else tail


def test_core_drops_full_suite_after_every_change_rule() -> None:
    core = _read("agents/mb-engineering-core.md")
    flat = " ".join(core.split())
    assert "After every significant change" not in flat
    assert "tests (all green)" not in flat


def test_core_runs_targeted_tests_for_changed_files() -> None:
    core = " ".join(_read("agents/mb-engineering-core.md").split())
    assert "mb-test-run.sh --changed-since" in core
    assert "full suite" in core


def test_verifier_reuses_recorded_affected_tests_and_leaves_the_full_suite_to_publication() -> None:
    step = _section(_read("agents/plan-verifier.md"), "### Step 3.5", r"\n### ")
    assert "--changed-since" in step
    assert "Verify only item" in step, "the verifier must say how it recognises a per-item run"
    assert "Final item: yes" in step
    assert 'mb-evidence.py" test --changed-since <Baseline ref>' in step
    assert "AGR-142" in step and "before a push or PR" in step


def test_work_verify_dispatch_carries_baseline_and_final_flag() -> None:
    work = _read("commands/work.md")
    verify = _section(work, "### 5c. Verify step", r"\n   ### 5d")
    assert "Baseline ref:" in verify
    assert "Final item:" in verify


def test_work_cost_ladder_reports_targeted_runs_per_item() -> None:
    ladder = _section(_read("commands/work.md"), "## Cost ladder", r"\n## ")
    assert "targeted" in ladder
    assert "~28" not in ladder


def test_commit_runs_affected_tests_and_the_push_runs_the_full_suite() -> None:
    commit = " ".join(_read("commands/commit.md").split())
    assert "mb-test-run.sh" in commit
    assert "same tree" in commit
    assert "before a push or PR" in commit and "publish_gate" in commit
    publish = " ".join(_read("rules/phases/publish.md").split())
    assert 'mb-evidence.py test --full' in publish
    assert "not the full suite" in publish
    assert all(mode in publish for mode in ("`block` (default)", "`warn`", "`block-without-ci`"))
