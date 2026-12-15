"""Rules gate before `team commit`: the project's lint-on-new-code command plus mb-rules-check.sh.

Thresholds that live only in prose are never enforced; the gate runs both checks on each selected track's
files, sends a failing track back to `fixing` and refuses the commit with nothing staged.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
DEFAULT = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
sys.path.insert(0, str(SCRIPTS))

from test_mb_team_state import _bank, _cli, _team  # noqa: E402


def _git(tree: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(tree), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _finished_track(tmp_path: Path, gate: str | None, body: str) -> tuple[Path, Path]:
    bank = _bank(tmp_path)
    tree = bank.parent
    if gate is not None:
        (bank / "pipeline.yaml").write_text(
            DEFAULT.replace("\nteam:\n", f"\nteam:\n  rules_gate: {json.dumps(gate)}\n"),
            encoding="utf-8",
        )
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "bank")
    assert _cli(bank, "init", "demo", "--no-goal", "--tree", str(tree)).returncode == 0
    assert (
        _cli(
            bank,
            "track",
            "add",
            "A",
            "--task",
            "t",
            "--dod",
            "d",
            "--files",
            "a/**",
            "--size",
            "small",
        ).returncode
        == 0
    )
    for s in ("dispatched", "returned", "done"):
        assert _cli(bank, "track", "set", "A", "--status", s).returncode == 0
    (tree / "a").mkdir()
    (tree / "a" / "mod.txt").write_text(body, encoding="utf-8")
    return bank, tree


def _commit(bank: Path, tree: Path) -> subprocess.CompletedProcess:
    return _commit_ids(bank, tree, "A")


def _go(bank: Path, ids: str) -> None:
    """The judge's GO verdict on the current diff: `team commit` refuses a track without one."""
    for step in (["--begin"], ["--decision", "GO"]):
        r = subprocess.run([sys.executable, str(SCRIPTS / "mb_team_verdict.py"), "verdict", "--tracks", ids,
                            *step, "--mb", str(bank)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_failing_rules_gate_returns_the_track_to_fixing_and_commits_nothing(tmp_path):
    bank, tree = _finished_track(
        tmp_path, "echo 'a/mod.txt:1: funlen: too long' >&2; exit 3", "x\n"
    )
    head = _git(tree, "rev-parse", "HEAD")
    r = _commit(bank, tree)
    assert r.returncode == 1
    assert "rules gate" in r.stderr and "funlen" in r.stderr
    assert _team(bank)["tracks"][0]["status"] == "fixing"
    assert _git(tree, "rev-parse", "HEAD") == head
    assert _git(tree, "diff", "--cached", "--name-only") == ""


def test_file_pushed_over_the_srp_threshold_does_not_refuse_the_commit(tmp_path):
    # Size is a split candidate (WARNING), not a blocker.
    bank, tree = _finished_track(tmp_path, None, "line\n" * 320)
    r = _commit(bank, tree)
    assert r.returncode == 0, r.stderr
    assert _team(bank)["tracks"][0]["status"] == "done"


def test_passing_gate_commits(tmp_path):
    bank, tree = _finished_track(tmp_path, "true", "small file\n")
    r = _commit(bank, tree)
    assert r.returncode == 0, r.stderr
    assert "a/mod.txt" in _git(tree, "show", "--name-only", "--format=", "HEAD")
    assert _team(bank)["tracks"][0]["status"] == "done"


def test_rules_gate_must_be_a_string(tmp_path):
    path = tmp_path / "pipeline.yaml"
    path.write_text(
        DEFAULT.replace("\nteam:\n", "\nteam:\n  rules_gate: [make, lint]\n"), encoding="utf-8"
    )
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "mb_team_config.py"), "show", "--pipeline", str(path)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and "team.rules_gate" in r.stderr
    path.write_text(
        DEFAULT.replace("\nteam:\n", "\nteam:\n  rules_gate: make lint-new\n"), encoding="utf-8"
    )
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "mb_team_config.py"), "show", "--pipeline", str(path)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["rules_gate"] == "make lint-new"


# ── review fixes (b728474): attribution, unreachable baseline, deleted files ──

def _two_tracks(tmp_path: Path, gate: str | None, setup=None) -> tuple[Path, Path]:
    bank = _bank(tmp_path)
    tree = bank.parent
    if gate is not None:
        (bank / "pipeline.yaml").write_text(
            DEFAULT.replace("\nteam:\n", f"\nteam:\n  rules_gate: {json.dumps(gate)}\n"), encoding="utf-8")
    if setup:
        setup(tree)
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "base")
    assert _cli(bank, "init", "demo", "--no-goal", "--tree", str(tree)).returncode == 0
    for tid in ("A", "B"):
        assert _cli(bank, "track", "add", tid, "--task", "t", "--dod", "d", "--files", f"{tid.lower()}/**",
                    "--size", "small").returncode == 0
        for s in ("dispatched", "returned", "done"):
            assert _cli(bank, "track", "set", tid, "--status", s).returncode == 0
    for d in ("a", "b"):
        (tree / d).mkdir(exist_ok=True)
        (tree / d / "new.txt").write_text("x\n", encoding="utf-8")
    return bank, tree


