"""Pi's login, checked and refreshed OUTSIDE the sandbox before a run (mb_team_pi_run.py).

Inside the sandbox Pi's auth.json is read-only; Pi writes it only to refresh an expired OAuth token. So
the launcher builds ONE launch plan (`plan`): `pi_command` must be `[perl -e 'alarm N; exec @ARGV']
[env|/usr/bin/env -u NAME …] pi …` — anything else is refused — Pi becomes one absolute path, and one
environment (the `-u` names dropped, the run's TMPDIR and agent dir) serves both the check and the run.
`ensure` runs `<pi> auth check --provider P --model M --json` with that plan (cwd = the tree): it
refreshes an expired token and prints a status, never the credential. Only exit 0 with a JSON object
whose status is "ready" lets the run start; anything else (another status, junk, a timeout) blocks it,
with a reason built from known codes only — nothing Pi printed reaches the reason.
A token that expires during a long run makes Pi fail inside; `inside_refresh` finds that in Pi's error
events and its stderr, never in the model's answer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

TIMEOUT = 120  # seconds: a token refresh is one HTTPS round trip
MARK = "Credential store modify failed"
_ALARM = re.compile(r"^alarm \d+; exec @ARGV$")
_STATES = {"not_ready": "not ready", "invalid": "invalid"}
_REASONS = {"credentials_not_configured": "no credentials", "expired": "expired", "refresh_failed": "refresh failed"}
SHAPE = "pi_command must run pi, optionally behind `perl -e 'alarm N; exec @ARGV'` and `env -u NAME`"


def plan(argv: list[str], env: dict) -> tuple[list[str], int, dict]:
    """(argv with Pi as an absolute path, Pi's index, the environment the run and the check share).
    Raises ValueError for any other form of the command."""
    i = 0
    if argv and os.path.basename(argv[0]) == "perl":
        if len(argv) < 3 or argv[1] != "-e" or not _ALARM.match(argv[2]):
            raise ValueError(SHAPE)
        i = 3
    unset: list[str] = []
    if i < len(argv) and argv[i] in ("env", "/usr/bin/env"):
        i += 1
        while i + 1 < len(argv) and argv[i] == "-u":
            unset.append(argv[i + 1])
            i += 2
    if i >= len(argv) or os.path.basename(argv[i]) != "pi" or "=" in argv[i]:
        raise ValueError(SHAPE)
    env = {k: v for k, v in env.items() if k not in unset}
    exe = argv[i] if os.path.isabs(argv[i]) else shutil.which(argv[i], path=env.get("PATH"))
    if not exe or not os.access(exe, os.X_OK):
        raise ValueError(f"{argv[i]}: not found or not executable")
    return [*argv[:i], os.path.abspath(exe), *argv[i + 1:]], i, env


def ensure(pi: str, provider: str, model: str, env: dict, cwd: str) -> str:
    """"" when the login is ready (refreshed if it had expired); else why the run must not start."""
    fix = f"run `pi auth login {provider}`"
    try:
        r = subprocess.run([pi, "auth", "check", "--provider", provider, "--model", model, "--json"],
                           capture_output=True, timeout=TIMEOUT, env=env, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Pi login check for {provider} did not finish ({type(exc).__name__}): {fix}"
    try:
        info = json.loads(r.stdout.decode("utf-8", errors="strict"))
    except ValueError:
        info = None
    if not isinstance(info, dict):
        return f"Pi login check for {provider} gave no status: {fix}"
    if r.returncode == 0 and info.get("status") == "ready":
        return ""
    state = _STATES.get(info.get("status"), "not ready")
    why = _REASONS.get(info.get("reason"))
    return f"Pi login for {provider} is {state}{f' ({why})' if why else ''}: {fix}"


def inside_refresh(output: str, stderr: str) -> str:
    """Why the run failed when Pi had to refresh its login inside the sandbox; "" otherwise. Only Pi's
    error fields (message.errorMessage, finalError) and its stderr count — never the model's text."""
    hit = MARK in stderr
    for line in output.splitlines():
        try:
            e = json.loads(line) if line.lstrip().startswith("{") else None
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        hit = hit or MARK in str(msg.get("errorMessage") or "") or MARK in str(e.get("finalError") or "")
    if not hit:
        return ""
    return ("Pi had to refresh its login inside the sandbox (auth.json is read-only there): the token expired "
            "during the run; run it again — the launcher refreshes the login first")
