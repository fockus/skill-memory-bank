#!/usr/bin/env python3
"""MB Team orchestrator guard — Claude Code PreToolUse (Edit|Write|NotebookEdit|Bash) and Stop hook.

A thin wrapper over the host-neutral core (scripts/mb_team_guard_core.py, `decide(event)`): it maps the hook
payload to an event (`agent_id` -> is_subagent), turns the decision into hookSpecificOutput (deny, or the rules
as additionalContext) and owns the Stop reminder. The core decides, for an orchestrator session (a shell command
running `mb-team.sh` / `team ...`, or MB_ORCHESTRATOR=1), main thread only:
  - Edit/Write/NotebookEdit of a file inside the project tree but outside the bank is denied: the orchestrator
    delegates code as a track (`team track add <id> --followup …` after close).
  - A Bash command that writes there (see scripts/mb_team_guard_shell.py) is denied the same way.
  - `git commit` is denied once per distinct command with the board and a pointer to `team commit`.
  - The first allowed tool call carries references/team-orchestrator-rules.md as additionalContext (once per
    session); an ordinary session gets nothing.
Stop (here): blocks once per decision state when the console no longer matches the team's decisions, or is
over its line cap. Decisions (`decisions()`): the track list, tier/deps/files, finished or halted statuses
(planned and the Workflow's working statuses count as one "open"), verdicts, ADaPT stops, closed teams, the
board's BLOCKED/QUESTION entries and its open (un-ACKed) BLOCKED/HANDOVER — not the STATUS notes and status
moves a track Workflow posts. The
orchestrator's own part of the console (all but the auto "## Tracks" block) is fingerprinted: when it changes,
the current decision state counts as written down. Before the first such record the old rule applies
(console older than the newest team.json / board change).
Opt-out: MB_TEAM_GUARD=off, or `team_guard=off` in <bank>/.mb-config. Any error fails open.
State: $MB_LOCK_DIR (default /tmp/mb-locks-<uid>)/team-guard/<session>.json — host-local, never in git.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
from mb_team_console import HEAD  # noqa: E402
from mb_team_guard_core import (  # noqa: E402
    OFF,
    decide,
    once,
    orchestrator,
    save,  # noqa: E402,F401  (kept importable from the hook: tests patch it here)
    state_dir,
)
from mb_team_rules import context_output  # noqa: E402

TOOLS = {
    "Edit": "edit",
    "MultiEdit": "edit",
    "NotebookEdit": "edit",
    "Write": "write",
    "Bash": "shell",
}


def user_dir(bank: Path) -> Path:
    """users/<nick> of a multi-user bank (resolved by scripts/_lib_users.sh), else the bank."""
    if not (bank / "users").is_dir():
        return bank
    lib = SKILL / "scripts" / "_lib_users.sh"
    res = subprocess.run(
        ["bash", "-c", '. "$1" && mb_user_dir "$2"', "_", str(lib), str(bank)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    out = res.stdout.strip()
    return Path(out) if res.returncode == 0 and out else bank

def to_event(payload: dict) -> dict:
    ti = payload.get("tool_input") or {}
    return {
        "tool": TOOLS.get(str(payload.get("tool_name")), "none"),
        "path": ti.get("file_path") or ti.get("notebook_path") or "",
        "command": ti.get("command") or "",
        "cwd": str(payload.get("cwd") or os.getcwd()),
        "session_id": str(payload.get("session_id") or ""),
        "is_subagent": bool(payload.get("agent_id")),
        "phase": "pre_tool",
    }


def on_pre_tool(payload: dict) -> None:
    out = decide(to_event(payload))
    if out["decision"] == "deny":
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": out["message"],
                    }
                }
            )
        )
    elif out["decision"] == "context":
        print(context_output(out["message"]))


OPEN = ("planned", "dispatched", "returned", "verifying", "reviewing", "fixing")
ASKS = ("## BLOCKED", "## QUESTION")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def decisions(bank: Path, teams: list[Path]) -> str:
    """Fingerprint of what the orchestrator must decide on; a Workflow's progress notes leave it unchanged."""
    facts = []
    for path in sorted(teams):
        team = json.loads(path.read_text(encoding="utf-8"))
        facts.append([path.parent.name, team.get("closed"), [
            [t.get("id"), t.get("tier"), t.get("deps"), t.get("files"),
             "open" if t.get("status") in OPEN else t.get("status"),
             (t.get("verdict") or {}).get("decision"), bool(t.get("adapt"))]
            for t in team.get("tracks") or []]])
    board = bank / "COORDINATION.md"
    asks = sum(ln.startswith(ASKS) for ln in board.read_text(encoding="utf-8").splitlines()) if board.exists() else 0
    return _sha(json.dumps([facts, asks, _open_entries(bank)], sort_keys=True, default=str))