def _commit_ids(bank: Path, tree: Path, ids: str) -> subprocess.CompletedProcess:
    _go(bank, ids)
    return subprocess.run([sys.executable, str(SCRIPTS / "mb_team_ops.py"), "commit", "--tracks", ids, "-m", "x",
                           "--yes", "--mb", str(bank)], capture_output=True, text=True, cwd=tree)


def _statuses(bank: Path) -> dict:
    return {t["id"]: t["status"] for t in _team(bank)["tracks"]}


def test_gate_output_blames_only_the_tracks_whose_files_it_names(tmp_path):
    bank, tree = _two_tracks(tmp_path, "echo 'a/new.txt:1: too long'; exit 1")
    r = _commit_ids(bank, tree, "A,B")
    assert r.returncode == 1
    assert _statuses(bank) == {"A": "fixing", "B": "done"}


def test_gate_output_naming_no_selected_file_refuses_without_sending_tracks_back(tmp_path):
    bank, tree = _two_tracks(tmp_path, "echo 'zz/other.go:3: unused'; exit 1")
    r = _commit_ids(bank, tree, "A,B")
    assert r.returncode == 1 and "names no file of the selected tracks" in r.stderr
    assert _statuses(bank) == {"A": "done", "B": "done"}


def test_path_match_respects_boundaries(tmp_path):
    bank, tree = _two_tracks(tmp_path, "echo 'xa/new.txt:1: lint'; exit 1")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 1
    assert _statuses(bank)["A"] == "done"


def test_unreachable_baseline_does_not_fake_an_srp_breach(tmp_path):
    def big(tree: Path) -> None:
        (tree / "a").mkdir()
        (tree / "a" / "big.txt").write_text("line\n" * 400, encoding="utf-8")
    bank, tree = _two_tracks(tmp_path, None, big)
    team = _team(bank)
    team["baseline"] = "deadbeef" * 5
    (bank / "reports" / "demo" / "team.json").write_text(json.dumps(team), encoding="utf-8")
    (tree / "a" / "big.txt").write_text("line\n" * 401, encoding="utf-8")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr
    assert "baseline" in r.stderr  # a warning says the threshold check ran without --base


def test_a_deleted_owned_file_is_not_a_tdd_breach(tmp_path):
    def gone(tree: Path) -> None:
        (tree / "a" / "internal").mkdir(parents=True)
        (tree / "a" / "internal" / "gone.go").write_text("package x\n", encoding="utf-8")
    bank, tree = _two_tracks(tmp_path, None, gone)
    (tree / "a" / "internal" / "gone.go").unlink()
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr


def test_go_package_level_tests_do_not_block_the_commit(tmp_path):
    bank, tree = _two_tracks(tmp_path, None)
    pkg = tree / "a" / "internal" / "orders"
    pkg.mkdir(parents=True)
    (pkg / "routes.go").write_text("package orders\n\nfunc Routes() {}\n", encoding="utf-8")
    (pkg / "handler_test.go").write_text("package orders\n\nfunc TestRoutes(t *testing.T) {}\n", encoding="utf-8")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr
    assert "tdd/delta" in r.stderr  # reported for the verifier, not a send-back


def test_generated_files_are_not_checked_for_size(tmp_path):
    bank, tree = _two_tracks(tmp_path, None)
    (tree / "a" / "orders.pb.go").write_text("// Code generated by protoc-gen-go. DO NOT EDIT.\n" + "x\n" * 400,
                                             encoding="utf-8")
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr


def test_a_preview_without_yes_changes_nothing_even_when_the_gate_fails(tmp_path):
    bank, tree = _two_tracks(tmp_path, "echo 'a/new.txt:1: lint'; exit 1")
    _go(bank, "A")
    r = subprocess.run([sys.executable, str(SCRIPTS / "mb_team_ops.py"), "commit", "--tracks", "A", "-m", "x",
                        "--mb", str(bank)], capture_output=True, text=True, cwd=tree, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "nothing was staged" in r.stderr
    assert _statuses(bank)["A"] == "done"


def test_gate_output_with_absolute_paths_names_the_track(tmp_path):
    bank, tree = _two_tracks(tmp_path, None)
    (bank / "pipeline.yaml").write_text(DEFAULT.replace(
        "\nteam:\n", f"\nteam:\n  rules_gate: {json.dumps('echo ' + str(tree) + '/a/new.txt:3:1: E501; exit 1')}\n"),
        encoding="utf-8")
    r = _commit_ids(bank, tree, "A,B")
    assert r.returncode == 1
    assert _statuses(bank) == {"A": "fixing", "B": "done"}


def test_a_baseline_that_is_not_an_ancestor_is_not_used(tmp_path):
    def big(tree: Path) -> None:
        (tree / "a").mkdir()
        (tree / "a" / "big.txt").write_text("line\n" * 290, encoding="utf-8")
    bank, tree = _two_tracks(tmp_path, None, big)
    old = _team(bank)["baseline"]
    # rewrite history: the old baseline still exists but HEAD no longer descends from it
    _git(tree, "checkout", "-q", "--orphan", "rewritten")
    (tree / "a" / "big.txt").write_text("line\n" * 310, encoding="utf-8")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "upstream grew the file")
    (tree / "a" / "big.txt").write_text("line\n" * 311, encoding="utf-8")
    assert _git(tree, "cat-file", "-t", old).strip() == "commit"
    r = _commit_ids(bank, tree, "A")
    assert r.returncode == 0, r.stderr
    assert "not an ancestor" in r.stderr or "not a reachable" in r.stderr


@pytest.mark.parametrize("seed", ["0", "2"])
def test_realpath_gate_output_names_the_track_when_the_tree_is_a_symlink(tmp_path, seed):
    bank, tree = _two_tracks(tmp_path, "echo \"$(pwd -P)/a/new.txt:3:1: E501\"; exit 1")
    # The stored tree is a non-canonical alias that is a suffix of the real path (macOS: /var → /private/var),
    # the shape that made the order of prefix stripping matter.
    if not str(tree).startswith("/private/"):
        pytest.skip("needs a /private-prefixed realpath (macOS)")
    t = _team(bank)
    t["tree"] = str(tree)[len("/private"):]
    (bank / "reports" / "demo" / "team.json").write_text(json.dumps(t), encoding="utf-8")
    _go(bank, "A,B")
    r = subprocess.run([sys.executable, str(SCRIPTS / "mb_team_ops.py"), "commit", "--tracks", "A,B", "-m", "x",
                        "--yes", "--mb", str(bank)], capture_output=True, text=True, cwd=tree,
                       env={**os.environ, "PYTHONHASHSEED": seed})
    assert r.returncode == 1
    assert _statuses(bank) == {"A": "fixing", "B": "done"}, r.stderr


def _contract_track(tmp_path: Path, item: str, *, freeze: bool) -> tuple[Path, Path]:
    """A finished track A whose frozen (or unfrozen) contract has one spec item."""
    bank, tree = _finished_track(tmp_path, None, "small file\n")
    path = bank / "contracts" / "a-1.md"
    path.parent.mkdir()
    path.write_text(f"# Contract: a-1\n\n## spec\n- REQ-001 a done — `{item}` — exit: 0\n", encoding="utf-8")
    if freeze:
        r = subprocess.run([sys.executable, str(SCRIPTS / "mb_contract.py"), "freeze", str(path), "--tree", str(tree)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    team_path = bank / "reports" / "demo" / "team.json"
    team = json.loads(team_path.read_text(encoding="utf-8"))
    team["tracks"][0]["contract"] = "contracts/a-1.md"
    team_path.write_text(json.dumps(team), encoding="utf-8")
    return bank, tree


def test_failing_frozen_contract_item_returns_the_track_to_fixing_and_commits_nothing(tmp_path):
    bank, tree = _contract_track(tmp_path, "test -f a/never.txt", freeze=True)
    head = _git(tree, "rev-parse", "HEAD")
    r = _commit(bank, tree)
    assert r.returncode == 1
    assert "contract spec REQ-001" in r.stderr
    assert _team(bank)["tracks"][0]["status"] == "fixing"
    assert _git(tree, "rev-parse", "HEAD") == head
    assert _git(tree, "diff", "--cached", "--name-only") == ""


def test_unfrozen_contract_refuses_the_commit(tmp_path):
    bank, tree = _contract_track(tmp_path, "true", freeze=False)
    head = _git(tree, "rev-parse", "HEAD")
    r = _commit(bank, tree)
    assert r.returncode == 1
    assert "not frozen" in r.stderr
    assert _git(tree, "rev-parse", "HEAD") == head


def test_frozen_passing_contract_lets_the_commit_through(tmp_path):
    bank, tree = _contract_track(tmp_path, "test -f a/ok.txt", freeze=True)
    (tree / "a" / "ok.txt").write_text("ok\n", encoding="utf-8")
    r = _commit(bank, tree)
    assert r.returncode == 0, r.stderr
    assert "a/ok.txt" in _git(tree, "show", "--name-only", "--format=", "HEAD")
    assert _team(bank)["tracks"][0]["status"] == "done"
