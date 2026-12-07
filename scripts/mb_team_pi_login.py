"""Pi's login, checked and refreshed OUTSIDE the sandbox before a run (mb_team_pi_run.py).

Inside the sandbox Pi's auth.json is read-only. Pi writes it only to refresh an expired OAuth token, so the
launcher first runs `pi auth check --provider P --model M --json` with the run's environment (same agent
dir, the variables the command's `env -u` drops): it refreshes an expired token and prints a status, never
the credential. A login that is not ready ends the run BLOCKED before any model call. A token that expires
during a long run still makes Pi fail inside ("Credential store modify failed"): `inside_refresh` names it,
and the next run refreshes first. Only a real `pi` in the command is checked (test stubs are not).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

TIMEOUT = 120  # seconds: a token refresh is one HTTPS round trip
MARK = "Credential store modify failed"


def _env(argv: list[str], agent_dir: str) -> dict:
    env = {**os.environ, "PI_CODING_AGENT_DIR": agent_dir}
    if "env" in argv:  # the variables the command's own `env -u NAME` drops
        tail = argv[argv.index("env") + 1:]
        for i, tok in enumerate(tail[:-1]):
            if tok == "-u":
                env.pop(tail[i + 1], None)
    return env


def ensure(argv: list[str], provider: str, model: str, agent_dir: str) -> str:
    """"" when the login is ready (refreshed if it had expired); else why the run must not start."""
    exe = next((a for a in argv if os.path.basename(a) == "pi"), None)
    if not exe:
        return ""
    cmd = [shutil.which(exe) or exe, "auth", "check", "--provider", provider, "--model", model, "--json"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=_env(argv, agent_dir))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Pi login check for {provider} failed ({type(exc).__name__}): run `pi auth check --provider {provider}`"
    if r.returncode == 0:
        return ""
    try:
        info = json.loads(r.stdout)
    except ValueError:
        info = {}
    state = " ".join(str(info.get(k)) for k in ("status", "reason") if info.get(k)) or f"exit {r.returncode}"
    return f"Pi login for {provider} is not ready ({state}): run `pi auth login {provider}`"


def inside_refresh(output: str) -> str:
    """Why a run failed when Pi had to refresh its login inside the sandbox; "" otherwise."""
    if MARK not in output:
        return ""
    return ("Pi had to refresh its login inside the sandbox (auth.json is read-only there): the token expired "
            "during the run; run it again — the launcher refreshes the login first")
