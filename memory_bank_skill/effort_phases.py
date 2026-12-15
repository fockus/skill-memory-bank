"""Per-task phase time, counters and the Stage-7 gate share for `mb-effort-report.sh`.

Time model. Each stream (main session, every subagent) is walked as a series of
gaps between consecutive events; a gap belongs to the event that ends it:

* ending at a ``tool_use`` — the model wrote that call: the call's phase;
* ending at a ``tool_result`` — the tool ran: the call's phase;
* ending at an ``assistant`` text — the phase of the last call (``discussion``
  right after a user prompt);
* ending at a ``human`` prompt — user wait, measured from the last agent event and
  counted only up to ``WAIT_CAP_SEC`` (beyond it the user was away);
* model gaps over ``IDLE_GAP_SEC`` and tool gaps over ``TOOL_CAP_SEC`` are idle.

A main-session wait for a dispatch whose subagent has its own transcript is not
counted there: the subagent stream carries that time. Agent time therefore sums
effort across parallel streams; wall time is first → last event.

Overlays (disjoint, priority in this order) give the Stage-7 gate share:
hand-off — writing a dispatch, a subagent's first model turn (cold start), and the
orchestrator's first turn after a dispatch result or completion notice; repeated
checks — a test/lint command already run with no file write or mutating shell
command since; repeated exploration — a read of an unchanged file, or a search /
read-only shell command already run with no write since (across all streams).
"""

from __future__ import annotations

from pathlib import Path

from memory_bank_skill.effort_events import Event, Stream
from memory_bank_skill.effort_hosts import load_streams
from memory_bank_skill.effort_shell import (
    PHASES,
    TARGETED_RE,
    bash_kind,
    check_key,
    mutates,
    role_phase,
    shell_segments,
    tool_phase,
)

IDLE_GAP_SEC = 600
TOOL_CAP_SEC = 3600
WAIT_CAP_SEC = 3600
_TOKENS = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")
_COUNTERS = ["wall_sec", "agent_sec", "wait_sec", "user_turns", "dispatches", "subagents", "test_runs", "full_suite_runs", "repeat_checks", "repeat_reads", "handoff_sec", "repeat_check_sec", "repeat_explore_sec", "total_tokens"] + list(_TOKENS)
_OVERLAY = {"handoff": "handoff_sec", "check": "repeat_check_sec", "explore": "repeat_explore_sec"}


def mark_repeats(streams: list[Stream]) -> None:
    """Flag repeated checks and exploration across all streams in time order."""
    uses = sorted(
        (e for s in streams for e in s.events if e.kind == "tool_use"), key=lambda e: e.ts
    )
    writes = mutations = blind = 0  # blind: the last write whose path is unknown
    last_write: dict[str, int] = {}
    seen: dict[tuple, int] = {}
    for ev in uses:
        kind = bash_kind(ev.arg) if ev.tool == "bash" else ""
        if ev.tool == "write" or (kind == "other" and mutates(ev.arg)):
            mutations += 1
            if ev.tool == "write":
                writes += 1
                last_write[ev.arg] = writes
                blind = writes if not ev.arg else blind
            continue
        if ev.tool == "read":
            key = ("read", ev.arg, ev.extra)
            if key in seen and max(last_write.get(ev.arg, 0), blind) <= seen[key]:
                ev.repeat = "explore"
            seen[key] = writes
        elif ev.tool == "search" or kind == "explore":
            key = ("search", ev.arg if ev.tool == "search" else " ; ".join(shell_segments(ev.arg)))
            ev.repeat = "explore" if seen.get(key) == writes else ""
            seen[key] = writes
        elif kind in ("test", "check"):
            key = ("check", check_key(ev.arg))
            ev.repeat = "check" if seen.get(key) == mutations else ""
            seen[key] = mutations


def _count_use(ev: Event, acc: dict, threads: set[str]) -> None:
    if ev.tool == "dispatch":
        threads.add(ev.extra if ev.extra not in ("", "async") else ev.call_id)
    elif ev.tool == "bash" and bash_kind(ev.arg) == "test":
        acc["test_runs"] += 1
        runs = [s for s in shell_segments(ev.arg) if bash_kind(s) == "test"]
        acc["full_suite_runs"] += any(not TARGETED_RE.search(s) for s in runs)
    acc["repeat_checks"] += ev.repeat == "check"
    acc["repeat_reads"] += ev.repeat == "explore"


def _account(stream: Stream, events: list[Event], acc: dict) -> None:
    phase_cur = "discussion" if stream.main else (role_phase(stream.role) or "implementation")
    calls: dict[str, tuple[str, str, str]] = {}  # id -> phase, repeat, hand-over tool
    prev = last_real = pending = None  # pending: a dispatch result / notice not yet picked up
    cold = not stream.main
    threads: set[str] = set()
    for ev in events:
        for key, value in zip(_TOKENS, ev.usage, strict=True):
            acc[key] += value
        if ev.kind == "usage":
            continue
        tag, phase, cap = "", phase_cur, IDLE_GAP_SEC
        if ev.kind == "tool_use":
            phase = tool_phase(ev, stream.role) or phase_cur
            handover = ev.tool if ev.tool in ("dispatch", "coord") else ""
            calls[ev.call_id] = (phase, ev.repeat, handover)
            tag = "handoff" if handover else ev.repeat
            _count_use(ev, acc, threads)
        if prev is None:
            prev = last_real = ev.ts
            acc["user_turns"] += ev.kind == "human"
            continue
        gap, prev = (ev.ts - prev).total_seconds(), ev.ts
        if ev.kind == "notify":
            pending = ev.ts
            continue
        if ev.kind == "human":
            acc["user_turns"] += 1
            wait = (ev.ts - last_real).total_seconds()
            acc["wait_sec"] += wait if wait <= WAIT_CAP_SEC else 0
            last_real, phase_cur, pending = ev.ts, "discussion", None
            continue
        last_real = ev.ts
        if ev.kind == "prompt":
            continue
        if ev.kind == "tool_result":
            phase, tag, handover = calls.get(ev.call_id, (phase_cur, "", ""))
            cap = TOOL_CAP_SEC
            if handover:
                pending = ev.ts
                # the other agent's time is in its own stream, or unseen (a teammate session)
                if handover == "coord" or ev.call_id in stream.covered:
                    continue
        elif cold:
            tag, cold = "handoff", False
        if pending is not None and ev.kind != "tool_result":
            tag, pending = "handoff", None
        if ev.kind == "tool_use":
            phase_cur = phase
        if gap <= cap:
            acc["phases_sec"][phase] += gap
            acc["agent_sec"] += gap
            if tag:
                acc[_OVERLAY[tag]] += gap
    acc["dispatches"] += len(threads)


