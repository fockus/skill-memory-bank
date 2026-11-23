"""GATE2: a shared tree's foreign lint error does not refuse a commit, and widening a track with the paths
the judge already reviewed keeps its verdict valid."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from test_mb_team_gate import _commit_ids, _git, _statuses, _two_tracks  # noqa: E402
from test_mb_team_guards import _commit, _finished, _team_cmd, _verdict  # noqa: E402
from test_mb_team_state import _cli, _team  # noqa: E402

# ── A: the rules gate output names files outside this commit ───────────────────────────────────


def _with_running_track_c(tmp_path: Path, gate: str, committed: bool = False) -> tuple[Path, Path]:
    """A, B finished; C (c/**) running with an uncommitted c/lint.txt; unowned zz/loose.txt uncommitted."""
    bank, tree = _two_tracks(tmp_path, gate)
    assert _cli(bank, "track", "add", "C", "--task", "t", "--dod", "d", "--files", "c/**", "--size", "small").returncode == 0
    (tree / "c").mkdir()
    (tree / "c" / "lint.txt").write_text("x\n", encoding="utf-8")
    (tree / "zz").mkdir()
    (tree / "zz" / "loose.txt").write_text("x\n", encoding="utf-8")
    if committed:
        (tree / "base").mkdir()
        (tree / "base" / "old.txt").write_text("x\n", encoding="utf-8")
        _git(tree, "add", "base")
        _git(tree, "commit", "-q", "-m", "baseline file")
    return bank, tree


def test_another_unfinished_tracks_lint_error_does_not_refuse_the_commit(tmp_path):
    bank, tree = _with_running_track_c(tmp_path, "echo 'c/lint.txt:4: F401 unused'; exit 1")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr
    assert "not this commit" in r.stderr and "c/lint.txt:4" in r.stderr
    assert _statuses(bank)["A"] == "done"


def test_an_uncommitted_file_outside_every_track_does_not_refuse_the_commit(tmp_path):
    bank, tree = _with_running_track_c(tmp_path, "echo 'zz/loose.txt:2: E501'; exit 1")
    (tree / "zz" / "loose.txt").write_text("y\n", encoding="utf-8")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr
    assert "not this commit" in r.stderr


def test_a_selected_tracks_file_still_refuses_next_to_a_foreign_line(tmp_path):
    bank, tree = _with_running_track_c(tmp_path, "echo 'c/lint.txt:4: F401'; echo 'a/new.txt:1: F401'; exit 1")
    r = _commit_ids(bank, tree, "A,B")
    assert r.returncode == 1 and "a/new.txt:1" in r.stderr
    assert _statuses(bank) == {"A": "fixing", "B": "done", "C": "planned"}


def test_gate_output_naming_nothing_attributable_still_refuses(tmp_path):
    bank, tree = _with_running_track_c(tmp_path, "echo 'make: *** [lint] Error 2'; exit 2")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 1 and "names no file of the selected tracks" in r.stderr


def test_a_foreign_line_does_not_hide_a_baseline_breach(tmp_path):
    bank, tree = _with_running_track_c(
        tmp_path, "echo 'c/lint.txt:4: F401'; echo 'base/old.txt:9: E501'; exit 1", committed=True
    )
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 1 and "base/old.txt:9" in r.stderr
    assert _statuses(bank)["A"] == "done"


# ── B: --paths binds the judge's commit path list into the verdict digest ──────────────────────


def _judged(tmp_path: Path, extra_after: bool = False) -> tuple[Path, Path]:
    """Track A finished and judged GO with --paths a/x.txt,shared/util.txt (shared/** not yet in A's globs)."""
    bank, tree = _finished(tmp_path)
    (tree / "shared").mkdir()
    (tree / "shared" / "util.txt").write_text("u\n", encoding="utf-8")
    if extra_after:
        (tree / "shared" / "extra.txt").write_text("e\n", encoding="utf-8")
    assert _team_cmd(bank, "verdict", "--tracks", "A", "--begin").returncode == 0
    r = _team_cmd(bank, "verdict", "--tracks", "A", "--decision", "GO", "--paths", "a/x.txt, shared/util.txt")
    assert r.returncode == 0, r.stderr
    return bank, tree


def _widen(bank: Path) -> None:
    r = _team_cmd(bank, "track", "set", "A", "--add-files", "shared/**")
    assert r.returncode == 0, r.stderr


def test_verdict_stores_the_judged_paths(tmp_path):
    bank, _tree = _judged(tmp_path)
    assert _team(bank)["tracks"][0]["verdict"]["paths"] == ["a/x.txt", "shared/util.txt"]


def test_widening_with_exactly_the_judged_paths_keeps_the_verdict(tmp_path):
    bank, tree = _judged(tmp_path)
    _widen(bank)
    r = _commit(bank)
    assert r.returncode == 0, r.stderr
    assert "shared/util.txt" in subprocess.run(
        ["git", "-C", str(tree), "show", "--name-only", "--format=", "HEAD"], capture_output=True, text=True
    ).stdout


def test_widening_with_an_unjudged_file_invalidates_the_verdict(tmp_path):
    bank, _tree = _judged(tmp_path, extra_after=True)
    _widen(bank)
    r = _commit(bank)
    assert r.returncode == 1 and "diff changed after the judge" in r.stderr


def test_editing_a_judged_path_after_the_verdict_invalidates_it(tmp_path):
    for widened in (False, True):
        bank, tree = _judged(tmp_path / str(widened))
        if widened:
            _widen(bank)
        (tree / "shared" / "util.txt").write_text("changed\n", encoding="utf-8")
        r = _commit(bank)
        assert r.returncode == 1 and "diff changed after the judge" in r.stderr, widened


def test_verdict_without_paths_is_unchanged_and_bad_paths_are_refused(tmp_path):
    bank, _tree = _finished(tmp_path)
    _verdict(bank)
    assert _team(bank)["tracks"][0]["verdict"]["paths"] == []
    for bad in (("--begin", "--paths", "a/x.txt"), ("--decision", "GO", "--paths", "../etc/passwd"),
                ("--decision", "GO", "--paths", "/etc/passwd")):
        assert _team_cmd(bank, "verdict", "--tracks", "A", *bad).returncode == 2, bad
