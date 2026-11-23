"""MB Team pipeline guards (AGR-063): a stale workflow script refuses to run, and `team commit` needs a
judge verdict bound to the track's diff (`mb-team.sh verdict`), so a track cannot be committed outside
its pipeline."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
WORKFLOW = REPO_ROOT / "workflows" / "mb-team-track.js"
DEFAULT = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
sys.path.insert(0, str(SCRIPTS))

import mb_team_script_sha as sha_mod  # noqa: E402
import test_mb_team_workflow_script as wf  # noqa: E402
from test_mb_team_state import _bank, _cli, _team  # noqa: E402
from test_mb_team_workflow_args import _args, _with_tracks  # noqa: E402


def test_committed_script_sha_is_the_digest_of_the_committed_script():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert f"const SCRIPT_SHA = '{sha_mod.digest(text)}'" in text, (
        "run: python3 scripts/mb_team_script_sha.py --refresh"
    )


def test_digest_ignores_only_the_constant_value():
    base = "a\nconst SCRIPT_SHA = 'abc'\nb\n"
    assert sha_mod.digest(base) == sha_mod.digest(base.replace("'abc'", "'ffff'"))
    assert sha_mod.digest(base) != sha_mod.digest(base.replace("b\n", "c\n"))


def test_refresh_rewrites_a_stale_constant(tmp_path):
    js = tmp_path / "w.js"
    js.write_text("const SCRIPT_SHA = '00'\nreturn 1\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "mb_team_script_sha.py"), "--refresh", str(js)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    text = js.read_text(encoding="utf-8")
    assert f"const SCRIPT_SHA = '{sha_mod.digest(text)}'" in text


def test_workflow_args_emit_the_script_sha_of_the_skill_tree(tmp_path):
    bank = _with_tracks(tmp_path, None, {"A": "small"})
    assert _args(bank, "A")["script_sha"] == sha_mod.digest(WORKFLOW.read_text(encoding="utf-8"))


def test_stale_or_missing_script_sha_returns_stale_script_without_agents(monkeypatch):
    for bad in ("deadbeef", None):
        if bad is None:
            monkeypatch.delitem(wf._ARGS, "script_sha")
        else:
            monkeypatch.setitem(wf._ARGS, "script_sha", bad)
        out = wf._run(wf._track("A"), wf._track("B"))
        assert out["calls"] == []
        assert [r["id"] for r in out["res"]] == ["A", "B"]
        res = out["res"][0]
        assert (
            res["decision"] == "STALE_SCRIPT"
            and "relaunch the current workflow" in res["blocking"][0]
        )
        assert f"args.script_sha {bad or '<none>'} != script " in res["blocking"][0]


def test_judge_records_its_verdict_after_the_commit_check():
    judge = wf._prompt(wf._run(wf._track(rounds=0)), "judge")
    verdict = "mb-team.sh --mb /b --topic demo verdict --tracks A --decision"
    assert (
        judge.index("verdict --tracks A --begin")
        < judge.index("commit-check --tracks A")
        < judge.index(verdict)
        < judge.index("track set A --status done")
    )


# ── verdict bound to the diff ──────────────────────────────────────────────────────────────────


def _git(tree: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(tree), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        capture_output=True,
        check=True,
    )


def _finished(tmp_path: Path) -> tuple[Path, Path]:
    """Track A (a/** and the bank's tasks.md) finished through `track set` only, a/x.txt edited."""
    bank = _bank(tmp_path)
    tree = bank.parent
    (bank / "tasks.md").write_text("- [ ] a\n", encoding="utf-8")
    (tree / "a").mkdir()
    (tree / "a" / "old.txt").write_text("old\n", encoding="utf-8")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "base")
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
            "a/**,.memory-bank/tasks.md",
            "--size",
            "small",
        ).returncode
        == 0
    )
    for s in ("dispatched", "returned", "done"):
        assert _cli(bank, "track", "set", "A", "--status", s).returncode == 0
    (tree / "a" / "x.txt").write_text("x\n", encoding="utf-8")
    return bank, tree


def _team_cmd(bank: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPTS / "mb-team.sh"), "--mb", str(bank), "--topic", "demo", *args],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )


def _commit(bank: Path) -> subprocess.CompletedProcess:
    return _team_cmd(bank, "commit", "--tracks", "A", "-m", "feat: a", "--yes")


def _verdict(bank: Path, decision: str = "GO") -> None:
    for step in ("--begin",), ("--decision", decision):
        r = _team_cmd(bank, "verdict", "--tracks", "A", *step)
        assert r.returncode == 0, r.stderr


def test_verdict_stores_the_decision_and_the_track_digest(tmp_path):
    bank, _tree = _finished(tmp_path)
    _verdict(bank, "GO_WITH_BACKLOG")
    v = _team(bank)["tracks"][0]["verdict"]
    assert v["decision"] == "GO_WITH_BACKLOG" and len(v["digest"]) == 64 and v["at"]
    assert _team_cmd(bank, "verdict", "--tracks", "A", "--decision", "MAYBE").returncode == 2


def test_commit_refuses_a_track_finished_by_track_set_without_a_verdict(tmp_path):
    bank, tree = _finished(tmp_path)
    r = _commit(bank)
    assert r.returncode == 1 and "A: no judge verdict" in r.stderr
    assert "verdict" not in _team(bank)["tracks"][0]


def test_commit_refuses_a_no_go_verdict(tmp_path):
    bank, _tree = _finished(tmp_path)
    _verdict(bank, "NO_GO")
    r = _commit(bank)
    assert r.returncode == 1 and "A: judge verdict is NO_GO" in r.stderr


def test_commit_refuses_any_track_edit_after_the_verdict(tmp_path):
    for edit in ("change", "new", "delete"):
        bank, tree = _finished(tmp_path / edit)
        _verdict(bank)
        if edit == "change":
            (tree / "a" / "x.txt").write_text("y\n", encoding="utf-8")
        elif edit == "new":
            (tree / "a" / "y.txt").write_text("y\n", encoding="utf-8")
        else:
            (tree / "a" / "old.txt").unlink()
        r = _commit(bank)
        assert (
            r.returncode == 1
            and "diff changed after the judge: re-run the judge (start: judge)" in r.stderr
        ), edit


def test_commit_passes_when_only_the_bank_changed_after_the_verdict(tmp_path):
    bank, tree = _finished(tmp_path)
    _verdict(bank)
    (bank / "tasks.md").write_text("- [x] a\n", encoding="utf-8")
    r = _commit(bank)
    assert r.returncode == 0, r.stderr
    log = subprocess.run(
        ["git", "-C", str(tree), "log", "-1", "--name-only", "--format=%s"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "a/x.txt" in log and json.dumps(_team(bank)["commits"][0]["tracks"]) == '["A"]'


def test_go_needs_the_digest_taken_when_the_judge_started(tmp_path):
    bank, tree = _finished(tmp_path)
    go = ("verdict", "--tracks", "A", "--decision", "GO")
    r = _team_cmd(bank, *go)
    assert r.returncode == 1 and "A: no judge start" in r.stderr
    assert _team_cmd(bank, "verdict", "--tracks", "A", "--begin").returncode == 0
    (tree / "a" / "x.txt").write_text("saved while the judge reviewed\n", encoding="utf-8")
    r = _team_cmd(bank, *go)
    assert r.returncode == 1 and "A: diff changed during the judge" in r.stderr
    assert "verdict" not in _team(bank)["tracks"][0]
    _verdict(bank, "NO_GO")  # a refusal needs no matching start


def test_commit_refuses_a_mode_or_symlink_change_after_the_verdict(tmp_path):
    for edit in ("mode", "link"):
        bank, tree = _finished(tmp_path / edit)
        (tree / "a" / "same1").write_text("same\n", encoding="utf-8")
        (tree / "a" / "same2").write_text("same\n", encoding="utf-8")
        (tree / "a" / "ln").symlink_to("same1")
        _verdict(bank)
        if edit == "mode":
            (tree / "a" / "x.txt").chmod(0o755)
        else:
            (tree / "a" / "ln").unlink()
            (tree / "a" / "ln").symlink_to("same2")
        r = _commit(bank)
        assert r.returncode == 1 and "diff changed after the judge" in r.stderr, edit


def test_commit_refuses_an_unknown_recorded_decision(tmp_path):
    bank, _tree = _finished(tmp_path)
    _verdict(bank)
    path = next(bank.rglob("team.json"))
    team = json.loads(path.read_text(encoding="utf-8"))
    team["tracks"][0]["verdict"]["decision"] = "MAYBE"
    path.write_text(json.dumps(team), encoding="utf-8")
    r = _commit(bank)
    assert r.returncode == 1 and "A: judge verdict MAYBE is not GO or GO_WITH_BACKLOG" in r.stderr


def test_commit_refuses_a_track_file_saved_during_the_rules_gate(tmp_path):
    bank, tree = _finished(tmp_path)
    edit = "printf late > a/x.txt"  # runs in the tree
    (bank / "pipeline.yaml").write_text(
        DEFAULT.replace("\nteam:\n", f"\nteam:\n  rules_gate: {json.dumps(edit)}\n"), encoding="utf-8"
    )
    _verdict(bank)
    r = _commit(bank)
    assert r.returncode == 1 and "diff changed after the judge" in r.stderr
    assert _team(bank)["commits"] == []
