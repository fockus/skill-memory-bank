"""Scorer, summary and safety rails of tools/skill_benchmark/run.py (performance-simplification Stage 2).

A task counts as solved only when every required check ran and passed; the paid
`run` refuses to start without an explicit `--yes`. No test here calls a model.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

RUN_PY = Path(__file__).resolve().parents[2] / "tools" / "skill_benchmark" / "run.py"


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("skill_benchmark_run", RUN_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check(name, exit_code, required=True):
    return {"name": name, "required": required, "exit": exit_code}


def test_task_is_solved_when_every_required_check_passes(bench):
    task = {"checks": [{"name": "unit"}, {"name": "regression"}]}
    results = [_check("unit", 0), _check("regression", 0)]

    assert bench.is_solved(task, results) is True


def test_task_is_not_solved_when_one_required_check_fails(bench):
    task = {"checks": [{"name": "unit"}, {"name": "regression"}]}

    assert bench.is_solved(task, [_check("unit", 0), _check("regression", 1)]) is False


def test_task_is_not_solved_when_a_required_check_did_not_run(bench):
    task = {"checks": [{"name": "unit"}, {"name": "regression"}]}

    assert bench.is_solved(task, [_check("unit", 0)]) is False


def test_task_without_required_checks_is_never_solved(bench):
    task = {"checks": [{"name": "lint", "required": False}]}

    assert bench.is_solved(task, [_check("lint", 0, required=False)]) is False


def test_failing_optional_check_does_not_block_a_solve(bench):
    task = {"checks": [{"name": "unit"}, {"name": "lint", "required": False}]}

    assert bench.is_solved(task, [_check("unit", 0), _check("lint", 1, required=False)]) is True


def test_summary_reports_solve_rate_median_cost_time_and_draw_spread(bench):
    rows = [
        {"task": "a", "arm": "none", "draw": 1, "solved": True, "cost_usd": 1.0, "wall_sec": 100},
        {"task": "b", "arm": "none", "draw": 1, "solved": False, "cost_usd": 3.0, "wall_sec": 300},
        {"task": "a", "arm": "none", "draw": 2, "solved": True, "cost_usd": 2.0, "wall_sec": 200},
        {"task": "b", "arm": "none", "draw": 2, "solved": True, "cost_usd": 4.0, "wall_sec": 400},
    ]

    (arm,) = bench.summarize(rows)

    assert arm == {
        "arm": "none",
        "tasks": 2,
        "runs": 4,
        "solve_rate": 0.75,
        "median_cost_usd": 2.5,
        "median_wall_sec": 250.0,
        "solve_rate_by_draw": [0.5, 1.0],
        "draw_spread": 0.5,
    }


def test_estimate_multiplies_tasks_draws_and_per_arm_cost(bench):
    est = bench.estimate(
        tasks=3,
        draws=1,
        arms=["none", "baseline", "head"],
        cost={"none": 0.75, "skill": 2.19},
        seconds={"none": 417, "skill": 887},
    )

    assert est["runs"] == 9
    assert est["cost_usd"] == pytest.approx(15.39)
    assert est["sequential_hours"] == pytest.approx(3 * (417 + 887 + 887) / 3600)


def test_arm_environment_keeps_only_allowlisted_keys(bench, tmp_path):
    host = {"PATH": "/bin", "HOME": "/Users/me", "ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "o",
            "AWS_SECRET": "s", "SSH_AUTH_SOCK": "x"}  # fmt: skip
    arm = tmp_path / "arm"

    claude = bench.arm_env(arm, base=host)
    pi = bench.arm_env(arm, base=host, backend="pi")

    assert claude == {"PATH": "/bin", "HOME": str(arm), "CLAUDE_CONFIG_DIR": str(arm / ".claude"),
                      "ANTHROPIC_API_KEY": "k"}  # fmt: skip
    assert "ANTHROPIC_API_KEY" not in bench.arm_env(arm, base=host, credential=False)
    assert pi == {"PATH": "/bin", "HOME": str(arm), "PI_CODING_AGENT_DIR": str(arm / ".pi" / "agent"),
                  "PI_OFFLINE": "1"}  # fmt: skip
    with_peers = bench.arm_env(arm, base={**host, "NODE_PATH": "/n"}, backend="pi")
    assert with_peers["NODE_PATH"] == "/n" and "OPENAI_API_KEY" not in with_peers


def test_agent_command_uses_a_tool_allowlist_and_never_bypasses_permissions(bench):
    cmd = bench.claude_command("fix it", "m", 10.0, ["pytest", "go test"])

    assert "--dangerously-skip-permissions" not in cmd
    assert cmd[cmd.index("--allowedTools") + 1] == "Read,Edit,Write,Glob,Grep,Bash(pytest:*),Bash(go test:*)"


def _run_args(tmp_path, *extra):
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"tasks": [{"id": "t", "repo": "r", "base_commit": "c", "statement": "s.md",
                                            "checks": [{"name": "unit", "cmd": "pytest"}, {"name": "grader"}]}]}))
    return ["run", "--tasks", str(tasks), "--arm", "none", "--out", str(tmp_path / "r.jsonl"),
            "--model", "m", "--work-root", str(tmp_path / "w"), *extra]


def test_run_without_sandbox_declaration_exits_non_zero(bench, tmp_path, capsys):
    code = bench.main(_run_args(tmp_path, "--yes"))

    assert code == 2
    assert "--sandbox" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()
    assert not (tmp_path / "w").exists()


def test_run_in_a_sandbox_still_needs_yes_for_paid_calls(bench, tmp_path, capsys):
    code = bench.main(_run_args(tmp_path, "--sandbox", "container"))

    assert code == 2
    assert "--yes" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()


def test_dry_run_prints_commands_without_running_anything(bench, tmp_path, capsys):
    code = bench.main(_run_args(tmp_path, "--dry-run"))

    out = capsys.readouterr().out
    assert code == 0
    assert "--allowedTools" in out and "--dangerously-skip-permissions" not in out
    assert not (tmp_path / "w").exists() and not (tmp_path / "r.jsonl").exists()


def _git(*args, cwd):
    import subprocess

    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def test_checkout_seeds_a_one_commit_history_without_later_commits(bench, tmp_path):
    origin = tmp_path / "origin"
    origin.mkdir()
    _git("init", "-q", "-b", "main", cwd=origin)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "base", cwd=origin)
    base = _git("rev-parse", "HEAD", cwd=origin).strip()
    (origin / "answer.txt").write_text("the fix\n")
    _git("add", "-A", cwd=origin)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "future fix", cwd=origin)
    future = _git("rev-parse", "HEAD", cwd=origin).strip()
    work = tmp_path / "work"

    seed = bench._checkout({"repo": str(origin), "base_commit": base}, tmp_path, work, {"PATH": os.environ["PATH"]})

    assert _git("rev-list", "--all", cwd=work).split() == [seed]
    assert not (work / "answer.txt").exists()
    import subprocess

    missing = subprocess.run(["git", "cat-file", "-e", future], cwd=work, capture_output=True)
    assert missing.returncode != 0
    assert _git("remote", cwd=work).strip() == ""


def test_check_without_a_command_is_left_to_an_external_grader(bench, tmp_path):
    task = {"id": "t", "checks": [{"name": "grader"}]}

    (result,) = bench._run_checks(task, tmp_path, tmp_path / "p.patch", {"PATH": os.environ["PATH"]})

    assert result == {"name": "grader", "required": True, "exit": None, "external": True}
    assert bench.is_solved(task, [result]) is False


GRADE_PY = RUN_PY.parent / "pilot" / "grade.py"


@pytest.fixture(scope="module")
def grader():
    spec = importlib.util.spec_from_file_location("skill_benchmark_grade", GRADE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_grader_container_has_no_network_no_socket_and_read_only_inputs(grader, tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test.patch").write_text("--- a/spec/x_spec.lua\n+++ b/spec/x_spec.lua\n")
    task = {"base_commit": "abc", "grader": {"image": "img@sha256:1", "workdir": "/repo"}}

    cmd = grader.docker_command(task, tests, tmp_path / "c.patch", tmp_path / "logs")

    joined = " ".join(cmd)
    assert "--network=none" in cmd and "--cap-drop=ALL" in cmd
    assert "docker.sock" not in joined
    assert f"type=bind,src={tests},dst=/tests,readonly" in cmd
    assert f"type=bind,src={tmp_path / 'c.patch'},dst=/candidate.patch,readonly" in cmd
    assert "--exclude=spec/x_spec.lua" in cmd and cmd[-1] == "--include=*"


def test_graded_row_is_solved_only_on_reward_one(grader):
    row = {"task": "t", "arm": "none", "draw": 1, "solved": False, "checks": []}

    assert grader.graded_row(row, "1")["solved"] is True
    failed = grader.graded_row(row, "0")
    assert failed["solved"] is False and failed["grader_error"] is False
    assert failed["checks"] == [{"name": "longtail-verifier", "required": True, "exit": 1}]
    crashed = grader.graded_row(row, "error")
    assert crashed["solved"] is False and crashed["grader_error"] is True


def test_pilot_tasks_reference_existing_statements_and_an_external_grader():
    pilot = RUN_PY.parent / "pilot"
    tasks = json.loads((pilot / "tasks.json").read_text())["tasks"]

    assert len(tasks) == 3 and len({t["language"] for t in tasks}) == 3
    for task in tasks:
        statement = (pilot / task["statement"]).read_bytes()
        assert hashlib.sha256(statement).hexdigest() == task["grader"]["instruction_sha256"]
        assert task["checks"] == [{"name": "longtail-verifier", "required": True}]
        assert "@sha256:" in task["grader"]["image"]


def _agent_out(tmp_path):
    out = tmp_path / "pilot-out"
    work = out / "agent" / "work" / "none"
    work.mkdir(parents=True, exist_ok=True)
    (work / "t-d1.patch").write_text("diff --git a/x b/x\n")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"tasks": [{"id": "t"}]}))
    return out, tasks


def _grade_rows(grader, monkeypatch, tmp_path, rows):
    out, tasks = _agent_out(tmp_path)
    (out / "agent" / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    graded_calls = []
    monkeypatch.setattr(grader, "grade", lambda task, patch, target, cache: graded_calls.append(patch) or "1")
    code = grader.main(["results", "--tasks", str(tasks), "--out", str(out)])
    lines = (out / "results.graded.jsonl").read_text().splitlines()
    return code, graded_calls, [json.loads(x) for x in lines]


def _row(**kw):
    return {"task": "t", "arm": "none", "draw": 1, "patch": "/out/work/none/t-d1.patch", **kw}


def test_valid_row_maps_its_patch_inside_the_agent_work_dir(grader, monkeypatch, tmp_path):
    code, calls, (row,) = _grade_rows(grader, monkeypatch, tmp_path, [_row()])

    assert code == 0 and row["solved"] is True
    assert calls == [(tmp_path / "pilot-out" / "agent" / "work" / "none" / "t-d1.patch").resolve()]


@pytest.mark.parametrize("bad", [
    {"patch": "/out/work/../../../secret.txt"},
    {"arm": "../../escape"},
    {"task": "t/../../escape"},
    {"draw": "1; rm -rf /"},
    {"patch": "/etc/passwd"},
])
def test_untrusted_rows_are_refused_and_graded_unsolved(grader, monkeypatch, tmp_path, bad):
    (tmp_path / "secret.txt").write_text("host secret\n")
    outside = lambda: sorted(p for p in tmp_path.rglob("*") if "pilot-out" not in p.parts and p.name != "tasks.json")  # noqa: E731
    before = outside()

    code, calls, (row,) = _grade_rows(grader, monkeypatch, tmp_path, [_row(**bad)])

    assert code == 1 and calls == []
    assert row["solved"] is False and row["refused"]
    assert outside() == before  # nothing written outside the output directory


def test_patch_symlink_to_a_file_outside_is_refused(grader, monkeypatch, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("host file\n")
    out, _ = _agent_out(tmp_path)
    link = out / "agent" / "work" / "none" / "link-d1.patch"
    link.symlink_to(outside)

    code, calls, (row,) = _grade_rows(grader, monkeypatch, tmp_path,
                                      [_row(patch="/out/work/none/link-d1.patch")])  # fmt: skip

    assert code == 1 and calls == [] and "symlink" in row["refused"]


def test_read_nofollow_refuses_a_symlink(grader, tmp_path):
    (tmp_path / "real").write_text("x")
    (tmp_path / "link").symlink_to(tmp_path / "real")

    with pytest.raises(OSError):
        grader.read_nofollow(tmp_path / "link")


def test_summary_tolerates_refused_rows_without_cost_or_time(bench, capsys, tmp_path):
    rows = [
        {"task": "a", "arm": "none", "draw": 1, "solved": True, "cost_usd": 1.0, "wall_sec": 60},
        {"task": "x", "arm": "refused", "draw": 0, "solved": False, "cost_usd": None, "wall_sec": None},
    ]
    results = tmp_path / "r.jsonl"
    results.write_text("".join(json.dumps(r) + "\n" for r in rows))

    assert bench.main(["score", str(results)]) == 0
    assert "refused" in capsys.readouterr().out


def test_pi_command_has_a_shell_and_a_bare_none_arm(bench, tmp_path):
    none = bench.pi_command("none", tmp_path, "openai", "gpt-6.2-sol", "high", tmp_path / "s")
    skill = bench.pi_command("baseline", tmp_path, "openai", "gpt-6.2-sol", "high", tmp_path / "s")

    tools = lambda cmd: cmd[cmd.index("--tools") + 1].split(",")  # noqa: E731
    assert tools(none) == ["read", "bash", "edit", "write", "grep", "find", "ls"]
    assert "bash" in tools(skill) and "Agent" not in tools(skill) and "code_context" in tools(skill)
    assert "code_context" not in tools(none)
    assert {"--no-extensions", "--no-skills", "--no-prompt-templates"} <= set(none)
    assert "--no-extensions" not in skill
    assert none[:4] == ["pi", "--mode", "json", "-p"]
    assert none[none.index("--agent-dir") + 1] == str(tmp_path / ".pi" / "agent")


def test_pi_report_sums_usage_from_message_end_events(bench):
    events = [
        {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "x"}],
         "usage": {"input": 10, "output": 5, "cacheRead": 100, "cacheWrite": 0, "cost": {"total": 0.25}}}},
        {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "done"}],
         "usage": {"input": 1, "output": 2, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.05}}}},
    ]  # fmt: skip

    report = bench.parse_report("pi", "\n".join(json.dumps(e) for e in events))

    assert report == {"cost_usd": 0.3, "tokens": 118, "turns": 2, "is_error": False}
    assert bench.parse_report("pi", "not json")["is_error"] is True


def test_pi_run_refuses_without_a_model_proxy(bench, tmp_path, capsys):
    code = bench.main(_run_args(tmp_path, "--backend", "pi", "--sandbox", "container", "--yes"))

    assert code == 2
    assert "--model-proxy" in capsys.readouterr().err
    assert not (tmp_path / "w").exists()


def test_pi_dry_run_prints_pi_commands_with_prompt_on_stdin(bench, tmp_path, capsys):
    code = bench.main(_run_args(tmp_path, "--backend", "pi", "--dry-run"))

    out = capsys.readouterr().out
    assert code == 0
    assert "pi --mode json -p" in out and "< s.md" in out and "bash" in out.split("--tools")[1].split()[0]
