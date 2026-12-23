"""Scorer, summary and safety rails of tools/skill_benchmark/run.py (performance-simplification Stage 2).

A task counts as solved only when every required check ran and passed; the paid
`run` refuses to start without an explicit `--yes`. No test here calls a model.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import threading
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


@pytest.fixture(scope="module")
def roster():
    return json.loads((RUN_PY.parent / "tasks.json").read_text())


def test_every_ported_task_carries_a_pinned_statement_an_image_and_one_required_check(roster):
    """A task the agent can be given and the grader can score: statement, image, check."""
    tasks = roster["tasks"]

    assert len(tasks) == 30 and len({t["id"] for t in tasks}) == 30
    assert "superpowers-benchmark@" in roster["source"]
    for task in tasks:
        statement = (RUN_PY.parent / task["statement"]).read_bytes()
        assert hashlib.sha256(statement).hexdigest() == task["grader"]["instruction_sha256"]
        assert task["checks"] == [{"name": "longtail-verifier", "required": True}]
        assert task["grader"]["suite"] == "longtail-swe"
        assert "@sha256:" in task["grader"]["image"] and task["grader"]["workdir"].startswith("/")
        assert task["repo"].startswith("https://github.com/") and len(task["base_commit"]) == 40


def test_the_pilot_subset_is_three_languages_of_the_ported_roster(roster):
    subset = _pilot_subset()
    tasks = [t for t in roster["tasks"] if t["id"] in subset]

    assert len(tasks) == 3 == len(subset) and len({t["language"] for t in tasks}) == 3


def _pilot_subset() -> set[str]:
    line = next(
        text for text in (RUN_PY.parent / "pilot" / "pilot.sh").read_text().splitlines()
        if text.startswith("PILOT_SUBSET=")
    )  # fmt: skip
    return set(line.split("=", 1)[1].strip('"').split(","))


@pytest.mark.parametrize(("only", "shard", "expected"), [
    (None, None, ["a", "b", "c", "d", "e"]),
    ("c,a", None, ["a", "c"]),
    (None, "1/2", ["a", "c", "e"]),
    (None, "2/2", ["b", "d"]),
    ("a,b,c", "2/2", ["b"]),
])  # fmt: skip
def test_only_and_shard_pick_the_subset_a_run_owns(bench, only, shard, expected):
    tasks = [{"id": name} for name in "abcde"]

    assert [t["id"] for t in bench.select_tasks(tasks, only, shard)] == expected


def test_shards_cover_every_task_exactly_once(bench):
    tasks = [{"id": str(n)} for n in range(30)]

    covered = [t["id"] for n in range(1, 5) for t in bench.select_tasks(tasks, None, f"{n}/4")]

    assert sorted(covered, key=int) == [t["id"] for t in tasks]


@pytest.mark.parametrize("bad", ["0/4", "5/4", "1/0", "x/4", "1", ""])
def test_a_malformed_shard_stops_the_run(bench, bad):
    with pytest.raises(SystemExit):
        bench.select_tasks([{"id": "a"}], None, bad or "nope")


def test_only_with_an_unknown_task_stops_the_run(bench):
    with pytest.raises(SystemExit, match="ghost"):
        bench.select_tasks([{"id": "a"}], "a,ghost", None)


def _ids(grader, tmp_path, tasks, *extra):
    """The admitted ids as the runner reads them back: `grade.py ids`, from the record."""
    (tmp_path / "t.json").write_text(json.dumps({"tasks": [{"id": name} for name in tasks]}))
    return grader.main(["ids", "--tasks", str(tmp_path / "t.json"), "--out", str(tmp_path), *extra])


def test_concurrent_workers_lose_no_verdict_and_leave_the_pair_agreeing(grader, monkeypatch, tmp_path):
    """Every worker's verdict lands, and the count the run prints is the list it wrote."""
    tasks = {
        f"t{n}": {"id": f"t{n}", "language": "Lua", "base_commit": "b", "repo": "https://example/r",
                  "grader": {"suite": "longtail-swe", "image": f"img{n}@sha256:1", "workdir": "/r",
                             "harbor_task_revision": 1}}
        for n in range(24)
    }  # fmt: skip
    monkeypatch.setattr(grader, "fetch_fixtures", lambda task, cache, files=None: tmp_path / "fx")
    monkeypatch.setattr(grader, "source_available", lambda task, timeout=60: "")
    # every third task fails its reference control, so both lists are non-trivial
    monkeypatch.setattr(grader, "grade", lambda task, patch, out, cache, runner=None, swift=(): (
        "1" if patch.name == "gold.patch" and int(task["id"][1:]) % 3 else "0"
    ))  # fmt: skip
    record = tmp_path / "controls" / "admit.json"

    code = grader._controls("admit", {"portable_python": {}}, tasks, tmp_path,
                            tmp_path / "fixtures", 8, True)  # fmt: skip

    verdicts = json.loads(record.read_text())
    assert len(verdicts) == 24  # nothing lost between eight workers
    assert grader.admitted_ids(verdicts) == [n for n, v in verdicts.items() if v["admitted"]]
    assert len(grader.admitted_ids(verdicts)) == 16 and code == 1


