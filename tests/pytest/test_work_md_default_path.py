"""commands/work.md keeps the default path; moved sections live in the loop reference (Stage 7)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORK = REPO_ROOT / "commands" / "work.md"
LOOP_REF = REPO_ROOT / "references" / "work-loop-reference.md"
WORK_REF = REPO_ROOT / "references" / "work-reference.md"
LINK = "`references/work-loop-reference.md` §"

# Headings of commands/work.md before the move (baseline 4fae61d), fenced comments excluded.
BASELINE_HEADINGS = [
    "Cost ladder",
    "Reference material",
    "How `/mb work` resolves your input",
    "Per-item workflow for every host",
    "5a0. Eval-first gate (red MANDATORY — before implement)",
    "5a0b. Quality DoD — render once, give it to all three (C6)",
    "5a0c. Graph context — build once per item, push into 5a, 5d and 5e",
    "5a1. Contract task: two dispatches, then the red gate",
    "5a. Implement step (only if workflow includes `implement`)",
    "5b. Protected-path check (after every implement/fix dispatch)",
    "5b1. Eval and contract evidence (independent of verifier cadence)",
    "5c. Verify step (only if workflow includes `verify` and the item has `verify: true`)",
    "5c1. ADaPT fork (only when step 1's `adapt.enabled`; `--no-adapt` = today's halt)",
    "5c2. QA (only when step 1 JSON has `qa` and the item has `qa: true`)",
    "5d. Review step (only if workflow includes `review`)",
    "5e. Judge step (only if workflow includes `judge`)",
    "5f. Fix-cycle (only if workflow includes `fix`)",
    "5g. Item done",
    "Concurrent core-file writes",
    "Resume after interruption",
    "Hard stops for `--auto`",
]

# Section tag linked from work.md → heading prefix in the loop reference.
MOVED = {
    "Step 1 — composition flags": "Step 1 — composition flags",
    "Step 2 — planning steps": "Step 2 — planning steps",
    "5a0.": "5a0. Eval-first gate",
    "5a0b.": "5a0b. Quality DoD",
    "5a1.": "5a1. Contract task",
    "5b1.": "5b1. Eval and contract evidence",
    "5c. Verifier diff scope": "5c. Verifier diff scope",
    "5c1.": "5c1. ADaPT fork",
    "5c2.": "5c2. QA",
    "5d.": "5d. Review step",
    "5e.": "5e. Judge step",
    "5f.": "5f. Fix-cycle",
    "5g.": "5g. Item done — the sequence `close` runs",
    "Parallel runs from one session": "Parallel runs from one session",
    "Concurrent core-file writes": "Concurrent core-file writes",
}


def _headings(path: Path) -> list[str]:
    out, fenced = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (m := re.match(r"^\s*#{1,6}\s+(.+?)\s*$", line)):
            out.append(m.group(1))
    return out


def test_work_md_default_path_fits_25_kb() -> None:
    assert len(WORK.read_bytes()) <= 25_000


def test_work_md_every_baseline_heading_survives_in_work_md_or_a_reference() -> None:
    present = set(_headings(WORK)) | set(_headings(LOOP_REF)) | set(_headings(WORK_REF))
    assert [h for h in BASELINE_HEADINGS if h not in present] == []


def test_work_md_links_every_moved_section_and_the_reference_holds_it() -> None:
    work = WORK.read_text(encoding="utf-8")
    ref_headings = _headings(LOOP_REF)
    unlinked = [tag for tag in MOVED if f"{LINK} {tag}" not in work]
    missing = [h for h in MOVED.values() if not any(r.startswith(h) for r in ref_headings)]
    assert unlinked == [] and missing == []


def test_work_md_closes_an_item_with_one_call() -> None:
    work = WORK.read_text(encoding="utf-8")
    assert "mb-work-state.sh close <item_no>" in work
    assert "mb-work-checkbox.sh flip <source_path>" not in work
