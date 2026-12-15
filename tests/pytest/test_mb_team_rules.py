"""AGR-106: the orchestrator rules ship as references/team-orchestrator-rules.md and the MB Team guard
injects them once per orchestrator session (hookSpecificOutput.additionalContext); never for others."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from test_mb_team_orchestration import _demo, _edit, _hook

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "references" / "team-orchestrator-rules.md"


def _bash(bank: Path, cmd: str, sid: str = "S1", **extra) -> dict:
    return {
        "hook_event_name": "PreToolUse",
        "session_id": sid,
        "cwd": str(bank.parent),
        "tool_name": "Bash",
        "tool_input": {"command": cmd},
        **extra,
    }


def _context(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    out = r.stdout.strip()
    if out in ("", "{}"):
        return ""
    return json.loads(out)["hookSpecificOutput"].get("additionalContext", "")


def _register_raw(
    tmp_path: Path, bank: Path, sid: str = "S1", **env: str
) -> subprocess.CompletedProcess:
    return _hook(tmp_path, _bash(bank, f"bash mb-team.sh --mb '{bank}' next", sid), **env)


def test_reference_exists_and_is_compact():
    lines = RULES.read_text(encoding="utf-8").splitlines()
    assert 0 < len(lines) <= 60
    text = "\n".join(lines)
    for fact in (
        "team track add",
        "team commit",
        "scriptPath",
        "mb-coord.sh active",
        "pipeline.yaml",
    ):
        assert fact in text, fact


def test_orchestrator_session_gets_the_rules_exactly_once(tmp_path):
    bank = _demo(tmp_path)
    first = _context(_register_raw(tmp_path, bank))
    assert first == RULES.read_text(encoding="utf-8").strip()
    assert _context(_register_raw(tmp_path, bank)) == ""
    assert _context(_hook(tmp_path, _bash(bank, "git status"))) == ""
    assert _context(_hook(tmp_path, _edit(bank, bank / "progress.md"))) == ""


def test_rules_arrive_on_a_bank_edit_when_the_first_event_is_an_edit(tmp_path):
    bank = _demo(tmp_path)
    r = _hook(tmp_path, _edit(bank, bank / "progress.md", sid="S5"), MB_ORCHESTRATOR="1")
    assert "orchestrator" in _context(r).lower()
    assert (
        _context(_hook(tmp_path, _edit(bank, bank / "progress.md", sid="S5"), MB_ORCHESTRATOR="1"))
        == ""
    )


def test_env_orchestrator_gets_the_rules_once_and_stays_guarded(tmp_path):
    bank = _demo(tmp_path)
    env = {"MB_ORCHESTRATOR": "1"}
    assert _context(_hook(tmp_path, _bash(bank, "git status", "S9"), **env)) != ""
    assert _context(_hook(tmp_path, _bash(bank, "git status", "S9"), **env)) == ""
    denied = _hook(tmp_path, _bash(bank, "echo x >> f/x.txt", "S9"), **env)
    assert json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_denied_call_does_not_use_up_the_rules(tmp_path):
    bank = _demo(tmp_path)
    env = {"MB_ORCHESTRATOR": "1"}
    denied = _hook(tmp_path, _edit(bank, bank.parent / "f" / "x.txt", sid="S3"), **env)
    assert "additionalContext" not in denied.stdout
    assert _context(_hook(tmp_path, _bash(bank, "git status", "S3"), **env)) != ""


def test_ordinary_sessions_never_get_the_rules(tmp_path):
    bank = _demo(tmp_path)
    for payload in (
        _bash(bank, "git status", "O1"),
        _bash(bank, "ls", "O1"),
        _edit(bank, bank / "progress.md", sid="O1"),
        _bash(bank, "echo hi", "O1", agent_id="sub-1"),
    ):
        assert _context(_hook(tmp_path, payload)) == ""
    _register_raw(tmp_path, bank, "S1")
    assert _context(_hook(tmp_path, _bash(bank, "git status", "O2"))) == ""  # another session
    assert (
        _context(_hook(tmp_path, _bash(bank, "git status", "S1", agent_id="sub-1"))) == ""
    )  # a subagent


def test_opt_out_disables_the_rules(tmp_path):
    bank = _demo(tmp_path)
    assert _context(_register_raw(tmp_path, bank, "T1", MB_TEAM_GUARD="off")) == ""
    assert (
        _context(
            _hook(
                tmp_path, _bash(bank, "git status", "T2"), MB_TEAM_GUARD="off", MB_ORCHESTRATOR="1"
            )
        )
        == ""
    )
    (bank / ".mb-config").write_text("team_guard=off\n", encoding="utf-8")
    assert _context(_register_raw(tmp_path, bank, "T3")) == ""
    assert _context(_hook(tmp_path, _bash(bank, "git status", "T4"), MB_ORCHESTRATOR="1")) == ""


def test_team_command_links_the_reference():
    text = (ROOT / "commands" / "team.md").read_text(encoding="utf-8")
    assert "references/team-orchestrator-rules.md" in text


def test_rules_module_fails_open_when_the_reference_is_missing(tmp_path):
    sys.path.insert(0, str(ROOT / "hooks"))
    import mb_team_rules

    assert mb_team_rules.rules_output(lambda *_: True, "S", tmp_path / "missing.md") == ""


def test_a_command_that_only_mentions_mb_team_sh_does_not_make_an_orchestrator(tmp_path):
    bank = _demo(tmp_path)
    code = bank.parent / "f" / "x.txt"
    for cmd in ("rg -n mb-team.sh commands/team.md", "echo mb-team.sh status", "grep -r 'mb-team.sh' ."):
        assert _context(_hook(tmp_path, _bash(bank, cmd, "M1"))) == ""
    quoted = f'bash "{ROOT}/scripts/mb-team.sh" --mb \'{bank}\' next'  # a real driving call still registers
    assert "orchestrator" in _context(_hook(tmp_path, _bash(bank, quoted, "M2"))).lower()
    r = _hook(tmp_path, _edit(bank, code, sid="M1"))
    assert "permissionDecision" not in r.stdout and _context(r) == ""


def test_explicit_mb_bank_with_team_guard_off_gets_no_rules(tmp_path):
    bank = _demo(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (bank / ".mb-config").write_text("team_guard=off\n", encoding="utf-8")
    payload = _bash(bank, f"bash mb-team.sh --mb '{bank}' next", "X1")
    payload["cwd"] = str(other)  # project A (no bank) runs a command against bank B
    assert _context(_hook(tmp_path, payload)) == ""
    (bank / ".mb-config").write_text("team_guard=on\n", encoding="utf-8")
    assert "orchestrator" in _context(_hook(tmp_path, payload, MB_ORCHESTRATOR="")).lower()


def test_parallel_first_events_inject_the_rules_once(tmp_path, monkeypatch):
    import importlib.util
    import threading
    import time

    monkeypatch.setenv("MB_LOCK_DIR", str(tmp_path / "locks"))
    spec = importlib.util.spec_from_file_location("mb_team_guard_mod", ROOT / "hooks" / "mb-team-guard.py")
    sys.path.insert(0, str(ROOT / "hooks"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    real_save = guard.save
    monkeypatch.setattr(guard, "save", lambda p, d: (time.sleep(0.2), real_save(p, d))[1])
    wins: list[bool] = []
    threads = [threading.Thread(target=lambda: wins.append(guard.once("P1", "rules"))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 1
