"""Acceptance of tiered tracks through the real CLI (Astra r3): the verdict binds to the tier and its
policy revision, the evidence parse refuses ambiguous output, topics stay inside the bank, and the
topic stays inside the bank."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402
from test_mb_team_workflow_args import _args, _run  # noqa: E402

GO_OUT = "ISSUES:\nnone\nBACKLOG:\nnone\nCOMMIT_PATHS:\ns/a.py\nVERDICT: GO\n"


def _ready(tmp_path: Path, tier: str = "simple") -> tuple[Path, dict]:
    bank = _tiered(tmp_path, S=tier)
    (bank.parent / "s").mkdir()
    (bank.parent / "s" / "a.py").write_text("x = 1\n", encoding="utf-8")
    for step in (
        ["track", "set", "S", "--status", "dispatched"],
        ["track", "set", "S", "--status", "returned"],
    ):
        assert _run(bank, *step).returncode == 0
    return bank, _args(bank, "S")["tracks"][0]


def _begin(bank: Path, t: dict) -> subprocess.CompletedProcess:
    return _run(
        bank, "verdict", "--tracks", "S", "--begin", "--tier", t["tier"], "--policy", t["policy"]
    )


def test_stale_workflow_args_cannot_begin_a_judge(tmp_path):
    bank, simple = _ready(tmp_path)
    assert _run(bank, "track", "set", "S", "--tier", "complex").returncode == 0
    stale = _begin(bank, simple)
    assert stale.returncode == 1 and "relaunch workflow-args" in stale.stderr
    assert "judge_start" not in _team(bank)["tracks"][0]
    fresh = _args(bank, "S")["tracks"][0]
    assert _begin(bank, fresh).returncode == 0
    assert _team(bank)["tracks"][0]["judge_start"]["tier"] == "complex"
    # a judged tier records without evidence and refuses it
    out = tmp_path / "out.md"
    out.write_text(GO_OUT, encoding="utf-8")
    r = _run(
        bank,
        "verdict",
        "--tracks",
        "S",
        "--decision",
        "GO",
        "--evidence",
        str(out),
        "--exit-code",
        "0",
    )
    assert r.returncode == 1 and "belongs to a combined tier" in r.stderr
    assert _run(bank, "verdict", "--tracks", "S", "--decision", "GO").returncode == 0


def test_a_policy_change_after_begin_voids_the_judge(tmp_path):
    bank, t = _ready(tmp_path, "medium")
    assert _begin(bank, t).returncode == 0
    yaml = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    medium = yaml.index("      medium:")
    changed = yaml[:medium] + yaml[medium:].replace(
        "judge: {model: opus, effort: medium}", "judge: {model: opus, effort: low}", 1
    )
    (bank / "pipeline.yaml").write_text(changed, encoding="utf-8")
    r = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert r.returncode == 1 and "re-run the judge" in r.stderr
    assert "verdict" not in _team(bank)["tracks"][0]


@pytest.mark.skip(reason="MBPIPE-2: the combined pass is off (refused by the validator)")
def test_combined_tier_needs_evidence_and_refuses_an_ambiguous_one(tmp_path):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    plain = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert plain.returncode == 1 and "needs --evidence" in plain.stderr
    out = tmp_path / "out.md"
    out.write_text(
        "ISSUES:\nnone\nBACKLOG:\nnone\nISSUES:\nblocker a.py:1 data loss\nVERDICT: GO\n",
        encoding="utf-8",
    )
    two = _run(
        bank,
        "verdict",
        "--tracks",
        "S",
        "--decision",
        "GO",
        "--evidence",
        str(out),
        "--exit-code",
        "0",
    )
    assert two.returncode == 1 and "exactly one ISSUES block" in two.stderr
    out.write_text("VERDICT: GO\nISSUES:\nnone\nVERDICT: GO\n", encoding="utf-8")
    assert (
        _run(
            bank,
            "verdict",
            "--tracks",
            "S",
            "--decision",
            "GO",
            "--evidence",
            str(out),
            "--exit-code",
            "0",
        ).returncode
        == 1
    )
    assert "verdict" not in _team(bank)["tracks"][0]
    out.write_text(GO_OUT, encoding="utf-8")
    assert (
        _run(
            bank,
            "verdict",
            "--tracks",
            "S",
            "--decision",
            "GO",
            "--evidence",
            str(out),
            "--exit-code",
            "0",
        ).returncode
        == 0
    )
    assert _team(bank)["tracks"][0]["verdict"]["decision"] == "GO"
    # a finished track can be re-judged: begin again, note only, the same evidence-backed GO
    assert _run(bank, "track", "set", "S", "--status", "done").returncode == 0
    assert _begin(bank, t).returncode == 0
    assert _run(bank, "track", "set", "S", "--note", "combined pass 2 started").returncode == 0
    assert (
        _run(
            bank,
            "verdict",
            "--tracks",
            "S",
            "--decision",
            "GO",
            "--evidence",
            str(out),
            "--exit-code",
            "0",
        ).returncode
        == 0
    )


def test_a_topic_outside_the_bank_is_refused_and_nothing_changes(tmp_path):
    one = _tiered(tmp_path / "one", S="simple")
    two = _tiered(tmp_path / "two", S="simple")
    before = (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    (one / "reports" / "evil").symlink_to(two / "reports" / "demo")
    for topic in (
        str(two / "reports" / "demo"),
        "../../../two/proj with space/.memory-bank/reports/demo",
        "evil",
    ):
        r = _run(
            one, "tier", "escalate", "S", "--topic", topic, "--from", "simple", "--reason", "NO_GO"
        )
        assert r.returncode == 2 and "must be a team name" in r.stderr, topic
    assert (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8") == before
    assert _team(one)["tracks"][0]["tier"] == "simple"
