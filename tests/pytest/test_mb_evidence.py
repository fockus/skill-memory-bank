"""mb-evidence.py — tool-recorded test and review evidence, the fast-track gate (Stage 7)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "mb-evidence.py"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, timeout=30
    ).stdout


def _ev(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, **(env or {})},
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A small project: calc.py + a passing test, one commit, a bank inside the repo."""
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / ".memory-bank").mkdir()
    (root / ".memory-bank" / "checklist.md").write_text("- ⬜ item\n")
    (root / ".gitignore").write_text("__pycache__/\n")
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (root / "tests" / "check_add.sh").write_text(
        "python3 -c 'import calc; assert calc.add(2, 2) == 4'\n"
    )
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    return root


def _counting(repo: Path, tmp_path: Path) -> tuple[list[str], Path]:
    """A test command that also counts its own runs in a file outside the repo."""
    log = tmp_path / "runs.log"
    return ["bash", "-c", f"echo run >> {log}; bash tests/check_add.sh"], log


def test_check_test_record_exists_only_after_the_tool_ran_the_command(
    repo: Path, tmp_path: Path
) -> None:
    cmd, log = _counting(repo, tmp_path)
    assert _ev(repo, "check", "test").returncode == 1
    run = _ev(repo, "test", "--", *cmd)
    assert run.returncode == 0, run.stderr
    assert log.read_text().count("run") == 1
    checked = _ev(repo, "check", "test")
    assert checked.returncode == 0
    assert json.loads(checked.stdout)["test"]["command"].endswith("bash tests/check_add.sh'")


def test_check_test_hand_edited_record_is_not_evidence(repo: Path, tmp_path: Path) -> None:
    store = Path(
        _git(repo, "rev-parse", "--path-format=absolute", "--git-path", "mb-evidence").strip()
    )
    _ev(repo, "test", "--", "false")
    record = next(store.glob("test-*.json"))
    data = json.loads(record.read_text())
    assert data["passed"] is False
    record.write_text(json.dumps({**data, "passed": True, "rc": 0}))
    assert _ev(repo, "check", "test").returncode == 1


def test_test_edited_tree_invalidates_unchanged_tree_reuses(repo: Path, tmp_path: Path) -> None:
    cmd, log = _counting(repo, tmp_path)
    assert _ev(repo, "test", "--", *cmd).returncode == 0
    reused = _ev(repo, "test", "--", *cmd)
    assert reused.returncode == 0 and "reused passing record" in reused.stderr
    (repo / ".memory-bank" / "checklist.md").write_text("- ✅ item\n")  # bank edits are not code
    assert _ev(repo, "check", "test").returncode == 0
    (repo / "calc.py").write_text("def add(a, b):\n    return b + a\n")
    assert _ev(repo, "check", "test").returncode == 1
    assert _ev(repo, "test", "--", *cmd).returncode == 0
    assert log.read_text().count("run") == 2
    (repo / "notes.txt").write_text("untracked\n")
    assert _ev(repo, "check", "test").returncode == 1


def test_test_against_base_reports_no_failing_test_when_it_passes_on_both(repo: Path) -> None:
    (repo / "calc.py").write_text("def add(a, b):\n    return b + a\n")
    status_before = _git(repo, "status", "--porcelain")
    run = _ev(repo, "test", "--against", "HEAD", "--", "bash", "tests/check_add.sh")
    assert run.returncode == 3
    assert "no failing test on base" in run.stderr
    assert _git(repo, "status", "--porcelain") == status_before
    assert _git(repo, "worktree", "list").count("\n") == 1


def test_test_against_base_records_the_red_when_a_new_test_fails_there(repo: Path) -> None:
    (repo / "calc.py").write_text(
        "def add(a, b):\n    return a + b\n\n\ndef neg(a):\n    return -a\n"
    )
    (repo / "tests" / "check_neg.sh").write_text(
        "python3 -c 'import calc; assert calc.neg(2) == -2'\n"
    )
    run = _ev(repo, "test", "--against", "HEAD", "--", "bash", "tests/check_neg.sh")
    assert run.returncode == 0, run.stderr
    against = json.loads(_ev(repo, "check", "test").stdout)["test"]["against"]
    assert against["rc"] != 0
    assert not (repo.parent / "tree").exists()


def _review(repo: Path, tmp_path: Path, issues: list[dict]) -> subprocess.CompletedProcess:
    prompt = _ev(repo, "review", "--prompt")
    assert prompt.returncode == 4, prompt.stderr
    assert Path(json.loads(prompt.stdout)["prompt"]).is_file()
    report = tmp_path / "reply.md"
    verdict = "CHANGES_REQUESTED" if issues else "APPROVED"
    report.write_text("Looked at it.\n" + json.dumps({"verdict": verdict, "issues": issues}))
    return _ev(repo, "review", "--report", str(report))


