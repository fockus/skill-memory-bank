"""MBT-PORTCORE: the host-neutral core of the MB Team orchestrator guard (decide(event) + JSON CLI),
and the Claude Code hook as a thin wrapper over it (the shell helper's `cd` tracking: test_mb_team_guard_shell_cd.py)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import mb_team_guard_core as core  # noqa: E402

CORE = ROOT / "scripts" / "mb_team_guard_core.py"
GUARD = ROOT / "hooks" / "mb-team-guard.py"
ALLOW = {"decision": "allow", "message": ""}


@pytest.fixture
def proj(tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith("MB_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MB_LOCK_DIR", str(tmp_path / "locks"))
    tree = tmp_path / "proj"
    (tree / ".memory-bank").mkdir(parents=True)
    (tree / "src").mkdir()
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    return tree


def _ev(proj: Path, tool: str = "none", sid: str = "S1", **kw) -> dict:
    return {"tool": tool, "cwd": str(proj), "session_id": sid, "phase": "pre_tool", **kw}


def _shell(proj: Path, command: str, sid: str = "S1", **kw) -> dict:
    return core.decide(_ev(proj, "shell", sid, command=command, **kw))


def _register(proj: Path, sid: str = "S1") -> dict:
    return _shell(proj, f"bash mb-team.sh --mb '{proj / '.memory-bank'}' next", sid)


def _edit(proj: Path, rel: str, tool: str = "edit", **kw) -> dict:
    return core.decide(_ev(proj, tool, path=rel, **kw))


def test_non_orchestrator_session_is_allowed(proj):
    assert _edit(proj, "src/a.py") == ALLOW
    assert _shell(proj, "echo x > src/a.py") == ALLOW


def test_orchestrator_edit_into_the_tree_is_denied_and_the_bank_is_allowed(proj):
    assert _register(proj)["decision"] == "context"
    for tool in ("edit", "write"):
        out = _edit(proj, "src/a.py", tool)
        assert out["decision"] == "deny" and "delegate this as a track" in out["message"]
    assert _edit(proj, str(proj / ".memory-bank" / "notes.md")) == ALLOW
    assert _edit(proj, "") == ALLOW


def test_orchestrator_shell_write_into_the_tree_is_denied(proj):
    _register(proj)
    out = _shell(proj, "echo x >> src/a.py")
    assert out["decision"] == "deny" and "shell write to src/a.py" in out["message"]
    assert _shell(proj, "cat src/a.py") == ALLOW
    assert _shell(proj, "echo x > /tmp/mbt-core-out.txt") == ALLOW


def test_raw_git_commit_is_denied_once_per_session(proj):
    _register(proj)
    first = _shell(proj, "git commit -m x")
    assert first["decision"] == "deny" and "team commit" in first["message"]
    assert _shell(proj, "git commit -m x") == ALLOW
    assert _shell(proj, "git commit -m y") == ALLOW


def test_rules_come_once_per_session_as_context(proj):
    first = _register(proj)
    assert first["decision"] == "context" and "Delegate" in first["message"]
    assert _shell(proj, "git status") == ALLOW
    assert _register(proj, "S2")["decision"] == "context"  # the registering call of a new session


def test_prompt_phase_gives_the_rules_once_and_never_denies(proj, monkeypatch):
    assert core.decide(_ev(proj, phase="prompt")) == ALLOW  # not an orchestrator
    monkeypatch.setenv("MB_ORCHESTRATOR", "1")
    out = core.decide(_ev(proj, "edit", path="src/a.py", phase="prompt"))
    assert out["decision"] == "context" and "Delegate" in out["message"]
    assert core.decide(_ev(proj, "edit", path="src/a.py", phase="prompt")) == ALLOW
    assert _edit(proj, "src/a.py")["decision"] == "deny"  # the pre_tool phase still guards


def test_env_orchestrator_is_guarded_without_a_team_command(proj, monkeypatch):
    monkeypatch.setenv("MB_ORCHESTRATOR", "1")
    assert _edit(proj, "src/a.py")["decision"] == "deny"
    assert (
        _shell(proj, "git commit -m x")["decision"] == "deny"
    )  # the state file with `seen` marks stays env-mode
    assert _edit(proj, "src/a.py")["decision"] == "deny"


def test_env_orchestrator_with_an_external_bank_guards_the_project_not_the_banks_parent(
    proj, tmp_path, monkeypatch
):
    bank = tmp_path / "elsewhere" / ".memory-bank"
    bank.mkdir(parents=True)
    monkeypatch.setenv("MB_ORCHESTRATOR", "1")
    monkeypatch.setenv("MB_PATH", str(bank))
    assert _edit(proj, "src/a.py")["decision"] == "deny"
    assert _edit(proj, str(tmp_path / "elsewhere" / "README.md"))["decision"] != "deny"


def test_subagent_is_always_allowed(proj):
    _register(proj)
    assert _edit(proj, "src/a.py", is_subagent=True) == ALLOW
    assert _shell(proj, "echo x > src/a.py", is_subagent=True) == ALLOW


def test_opt_outs_allow(proj, monkeypatch):
    _register(proj)
    assert _edit(proj, "src/a.py")["decision"] == "deny"
    (proj / ".memory-bank" / ".mb-config").write_text("team_guard=off\n", encoding="utf-8")
    assert _edit(proj, "src/a.py") == ALLOW
    (proj / ".memory-bank" / ".mb-config").unlink()
    monkeypatch.setenv("MB_TEAM_GUARD", "off")
    assert _edit(proj, "src/a.py") == ALLOW


@pytest.mark.parametrize("sub", ["status", "commit-check", "tier show", "known-red"])
def test_a_read_only_team_call_does_not_register_so_an_edit_is_allowed(proj, sub):
    assert _shell(proj, f"bash mb-team.sh --mb '{proj / '.memory-bank'}' {sub}") == ALLOW
    assert _edit(proj, "src/a.py") == ALLOW


def test_a_command_that_only_mentions_the_team_script_does_not_register(proj):
    assert _shell(proj, "rg -n mb-team.sh commands/team.md") == ALLOW
    assert _edit(proj, "src/a.py") == ALLOW


@pytest.mark.parametrize("bad", [None, "x", [], 7, {"tool": "shell", "command": 5, "cwd": 3}, {}])
def test_malformed_events_fail_open(bad):
    assert core.decide(bad) == ALLOW


def test_an_internal_error_fails_open(proj, monkeypatch):
    _register(proj)

    def boom(*_a, **_k):
        raise RuntimeError("state is broken")

    monkeypatch.setattr(core, "orchestrator", boom)
    assert _edit(proj, "src/a.py") == ALLOW


def test_missing_rules_file_gives_no_context(proj, tmp_path):
    assert core.rules_text(lambda *_: True, "S", tmp_path / "none.md") == ""
    empty = tmp_path / "empty.md"
    empty.write_text("\n", encoding="utf-8")
    assert core.rules_text(lambda *_: True, "S", empty) == ""


def test_parallel_first_events_mark_a_key_once(proj, monkeypatch):
    real_save = core.save
    monkeypatch.setattr(core, "save", lambda p, d: (time.sleep(0.2), real_save(p, d))[1])
    wins: list[bool] = []
    threads = [
        threading.Thread(target=lambda: wins.append(core.once("P1", "rules"))) for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 1


def test_a_symlinked_state_dir_fails_open(proj, tmp_path):
    _register(proj)
    assert _edit(proj, "src/a.py")["decision"] == "deny"
    guard = tmp_path / "locks" / "team-guard"
    guard.rename(tmp_path / "moved")
    guard.symlink_to(tmp_path / "moved")
    with pytest.raises(OSError):
        core.state_dir()
    assert _edit(proj, "src/a.py") == ALLOW


def test_a_team_command_without_any_bank_registers_nothing(proj, tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    assert core.decide(_ev(bare, "shell", command="team status")) == ALLOW
    assert core.decide(_ev(bare, "edit", path="a.py")) == ALLOW


def test_main_reads_stdin_and_prints_the_decision(proj, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_ev(proj, "edit", path="src/a.py"))))
    core.main()
    assert json.loads(capsys.readouterr().out) == ALLOW  # not an orchestrator
    monkeypatch.setattr(sys, "stdin", io.StringIO("{broken"))
    core.main()
    assert json.loads(capsys.readouterr().out) == ALLOW


def _cli(payload: str, tmp_path: Path, **env: str) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    full.update(MB_LOCK_DIR=str(tmp_path / "locks"), **env)
    return subprocess.run(
        [sys.executable, str(CORE)],
        input=payload,
        capture_output=True,
        text=True,
        env=full,
        timeout=30,
    )


def test_cli_round_trip_prints_one_json_decision(proj, tmp_path):
    reg = _ev(proj, "shell", command=f"bash mb-team.sh --mb '{proj / '.memory-bank'}' next")
    assert json.loads(_cli(json.dumps(reg), tmp_path).stdout)["decision"] == "context"
    r = _cli(json.dumps(_ev(proj, "edit", path="src/a.py")), tmp_path)
    out = json.loads(r.stdout)
    assert (
        r.returncode == 0
        and out["decision"] == "deny"
        and "delegate this as a track" in out["message"]
    )
    sub = _cli(json.dumps(_ev(proj, "edit", path="src/a.py", is_subagent=True)), tmp_path)
    assert json.loads(sub.stdout) == ALLOW


@pytest.mark.parametrize("payload", ["", "not json", "[1, 2]", "null", "\xff"])
def test_cli_malformed_input_prints_allow_and_exits_zero(payload, tmp_path):
    r = _cli(payload, tmp_path)
    assert r.returncode == 0 and json.loads(r.stdout) == ALLOW


def _hook(proj: Path, tmp_path: Path, payload: dict) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    env["MB_LOCK_DIR"] = str(tmp_path / "locks")
    return subprocess.run(
        [sys.executable, str(GUARD)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def test_claude_hook_matches_the_core_decision_end_to_end(proj, tmp_path):
    base = {"hook_event_name": "PreToolUse", "session_id": "H1", "cwd": str(proj)}
    bank = proj / ".memory-bank"
    reg = _hook(
        proj,
        tmp_path,
        {
            **base,
            "tool_name": "Bash",
            "tool_input": {"command": f"bash mb-team.sh --mb '{bank}' next"},
        },
    )
    ctx = json.loads(reg.stdout)["hookSpecificOutput"]
    assert "additionalContext" in ctx and "permissionDecision" not in ctx

    edit = {**base, "tool_name": "Edit", "tool_input": {"file_path": "src/a.py"}}
    hooked = json.loads(_hook(proj, tmp_path, edit).stdout)["hookSpecificOutput"]
    via_core = json.loads(
        _cli(json.dumps(_ev(proj, "edit", "H1", path="src/a.py")), tmp_path).stdout
    )
    assert via_core["decision"] == "deny"
    assert (
        hooked["permissionDecision"] == "deny"
        and hooked["permissionDecisionReason"] == via_core["message"]
    )

    sub = _hook(proj, tmp_path, {**edit, "agent_id": "a1"})
    assert sub.returncode == 0 and sub.stdout.strip() == ""


def test_light_model_gets_no_commit_reminder(proj):
    _register(proj)
    assert _shell(proj, "git commit -m x", model="claude-opus-5-6") == ALLOW
    assert _shell(proj, "git commit -m x", model="gpt-6.3-astra")["decision"] == "deny"
