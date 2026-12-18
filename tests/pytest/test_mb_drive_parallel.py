"""`/mb drive` on Claude Code: each ready plan is its own Workflow, and `next` works while others run (AGR-164)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_mb_drive_brain  # noqa: E402
from test_mb_drive_brain import close, drive, goal, nxt, plan, ret, started  # noqa: E402

bank = test_mb_drive_brain.bank


def _launch(bank: Path, rid: str, *plans: str):
    """`launched` with what `mb_work_workflow.py args` prints for these plans."""
    lanes = [{"source": str(bank / p), "plan": "", "waves": [[{"n": 1, "run_id": f"run-{Path(p).stem}"}]]} for p in plans]
    args = bank.parent / "args.json"
    args.write_text(json.dumps({"lanes": lanes}), encoding="utf-8")
    return drive(bank, "launched", "--run-id", rid, "--args", str(args))


def _setup(bank: Path, *flags: str) -> tuple[str, str, str, str]:
    a, b = plan(bank, "a", "src/a.py"), plan(bank, "b", "src/b.py")
    c = plan(bank, "c", "src/c.py", deps=a)
    goal(bank, ("A", [f"plan: {a}"]), ("B", [f"plan: {b}"]), ("C", [f"plan: {c}"]))
    return started(bank, *flags), a, b, c


def test_a_returned_plan_frees_the_next_one_while_the_others_run(bank: Path) -> None:
    rid, a, b, c = _setup(bank)
    assert nxt(bank, rid) == f"team {a} {b}"
    for p in (a, b):
        assert _launch(bank, rid, p).returncode == 0
    assert nxt(bank, rid) == f"running {a} {b}"  # never printed twice for a launch
    twice = _launch(bank, rid, a)
    assert twice.returncode == 1 and "already running" in twice.stderr

    close(bank, a)
    ret(bank, rid, f"work {a}", "--tokens", "10")
    assert nxt(bank, rid) == f"work {c}"  # c waited for a, b still runs
    assert _launch(bank, rid, c).returncode == 0
    for p in (b, c):
        close(bank, p)
        ret(bank, rid, f"work {p}", "--tokens", "10")
    assert nxt(bank, rid) == "stop_success"


def test_no_stop_is_printed_while_a_plan_runs(bank: Path) -> None:
    rid, a, b, _c = _setup(bank)
    for p in (a, b):
        assert _launch(bank, rid, p).returncode == 0
    ret(bank, rid, f"work {a}", "--item-outcome", f"{a}=stop_human:no-go")
    assert nxt(bank, rid) == f"running {b}"  # the stop waits until b is reported
    close(bank, b)
    ret(bank, rid, f"work {b}")
    assert nxt(bank, rid) == "stop_human halted:no-go"


def test_files_of_a_running_plan_the_serial_mode_and_the_limit_hold_a_launch_back(bank: Path) -> None:
    rid, a, b, _c = _setup(bank)
    assert _launch(bank, rid, a).returncode == 0
    plan(bank, "b", "src/a.py")  # now needs the file of the running plan
    assert nxt(bank, rid) == f"running {a}"
    plan(bank, "b", "src/b.py")
    assert nxt(bank, rid) == f"work {b}"
    (bank / "pipeline.yaml").write_text("team:\n  max_parallel: 1\n", encoding="utf-8")
    full = _launch(bank, rid, b)
    assert full.returncode == 1 and "max_parallel" in full.stderr


def test_serial_runs_one_plan_at_a_time(bank: Path) -> None:
    rid, a, _b, _c = _setup(bank, "--serial")
    assert nxt(bank, rid) == f"work {a}"
    assert _launch(bank, rid, a).returncode == 0
    assert nxt(bank, rid) == f"running {a}"


def test_a_new_session_takes_over_the_plans_whose_workflows_died(bank: Path) -> None:
    rid, a, b, _c = _setup(bank, "--session", "s1")
    for p in (a, b):
        assert _launch(bank, rid, p).returncode == 0
    assert drive(bank, "resume", "--run-id", rid, "--session", "s1").returncode == 0
    assert nxt(bank, rid) == f"running {a} {b}"  # after a compaction they are still alive
    assert drive(bank, "resume", "--run-id", rid, "--session", "s2").returncode == 0
    assert nxt(bank, rid) == f"team {a} {b}"
    item = json.loads(drive(bank, "status", "--run-id", rid).stdout)["items"][0]
    assert item["work_runs"] == ["run-a"] and item["running"] is False


def test_a_plan_outside_the_goal_is_refused(bank: Path) -> None:
    rid, *_ = _setup(bank)
    stray = _launch(bank, rid, plan(bank, "stray", "src/s.py"))
    assert stray.returncode == 1 and "not a plan of this run" in stray.stderr