def test_fast_track_small_task_needs_one_test_record_and_one_review_record(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "calc.py").write_text(
        "def add(a, b):\n    return a + b\n\n\ndef neg(a):\n    return -a\n"
    )
    (repo / "tests" / "check_neg.sh").write_text(
        "python3 -c 'import calc; assert calc.neg(2) == -2'\n"
    )
    gate = _ev(repo, "check", "fast-track")
    assert gate.returncode == 1 and len(json.loads(gate.stdout)["missing"]) == 2
    assert (
        _ev(repo, "test", "--against", "HEAD", "--", "bash", "tests/check_neg.sh").returncode == 0
    )
    assert _ev(repo, "check", "fast-track").returncode == 1  # no review yet
    minor = {"severity": "minor", "file": "calc.py", "line": 5, "message": "docstring"}
    assert _review(repo, tmp_path, [minor]).returncode == 0
    gate = _ev(repo, "check", "fast-track")
    assert gate.returncode == 0, gate.stdout
    out = json.loads(gate.stdout)
    assert out["review"] == {
        "verdict": "pass",
        "round": 1,
        "reviewer": "mb-reviewer",
        "followups": 1,
    }
    store = Path(
        _git(repo, "rev-parse", "--path-format=absolute", "--git-path", "mb-evidence").strip()
    )
    assert len(list(store.glob("test-*.json"))) == 1
    assert len(list(store.glob("review-*.json"))) == 1