def _open_entries(bank: Path) -> list:
    """Open BLOCKED and HANDOVER entries (no ACK yet): each asks the orchestrator to act (widen files, ACK)."""
    r = subprocess.run(["bash", str(SKILL / "scripts" / "mb-coord.sh"), "tracks", "--json", "--mb", str(bank)],
                       capture_output=True, text=True, timeout=10)
    try:
        board = json.loads(r.stdout) if r.returncode == 0 else {}
    except ValueError:
        board = {}
    return [len(board.get("open_blocked") or []), len(board.get("open_handover") or [])]


def own_part(console: Path) -> str:
    """The orchestrator's part of the console: everything but the auto track lines `track set` writes."""
    lines = console.read_text(encoding="utf-8").splitlines()
    if HEAD in lines:
        start = lines.index(HEAD)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = lines[:start] + lines[end:]
    return _sha("\n".join(lines))


def stale(bank: Path, teams: list[Path], console: Path, newest: float, fp: str) -> bool:
    """Does the console lag the team's decisions? Records the decision state each time the orchestrator's
    part of the console changes (host-local state, one file per bank)."""
    if not console.exists():
        return True
    record = state_dir() / f"console-{_sha(str(bank.resolve()))}.json"
    own = own_part(console)
    saved = json.loads(record.read_text()) if record.exists() else None
    if saved and saved.get("own") == own:
        return saved.get("fp") != fp
    if not saved and console.stat().st_mtime < newest:
        return True  # nothing recorded yet: the old timestamp rule
    save(record, {"own": own, "fp": fp})
    return False


def on_stop(payload: dict, sid: str, st: dict) -> None:
    if payload.get("stop_hook_active"):
        return
    bank = Path(st["bank"])
    teams = list((bank / "reports").glob("*/team.json"))
    if not teams:
        return
    changes = [p.stat().st_mtime for p in teams]
    if (
        any(not json.loads(p.read_text()).get("closed") for p in teams)
        and (bank / "COORDINATION.md").exists()
    ):
        changes.append((bank / "COORDINATION.md").stat().st_mtime)
    console = user_dir(bank) / "orchestrator-console.md"
    fp = decisions(bank, teams)
    why = []
    if stale(bank, teams, console, max(changes), fp):
        why.append(
            "orchestrator-console.md lags the team's decisions (a track finished or halted, a verdict, an "
            "ADaPT stop, a BLOCKED/QUESTION entry, or a hand edit): update Open questions, Running, Next and "
            "Unrecorded decisions (track lines are written by `track set`)"
        )
    cap = subprocess.run(
        ["bash", str(SKILL / "scripts" / "mb-console.sh"), "check", "--mb", str(bank)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if cap.returncode == 1:
        why.append(cap.stderr.strip())
    if why and once(sid, f"stop:{fp}:{cap.returncode}"):  # once per decision state
        print(json.dumps({"decision": "block", "reason": "MB Team console: " + "; ".join(why)}))


def main() -> None:
    if os.environ.get("MB_TEAM_GUARD", "on").lower() in OFF:
        return
    payload = json.loads(sys.stdin.read() or "{}")
    if not isinstance(payload, dict):
        return
    event, sid = payload.get("hook_event_name"), str(payload.get("session_id") or "")
    if event == "PreToolUse":
        on_pre_tool(payload)
    elif event == "Stop" and sid and not payload.get("agent_id"):
        st = orchestrator(sid, str(payload.get("cwd") or os.getcwd()))
        if st:
            on_stop(payload, sid, st)


if __name__ == "__main__":
    with contextlib.suppress(Exception):  # a guard must never break the host session
        main()
    sys.exit(0)
