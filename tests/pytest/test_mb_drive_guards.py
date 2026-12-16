"""Guards of the drive loop: the stops it must make and the ticks it must not trust.

Runs through `scripts/mb-drive.sh` on the brain's temp bank (`test_mb_drive_brain.py` helpers); the
only mock is the firewall stub of that fixture.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_mb_drive_brain  # noqa: E402
from test_mb_drive_brain import (  # noqa: E402
    ROOT,
    SCRIPTS,
    close,
    drive,
    env_for,
    goal,
    nxt,
    plan,
    ret,
    started,
)

bank = test_mb_drive_brain.bank  # the brain's temp-bank fixture (git project + firewall stub)


def stop_gate_blocks(bank: Path, session: str) -> bool:
    payload = json.dumps({"stop_hook_active": False, "session_id": session, "cwd": str(bank.parent)})
    res = subprocess.run(["bash", str(ROOT / "hooks" / "mb-drive-resume-gate.sh")], input=payload, cwd=bank.parent,
                         env=env_for(bank), capture_output=True, text=True, check=False)
    return '"decision":"block"' in res.stdout.replace(" ", "")


@pytest.mark.parametrize("why", ["fix-cycles:T1", "review-cycles", "blocked:dep-cancelled:T2",
                                 "shared-foundation:a/x.py"])
def test_hard_stop_outside_the_vocabulary_is_kept_as_halted_and_recorded(bank: Path, why: str) -> None:
    a = plan(bank, "a", "src/a.py")
    goal(bank, ("A", [f"plan: {a}"]))
    rid = started(bank)

    ret(bank, rid, f"work {a}", "--outcome", f"stop_human:{why}")

    assert nxt(bank, rid) == f"stop_human halted:{why}"
    stop = ["bash", str(SCRIPTS / "mb-drive-stop.sh")]
    flags = ["--bank", str(bank), "--run-id", rid]
    recorded = subprocess.run([*stop, "record", *flags, "--action", f"stop_human halted:{why}"],
                              cwd=bank.parent, env=env_for(bank), capture_output=True, text=True, check=False)
    assert recorded.returncode == 0, recorded.stderr
    run_file = subprocess.run([*stop, "path", *flags], cwd=bank.parent, env=env_for(bank),
                              capture_output=True, text=True, check=False).stdout.strip()
    assert json.loads(Path(run_file).read_text())["stop_reason"] == f"human:halted:{why}"


@pytest.mark.parametrize("strip_all", [False, True])
def test_hand_ticked_criterion_without_a_link_stays_unmet_after_returned(bank: Path, strip_all: bool) -> None:
    # `returned --tick` rewrites linked boxes only, so a criterion whose link was removed keeps its
    # hand tick; `next` and `status` must not read that tick as met.
    a, b = plan(bank, "a", "src/a.py"), plan(bank, "b", "src/b.py")
    path = goal(bank, ("A", [f"plan: {a}"]), ("B", [f"plan: {b}"]))
    rid = started(bank)
    text = path.read_text().replace(f"- [ ] B\n  - plan: {b}\n  - check: true\n", "- [x] B\n")
    if strip_all:
        text = text.replace(f"- [ ] A\n  - plan: {a}\n  - check: true\n", "- [x] A\n")
    assert text.count("plan:") == (0 if strip_all else 1)
    path.write_text(text)
    close(bank, a)
    ret(bank, rid, f"work {a}")
    assert nxt(bank, rid) == f"stop_human acceptance-red:{1 if strip_all else 2}"
    status = json.loads(drive(bank, "status", "--run-id", rid).stdout)
    assert [c["met"] for c in status["criteria"]] == [not strip_all, False]
    assert "B" in status["unbacked"]


def test_third_claim_refusal_of_one_plan_stops_the_run(bank: Path) -> None:
    # A refusal with no foreign claim in the listing counts too: `work` is not offered a fourth time.
    a = plan(bank, "a", "src/a.py")
    goal(bank, ("A", [f"plan: {a}"]))
    rid = started(bank)
    for _ in range(3):
        assert nxt(bank, rid) == f"work {a}"
        ret(bank, rid, f"work {a}", "--outcome", "owned-elsewhere")
    assert nxt(bank, rid) == "stop_human owned-elsewhere:unlisted"
    item = json.loads(drive(bank, "status", "--run-id", rid).stdout)["items"][0]
    assert (item["refused"], item["ready"]) == (3, False)


def test_refused_plan_does_not_stop_the_run_while_another_plan_is_ready(bank: Path) -> None:
    a, b = plan(bank, "a", "src/a.py"), plan(bank, "b", "src/b.py")
    goal(bank, ("A", [f"plan: {a}"]), ("B", [f"plan: {b}"]))
    rid = started(bank, "--serial")
    for _ in range(3):
        ret(bank, rid, f"work {a}", "--outcome", "owned-elsewhere")
    assert nxt(bank, rid) == f"work {b}"
    close(bank, b)
    ret(bank, rid, f"work {b}")
    assert nxt(bank, rid) == "stop_human owned-elsewhere:unlisted"


def test_resume_and_returned_bind_the_run_to_the_calling_session(bank: Path) -> None:
    # The Stop gate holds a run only in the session recorded on it, so that record follows the driver.
    a = plan(bank, "a", "src/a.py")
    goal(bank, ("A", [f"plan: {a}"]))
    rid = started(bank, "--session", "S1")
    assert stop_gate_blocks(bank, "S1")

    assert drive(bank, "resume", "--run-id", rid, "--session", "S2").returncode == 0
    assert stop_gate_blocks(bank, "S2") and not stop_gate_blocks(bank, "S1")

    assert drive(bank, "returned", "--run-id", rid, "--action", f"work {a}", MB_SESSION_ID="S3").returncode == 0
    assert stop_gate_blocks(bank, "S3") and not stop_gate_blocks(bank, "S2")

    assert drive(bank, "resume", "--run-id", rid).returncode == 0  # a host without a session id keeps the binding
    assert stop_gate_blocks(bank, "S3")


def test_planning_gate_refuses_a_criterion_without_a_check(bank: Path) -> None:
    # AGR-157: a plan's DoD boxes can be ticked without the work being observed.
    a = plan(bank, "a", "src/a.py")
    goal(bank, ("Plan only", [f"plan: {a}"]), ("Proven", [f"plan: {a}", "check: true"]), bare=True)
    rid = drive(bank, "start").stdout.strip()
    res = drive(bank, "phase", "execution", "--run-id", rid)
    assert res.returncode == 1
    assert "criterion 1 'Plan only' has no check: link" in res.stderr and "Proven" not in res.stderr


def test_hand_ticked_plan_does_not_meet_a_criterion_until_its_check_passes(bank: Path) -> None:
    a = plan(bank, "a", "src/a.py")
    goal(bank, ("A", [f"plan: {a}", "check: test -f built.txt"]))
    rid = started(bank)
    close(bank, a)  # the DoD boxes ticked by hand, no /mb work run
    assert nxt(bank, rid) == "stop_human acceptance-red:1"
    (bank.parent / "built.txt").write_text("x")
    assert nxt(bank, rid) == "stop_success"


def test_criterion_that_lost_its_check_is_unmet_however_its_plan_closed(bank: Path) -> None:
    a = plan(bank, "a", "src/a.py")
    path = goal(bank, ("A", [f"plan: {a}"]))
    rid = started(bank)
    path.write_text(path.read_text().replace("  - check: true\n", ""))
    close(bank, a)
    assert nxt(bank, rid) == "stop_human acceptance-red:1"  # the goal changed: evaluated in full
    ret(bank, rid, f"work {a}")
    assert nxt(bank, rid) == "stop_human acceptance-red:1"  # from the ticks `returned` wrote
    assert json.loads(drive(bank, "status", "--run-id", rid).stdout)["unbacked"] == ["A"]