def _segments(main: Stream, split_sec: float) -> list[list[Event]]:
    segments: list[list[Event]] = [[]]
    last = None
    for ev in main.events:
        idle = last is not None and (ev.ts - last).total_seconds() >= split_sec
        if split_sec and ev.kind == "human" and idle and segments[-1]:
            segments.append([])
        segments[-1].append(ev)
        if ev.kind != "usage":
            last = ev.ts
    return [s for s in segments if s]


def _new_acc(name: str, path: Path, fmt: str) -> dict:
    acc: dict = {"task": name, "path": str(path), "format": fmt}
    acc.update(dict.fromkeys(_COUNTERS, 0))
    acc["phases_sec"] = dict.fromkeys(PHASES, 0)
    return acc


def _tidy(value: float) -> float | int:
    return round(value, 1) if value % 1 else int(value)


def build_tasks(path: Path, split_idle_min: float = 0) -> list[dict]:
    """One dict per task: the whole session, or its parts split at prompts after ≥ N idle minutes."""
    fmt, streams = load_streams(path)
    mark_repeats(streams)
    main, subs = streams[0], [s for s in streams[1:] if s.events]
    segments = _segments(main, split_idle_min * 60)
    starts = [seg[0].ts for seg in segments]
    tasks = []
    for i, seg in enumerate(segments):
        stem = path.stem[:8] if fmt == "claude" else path.stem[-8:]  # Pi/Codex names end in the id
        acc = _new_acc(f"{stem}#{i + 1}", path, fmt)
        _account(main, seg, acc)
        moments = [seg[0].ts, seg[-1].ts]
        for sub in subs:
            if max((j for j, t in enumerate(starts) if t <= sub.events[0].ts), default=0) == i:
                acc["subagents"] += 1
                _account(sub, sub.events, acc)
                moments += [sub.events[0].ts, sub.events[-1].ts]
        acc["started_at"], acc["ended_at"] = min(moments).isoformat(), max(moments).isoformat()
        acc["wall_sec"] = (max(moments) - min(moments)).total_seconds()
        acc["total_tokens"] = sum(acc[k] for k in _TOKENS)
        acc.update({k: _tidy(v) for k, v in acc.items() if isinstance(v, float)})
        acc["phases_sec"] = {k: _tidy(v) for k, v in acc["phases_sec"].items()}
        tasks.append(acc)
    return tasks


def total_of(tasks: list[dict]) -> dict:
    total: dict = {k: _tidy(sum(t[k] for t in tasks)) for k in _COUNTERS}
    total["phases_sec"] = {p: _tidy(sum(t["phases_sec"][p] for t in tasks)) for p in PHASES}
    return total


def gate_share(row: dict) -> dict:
    """Share of agent time in hand-offs, repeated exploration and repeated checks."""
    agent = row["agent_sec"] or 1
    parts = {k: row[f"{k}_sec"] / agent for k in ("handoff", "repeat_explore", "repeat_check")}
    return {"total": sum(parts.values()), **parts}


def render_tasks(tasks: list[dict]) -> str:
    head = ["task", "fmt", "wall", "agent", "wait", "uturn", "disp", "tests", "full", "rchk", "rread", "hoff"]
    head += [p[:5] for p in PHASES]
    fmt = "{:<12} {:<6}" + " {:>6}" * (len(head) - 2)
    lines = ["", "per-task phases (minutes; agent = effort summed over parallel streams)"]
    lines.append(fmt.format(*head))
    total = {"task": "TOTAL", "format": "", **total_of(tasks)}
    for row in [*tasks, total]:
        minutes = [round(row[k] / 60, 1) for k in ("wall_sec", "agent_sec", "wait_sec")]
        counts = [
            row[k]
            for k in ["user_turns", "dispatches", "test_runs", "full_suite_runs", "repeat_checks", "repeat_reads"]
        ]
        phase_min = [round(row["phases_sec"][p] / 60, 1) for p in PHASES]
        lines.append(fmt.format(row["task"][:12], row["format"], *minutes, *counts,
                                round(row["handoff_sec"] / 60, 1), *phase_min))  # fmt: skip
    share = gate_share(total)
    lines.append(
        "gate share (hand-off + repeated exploration + repeated checks) / agent time:"
        f" {share['total']:.1%} (hand-off {share['handoff']:.1%},"
        f" exploration {share['repeat_explore']:.1%}, checks {share['repeat_check']:.1%})"
    )
    return "\n".join(lines)
