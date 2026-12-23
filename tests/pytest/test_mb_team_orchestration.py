"""MB Team orchestration guard rails: follow-up tracks, console automation, the orchestrator
guard hook, the codex reviewer model, the agree cap (the track Workflow: test_mb_team_workflow_*.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
GUARD = ROOT / "hooks" / "mb-team-guard.py"


def _env(tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    env.update(MB_LOCK_DIR=str(tmp_path / "locks"), **extra)
    return env


def _bank(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    bank = proj / ".memory-bank"
    bank.mkdir(parents=True)
    (bank / "COORDINATION.md").write_text("# Coordination board\n", encoding="utf-8")
    (bank / "progress.md").write_text("# Progress\n", encoding="utf-8")
    (proj / "f").mkdir()
    (proj / "f" / "x.txt").write_text("base\n", encoding="utf-8")
    git = ["git", "-C", str(proj), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    return bank


def _team(tmp_path: Path, bank: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPTS / "mb-team.sh"), "--mb", str(bank), *args],
                          capture_output=True, text=True, cwd=bank.parent, env=_env(tmp_path))


def _ok(r: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def _team_json(bank: Path, topic: str = "demo") -> dict:
    return json.loads((bank / "reports" / topic / "team.json").read_text(encoding="utf-8"))


def _demo(tmp_path: Path) -> Path:
    bank = _bank(tmp_path)
    _ok(_team(tmp_path, bank, "init", "demo", "--no-goal", "--tree", str(bank.parent)))
    _ok(_team(tmp_path, bank, "track", "add", "A", "--task", "task A", "--dod", "a test proves it",
              "--files", "f/**", "--size", "standard"))
    return bank


# ---- 6. built-in console lock resource -------------------------------------------------------


def test_console_resource_is_builtin_and_bank_scoped(tmp_path):
    bank = _bank(tmp_path)
    cmd = [sys.executable, str(SCRIPTS / "mb_team_config.py"), "resource", "console", "--mb", str(bank)]
    r = _ok(subprocess.run(cmd, capture_output=True, text=True, env=_env(tmp_path)))
    res = json.loads(r.stdout)
    assert res["scope"] == "bank" and res["path"] == str(bank / ".locks" / "res" / "console")


def test_track_may_declare_the_console_resource_without_team_resources(tmp_path):
    bank = _demo(tmp_path)
    _ok(_team(tmp_path, bank, "track", "add", "B", "--task", "t", "--dod", "d", "--files", "g/**",
              "--resources", "console"))


# ---- 4. console automation --------------------------------------------------------------------


def test_track_set_writes_the_track_console_line_in_place_and_posts_the_note(tmp_path):
    bank = _demo(tmp_path)
    _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "dispatched", "--note", "executor started"))
    _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "returned", "--note", "12 tests green"))
    _ok(_team(tmp_path, bank, "track", "set", "A", "--note", "verifier PASS"))
    console = (bank / "orchestrator-console.md").read_text(encoding="utf-8")
    lines = [ln for ln in console.splitlines() if ln.startswith("- A [")]
    assert len(lines) == 1 and "returned" in lines[0] and "verifier PASS" in lines[0]
    assert "## Tracks" in console
    board = (bank / "COORDINATION.md").read_text(encoding="utf-8")
    assert "A returned: 12 tests green" in board and "A note: verifier PASS" in board
    assert _team_json(bank)["tracks"][0]["status"] == "returned"


def test_console_check_enforces_the_line_cap(tmp_path):
    bank = _bank(tmp_path)
    console = bank / "orchestrator-console.md"
    console.write_text("# c\n" + "- x\n" * 39, encoding="utf-8")
    cmd = ["bash", str(SCRIPTS / "mb-console.sh"), "check", "--mb", str(bank)]
    _ok(subprocess.run(cmd, capture_output=True, text=True, env=_env(tmp_path)))
    console.write_text("# c\n" + "- x\n" * 45, encoding="utf-8")
    r = subprocess.run(cmd, capture_output=True, text=True, env=_env(tmp_path))
    assert r.returncode == 1 and "46" in r.stderr and "progress.md" in r.stderr


# ---- 2. follow-up tracks ----------------------------------------------------------------------


def _finish(tmp_path, bank, tid):
    for s in ("dispatched", "returned", "done"):
        _ok(_team(tmp_path, bank, "--topic", "demo", "track", "set", tid, "--status", s))
    for step in (["--begin"], ["--decision", "GO"]):  # commit needs a judge verdict
        _ok(_team(tmp_path, bank, "--topic", "demo", "verdict", "--tracks", tid, *step))


def test_track_set_same_status_books_without_a_transition(tmp_path):
    bank = _demo(tmp_path)
    for st_ in ("dispatched", "returned", "fixing"):
        _ok(_team(tmp_path, bank, "track", "set", "A", "--status", st_))
    _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "fixing", "--note", "fix stage started"))
    track = _team_json(bank)["tracks"][0]
    assert track["status"] == "fixing" and track["fix_cycle"] == 1
    assert "A fixing: fix stage started" in (bank / "COORDINATION.md").read_text(encoding="utf-8")


def test_followup_track_reopens_a_closed_team_and_commits_through_team_commit(tmp_path):
    bank = _demo(tmp_path)
    _finish(tmp_path, bank, "A")
    _ok(_team(tmp_path, bank, "close"))
    refused = _team(tmp_path, bank, "--topic", "demo", "track", "add", "F", "--task", "fix", "--dod", "d",
                    "--files", "f/**")
    assert refused.returncode == 2 and "--followup" in refused.stderr
    _ok(_team(tmp_path, bank, "track", "add", "F", "--followup", "--task", "fix it", "--dod", "d",
              "--files", "f/**", "--size", "small"))
    team = _team_json(bank)
    assert team["closed"] is False and team["tracks"][-1]["followup"] is True
    assert "reopened for follow-up F" in (bank / "COORDINATION.md").read_text(encoding="utf-8")
    (bank.parent / "f" / "x.txt").write_text("fixed\n", encoding="utf-8")
    _finish(tmp_path, bank, "F")
    _ok(_team(tmp_path, bank, "commit", "--tracks", "F", "-m", "fix: follow-up F", "--yes"))
    log = subprocess.run(["git", "-C", str(bank.parent), "log", "-1", "--name-only", "--format=%s"],
                         capture_output=True, text=True, check=True).stdout
    assert "fix: follow-up F" in log and "f/x.txt" in log


# ---- 3 / 4 / 5. orchestrator guard hook -------------------------------------------------------


def _hook(tmp_path: Path, payload, **env: str) -> subprocess.CompletedProcess:
    data = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(GUARD)], input=data, capture_output=True, text=True,
                          env=_env(tmp_path, **env), timeout=30)


def _register(tmp_path: Path, bank: Path, sid: str = "S1") -> None:
    r = _hook(tmp_path, {"hook_event_name": "PreToolUse", "session_id": sid, "cwd": str(bank.parent),
                         "tool_name": "Bash", "tool_input": {"command": f"bash mb-team.sh --mb '{bank}' next"}})
    assert r.returncode == 0 and "permissionDecision" not in r.stdout, r.stdout + r.stderr  # rules context is fine


def _edit(bank: Path, path: Path, sid: str = "S1", **extra) -> dict:
    return {"hook_event_name": "PreToolUse", "session_id": sid, "cwd": str(bank.parent), "tool_name": "Edit",
            "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}, **extra}


def _decision(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    out = r.stdout.strip()
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out not in ("", "{}") else ""


def test_guard_denies_orchestrator_code_edits_and_allows_bank_subagents_and_others(tmp_path):
    bank = _demo(tmp_path)
    code = bank.parent / "f" / "x.txt"
    assert _decision(_hook(tmp_path, _edit(bank, code))) == ""  # not an orchestrator yet
    _register(tmp_path, bank)
    denied = _hook(tmp_path, _edit(bank, code))
    assert _decision(denied) == "deny" and "delegate this as a track" in denied.stdout
    assert _decision(_hook(tmp_path, _edit(bank, bank / "orchestrator-console.md"))) == ""
    assert _decision(_hook(tmp_path, _edit(bank, code, agent_id="sub-1"))) == ""
    assert _decision(_hook(tmp_path, _edit(bank, tmp_path / "elsewhere.txt"))) == ""
    assert _decision(_hook(tmp_path, _edit(bank, code, sid="S2"))) == ""
    assert _decision(_hook(tmp_path, _edit(bank, code), MB_TEAM_GUARD="off")) == ""
    (bank / ".mb-config").write_text("team_guard=off\n", encoding="utf-8")
    assert _decision(_hook(tmp_path, _edit(bank, code))) == ""


def test_guard_explicit_orchestrator_flag_and_fail_open(tmp_path):
    bank = _demo(tmp_path)
    code = bank.parent / "f" / "x.txt"
    assert _decision(_hook(tmp_path, _edit(bank, code, sid="S9"), MB_ORCHESTRATOR="1")) == "deny"
    for junk in ("", "not json", "[]", json.dumps({"tool_name": "Edit"})):
        r = _hook(tmp_path, junk)
        assert r.returncode == 0 and r.stdout.strip() in ("", "{}")


def test_guard_points_git_commit_to_team_commit_once_per_command(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    commit = {"hook_event_name": "PreToolUse", "session_id": "S1", "cwd": str(bank.parent), "tool_name": "Bash",
              "tool_input": {"command": "git -C . commit -m 'x' -- f/x.txt"}}
    first = _hook(tmp_path, commit)
    assert _decision(first) == "deny"
    assert "team commit" in first.stdout and "FREEZE (active)" in first.stdout
    assert _decision(_hook(tmp_path, commit)) == ""  # the same command again passes
    other = {**commit, "session_id": "S2"}
    assert _decision(_hook(tmp_path, other)) == ""


def test_guard_stop_reminds_once_when_the_console_is_stale(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n", encoding="utf-8")
    old = time.time() - 600
    os.utime(console, (old, old))
    stop = {"hook_event_name": "Stop", "session_id": "S1", "cwd": str(bank.parent), "stop_hook_active": False}
    first = _hook(tmp_path, stop)
    assert first.returncode == 0 and json.loads(first.stdout)["decision"] == "block"
    assert "orchestrator-console.md" in json.loads(first.stdout)["reason"]
    assert _hook(tmp_path, stop).stdout.strip() == ""  # once per change
    assert _hook(tmp_path, {**stop, "stop_hook_active": True}).stdout.strip() == ""
    assert _hook(tmp_path, {**stop, "session_id": "S2"}).stdout.strip() == ""


def _stopper(tmp_path: Path, bank: Path):
    def blocks(sid: str = "S1") -> bool:
        stop = {"hook_event_name": "Stop", "session_id": sid, "cwd": str(bank.parent), "stop_hook_active": False}
        return bool(_hook(tmp_path, stop).stdout.strip())
    return blocks


def _note(console: Path, text: str) -> None:
    """The orchestrator edits its own part: a line under Open questions (not the auto Tracks block)."""
    lines = console.read_text(encoding="utf-8").splitlines()
    lines.insert(lines.index("## Open questions") + 1, f"- {text}")
    console.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _board(tmp_path: Path, bank: Path, *args: str) -> None:
    _ok(subprocess.run(["bash", str(SCRIPTS / "mb-coord.sh"), *args, "--mb", str(bank)],
                       capture_output=True, text=True, env=_env(tmp_path)))


def test_guard_stop_ignores_track_progress_and_wakes_on_a_decision(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    blocks = _stopper(tmp_path, bank)
    assert not blocks()  # fresh console: its decision state is recorded
    # the track Workflow moves the track along and posts notes: no decision for the orchestrator
    for status in ("dispatched", "returned", "verifying"):
        _ok(_team(tmp_path, bank, "track", "set", "A", "--status", status, "--note", f"workflow {status}"))
        assert not blocks(), status
    _ok(_team(tmp_path, bank, "track", "set", "A", "--note", "external review r1 started"))
    assert not blocks()
    # a decision lands (the track finished): the console must be brought up to date
    _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "done", "--note", "judge GO"))
    assert blocks()
    assert not blocks()  # reminded once while the state stays the same
    _register(tmp_path, bank, "S2")
    assert blocks("S2")  # the record is the console's, not the session's: a new session is reminded too
    _note(console, "A done, next: commit")
    _register(tmp_path, bank, "S3")  # a session never reminded before: its silence proves the ack
    assert not blocks("S3") and not blocks("S2")
    # a hand edit of team.json that changes a decision field wakes it again
    path = bank / "reports" / "demo" / "team.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["tracks"][0]["deps"] = ["X"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert blocks()
    _note(console, "A deps X noted")
    assert not blocks()
    # an open HANDOVER (no ACK) asks the orchestrator to widen files or acknowledge
    _board(tmp_path, bank, "append", "--type", "HANDOVER", "--title", "needs g/y.py", "--track", "A")
    assert blocks()


def test_guard_stop_records_only_what_the_console_edit_could_see(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    blocks = _stopper(tmp_path, bank)
    assert not blocks()
    # in one turn: the orchestrator edits its console, and a new BLOCKED lands before the Stop
    _note(console, "next: review A")
    _board(tmp_path, bank, "append", "--type", "BLOCKED", "--title", "needs a key", "--track", "A")
    assert blocks()  # the edit predates the entry: it is not acknowledged by it
    _note(console, "A blocked: key asked")
    assert not blocks()


def test_guard_stop_sees_a_changed_entry_at_the_same_count_and_reminds_again(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    blocks = _stopper(tmp_path, bank)
    assert not blocks()
    _board(tmp_path, bank, "append", "--type", "HANDOVER", "--title", "needs a.py", "--track", "A")
    assert blocks()
    _note(console, "A: widen a.py")
    _board(tmp_path, bank, "append", "--type", "ACK", "--title", "A: needs a.py")
    _board(tmp_path, bank, "append", "--type", "HANDOVER", "--title", "needs b.py", "--track", "A")
    assert blocks()  # one open HANDOVER as before, but another one


def test_guard_stop_rebuilds_a_broken_record(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    blocks = _stopper(tmp_path, bank)
    assert not blocks()
    lock_root = Path(_env(tmp_path)["MB_LOCK_DIR"]) / "team-guard"
    for rec in lock_root.glob("console-*.json"):
        rec.write_text("{broken", encoding="utf-8")
    _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "cancelled", "--note", "dropped"))
    assert blocks()  # a broken record is rebuilt, never a silent fail-open


def test_guard_stop_a_held_record_lock_skips_without_hanging(tmp_path):
    import fcntl
    import time as _time

    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    blocks = _stopper(tmp_path, bank)
    assert not blocks()
    lock = next((Path(_env(tmp_path)["MB_LOCK_DIR"]) / "team-guard").glob("console-*.json.lock"))
    fd = os.open(lock, os.O_WRONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        _ok(_team(tmp_path, bank, "track", "set", "A", "--status", "cancelled", "--note", "dropped"))
        t0 = _time.monotonic()
        assert not blocks()  # the record is busy: skipped, never a hang and never a block
        assert _time.monotonic() - t0 < 15
    finally:
        os.close(fd)
    assert blocks()  # the next Stop sees it


def test_guard_stop_checks_the_line_cap_even_when_the_board_is_unreadable(tmp_path):
    bank = _demo(tmp_path)
    _register(tmp_path, bank)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n" + "".join(f"- line {i}\n" for i in range(60)), encoding="utf-8")
    (bank / "COORDINATION.md").write_bytes(b"\xff\xfe not utf-8 \x00")
    stop = {"hook_event_name": "Stop", "session_id": "S1", "cwd": str(bank.parent), "stop_hook_active": False}
    out = _hook(tmp_path, stop).stdout.strip()
    assert out and "cap" in json.loads(out)["reason"]


def test_guard_is_registered_for_claude_code():
    hooks = json.loads((ROOT / "settings" / "hooks.json").read_text(encoding="utf-8"))
    pre = [h["command"] for e in hooks["PreToolUse"] for h in e["hooks"]
           if "mb-team-guard.py" in h["command"] and "Edit" in e["matcher"] and "Bash" in e["matcher"]]
    stop = [h["command"] for e in hooks["Stop"] for h in e["hooks"] if "mb-team-guard.py" in h["command"]]
    assert pre and stop
    assert os.access(GUARD, os.X_OK)


# ---- 6. codex reviewer model from pipeline.yaml ------------------------------------------------


def test_external_reviewer_model_comes_from_the_pipeline(tmp_path):
    bank = _bank(tmp_path)
    cmd = ["bash", str(SCRIPTS / "mb-reviewer-resolve.sh"), "--external", "--mb", str(bank)]
    default = json.loads(_ok(subprocess.run(cmd, capture_output=True, text=True, env=_env(tmp_path))).stdout)
    assert default["model"] == "gpt-6-astra" and default["effort"] == "high"
    (bank / "pipeline.yaml").write_text(
        "version: 1\nmodel_profiles:\n  codex: {premium: gpt-6.2-astra, mid: gpt-6.1-sol}\n",
        encoding="utf-8",
    )
    assert json.loads(_ok(subprocess.run(cmd, capture_output=True, text=True, env=_env(tmp_path))).stdout)[
        "model"] == "gpt-6.2-astra"
    agent = (ROOT / "agents" / "codex-reviewer.md").read_text(encoding="utf-8")
    assert "mb-reviewer-resolve.sh" in agent and "--external" in agent and "gpt-5.6-sol" not in agent


# ---- 6. agreements cap -----------------------------------------------------------------------


def test_agree_list_suggests_consolidation_above_the_cap(tmp_path):
    bank = _bank(tmp_path)
    rows = "".join(f"- AGR-{i:03d}: decision {i} [2026-11-01]\n" for i in range(1, 27))
    (bank / "agreements.md").write_text(
        f"# Agreements\n\n## Active\n{rows}\n## Open questions\n\n## Archive\n", encoding="utf-8"
    )
    r = _ok(subprocess.run(["bash", str(SCRIPTS / "mb-agree.sh"), "list", "--mb", str(bank)],
                           capture_output=True, text=True, env=_env(tmp_path), cwd=bank.parent))
    assert "AGR-026" in r.stdout
    assert "26 active" in r.stderr and "consolidate" in r.stderr and "--supersedes" in r.stderr


def test_guard_never_writes_state_through_a_symlinked_state_dir(tmp_path):
    bank = _demo(tmp_path)
    victim = tmp_path / "victim"
    victim.mkdir()
    (tmp_path / "locks").mkdir(mode=0o700)
    (tmp_path / "locks" / "team-guard").symlink_to(victim)
    _register(tmp_path, bank)
    assert list(victim.iterdir()) == []
    assert _decision(_hook(tmp_path, _edit(bank, bank.parent / "f" / "x.txt"))) == ""


def test_track_set_add_files_widens_globs_for_team_commit_and_refuses_overlap(tmp_path):
    bank = _demo(tmp_path)
    _ok(_team(tmp_path, bank, "track", "add", "B", "--task", "t", "--dod", "d", "--files", "lib/b/**"))
    (bank.parent / "shared").mkdir()
    (bank.parent / "shared" / "helper.py").write_text("fixed\n", encoding="utf-8")
    refused = _team(tmp_path, bank, "track", "set", "A", "--add-files", "lib/**")
    assert refused.returncode == 2 and "B" in refused.stderr
    _ok(_team(tmp_path, bank, "track", "set", "A", "--add-files", "shared/helper.py"))
    assert _team_json(bank)["tracks"][0]["files"] == ["f/**", "shared/helper.py"]
    _finish(tmp_path, bank, "A")
    _ok(_team(tmp_path, bank, "commit", "--tracks", "A", "-m", "fix: shared helper", "--yes"))
    log = subprocess.run(["git", "-C", str(bank.parent), "log", "-1", "--name-only", "--format=%s"],
                         capture_output=True, text=True, check=True).stdout
    assert "shared/helper.py" in log


def test_guard_stop_a_late_stop_never_records_an_older_snapshot(tmp_path, monkeypatch):
    """The decision state is read under the record lock: a Stop that waited for the lock records the
    state of that moment, never the one it saw before waiting."""
    import fcntl
    import threading
    monkeypatch.setenv("MB_LOCK_DIR", str(tmp_path / "locks"))
    sys.path.insert(0, str(SCRIPTS))
    import mb_team_console_guard as cg

    bank = _demo(tmp_path)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    teams = list((bank / "reports").glob("*/team.json"))
    state = {"fp": "old"}
    monkeypatch.setattr(cg, "decisions", lambda b, t: state["fp"])
    assert cg.check(bank, teams, console, "S1") == (False, False)
    lock = next(cg.state_dir().glob("console-*.json.lock"))
    fd = os.open(lock, os.O_WRONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    out = {}
    waiting = threading.Event()
    real_flock = fcntl.flock

    def spy(f, op):  # signals once the late Stop has really hit the held lock
        try:
            return real_flock(f, op)
        except BlockingIOError:
            waiting.set()
            raise

    monkeypatch.setattr(cg.fcntl, "flock", spy)
    late = threading.Thread(target=lambda: out.setdefault("r", cg.check(bank, teams, console, "S1")))
    late.start()
    assert waiting.wait(5)  # the late Stop is waiting for the lock we hold
    state["fp"] = "new"  # a decision lands meanwhile
    os.close(fd)
    late.join()
    rec = json.loads(next(cg.state_dir().glob("console-*.json")).read_text())
    assert rec["seen"] == "new" and out["r"][0] is True


def test_guard_stop_a_hanging_board_read_skips_the_decision_check(tmp_path, monkeypatch):
    monkeypatch.setenv("MB_LOCK_DIR", str(tmp_path / "locks"))
    sys.path.insert(0, str(SCRIPTS))
    import mb_team_console_guard as cg

    bank = _demo(tmp_path)
    console = bank / "orchestrator-console.md"
    console.write_text("# console\n## Open questions\n- none\n", encoding="utf-8")
    teams = list((bank / "reports").glob("*/team.json"))
    seen = {}

    def slow(cmd, **kw):
        seen["timeout"] = kw.get("timeout")
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout") or 0)

    monkeypatch.setattr(cg.subprocess, "run", slow)
    assert cg.check(bank, teams, console, "S1") == (False, False)  # skipped, nothing recorded as seen
    assert cg.check(bank, teams, console, "S1", "cap") == (False, True)  # the line cap still reminds
    assert seen["timeout"] is not None and seen["timeout"] <= 2


def test_a_later_fix_round_of_one_run_adds_no_fix_cycle(tmp_path):
    bank = _demo(tmp_path)
    for step in (["dispatched"], ["returned"], ["fixing"], ["returned"], ["fixing", "--same-cycle"]):
        _ok(_team(tmp_path, bank, "track", "set", "A", "--status", *step))
    track = _team_json(bank)["tracks"][0]
    assert track["status"] == "fixing" and track["fix_cycle"] == 1
