"""Recall labels and ranks down agreements that `mb-agree.sh` retired.

`mb-agree.sh` moves an entry to the Archive section with ` [superseded by AGR-N]`
(add --supersedes) or ` [rejected]` (reject). The index holds agreements.md whole,
so without these markers recall returned archived decisions unlabelled, ranked
like live ones.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

from recall_index import _build_hits, render_compact  # noqa: E402

ACTIVE = (
    "- AGR-007 (2026-01-02, user-confirmed): retries use exponential backoff [supersedes AGR-003]"
)
SUPERSEDED = (
    "- AGR-003 (2026-01-01, user-confirmed): retries use a fixed delay [superseded by AGR-007]"
)
REJECTED = "- AGR-004 (2026-01-01, user-confirmed): retries are disabled [rejected]"


def _bank(tmp_path: Path) -> Path:
    mb = tmp_path / ".memory-bank"
    mb.mkdir()
    (mb / "agreements.md").write_text("registry\n", encoding="utf-8")
    return mb


def _hit(text: str, anchor: str) -> dict:
    return {"source": "agreements.md", "text": text, "score": 9.0, "anchor": anchor}


def test_superseded_agreement_is_labelled_and_ranks_below_active(tmp_path):
    mb = _bank(tmp_path)
    req = {"mb": str(mb), "semantic": [_hit(SUPERSEDED, "p3"), _hit(ACTIVE, "p0")]}

    lines = render_compact(_build_hits(req), 10).splitlines()

    assert "exponential backoff" in lines[0]
    assert "⊘" not in lines[0]
    assert "⊘ superseded" in lines[1]
    assert "fixed delay" in lines[1]


def test_rejected_agreement_is_labelled_rejected(tmp_path):
    mb = _bank(tmp_path)
    req = {"mb": str(mb), "semantic": [_hit(REJECTED, "p4"), _hit(ACTIVE, "p0")]}

    lines = render_compact(_build_hits(req), 10).splitlines()

    assert "exponential backoff" in lines[0]
    assert "⊘ rejected" in lines[1]


def test_chunk_with_a_live_agreement_is_not_labelled(tmp_path):
    mb = _bank(tmp_path)
    req = {"mb": str(mb), "semantic": [_hit(ACTIVE + "\n" + SUPERSEDED, "p0")]}

    line = render_compact(_build_hits(req), 10)

    assert "⊘" not in line


def test_lexical_hit_on_a_superseded_line_is_labelled(tmp_path):
    mb = _bank(tmp_path)
    req = {"mb": str(mb), "lexical": [{"source": "agreements.md", "line": 1, "text": SUPERSEDED}]}

    line = render_compact(_build_hits(req), 10)

    assert "⊘ superseded" in line


EXPIRED = (
    "- AGR-005 (2026-01-01, user-confirmed): one-off download allowed [scope: rollout] [expired]"
)
DONE = "- AGR-006 (2026-01-01, user-confirmed): skip the gate for one commit [done]"


def test_finished_agreements_leave_recall_and_live_neighbours_stay(tmp_path):
    mb = _bank(tmp_path)
    req = {
        "mb": str(mb),
        "semantic": [_hit(EXPIRED + "\n" + DONE, "p5"), _hit(ACTIVE + "\n" + EXPIRED, "p0")],
        "lexical": [{"source": "agreements.md", "line": 9, "text": DONE}],
    }

    out = render_compact(_build_hits(req), 10)

    assert "exponential backoff" in out
    assert "one-off download" not in out
    assert "skip the gate" not in out
    assert len(out.splitlines()) == 1