def test_a_reader_during_the_sweep_never_sees_a_half_written_record(grader, tmp_path):
    """The record is replaced in one step, so every read parses and holds a whole snapshot."""
    record = tmp_path / "controls" / "admit.json"
    results, seen, stop = {}, [], threading.Event()

    def reader():
        while not stop.is_set():
            if record.is_file():
                seen.append(json.loads(record.read_text()))  # a torn write would raise here

    watcher = threading.Thread(target=reader, daemon=True)
    watcher.start()
    for n in range(60):
        results[f"t{n}"] = {"empty": "0", "reference": "1", "admitted": n % 2 == 0}
        grader.write_record(record, dict(results))
    stop.set()
    watcher.join(timeout=5)

    assert seen, "the reader never managed to read the record"
    assert all(len(snapshot) == sum(1 for _ in snapshot) for snapshot in seen)
    assert len(seen[-1]) <= 60 and json.loads(record.read_text()) == results


def test_the_admitted_ids_are_read_back_out_of_the_record(grader, capsys, tmp_path):
    """One stored answer: `ids` derives the list, so no second file can disagree with it."""
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({
        "good": {"empty": "0", "reference": "1", "admitted": True},
        "bad": {"empty": "0", "reference": "0", "admitted": False},
        "other": {"empty": "0", "reference": "1", "admitted": True},
    }))

    assert _ids(grader, tmp_path, ["good", "bad", "other"]) == 0
    assert capsys.readouterr().out.strip() == "good,other"


def test_the_admitted_ids_are_the_whole_record_whatever_tasks_the_run_selects(grader, capsys, tmp_path):
    """The paid run is started from this list: a narrowed one would silently shrink the run."""
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({
        name: {"empty": "0", "reference": "1", "admitted": True} for name in ("a", "b", "c")
    }))

    with pytest.raises(SystemExit, match="--only does not apply"):
        _ids(grader, tmp_path, ["a", "b", "c"], "--only", "a")

    assert _ids(grader, tmp_path, ["a", "b", "c"]) == 0
    assert capsys.readouterr().out.strip() == "a,b,c"


def test_an_admitted_id_the_task_file_does_not_hold_stops_the_run(grader, tmp_path):
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"ghost": {"empty": "0", "reference": "1", "admitted": True}}))

    with pytest.raises(SystemExit, match="ghost"):
        _ids(grader, tmp_path, ["a"])


def test_the_admitted_ids_of_a_sweep_that_never_ran_are_empty(grader, capsys, tmp_path):
    assert _ids(grader, tmp_path, ["a"]) == 0
    assert capsys.readouterr().out.strip() == ""


