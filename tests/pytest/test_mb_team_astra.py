"""What the judge of an `extra` track is asked about: its scope follows the review rounds that ran (AGR-160)."""

from __future__ import annotations

from test_mb_team_workflow_script import _extra, _labels, _prompt, _run


def test_no_finding_count_starts_a_third_round_or_a_second_fix():
    out = _run(_extra(), strict=True)  # every review keeps finding a major
    assert _labels(out).count("fix") == 1 and "review-r3" not in _labels(out) and "judge" not in _labels(out)
    assert out["res"][0]["decision"] == "NO_GO"


def test_judge_of_a_track_without_review_asks_no_review_evidence():
    judge = _prompt(_run(_extra(rounds=0)), "judge")
    assert "review_rounds 0" in judge and "never ask for review evidence" in judge
    assert "review evidence of this run" not in judge and "-execute-*" not in judge


def test_judge_of_a_reviewed_track_names_the_review_evidence():
    judge = _prompt(_run(_extra()), "judge")
    assert "review evidence of this run in /b/reports/demo/A-review/R1-execute-*" in judge
    assert "CHANGES_REQUESTED" in judge and "review_rounds 0" not in judge
