"""Every registered hook finishes inside its registered timeout (Stage 9).

Each file-backed command of `settings/hooks.json` runs once from this checkout with a representative
payload for its event, in an empty project and a throwaway HOME; a hook without a `timeout` gets the
host default (60 s). A hook that outruns its budget is killed by the host and its work is lost.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOKS_JSON = REPO_ROOT / "settings" / "hooks.json"
DEFAULT_TIMEOUT = 60
HOOK_PATH = re.compile(r"~/\.claude/(?:skills/memory-bank/)?hooks/(\S+)")


def _payload(event: str, matcher: str | None, cwd: Path) -> dict:
    base = {
        "session_id": "budget-test",
        "hook_event_name": event,
        "cwd": str(cwd),
        "transcript_path": str(cwd / "missing.jsonl"),
    }
    tool = (matcher or "Bash").split("|")[0]
    tool_input = (
        {"command": "ls"}
        if tool == "Bash"
        else {
            "file_path": str(cwd / "a.py"),
            "content": "x = 1\n",
            "old_string": "",
            "new_string": "x = 1\n",
            "prompt": "hi",
            "pattern": "foo",
        }
    )
    extra = {
        "PreToolUse": {"tool_name": tool, "tool_input": tool_input},
        "PostToolUse": {
            "tool_name": tool,
            "tool_input": tool_input,
            "tool_response": {"success": True},
        },
        "UserPromptSubmit": {"prompt": "hello"},
        "SessionStart": {"source": matcher.split("|")[0] if matcher else "startup"},
        "SessionEnd": {"reason": "other"},
        "PreCompact": {"trigger": "manual", "custom_instructions": ""},
        "Stop": {"stop_hook_active": False},
    }
    return {**base, **extra.get(event, {})}


def _registered() -> list[tuple[str, str | None, str, int]]:
    hooks = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    out = []
    for event, entries in hooks.items():
        for entry in entries:
            for hook in entry["hooks"]:
                command = hook["command"].split(" # ")[0]
                if HOOK_PATH.search(command):
                    out.append(
                        (event, entry.get("matcher"), command, hook.get("timeout", DEFAULT_TIMEOUT))
                    )
    return out


REGISTERED = _registered()


def test_every_file_hook_is_found() -> None:
    assert len(REGISTERED) >= 20
    assert any("mb-phase-context.sh" in c for _, _, c, _ in REGISTERED)


@pytest.mark.parametrize(
    "event,matcher,command,timeout",
    REGISTERED,
    ids=[f"{e}:{HOOK_PATH.search(c).group(1)}" for e, _, c, _ in REGISTERED],
)
def test_registered_hook_finishes_inside_its_timeout(
    tmp_path: Path, event: str, matcher: str | None, command: str, timeout: int
) -> None:
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    local = HOOK_PATH.sub(lambda m: str(REPO_ROOT / "hooks" / m.group(1)), command)
    env = {
        **os.environ,
        "HOME": str(home),
        "CLAUDE_PROJECT_DIR": str(project),
        "MB_PHASE_STATE_DIR": str(tmp_path / "phase"),
        "MB_AUTO_UPDATE": "off",
        "MB_VERSION_CHECK_CACHE": str(tmp_path / "version.json"),
    }

    started = time.monotonic()
    proc = subprocess.run(
        ["bash", "-c", local],
        input=json.dumps(_payload(event, matcher, project)),
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout + 5,
        check=False,
    )
    elapsed = time.monotonic() - started

    assert elapsed < timeout, f"{command}: {elapsed:.1f}s >= {timeout}s"
    assert proc.returncode in (0, 2), proc.stderr[-500:]