def _record_with(tmp_path, **verdicts):
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({
        name: {"empty": "0", "reference": "1", "admitted": True,
               **({"backend": backend} if backend else {})}
        for name, backend in verdicts.items()
    }))  # fmt: skip
    return record


def test_a_verdict_records_the_backend_that_measured_it(grader, monkeypatch, tmp_path):
    """Rosetta and QEMU disagree on real tasks, so a verdict says which one scored it."""
    _, verdict, _, _ = _admit(grader, monkeypatch, tmp_path, ["0", "1"], backend="rosetta")

    assert verdict == {"empty": "0", "reference": "1", "admitted": True, "backend": "rosetta"}


def test_a_run_refuses_to_add_its_verdicts_to_another_backends_record(grader, tmp_path):
    """Two backends in one record would read as one set: the sweep stops instead of merging."""
    record = _record_with(tmp_path, qemu_task="qemu")

    with pytest.raises(SystemExit, match="qemu"):
        grader.carried_over(record, True, "rosetta")

    assert json.loads(record.read_text())["qemu_task"]["backend"] == "qemu"  # untouched


def test_a_labelled_run_refuses_an_unlabelled_record_and_the_reverse(grader, tmp_path):
    unlabelled = _record_with(tmp_path, old_task="")

    with pytest.raises(SystemExit, match="unlabelled"):
        grader.carried_over(unlabelled, True, "rosetta")

    labelled = _record_with(tmp_path, new_task="rosetta")
    with pytest.raises(SystemExit, match="rosetta"):
        grader.carried_over(labelled, True, "")


def test_assume_backend_adopts_a_record_written_before_the_label_existed(grader, tmp_path):
    record = _record_with(tmp_path, old_task="")

    carried = grader.carried_over(record, True, "qemu", assume="qemu")

    assert carried["old_task"]["backend"] == "qemu"
    with pytest.raises(SystemExit, match="qemu"):  # and it still cannot be adopted as rosetta
        grader.carried_over(record, True, "rosetta", assume="qemu")


def test_one_backend_carries_over_as_before(grader, tmp_path):
    record = _record_with(tmp_path, a="rosetta", b="rosetta")

    assert sorted(grader.carried_over(record, True, "rosetta")) == ["a", "b"]
    assert grader.carried_over(record, False, "rosetta") == {}  # no --resume: nothing carried


def test_a_fresh_sweep_will_not_overwrite_another_backends_record(grader, tmp_path):
    """Without --resume the record is replaced wholesale, which would destroy it just as quietly."""
    record = _record_with(tmp_path, measured_on_qemu="qemu")

    with pytest.raises(SystemExit, match="qemu"):
        grader.carried_over(record, False, "rosetta")

    assert json.loads(record.read_text())["measured_on_qemu"]["backend"] == "qemu"


def test_a_record_that_does_not_parse_stops_a_resume_instead_of_dropping_it(grader, tmp_path):
    """Proven verdicts are never discarded quietly, and never reported as a traceback."""
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text("{ not json")

    with pytest.raises(SystemExit, match="does not parse"):
        grader.carried_over(record, True, "rosetta")

    assert grader.carried_over(record, False, "rosetta") == {}  # no --resume: it is replaced


def test_a_mixed_record_is_refused_whatever_this_run_measures(grader, tmp_path):
    record = _record_with(tmp_path, a="rosetta", b="qemu")

    for backend in ("rosetta", "qemu", ""):
        with pytest.raises(SystemExit):
            grader.carried_over(record, True, backend)


def test_two_graders_cannot_share_one_output_dir(grader, tmp_path):
    """Two graders on one dir overwrite each other's evidence and can record a wrong verdict."""
    first = grader.hold_output(tmp_path / "out")

    with pytest.raises(SystemExit, match="another grader"):
        grader.hold_output(tmp_path / "out")

    first.close()  # the lock dies with the handle, so the next run may take it
    assert grader.hold_output(tmp_path / "out")


def test_the_output_lock_names_the_process_that_holds_it(grader, tmp_path):
    grader.hold_output(tmp_path / "out")

    assert (tmp_path / "out" / ".grade.lock").read_text().strip() == str(os.getpid())