def test_fast_track_confirmed_major_blocks_unconfirmed_major_does_not(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    assert _ev(repo, "test", "--", "true").returncode == 0
    unconfirmed = {"severity": "major", "file": "calc.py", "line": 2, "message": "maybe wrong"}
    assert _review(repo, tmp_path, [unconfirmed]).returncode == 0
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b - 0\n")
    assert _ev(repo, "test", "--", "true").returncode == 0
    confirmed = {**unconfirmed, "evidence": "run: bash tests/check_add.sh -> AssertionError"}
    blocked = _review(repo, tmp_path, [confirmed])
    assert blocked.returncode == 1 and json.loads(blocked.stdout)["round"] == 2
    gate = _ev(repo, "check", "fast-track")
    assert gate.returncode == 1 and "last review blocks" in gate.stdout
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b + 0\n")
    third = _ev(repo, "review", "--prompt")
    assert third.returncode == 2 and "needs the owner" in third.stderr


def test_review_report_refused_when_tree_changed_after_prompt(repo: Path, tmp_path: Path) -> None:
    (repo / "calc.py").write_text("x = 1\n")
    assert _ev(repo, "review", "--prompt").returncode == 4
    (repo / "calc.py").write_text("x = 2\n")
    report = tmp_path / "r.json"
    report.write_text(json.dumps({"verdict": "APPROVED", "issues": []}))
    refused = _ev(repo, "review", "--report", str(report))
    assert refused.returncode == 2 and "tree changed" in refused.stderr


def test_review_runs_the_configured_external_reviewer_itself(repo: Path, tmp_path: Path) -> None:
    (repo / "calc.py").write_text("x = 1\n")
    reply = tmp_path / "external-reply.json"
    reply.write_text(json.dumps({"verdict": "APPROVED", "issues": []}))
    (repo / ".memory-bank" / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  external_review:\n    model: fake\n    max_rounds: 2\n"
        f"    command: cat {reply} > {{out}}\n"
    )
    done = _ev(repo, "--mb", str(repo / ".memory-bank"), "review")
    assert done.returncode == 0, done.stderr + done.stdout
    assert json.loads(done.stdout)["reviewer"] == "external:fake"
    assert _ev(repo, "check", "review").returncode == 0


@pytest.fixture
def bats_repo(tmp_path: Path) -> Path:
    """scripts/calc.sh with tests/test_calc.bats, scripts/other.sh with tests/test_other.bats."""
    import shutil

    if not shutil.which("bats"):
        pytest.skip("bats required")
    root = tmp_path / "bproj"
    (root / "scripts").mkdir(parents=True)
    (root / "tests").mkdir()
    for name in ("calc", "other"):
        (root / "scripts" / f"{name}.sh").write_text(f"echo {name}\n")
        (root / "tests" / f"test_{name}.bats").write_text(f'@test "{name}" {{ true; }}\n')
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    return root


def test_test_changed_since_records_affected_tests_keyed_by_resolved_ref(bats_repo: Path) -> None:
    (bats_repo / "scripts" / "calc.sh").write_text("echo calc2\n")
    sha = _git(bats_repo, "rev-parse", "HEAD").strip()
    first = _ev(bats_repo, "test", "--changed-since", "HEAD")
    assert first.returncode == 0, first.stderr
    assert '"selected":["tests/test_calc.bats"]' in first.stdout
    again = _ev(bats_repo, "test", "--changed-since", sha)
    assert "reused passing record" in again.stderr
    assert _ev(bats_repo, "check", "test").returncode == 0


def test_test_changed_since_failing_tests_are_not_a_passing_record(bats_repo: Path) -> None:
    (bats_repo / "tests" / "test_calc.bats").write_text('@test "calc" { false; }\n')
    run = _ev(bats_repo, "test", "--changed-since", "HEAD")
    assert '"tests_pass":false' in run.stdout
    assert _ev(bats_repo, "check", "test").returncode == 1
    assert "reused" not in _ev(bats_repo, "test", "--changed-since", "HEAD").stderr


def test_test_changed_since_over_half_the_suite_runs_nothing_without_allow_full(
    bats_repo: Path,
) -> None:
    for name in ("calc", "other"):
        (bats_repo / "scripts" / f"{name}.sh").write_text(f"echo {name}2\n")
    wide = _ev(bats_repo, "test", "--changed-since", "HEAD")
    assert '"selection":"none"' in wide.stdout
    assert "before a release" in wide.stdout and "--allow-full" in wide.stdout
    assert _ev(bats_repo, "check", "test").returncode == 1, "a refused run is not a pass"
    forced = _ev(bats_repo, "test", "--changed-since", "HEAD", "--allow-full")
    assert '"tests_pass":true,"tests_total":2' in forced.stdout
    assert _ev(bats_repo, "check", "test").returncode == 0


def test_test_changed_since_accepts_a_full_suite_record_of_the_same_tree(bats_repo: Path) -> None:
    (bats_repo / "scripts" / "calc.sh").write_text("echo calc2\n")
    assert _ev(bats_repo, "test", "--full").returncode == 0
    affected = _ev(bats_repo, "test", "--changed-since", "HEAD")
    assert "reused passing record" in affected.stderr
    assert "full-suite" in affected.stderr


def test_check_publish_needs_a_full_suite_record_of_the_pushed_commit(bats_repo: Path) -> None:
    assert _ev(bats_repo, "check", "publish").returncode == 1
    assert _ev(bats_repo, "test", "--changed-since", "HEAD").returncode == 0
    assert _ev(bats_repo, "check", "publish").returncode == 1, (
        "affected tests are not the full suite"
    )
    assert _ev(bats_repo, "test", "--full").returncode == 0
    head = _git(bats_repo, "rev-parse", "HEAD").strip()
    checked = _ev(bats_repo, "check", "publish", "--rev", head)
    assert checked.returncode == 0, checked.stderr
    # An uncommitted edit does not change what HEAD publishes; a new commit does.
    (bats_repo / "scripts" / "calc.sh").write_text("echo calc2\n")
    assert _ev(bats_repo, "check", "publish").returncode == 0
    _git(bats_repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "edit")
    refused = _ev(bats_repo, "check", "publish")
    assert refused.returncode == 1
    assert "test --full" in refused.stderr


@pytest.mark.parametrize("ci_file", [".github/workflows/ci.yaml", ".gitlab-ci.yml", "Jenkinsfile"])
def test_check_publish_block_without_ci_warns_once_when_ci_exists(
    bats_repo: Path, ci_file: str
) -> None:
    (bats_repo / ".memory-bank").mkdir()
    (bats_repo / ".memory-bank" / ".mb-config").write_text("publish_gate=block-without-ci\n")
    assert _ev(bats_repo, "check", "publish").returncode == 1, "no CI yet: blocked"
    (bats_repo / ci_file).parent.mkdir(parents=True, exist_ok=True)
    (bats_repo / ci_file).write_text("ci\n")
    _git(bats_repo, "add", "-A")
    _git(bats_repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "ci")
    checked = _ev(bats_repo, "check", "publish")
    assert checked.returncode == 0
    out = json.loads(checked.stdout)
    assert (out["ok"], out["ci"], out["mode"]) == (False, True, "block-without-ci")
    assert checked.stderr.count("\n") == 1 and "CI runs it" in checked.stderr
    assert _ev(bats_repo, "test", "--full").returncode == 0
    silent = _ev(bats_repo, "check", "publish")
    assert silent.returncode == 0 and silent.stderr == ""


def test_check_publish_unset_mode_asks_only_with_ask(bats_repo: Path) -> None:
    asked = _ev(bats_repo, "check", "publish", "--ask")
    assert asked.returncode == 1 and "Ask the user which mode it uses" in asked.stderr
    default = _ev(bats_repo, "check", "publish")
    assert default.returncode == 1
    assert "applying the default block" in default.stderr
    assert "Ask the user" not in default.stderr


def test_digest_survives_a_bank_file_staged_and_edited_again(repo: Path) -> None:
    clean = _ev(repo, "digest").stdout
    page = repo / ".memory-bank" / "session.md"
    page.write_text("one\n")
    _git(repo, "add", str(page))
    page.write_text("two\n")
    got = _ev(repo, "digest")
    assert got.returncode == 0, got.stderr
    assert got.stdout == clean
