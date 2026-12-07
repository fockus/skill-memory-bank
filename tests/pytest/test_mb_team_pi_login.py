"""Pi's login is checked and refreshed OUTSIDE the sandbox before a run (scripts/mb_team_pi_login.py), with
the same Pi binary and environment as the run; inside, auth.json stays read-only. A local executable
stand-in for Pi (tests/fixtures/pi-double/pi) answers `auth check`: no real Pi, no network."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_pi_login as login  # noqa: E402
from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402

DOUBLE = ROOT / "tests" / "fixtures" / "pi-double" / "pi"
REAL = sys.platform == "darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK)
SECRET = "sk-CONTROL-SECRET-123"
ANSWER = """printf '%s\\n' '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"done"}]}}'\n"""


def _bank(tmp_path: Path) -> Path:
    cfg = ("version: 1\nteam:\n  tiers:\n    pi_command: perl -e 'alarm 3600; exec @ARGV' env -u OPENAI_API_KEY "
           "pi {provider} < {prompt} > {out} 2>&1\n")
    bank = _tiered(tmp_path, cfg, A="simple")
    (bank.parent / "a").mkdir()
    return bank


def _launch(bank: Path, role: str, script: str, tag: str, env: dict) -> subprocess.CompletedProcess:
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True, exist_ok=True)
    Path(f"{rdir}/{tag}.prompt.md").write_text(script, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_pi_run.py"), "--mb", str(bank), "--topic", "demo",
         "--track", "A", "--role", role, "--stem", f"{rdir}/{tag}"],
        capture_output=True, text=True, cwd=bank.parent,
        env={**os.environ, "PATH": f"{DOUBLE.parent}{os.pathsep}{os.environ['PATH']}", "OPENAI_API_KEY": "from-shell",
             **env},
    )


def _log(path: Path) -> list[list[str]]:
    return [ln.split("|") for ln in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_the_check_and_the_run_use_one_pi_and_one_environment(tmp_path):
    if not REAL:
        pytest.skip("the writer run needs macOS sandbox-exec")
    bank = _bank(tmp_path)
    report = bank / next(t for t in _team(bank)["tracks"] if t["id"] == "A")["report"]
    report.parent.mkdir(parents=True, exist_ok=True)
    log = bank.parent / "a" / "double.log"  # the writer may write its globs
    r = _launch(bank, "executor", f"printf 'Files\\nSTATUS: DONE\\n' > '{report}'\n" + ANSWER, "e1",
                {"PI_DOUBLE_LOG": str(log)})
    assert r.returncode == 0, r.stdout + r.stderr
    (kind1, *check), (kind2, *run) = _log(log)
    assert (kind1, kind2) == ("check", "run")
    assert check == run  # argv0, agent dir, TMPDIR, cwd and the dropped key: the very same
    assert check[0] == str(DOUBLE) and check[4] == ""  # Pi by absolute path; OPENAI_API_KEY dropped by `env -u`


def test_a_check_without_a_status_blocks_and_never_runs_pi(tmp_path):
    bank = _bank(tmp_path)
    log = tmp_path / "double.log"
    for out in ("garbage", "null", "[1]", '{"status":"ready"} trailing'):
        r = _launch(bank, "verifier", "echo ran\n", f"v{len(_log(log))}", {"PI_DOUBLE_LOG": str(log),
                                                                          "PI_DOUBLE_CHECK": out})
        assert r.returncode == 1 and "gave no status" in r.stdout, out
    assert [k for k, *_ in _log(log)] == ["check"] * 4  # never a run after a broken check


def test_a_ready_status_with_a_failing_exit_or_another_status_blocks(tmp_path):
    bank = _bank(tmp_path)
    for i, (out, rc) in enumerate(((('{"status":"ready"}'), "1"), ('{"status":"not_ready"}', "0"))):
        r = _launch(bank, "verifier", "echo ran\n", f"s{i}", {"PI_DOUBLE_CHECK": out, "PI_DOUBLE_CHECK_RC": rc})
        assert r.returncode == 1 and "is not ready: run `pi auth login opencode-go`" in r.stdout


def test_what_pi_printed_never_reaches_the_reason_or_the_track_note(tmp_path):
    bank = _bank(tmp_path)
    bad = json.dumps({"status": SECRET, "reason": SECRET, "provider": "openai"})
    r = _launch(bank, "verifier", "echo ran\n", "x", {"PI_DOUBLE_CHECK": bad, "PI_DOUBLE_CHECK_RC": "1"})
    assert r.returncode == 1 and "is not ready: run `pi auth login opencode-go`" in r.stdout
    team = (bank / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    assert SECRET not in r.stdout + r.stderr + team
    known = json.dumps({"status": "not_ready", "reason": "credentials_not_configured"})
    r = _launch(bank, "verifier", "echo ran\n", "y", {"PI_DOUBLE_CHECK": known, "PI_DOUBLE_CHECK_RC": "1"})
    assert "not ready (no credentials)" in r.stdout


def test_only_a_bare_pi_on_the_launcher_path_is_planned():
    env = {"PATH": str(DOUBLE.parent), "K": "v"}
    argv, at, plan_env, wait = login.plan(["perl", "-e", "alarm 9; exec @ARGV", "env", "-u", "K", "pi", "-p"], env)
    assert argv[at] == str(DOUBLE) and "K" not in plan_env and wait == 9  # the check never outlives the alarm
    assert login.plan(["pi", "-p"], env)[3] == login.TIMEOUT
    for alarm in ("010", "0", "-5", "9.5"):  # Perl would read 010 as octal 8, and 0 means no alarm at all
        with pytest.raises(ValueError):
            login.plan(["perl", "-e", f"alarm {alarm}; exec @ARGV", "pi"], env)
    for bad in (["env", "K=v", "pi"], ["sh", "-c", "pi -p"], ["sh", "pi"], ["perl", "-e", "system 1", "pi"],
                ["env", "-i", "pi"], ["pi-wrapper"], ["/usr/bin/env", "-u"], [str(DOUBLE)], ["./pi"], ["bin/pi"]):
        with pytest.raises(ValueError):
            login.plan(bad, env)
    for pinned in ("PATH", "PI_CODING_AGENT_DIR", "TMPDIR", "HOME"):
        with pytest.raises(ValueError, match=pinned):
            login.plan(["env", "-u", pinned, "pi"], env)
    with pytest.raises(ValueError, match="not found"):
        login.plan(["pi"], {"PATH": "/nonexistent"})


def test_a_check_answer_of_the_wrong_types_blocks(tmp_path):
    bank = _bank(tmp_path)
    for i, out in enumerate(('{"status":[]}', '{"status":"not_ready","reason":{"k":1}}', '{"status":{"x":1}}')):
        r = _launch(bank, "verifier", "echo ran\n", f"t{i}", {"PI_DOUBLE_CHECK": out, "PI_DOUBLE_CHECK_RC": "1"})
        assert r.returncode == 1 and "is not ready: run `pi auth login opencode-go`" in r.stdout, out


def test_a_refresh_inside_is_read_from_pi_errors_never_from_the_answer():
    quoted = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "the log says Credential store modify failed"}]}})
    assert login.inside_refresh(quoted, "") == ""
    failed = json.dumps({"type": "message_end", "message": {"errorMessage": "Credential store modify failed for x"}})
    assert "refresh its login" in login.inside_refresh(failed, "")
    assert "refresh its login" in login.inside_refresh("", "Error: Credential store modify failed")
    assert "refresh its login" in login.inside_refresh(json.dumps({"finalError": "Credential store modify failed"}), "")