@pytest.mark.parametrize(("mode", "keep"), [("admit", False), ("empty", True), ("reference", True)])
def test_only_the_two_control_sweep_drops_the_images_it_pulled(grader, monkeypatch, tmp_path, mode, keep):
    seen = {}
    monkeypatch.setattr(grader, "_controls",
                        lambda mode, doc, tasks, out, cache, jobs, keep, *rest:
                        seen.setdefault("keep", keep) or 0)  # fmt: skip
    (tmp_path / "t.json").write_text(json.dumps({"tasks": []}))

    grader.main([mode, "--tasks", str(tmp_path / "t.json"), "--out", str(tmp_path)])

    assert seen["keep"] is keep


def test_the_grader_and_the_runner_agree_on_what_only_selects(grader, bench):
    """The grader stays standalone on the grading host, so it carries its own --only: same answer."""
    tasks = [{"id": name} for name in "abcde"]

    assert grader.select(tasks, "c,a") == bench.select_tasks(tasks, "c,a", None)
    assert grader.select(tasks, None) == tasks
    with pytest.raises(SystemExit, match="ghost"):
        grader.select(tasks, "ghost")


def test_grader_mounts_the_pinned_runtime_and_excludes_swift_fixtures(grader, tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test.patch").write_text("--- a/Tests/x.swift\n")
    task = {"language": "Swift", "base_commit": "abc",
            "grader": {"image": "img@sha256:1", "workdir": "/repo"}}  # fmt: skip

    cmd = grader.docker_command(task, tests, tmp_path / "c.patch", tmp_path / "logs",
                               tmp_path / "py", ("Tests/TUIkitTests/FrameDiffWriterTests.swift",))  # fmt: skip

    assert f"type=bind,src={tmp_path / 'py'},dst=/opt/benchmark/py,readonly" in cmd
    assert "--exclude=Tests/TUIkitTests/FrameDiffWriterTests.swift" in cmd
    assert "/opt/benchmark/py/bin" in cmd[cmd.index("-c") + 1]  # the verifier finds it on PATH


def test_swift_exclusions_are_not_applied_to_another_language(grader, tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test.patch").write_text("--- a/spec/x.lua\n")
    task = {"language": "Lua", "base_commit": "abc",
            "grader": {"image": "img@sha256:1", "workdir": "/repo"}}  # fmt: skip

    cmd = grader.docker_command(task, tests, tmp_path / "c.patch", tmp_path / "logs",
                               None, ("Tests/Only/For/Swift.swift",))  # fmt: skip

    assert not any("Swift.swift" in arg for arg in cmd)
    assert not any("dst=/opt/benchmark/py" in arg for arg in cmd)  # no runtime mount without one


def test_a_task_of_an_unimplemented_suite_is_never_graded(grader, tmp_path):
    task = {"id": "python-01", "grader": {"suite": "swe-bench-live", "image": "i", "workdir": "/r"}}

    with pytest.raises(ValueError, match="swe-bench-live"):
        grader.grade(task, tmp_path / "p.patch", tmp_path / "o", tmp_path / "cache")


def test_the_pinned_runtime_is_refused_when_its_digest_does_not_match(grader, monkeypatch, tmp_path):
    monkeypatch.setattr(grader, "_fetch", lambda url: b"not the pinned archive")

    with pytest.raises(ValueError, match="digest"):
        grader.portable_python({"url": "https://example/x.tar.gz", "archive_sha256": "0" * 64}, tmp_path)


def test_pool_runs_the_jobs_at_once_and_returns_them_in_order(grader):
    together = threading.Barrier(3, timeout=10)

    assert grader.pool(3, [1, 2, 3], lambda n: together.wait() and None or n * 2) == [2, 4, 6]


def test_pool_of_one_worker_runs_in_sequence(grader):
    seen = []

    assert grader.pool(1, [1, 2, 3], lambda n: seen.append(n) or n) == [1, 2, 3]
    assert seen == [1, 2, 3]


def _admit_task(**grader_extra):
    return {"id": "t", "language": "Lua", "base_commit": "b", "repo": "https://example/r.git",
            "grader": {"suite": "longtail-swe", "image": "img@sha256:1", "workdir": "/r",
                       "harbor_task_revision": 1, **grader_extra}}  # fmt: skip


def _admit(grader, monkeypatch, tmp_path, rewards, present=True, keep=False, resume=False,
           backend="", assume="", source=""):  # fmt: skip
    removed = []
    monkeypatch.setattr(grader, "source_available", lambda task, timeout=60: source)
    monkeypatch.setattr(grader, "fetch_fixtures", lambda task, cache, files=None: tmp_path / "fx")
    monkeypatch.setattr(grader, "_image_present", lambda image: present)
    monkeypatch.setattr(grader, "subprocess",
                        type("S", (), {"run": staticmethod(lambda cmd, **kw: removed.append(cmd))}))  # fmt: skip
    graded = []
    monkeypatch.setattr(grader, "grade", lambda task, patch, out, cache, runner=None, swift=():
                        graded.append(patch.name) or rewards[len(graded) - 1])  # fmt: skip
    doc = {"portable_python": {}, "swift_test_exclusions": []}
    code = grader._controls("admit", doc, {"t": _admit_task()}, tmp_path, tmp_path / "fixtures", 1,
                            keep, resume, backend, assume)  # fmt: skip
    record = json.loads((tmp_path / "controls" / "admit.json").read_text())
    return code, record["t"], graded, removed


def test_an_unreachable_source_is_not_admitted_and_is_not_graded(grader, monkeypatch, tmp_path):
    """A deleted repository passes both controls in the pinned image and then kills the run."""
    code, verdict, graded, _ = _admit(grader, monkeypatch, tmp_path, [],
                                      source="source unreachable: Repository not found")  # fmt: skip

    assert code == 1 and graded == []  # no image pulled, no verifier run
    assert verdict == {"source": "source unreachable: Repository not found", "admitted": False}


def test_an_unreachable_source_is_asked_again_on_the_next_sweep(grader, monkeypatch, tmp_path):
    """The repository may come back, and asking costs a second: it is not a proven verdict."""
    _admit(grader, monkeypatch, tmp_path, [], source="source unreachable: Repository not found")

    code, verdict, graded, _ = _admit(grader, monkeypatch, tmp_path, ["0", "1"], resume=True)

    assert code == 0 and len(graded) == 2 and verdict["admitted"] is True


def test_source_available_reports_why_the_remote_refused(grader, monkeypatch):
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw.get("env", {})))
        return subprocess.CompletedProcess(cmd, 128, "", "remote: Repository not found.\nfatal: no")

    monkeypatch.setattr(grader.subprocess, "run", fake)
    reason = grader.source_available({"repo": "https://github.com/gone/gone.git"})

    assert "unreachable" in reason and "fatal: no" in reason
    (cmd, env), = calls
    assert cmd[:3] == ["git", "ls-remote", "--exit-code"] and cmd[3].endswith("gone.git")
    assert env.get("GIT_TERMINAL_PROMPT") == "0"  # a private repo must not wait on a password


