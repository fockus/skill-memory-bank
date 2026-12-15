"""Normalized event streams for `mb-effort-report.sh`, and the Claude Code reader.

Every host transcript becomes the same shape so the accounting in
``effort_phases`` is host-blind (Pi and Codex readers: ``effort_hosts``):

    human        a prompt typed by the user (main stream only)
    prompt       any other incoming text (subagent brief, teammate message)
    notify       a background-agent completion notice
    assistant    model output without a tool call
    tool_use     a call; ``tool`` is read | search | bash | write | dispatch | ask | todo | other
    tool_result  the result of ``call_id``
    usage        token usage only (Codex reports it apart from messages)

Claude Code folds ``<session>/subagents/*.jsonl`` in as extra streams, linked to
their dispatch through ``agent-*.meta.json``. Malformed lines are skipped.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from memory_bank_skill.cost_report import iter_records

NO_USAGE = (0, 0, 0, 0)
_HUMAN_SKIP = (
    "<teammate-message", "<task-notification", "<local-command", "<system-reminder", "<bash-",
)  # fmt: skip
_SEARCH_TOOLS = frozenset(["Grep", "Glob", "LS", "WebSearch", "WebFetch"])
_TODO_TOOLS = frozenset(["TodoWrite", "TaskCreate", "TaskUpdate", "EnterPlanMode", "ExitPlanMode"])
# Moving work and results between agents; their time is hand-off.
COORD_TOOLS = frozenset(
    ["SendMessage", "Yield", "Workflow", "TaskStop", "TaskOutput", "ListAgents", "SubagentHandback", "get_subagent_result", "steer_subagent"]
)
_WRITE_TOOLS = frozenset(["Write", "Edit", "MultiEdit", "NotebookEdit"])


@dataclass
class Event:
    ts: datetime
    kind: str
    tool: str = ""
    arg: str = ""
    call_id: str = ""
    extra: str = ""
    usage: tuple[int, int, int, int] = NO_USAGE  # input, output, cache write, cache read
    repeat: str = ""  # "check" | "explore" — set by effort_phases.mark_repeats


@dataclass
class Stream:
    name: str
    events: list[Event] = field(default_factory=list)
    main: bool = True
    role: str = ""  # subagent type + description
    covered: set[str] = field(default_factory=set)  # dispatch ids that have their own stream


def parse_ts(raw) -> datetime | None:
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(raw / 1000, UTC)
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def text_of(content) -> str:
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return content if isinstance(content, str) else ""


def blocks(content, kind: str) -> list[dict]:
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind]


def claude_tool(name: str, inp: dict) -> tuple[str, str, str]:
    """(tool, arg, extra) for a Claude Code tool call."""
    path = str(inp.get("file_path") or inp.get("notebook_path") or "")
    if name in ("Read", "NotebookRead"):
        return "read", path, f"{inp.get('offset')}:{inp.get('limit')}"
    if name in _SEARCH_TOOLS or "code_context" in name:
        return "search", json.dumps(inp, sort_keys=True, default=str), ""
    if name == "Bash":
        return "bash", str(inp.get("command") or ""), ""
    if name in _WRITE_TOOLS:
        return "write", path, ""
    if name in ("Task", "Agent"):
        role = f"{inp.get('subagent_type') or ''} {inp.get('description') or ''}".strip()
        return "dispatch", role, "async" if inp.get("run_in_background") else ""
    if name in COORD_TOOLS:
        return "coord", "", ""
    if name == "AskUserQuestion":
        return "ask", "", ""
    return ("todo", "", "") if name in _TODO_TOOLS else ("other", name, "")


def _usage(msg: dict) -> tuple[int, int, int, int]:
    u = msg.get("usage") or {}
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    )
    return tuple(int(u.get(k) or 0) for k in keys)  # type: ignore[return-value]


def _incoming(rec: dict, main: bool) -> str:
    origin = str((rec.get("origin") or {}).get("kind") or "")
    text = text_of((rec.get("message") or {}).get("content")).lstrip()
    if origin == "task-notification" or text.startswith("<task-notification"):
        return "notify"
    if main and (origin == "human" or (not origin and text and not text.startswith(_HUMAN_SKIP))):
        return "human"
    return "prompt"


def claude_events(path: Path, main: bool) -> list[Event]:
    events: list[Event] = []
    seen_msgs: set[str] = set()
    for rec in iter_records(path):
        ts = parse_ts(rec.get("timestamp"))
        if ts is None or rec.get("type") not in ("user", "assistant") or rec.get("isMeta"):
            continue
        msg = rec.get("message") or {}
        content = msg.get("content")
        if rec["type"] == "assistant":
            mid = str(msg.get("id") or f"_anon{len(events)}")
            tokens = NO_USAGE if mid in seen_msgs else _usage(msg)
            seen_msgs.add(mid)
            uses = blocks(content, "tool_use")
            if not uses:
                events.append(Event(ts, "assistant", usage=tokens))
            for i, block in enumerate(uses):
                tool, arg, extra = claude_tool(
                    str(block.get("name") or ""), block.get("input") or {}
                )
                use_tokens = tokens if i == 0 else NO_USAGE
                events.append(
                    Event(ts, "tool_use", tool, arg, str(block.get("id") or ""), extra, use_tokens)
                )
            continue
        results = blocks(content, "tool_result")
        for block in results:
            events.append(Event(ts, "tool_result", call_id=str(block.get("tool_use_id") or "")))
        if not results:
            events.append(Event(ts, _incoming(rec, main)))
    return events


def _meta(sub: Path) -> dict:
    try:
        meta = json.loads(sub.with_suffix(".meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def claude_streams(path: Path) -> list[Stream]:
    main = Stream(path.stem, claude_events(path, main=True))
    streams = [main]
    subs = sorted((path.parent / path.stem / "subagents").glob("*.jsonl"))
    for sub in subs:
        meta = _meta(sub)
        if meta.get("toolUseId"):
            main.covered.add(str(meta["toolUseId"]))
        role = f"{meta.get('agentType') or ''} {meta.get('description') or ''}".strip()
        streams.append(Stream(sub.stem, claude_events(sub, main=False), main=False, role=role))
    if subs and not main.covered:  # layout without meta files: every sync dispatch has a stream
        dispatched = (e for e in main.events if e.tool == "dispatch" and e.extra != "async")
        main.covered.update(e.call_id for e in dispatched)
    return streams
