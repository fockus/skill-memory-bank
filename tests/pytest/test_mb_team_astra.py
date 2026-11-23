"""Large tracks get one more review round on the last fix diff before the judge; the judge scope follows review_rounds."""

from __future__ import annotations

from test_mb_team_workflow_script import _labels, _prompt, _run, _track

_ROUNDS = ["exec", "verify", "review-r1", "fix", "review-r2", "fix"]
_MINOR = {"verdict": "APPROVED", "file": "/r3", "findings": [{"severity": "minor", "text": "nit"}]}


def test_large_track_reviews_the_last_fix_diff_once_then_fixes_and_judges():
    out = _run(strict=True)
    assert _labels(out) == [*_ROUNDS, "review-r3", "fix", "judge"]
    r3 = _prompt(out, "review-r3")
    assert "round 3 of at most 3" in r3 and "A-review/R1-execute-fix2.diff" in r3
    assert "fix1.diff" not in r3 and "git diff --no-index" not in r3
    assert "execute-fix3.diff" in _prompt(out, "judge")
    res = out["res"][0]
    assert res["reviews"] == ["CHANGES_REQUESTED"] * 3 and res["unreviewed_fix"] is True


def test_last_round_with_only_minor_findings_triggers_no_extra_fix():
    out = _run(strict=True, rv={"3": _MINOR})
    assert _labels(out) == [*_ROUNDS, "review-r3", "judge"]
    assert out["res"][0]["unreviewed_fix"] is False


def test_last_round_fix_gets_only_blocker_and_major_findings():
    mixed = {
        "verdict": "CHANGES_REQUESTED",
        "file": "/r3",
        "findings": [
            {"severity": "minor", "where": "y:2", "text": "nit"},
            {"severity": "blocker", "where": "z:3", "text": "data loss"},
        ],
    }
    out = _run(strict=True, rv={"3": mixed})
    last_fix = [c for c in out["calls"] if c["label"].startswith("fix")][-1]["prompt"]
    assert "z:3" in last_fix and "y:2" not in last_fix


def test_skipped_last_round_leaves_the_fix_to_the_judge():
    skipped = {"verdict": "SKIPPED", "file": "/r3", "findings": []}
    out = _run(strict=True, rv={"3": skipped})
    assert _labels(out) == [*_ROUNDS, "review-r3", "judge"]
    assert "execute-fix2.diff" in _prompt(out, "judge") and out["res"][0]["unreviewed_fix"] is True


def test_large_track_without_review_rounds_runs_no_extra_round():
    out = _run(_track(rounds=0), strict=True)
    assert _labels(out) == ["exec", "verify", "judge"]


def test_approved_round_with_minor_fix_gets_no_extra_round_even_on_large():
    out = _run(approvedMinor=True)
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]


def test_standard_and_small_tracks_keep_their_stages():
    std = _run(_track(size="standard"), strict=True)
    assert _labels(std) == [*_ROUNDS, "judge"]
    small = _run(_track(rounds=0, size="small"), strict=True)
    assert _labels(small) == ["exec", "verify", "judge"]


def test_judge_of_a_track_without_review_asks_no_review_evidence():
    judge = _prompt(_run(_track(rounds=0, size="small")), "judge")
    assert "review_rounds 0" in judge and "never ask for review evidence" in judge
    assert "review evidence of this run" not in judge and "-execute-*" not in judge


def test_judge_of_a_reviewed_track_names_the_review_evidence():
    judge = _prompt(_run(_track(size="standard", rounds=1)), "judge")
    assert "review evidence of this run in /b/reports/demo/A-review/R1-execute-*" in judge
    assert "CHANGES_REQUESTED" in judge and "review_rounds 0" not in judge
