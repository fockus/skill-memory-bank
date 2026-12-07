"""Pi's login is checked and refreshed OUTSIDE the sandbox before a run (scripts/mb_team_pi_login.py): inside,
auth.json stays read-only. No real Pi and no network: subprocess.run is replaced."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import mb_team_pi_login as login  # noqa: E402

ARGV = ["perl", "-e", "alarm 3600; exec @ARGV", "env", "-u", "OPENAI_API_KEY", "pi", "--mode", "json", "-p"]


def _fake(monkeypatch, code: int, out: dict):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, code, json.dumps(out), "")

    monkeypatch.setattr(login.subprocess, "run", run)
    monkeypatch.setattr(login.shutil, "which", lambda exe: f"/bin/{exe}")
    return calls


def test_a_ready_login_is_checked_outside_with_the_run_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "should-not-leak")
    calls = _fake(monkeypatch, 0, {"status": "ready", "provider": "openai", "authType": "oauth"})
    assert login.ensure(ARGV, "openai", "gpt-6.2-sol", "/a/agent") == ""
    cmd, kw = calls[0]
    assert cmd == ["/bin/pi", "auth", "check", "--provider", "openai", "--model", "gpt-6.2-sol", "--json"]
    assert kw["env"]["PI_CODING_AGENT_DIR"] == "/a/agent" and "OPENAI_API_KEY" not in kw["env"]
    assert kw["timeout"] and "--credentials" not in cmd  # never asks for the secret


def test_a_login_that_is_not_ready_blocks_before_the_run(monkeypatch):
    _fake(monkeypatch, 1, {"status": "not_ready", "provider": "openai", "reason": "credentials_not_configured"})
    why = login.ensure(ARGV, "openai", "gpt-6.2-sol", "/a/agent")
    assert "not_ready" in why and "pi auth login openai" in why


def test_no_real_pi_in_the_command_means_no_check(monkeypatch):
    calls = _fake(monkeypatch, 0, {})
    assert login.ensure(["sh", "-s", "openai"], "openai", "m", "/a/agent") == "" and calls == []


def test_a_refresh_pi_had_to_do_inside_is_named():
    out = '{"type":"message_end","message":{"errorMessage":"Credential store modify failed for openai: EPERM"}}'
    assert "refresh its login" in login.inside_refresh(out)
    assert login.inside_refresh('{"type":"agent_end"}') == ""
