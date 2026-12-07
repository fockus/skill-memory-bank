"""Is the orchestrator console behind the team's decisions? (the Stop reminder of hooks/mb-team-guard.py)

The decision state (`decisions`) covers what the orchestrator must act on — the track list, tier, deps,
files, finished or halted statuses (planned and the Workflow's working statuses count as one "open"),
verdicts, ADaPT stops, closed teams, open BLOCKED/HANDOVER entries and QUESTION entries of the board —
by content, never by counts; a Workflow's STATUS notes and working-status moves leave it unchanged.

One record per bank (host-local, under a lock): `own` = fingerprint of the orchestrator's part of the
console (all but the auto "## Tracks" block), `seen` = the decision state at the last Stop, `ack` = the
state the console reflects, `last` = per session the last reminder given. An edit of the console
acknowledges `seen` — what the orchestrator could see in that turn — never what arrived meanwhile. With no
record yet, a console newer than every team.json and the board counts as current (the old rule).
A broken record is rebuilt (the console counts as behind until it is edited again).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from mb_team_console import HEAD
from mb_team_guard_core import save, state_dir

OPEN = ("planned", "dispatched", "returned", "verifying", "reviewing", "fixing")
SKILL = Path(__file__).resolve().parent.parent
BOARD_TIMEOUT = 2.0  # seconds; a slower board skips the decision check of this Stop


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _board(bank: Path) -> dict:
    """Open board entries; bounded (BOARD_TIMEOUT s): the caller holds the record lock while it waits."""
    try:
        r = subprocess.run(["bash", str(SKILL / "scripts" / "mb-coord.sh"), "tracks", "--json", "--mb", str(bank)],
                           capture_output=True, text=True, timeout=BOARD_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("board read timed out") from exc
    try:
        board = json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        board = None
    if not isinstance(board, dict):
        raise RuntimeError("board unreadable")  # the decision check is skipped; never a silent "nothing open"
    return board


def decisions(bank: Path, teams: list[Path]) -> str:
    """Fingerprint of the decision state, by content."""
    facts = []
    for path in sorted(teams):
        team = json.loads(path.read_text(encoding="utf-8"))
        facts.append([path.parent.name, team.get("closed"), [
            [t.get("id"), t.get("tier"), t.get("deps"), t.get("files"),
             "open" if t.get("status") in OPEN else t.get("status"),
             {k: v for k, v in (t.get("verdict") or {}).items() if k != "at"}, t.get("adapt")]
            for t in team.get("tracks") or []]])
    text = (bank / "COORDINATION.md").read_text(encoding="utf-8") if (bank / "COORDINATION.md").exists() else ""
    questions = [ln for ln in text.splitlines() if ln.startswith("## QUESTION")]
    board = _board(bank)
    return _sha(json.dumps([facts, questions, board.get("open_blocked"), board.get("open_handover")],
                           sort_keys=True, default=str))


def own_part(console: Path) -> str:
    lines = console.read_text(encoding="utf-8").splitlines()
    if HEAD in lines:
        start = lines.index(HEAD)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = lines[:start] + lines[end:]
    return _sha("\n".join(lines))


def _newest(bank: Path, teams: list[Path]) -> float:
    changes = [p.stat().st_mtime for p in teams]
    if any(not json.loads(p.read_text()).get("closed") for p in teams) and (bank / "COORDINATION.md").exists():
        changes.append((bank / "COORDINATION.md").stat().st_mtime)
    return max(changes)


@contextlib.contextmanager
def _record(bank: Path, wait: float = 3.0):
    """The bank's record, read-modify-written under an exclusive lock; a broken one starts over. A lock
    still held after `wait` seconds yields None: the caller skips this Stop instead of hanging."""
    path = state_dir() / f"console-{_sha(str(bank.resolve()))}.json"
    fd = os.open(f"{path}.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield None
                    return
                time.sleep(0.1)
        try:
            data = json.loads(path.read_text()) if path.exists() else {}
            data = data if isinstance(data, dict) else {"broken": True}
        except ValueError:
            data = {"broken": True}
        yield data
        data.pop("broken", None)
        save(path, data)
    finally:
        os.close(fd)


def check(bank: Path, teams: list[Path], console: Path, sid: str, extra: str = "") -> tuple[bool, bool]:
    """(the console is behind, remind now). `extra` joins the reminder key (the line-cap state). Everything
    is read under the record lock. An unreadable board skips the decision check (the line cap still counts);
    a busy record skips this Stop."""
    with _record(bank) as rec:
        if rec is None:
            return False, False
        own = own_part(console) if console.exists() else None
        # Read under the lock: a Stop that waited records the state of now, never an older one. The two
        # sources (decisions, then change times) cannot be read atomically; this order errs only toward an
        # extra reminder (a change in between makes the console look older), never a lost decision.
        try:
            fp = decisions(bank, teams)
            newest = _newest(bank, teams)
        except (RuntimeError, OSError, ValueError):
            fp, newest = None, 0.0
        behind = False
        if fp is not None:
            if not rec or ("own" not in rec and not rec.get("broken")):  # first sighting: the timestamp rule
                current = own is not None and console.stat().st_mtime >= newest
                rec["ack"] = fp if current else None
            elif own != rec.get("own"):
                rec["ack"] = None if rec.get("broken") else rec.get("seen")  # what that turn could see
            rec["own"], rec["seen"] = own, fp
            behind = own is None or rec.get("ack") != fp
        key = f"{fp if behind else ''}:{extra}" if behind or extra else ""
        last = rec.setdefault("last", {})
        remind = bool(key) and last.get(sid) != key
        last[sid] = key  # only the last reminder counts: a state that comes back reminds again
    return behind, remind