def test_source_available_is_silent_when_the_remote_answers(grader, monkeypatch):
    monkeypatch.setattr(grader.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "sha\tHEAD", ""))  # fmt: skip

    assert grader.source_available({"repo": "https://example/live.git"}) == ""


def test_a_remote_that_never_answers_is_not_a_verdict(grader, monkeypatch):
    def hang(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 60)

    monkeypatch.setattr(grader.subprocess, "run", hang)

    assert "unreachable" in grader.source_available({"repo": "https://example/slow.git"})


def test_admit_runs_both_controls_per_task_and_records_the_verdict(grader, monkeypatch, tmp_path):
    code, record, graded, _ = _admit(grader, monkeypatch, tmp_path, ["0", "1"])

    assert code == 0 and record == {"empty": "0", "reference": "1", "admitted": True}
    assert graded == ["t.empty.patch", "gold.patch"]  # empty first, then the published reference


def test_an_admitted_task_is_offered_to_the_run_and_a_rejected_one_is_not(grader, monkeypatch, tmp_path, capsys):
    _admit(grader, monkeypatch, tmp_path, ["0", "1"])
    capsys.readouterr()
    assert _ids(grader, tmp_path, ["t"]) == 0
    assert capsys.readouterr().out.strip() == "t"

    _admit(grader, monkeypatch, tmp_path, ["0", "0"])
    capsys.readouterr()
    assert _ids(grader, tmp_path, ["t"]) == 0
    assert capsys.readouterr().out.strip() == ""


