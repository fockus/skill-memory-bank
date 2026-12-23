"""`/mb work` runs a plan to its end; `--step` / `work_pause` opt into a pause per stage."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from test_mb_work_workflow import (  # noqa: F401,F811 — repo is a fixture: a three-stage plan
    _args,
    _git,
    _labels,
    _play,
    _prompt,
    _tool,
    repo,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(tmp_path):
    (tmp_path / "bank").mkdir()
    return {**os.environ, "HOME": str(tmp_path / "home"), "CLAUDE_CONFIG_DIR": str(tmp_path / "home/.claude")}


def run(env, tmp_path, script, *args):
    return subprocess.run(["bash", str(ROOT / "scripts" / script), *args], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)


def pause(env, tmp_path, *flags):
    result = run(env, tmp_path, "mb-workflow.sh", "--mb", str(tmp_path / "bank"), "--json", *flags)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["pause"]


def rules_set(env, tmp_path, value, scope):
    return run(env, tmp_path, "mb-rules.sh", "set", "work_pause", value, f"--scope={scope}",
               f"--project={tmp_path}", f"--mb={tmp_path / 'bank'}")


def test_no_pause_by_default_and_step_opts_in(env, tmp_path):
    assert pause(env, tmp_path) == "off"
    assert pause(env, tmp_path, "--auto") == "off"
    assert pause(env, tmp_path, "--step") == "stage"


def test_profile_sets_default_project_over_user_and_flag_wins(env, tmp_path):
    assert rules_set(env, tmp_path, "stage", "user").returncode == 0
    assert pause(env, tmp_path) == "stage"
    assert pause(env, tmp_path, "--auto") == "off"
    assert rules_set(env, tmp_path, "off", "project").returncode == 0
    assert pause(env, tmp_path) == "off"
    assert pause(env, tmp_path, "--step") == "stage"


def test_invalid_value_is_refused_and_effective_value_is_shown(env, tmp_path):
    assert rules_set(env, tmp_path, "sometimes", "project").returncode == 2
    assert rules_set(env, tmp_path, "stage", "project").returncode == 0
    shown = run(env, tmp_path, "mb-profile.sh", "quality", f"--mb={tmp_path / 'bank'}")
    assert "work_pause = stage (project)" in shown.stdout, shown.stderr


def test_opencode_driver_passes_the_flag_to_the_resolver(env, tmp_path):
    result = subprocess.run(["python3", str(ROOT / "adapters/opencode_work.py"), str(tmp_path / "bank"),
                             ], input="--workflow full-cycle --step topic", env={**env, "PYTHONPATH": str(ROOT)},
                            capture_output=True, text=True, timeout=60)
    assert json.loads(result.stdout)["workflow"]["pause"] == "stage", result.stderr


def test_command_text_continues_without_asking():
    text = (ROOT / "commands/work.md").read_text(encoding="utf-8")
    assert "Continue to the next item without asking" in text
    assert "confirm before moving to the next item" not in text
    assert "hard stop (below) fired or `pause: stage`" in text and "whole-plan request" not in text


def test_claude_args_hold_one_item_in_step_mode(repo):  # noqa: F811
    step = _args(repo, "--size", "large", "--step")
    assert step["pause"] == "stage" and [[i["n"] for i in w] for w in step["lanes"][0]["waves"]] == [[1]]
    assert [[i["n"] for i in w] for w in _args(repo)["lanes"][0]["waves"]] == [[1, 2], [3]]


def _close(repo, args, *flags):  # noqa: F811 — begin and close the only item of a step run
    lane = args["lanes"][0]
    n, run_id = lane["waves"][0][0]["n"], lane["waves"][0][0]["run_id"]
    name = f"one/{'abc'[n - 1]}.txt"
    (repo / "one").mkdir(exist_ok=True)
    (repo / name).write_text("x\n", encoding="utf-8")
    begun = _tool(repo, "begin", "--mb", ".memory-bank", "--kind", lane["kind"], "--source", lane["source"],
                  "--item", str(n), "--run-id", run_id)
    closed = _tool(repo, "close", "--mb", ".memory-bank", "--item", str(n), "--run-id", run_id, "--files", name, *flags)
    assert (begun.returncode, closed.returncode) == (0, 0), begun.stderr + closed.stderr


def test_step_runs_check_the_plan_once_after_its_last_item(repo):  # noqa: F811
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    for left in (2, 1):
        args = _args(repo, "--size", "extra", "--step")
        assert args["remaining"] == left
        out = _play(args)
        (item,) = _labels(out)  # no verifier, reviewer, judge or settle
        assert "--unchecked" in _prompt(out, item)
        assert out["res"][0]["decision"] == "CLOSED" and len(out["res"][0]["closed"]) == 1
        _close(repo, args, "--unchecked")
        _git(repo, "add", "-A")  # the owner commits each stage
        _git(repo, "commit", "-qm", f"stage {left}")
    last = _args(repo, "--size", "extra", "--step", "--range", "3")
    assert last["remaining"] == 0 and last["baseline"] == head
    assert last["lanes"][0]["prior"] == {"items": [1, 2], "files": ["one/a.txt", "one/b.txt"]}
    labels = _labels(_play(last))
    assert {"item-3", "verify", "judge", "settle"} <= set(labels) and labels.count("verify") == 1
    assert _args(repo, "--size", "small", "--step")["remaining"] == 0
    assert _args(repo, "--size", "small")["remaining"] == 0


def test_claude_command_tells_the_main_route_when_to_check():
    text = (ROOT / "references/claude/work.md").read_text(encoding="utf-8")
    assert "`remaining` above 0: record the tests" in text and "close with `--unchecked`" in text
    assert "| `CLOSED` |" in text


def test_drive_and_team_never_inherit_the_saved_pause(env, repo, tmp_path):  # noqa: F811
    drive = (ROOT / "commands/drive.md").read_text(encoding="utf-8")
    command = next(x for x in drive.splitlines() if "mb_work_workflow.py" in x and " args " in x)
    flags = re.search(r"--size <tier>([^`]*)`", command).group(1).split()
    (repo / ".memory-bank" / "rules-profile.json").write_text('{"work_pause": "stage"}', encoding="utf-8")
    assert len(_args(repo, "--size", "large")["lanes"][0]["waves"]) == 1
    launched = _args(repo, "--size", "large", *flags)
    assert launched["pause"] == "off" and len(launched["lanes"][0]["waves"]) == 2
    team = (ROOT / "commands/team.md").read_text(encoding="utf-8")
    assert "loop for the track, always with `--auto`" in team


def test_step_and_auto_together_are_refused_in_either_order(env, tmp_path):
    for flags in (("--step", "--auto"), ("--auto", "--step")):
        result = run(env, tmp_path, "mb-workflow.sh", "--mb", str(tmp_path / "bank"), "--json", *flags)
        assert result.returncode == 2 and "exclude each other" in result.stderr


def test_step_needs_a_workflow_that_closes_items(env, tmp_path):
    flags = ("--mb", str(tmp_path / "bank"), "--json", "--stages", "implement")
    refused = run(env, tmp_path, "mb-workflow.sh", *flags, "--step")
    assert refused.returncode == 2 and "'done' step" in refused.stderr
    assert rules_set(env, tmp_path, "stage", "project").returncode == 0
    assert json.loads(run(env, tmp_path, "mb-workflow.sh", *flags).stdout)["pause"] == "off"  # saved: no endless item 1


def test_an_unchecked_item_is_not_lost_after_a_rebase_or_another_settle(repo):  # noqa: F811
    def sha(ref="HEAD"):
        return subprocess.run(["git", "rev-parse", ref], cwd=repo, capture_output=True, text=True).stdout.strip()

    base = sha()
    (repo / "x.txt").write_text("local\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "unpublished")
    _close(repo, _args(repo, "--size", "extra", "--step"), "--unchecked")
    _git(repo, "reset", "-q", "--soft", base)  # history rewritten: the recorded commit is no ancestor any more
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "rewritten")
    assert _args(repo, "--size", "extra", "--range", "3")["baseline"] == base

    other = _args(repo, "--size", "extra", "--range", "2")["lanes"][0]
    run_id = other["waves"][0][0]["run_id"]
    (repo / "one" / "b.txt").write_text("x\n", encoding="utf-8")
    begun = _tool(repo, "begin", "--mb", ".memory-bank", "--kind", other["kind"], "--source", other["source"],
                  "--item", "2", "--run-id", run_id)
    assert begun.returncode == 0, begun.stdout + begun.stderr
    settled = _tool(repo, "settle", "--mb", ".memory-bank", "--item", "2", "--run-id", run_id, "--files", "one/b.txt")
    assert "SETTLED GO" in settled.stdout, settled.stdout + settled.stderr
    assert _args(repo, "--size", "extra")["lanes"][0]["prior"]["items"] == [1]  # item 1 is still to be checked


def test_an_unchecked_item_that_was_reopened_is_not_a_prior_one(repo):  # noqa: F811
    ledger = repo / ".memory-bank" / ".work-state" / "unchecked.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    source = str((repo / ".memory-bank/plans/2026-12-18_feature_one.md").resolve())
    ledger.write_text(json.dumps({"source": source, "item": 1, "files": ["one/a.txt"]}) + "\n", encoding="utf-8")
    assert "prior" not in _args(repo, "--size", "extra", "--range", "3")["lanes"][0]
