"""MBT-HERMESGUARD: the MB Team orchestrator guard and rules inside Hermes (fakes only, no live Hermes)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "hermes" / "memory-bank" / "team_guard.py"
spec = importlib.util.spec_from_file_location("hermes_mb_team_guard", MODULE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

REMINDER = "Orchestrator: update console and bank before you reply."


class Ctx:
    """The slice of Hermes's PluginContext the guard registers on."""

    def __init__(self):
        self.hooks = {}

    def register_hook(self, name, callback, **kwargs):
        self.hooks[name] = callback


def main_agent(sid):
    return types.SimpleNamespace(session_id=sid, _delegate_depth=0)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A real project (git tree + bank), the real core as the skill root, a private state dir."""
    for key in [k for k in os.environ if k.startswith("MB_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MB_LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setenv("MB_SKILLS_ROOT", str(ROOT))
    tree = tmp_path / "proj"
    (tree / ".memory-bank").mkdir(parents=True)
    (tree / "src").mkdir()
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    monkeypatch.chdir(tree)
    guard._pending.clear()
    monkeypatch.setattr(guard, "active_parent", lambda: main_agent("S1"))
    ctx = Ctx()
    guard.register(ctx)
    return types.SimpleNamespace(
        tree=tree, ctx=ctx, tool=ctx.hooks["pre_tool_call"], llm=ctx.hooks["pre_llm_call"]
    )


def team_call(env, sid="S1"):
    cmd = f"bash mb-team.sh --mb '{env.tree / '.memory-bank'}' next"
    return env.tool(tool_name="terminal", args={"command": cmd}, session_id=sid)


def fake_core(tmp_path, monkeypatch, body):
    root = tmp_path / "skill"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "mb_team_guard_core.py").write_text(body)
    monkeypatch.setenv("MB_SKILLS_ROOT", str(root))


def test_register_adds_the_pre_tool_call_and_pre_llm_call_hooks():
    ctx = Ctx()
    guard.register(ctx)
    assert set(ctx.hooks) == {"pre_tool_call", "pre_llm_call"}


def test_orchestrator_edit_into_the_tree_is_blocked_with_the_block_directive(env):
    assert team_call(env) is None
    for tool in ("write_file", "patch"):
        out = env.tool(tool_name=tool, args={"path": "src/a.py"}, session_id="S1")
        assert out["action"] == "block" and "delegate this as a track" in out["message"]


def test_orchestrator_may_edit_the_bank(env):
    team_call(env)
    path = str(env.tree / ".memory-bank" / "notes.md")
    assert env.tool(tool_name="write_file", args={"path": path}, session_id="S1") is None


def test_orchestrator_terminal_write_and_git_commit_are_blocked(env):
    team_call(env)
    out = env.tool(tool_name="terminal", args={"command": "echo x > src/a.py"}, session_id="S1")
    assert out["action"] == "block"
    out = env.tool(tool_name="terminal", args={"command": "git commit -m x"}, session_id="S1")
    assert out["action"] == "block" and "team commit" in out["message"]


def test_a_v4a_patch_naming_a_tree_file_is_blocked(env):
    team_call(env)
    body = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-a\n+b\n*** End Patch"
    out = env.tool(tool_name="patch", args={"mode": "patch", "patch": body}, session_id="S1")
    assert out["action"] == "block"


def test_terminal_workdir_decides_where_a_relative_write_lands(env):
    team_call(env)
    args = {"command": "echo x > a.py", "workdir": str(env.tree / "src")}
    assert env.tool(tool_name="terminal", args=args, session_id="S1")["action"] == "block"


def test_child_agent_is_allowed(env, monkeypatch):
    team_call(env)
    child = types.SimpleNamespace(session_id="S1", _delegate_depth=1)
    monkeypatch.setattr(guard, "active_parent", lambda: child)
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.llm(session_id="S1") is None


def test_unknown_caller_fails_open(env, monkeypatch):
    team_call(env)
    monkeypatch.setattr(guard, "active_parent", lambda: None)
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    monkeypatch.setattr(guard, "active_parent", lambda: main_agent("another"))
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    monkeypatch.setattr(
        guard, "active_parent", lambda: types.SimpleNamespace(session_id="S1", _delegate_depth="x")
    )
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None


def test_non_orchestrator_session_is_allowed_and_gets_no_rules(env):
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert (
        env.tool(tool_name="terminal", args={"command": "git commit -m x"}, session_id="S1") is None
    )
    assert env.llm(session_id="S1") is None


def test_rules_arrive_once_per_orchestrator_session_with_the_reminder(env):
    team_call(env)
    first = env.llm(session_id="S1")
    assert "MB Team orchestrator rules" in first["context"] and first["context"].endswith(REMINDER)
    assert env.llm(session_id="S1") is None
    assert team_call(env) is None and env.llm(session_id="S1") is None


def test_rules_reach_a_session_that_registered_through_a_tool_call_even_when_it_was_denied_first(
    env,
):
    team_call(env)
    env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1")
    assert env.llm(session_id="S1") is not None


def test_env_orchestrator_gets_the_rules_at_the_prompt_phase(env, monkeypatch):
    monkeypatch.setenv("MB_ORCHESTRATOR", "1")
    assert "MB Team orchestrator rules" in env.llm(session_id="S1")["context"]
    assert env.llm(session_id="S1") is None


def test_opt_out_disables_both_hooks(env, monkeypatch):
    team_call(env)
    monkeypatch.setenv("MB_TEAM_GUARD", "off")
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.llm(session_id="S1") is None


def test_bad_arguments_fail_open(env):
    team_call(env)
    for args in (None, "x", [], {"path": 5}, {"command": None}, {}):
        assert env.tool(tool_name="write_file", args=args, session_id="S1") is None
        assert env.tool(tool_name="terminal", args=args, session_id="S1") is None
    assert env.tool(tool_name="read_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="") is None
    assert env.tool() is None and env.llm() is None


def test_missing_core_allows(env, tmp_path, monkeypatch):
    monkeypatch.setenv("MB_SKILLS_ROOT", str(tmp_path / "nowhere"))
    monkeypatch.setattr(guard, "REPO_SKILL_ROOT", tmp_path / "nowhere")
    team_call(env)
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.llm(session_id="S1") is None


@pytest.mark.parametrize(
    "body",
    [
        "raise SystemExit(3)\n",
        "print('not json')\n",
        "print('[1]')\n",
        "import time\ntime.sleep(30)\n",
    ],
)
def test_core_crash_garbage_and_timeout_allow(env, tmp_path, monkeypatch, body):
    fake_core(tmp_path, monkeypatch, body)
    monkeypatch.setattr(guard, "TIMEOUT", 1)
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.llm(session_id="S1") is None


def test_a_fake_core_deny_becomes_the_block_directive_with_its_message(env, tmp_path, monkeypatch):
    fake_core(
        tmp_path,
        monkeypatch,
        "import json,sys\nev=json.load(sys.stdin)\n"
        "print(json.dumps({'decision':'deny','message':ev['tool']+':'+ev['path']+':'+str(ev['is_subagent'])}))\n",
    )
    out = env.tool(tool_name="write_file", args={"path": "x.py"}, session_id="S1")
    assert out == {"action": "block", "message": "write:x.py:False"}


def test_unexpected_error_inside_the_handler_fails_open(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(guard, "_decide", boom)
    assert env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1") is None
    assert env.llm(session_id="S1") is None


def test_sequence_team_call_then_denied_edit_then_rules_once(env):
    assert team_call(env) is None
    assert (
        env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1")["action"]
        == "block"
    )
    assert "MB Team orchestrator rules" in env.llm(session_id="S1")["context"]
    assert env.llm(session_id="S1") is None
    assert (
        env.tool(tool_name="write_file", args={"path": "src/a.py"}, session_id="S1")["action"]
        == "block"
    )