@pytest.mark.parametrize("rewards", [["1", "1"], ["0", "0"], ["0", "error"]])
def test_a_task_that_fails_either_control_is_not_admitted(grader, monkeypatch, tmp_path, rewards):
    code, record, _, _ = _admit(grader, monkeypatch, tmp_path, rewards)

    assert code == 1 and record["admitted"] is False


def test_resume_keeps_a_recorded_verdict_and_does_not_grade_it_again(grader, monkeypatch, tmp_path):
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"t": {"empty": "0", "reference": "1", "admitted": True}}))

    code, verdict, graded, _ = _admit(grader, monkeypatch, tmp_path, [], resume=True)

    assert code == 0 and graded == [] and verdict["admitted"] is True
    assert json.loads(record.read_text())["t"] == verdict  # the record survives the sweep


def test_resume_does_not_carry_over_a_control_that_never_scored(grader, monkeypatch, tmp_path):
    """"error" means the verifier never finished, so it proves nothing and must be graded again."""
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"t": {"empty": "0", "reference": "error", "admitted": False}}))

    code, verdict, graded, _ = _admit(grader, monkeypatch, tmp_path, ["0", "1"], resume=True)

    assert code == 0 and len(graded) == 2 and verdict == {"empty": "0", "reference": "1",
                                                          "admitted": True}  # fmt: skip


def test_without_resume_a_recorded_verdict_is_graded_again(grader, monkeypatch, tmp_path):
    record = tmp_path / "controls" / "admit.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"t": {"empty": "1", "reference": "1", "admitted": False}}))

    code, verdict, graded, _ = _admit(grader, monkeypatch, tmp_path, ["0", "1"])

    assert code == 0 and len(graded) == 2 and verdict["admitted"] is True


def test_admit_drops_only_an_image_it_pulled_itself(grader, monkeypatch, tmp_path):
    _, _, _, kept = _admit(grader, monkeypatch, tmp_path, ["0", "1"], present=True)
    _, _, _, dropped = _admit(grader, monkeypatch, tmp_path, ["0", "1"], present=False)
    _, _, _, asked_to_keep = _admit(grader, monkeypatch, tmp_path, ["0", "1"], present=False, keep=True)

    assert kept == [] and asked_to_keep == []
    assert dropped == [["docker", "image", "rm", "img@sha256:1"]]


def _agent_out(tmp_path):
    out = tmp_path / "pilot-out"
    work = out / "agent" / "work" / "none"
    work.mkdir(parents=True, exist_ok=True)
    (work / "t-d1.patch").write_text("diff --git a/x b/x\n")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"portable_python": {}, "tasks": [_admit_task()]}))
    return out, tasks


def _grade_rows(grader, monkeypatch, tmp_path, rows):
    out, tasks = _agent_out(tmp_path)
    (out / "agent" / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    graded_calls = []
    monkeypatch.setattr(grader, "fetch_fixtures", lambda task, cache, files=None: tmp_path / "fx")
    monkeypatch.setattr(grader, "grade", lambda task, patch, target, cache, runner=None, swift=():
                        graded_calls.append(patch) or "1")  # fmt: skip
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
