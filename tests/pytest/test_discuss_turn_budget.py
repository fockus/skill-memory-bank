"""`/mb discuss` reaches a confirmed draft in at most three user turns.

The fixture scripts the same feature under the legacy contract (one question per
turn, a confirmation after each phase) and under today's default (one round, one
confirmation); each `**User:**` line is one user turn. The contract half binds the
default transcript to `commands/discuss.md`.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "discuss_turns" / "product-search.md"
DISCUSS = REPO / "commands" / "discuss.md"


def _section(text: str, heading: str) -> str:
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def _user_turns(section: str) -> int:
    return sum(1 for line in section.splitlines() if line.startswith("**User:**"))


def test_legacy_contract_needed_thirteen_user_turns() -> None:
    legacy = _section(FIXTURE.read_text(encoding="utf-8"), "Legacy contract (before)")

    assert _user_turns(legacy) == 13


def test_default_contract_reaches_confirmed_draft_in_three_user_turns() -> None:
    default = _section(FIXTURE.read_text(encoding="utf-8"), "Default contract (after)")

    assert _user_turns(default) <= 3
    first_round = next(line for line in default.splitlines() if line.startswith("**Agent:**"))
    assert len(re.findall(r"\d\) D\d", first_round)) == 4, "every decisive question in one round"


def test_discuss_contract_matches_the_default_transcript() -> None:
    text = DISCUSS.read_text(encoding="utf-8")
    interview = _section(text.replace("### ", "## "), "Interview — one round by default")

    assert "there is no confirmation after each phase" in interview
    assert "`--deep`" in interview
    assert "After each phase, restate what was captured" not in text
    assert "the only confirmation the default interview asks for" in text
    assert "in the same message as the rule-8 summary" in text
