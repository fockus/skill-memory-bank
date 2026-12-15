"""Pi and Codex transcript readers for `mb-effort-report.sh`, plus format detection.

Pi (``~/.pi/agent/sessions/<cwd>/*.jsonl``): ``message`` records with roles user /
assistant / toolResult; usage per assistant message. A session whose header names
a ``parentSession`` is a subagent (or fork): its user messages are briefs, and it
is folded into its parent when the parent is reported. ``codemode`` batches are
classified by the strongest tool their code calls (write > dispatch > bash > read).

Codex (``~/.codex/sessions/**/rollout-*.jsonl``): ``item_completed`` events carry
start / end times for commands, file changes and subagent activity; usage comes
from ``token_count`` events (``input_tokens`` includes the cached part). Codex has
no per-call read/search tools — exploration is seen only through shell commands —
and subagent threads are separate rollouts that are not folded in.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from memory_bank_skill.cost_report import iter_records
from memory_bank_skill.effort_events import (
    COORD_TOOLS,
    NO_USAGE,
    Event,
    Stream,
    blocks,
    claude_streams,
    parse_ts,
)

_PI_TOOLS = {
    "read": "read", "bash": "bash", "edit": "write", "write": "write", "Agent": "dispatch",
    "grep": "search", "find": "search", "ls": "search", "code_context": "search",
    "web_fetch": "search", "web_search": "search", "read_symbol": "search",
    "lsp_navigation": "search", "TaskCreate": "todo", "TaskUpdate": "todo",
    "TaskList": "todo", "TaskGet": "todo",
}  # fmt: skip
_CODE_CALL_RE = re.compile(r"\btools\.(\w+)\s*\(")
_CODE_COMMAND_RE = re.compile(r'command\s*:\s*"((?:[^"\\]|\\.)*)"')


def pi_tool(name: str, args: dict) -> tuple[str, str, str]:
    """(tool, arg, extra) for a Pi tool call."""
    if name == "codemode":
        return _codemode(str(args.get("code") or ""))
    tool = "coord" if name in COORD_TOOLS else _PI_TOOLS.get(name, "other")
    if tool == "read":
        return tool, str(args.get("path") or ""), f"{args.get('offset')}:{args.get('limit')}"
    if tool == "search":
        return tool, json.dumps(args, sort_keys=True, default=str), ""
    if tool == "dispatch":
        role = f"{args.get('subagent_type') or ''} {args.get('description') or ''}".strip()
        return tool, role, "async" if args.get("run_in_background") else ""
    if tool in ("bash", "write"):
        return tool, str(args.get("command") or args.get("path") or ""), ""
    return tool, name if tool == "other" else "", ""


def _codemode(code: str) -> tuple[str, str, str]:
    called = {_PI_TOOLS.get(n, "other") for n in _CODE_CALL_RE.findall(code)}
    if "write" in called:
        return "write", "", ""
    if "dispatch" in called:
        return "dispatch", "", ""
    if "bash" in called:
        found = _CODE_COMMAND_RE.search(code)
        return "bash", found.group(1) if found else "", ""
    if called & {"read", "search"}:
        return "search", code, ""
    return "other", "codemode", ""


def _pi_header(path: Path) -> dict:
    for rec in iter_records(path):
        return rec if rec.get("type") == "session" else {}
    return {}


def _pi_events(path: Path, main: bool) -> list[Event]:
    events: list[Event] = []
    for rec in iter_records(path):
        ts = parse_ts(rec.get("timestamp"))
        msg = rec.get("message")
        if ts is None or rec.get("type") != "message" or not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "user":
            events.append(Event(ts, "human" if main else "prompt"))
        elif role == "toolResult":
            events.append(Event(ts, "tool_result", call_id=str(msg.get("toolCallId") or "")))
        elif role == "assistant":
            u = msg.get("usage") or {}
            keys = ("input", "output", "cacheWrite", "cacheRead")
            tokens = tuple(int(u.get(k) or 0) for k in keys)
            calls = blocks(msg.get("content"), "toolCall")
            if not calls:
                events.append(Event(ts, "assistant", usage=tokens))
            for i, block in enumerate(calls):
                args = block.get("arguments") if isinstance(block.get("arguments"), dict) else {}
                tool, arg, extra = pi_tool(str(block.get("name") or ""), args)
                use_tokens = tokens if i == 0 else NO_USAGE
                events.append(
                    Event(ts, "tool_use", tool, arg, str(block.get("id") or ""), extra, use_tokens)
                )
    return events


def pi_streams(path: Path) -> list[Stream]:
    main = Stream(path.stem, _pi_events(path, main=not _pi_header(path).get("parentSession")))
    streams = [main]
    for sibling in sorted(path.parent.glob("*.jsonl")):
        parent = str(_pi_header(sibling).get("parentSession") or "") if sibling != path else ""
        if parent and Path(parent).name == path.name:
            streams.append(Stream(sibling.stem, _pi_events(sibling, main=False), main=False))
    if len(streams) > 1:  # children carry no dispatch id: every sync dispatch has a stream
        dispatched = (e for e in main.events if e.tool == "dispatch" and e.extra != "async")
        main.covered.update(e.call_id for e in dispatched)
    return streams


def _codex_item(item: dict, start: datetime, end: datetime, child: bool) -> list[Event]:
    kind = item.get("type")
    iid = str(item.get("id") or "")
    if kind == "UserMessage":
        return [Event(end, "prompt" if child else "human")]
    if kind in ("AgentMessage", "Reasoning"):
        return [Event(end, "assistant")]
    if kind == "CommandExecution":
        cmd = item.get("command")
        use = Event(
            start,
            "tool_use",
            "bash",
            str(cmd[-1] if isinstance(cmd, list) and cmd else cmd or ""),
            iid,
        )
    elif kind == "FileChange":
        paths = list((item.get("changes") or {}).keys())
        use = Event(start, "tool_use", "write", str(paths[0]) if paths else "", iid)
    elif kind == "SubAgentActivity":
        thread = str(item.get("agent_thread_id") or iid)
        use = Event(start, "tool_use", "dispatch", str(item.get("agent_path") or ""), iid, thread)
    elif kind == "ImageView":
        use = Event(start, "tool_use", "read", str(item.get("path") or ""), iid)
    else:
        return []
    return [use, Event(end, "tool_result", call_id=iid)]


def _codex_usage(payload: dict, ts: datetime) -> Event:
    last = (payload.get("info") or {}).get("last_token_usage") or {}
    cached = int(last.get("cached_input_tokens") or 0)
    tokens = (
        int(last.get("input_tokens") or 0) - cached,
        int(last.get("output_tokens") or 0),
        int(last.get("cache_write_input_tokens") or 0),
        cached,
    )
    return Event(ts, "usage", usage=tokens)


def codex_streams(path: Path) -> list[Stream]:
    events: list[Event] = []
    child = False
    for rec in iter_records(path):
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ts = parse_ts(rec.get("timestamp"))
        if rec.get("type") == "session_meta":
            child = bool(payload.get("parent_thread_id"))
        if ts is None or rec.get("type") != "event_msg":
            continue
        if payload.get("type") == "token_count":
            events.append(_codex_usage(payload, ts))
        elif payload.get("type") == "item_completed" and isinstance(payload.get("item"), dict):
            start = parse_ts(payload.get("started_at_ms")) or ts
            end = parse_ts(payload.get("completed_at_ms")) or ts
            events.extend(_codex_item(payload["item"], start, end, child))
    return [Stream(path.stem, events)]


def detect_format(path: Path) -> str:
    for i, rec in enumerate(iter_records(path)):
        if rec.get("type") == "session_meta":
            return "codex"
        if rec.get("type") == "session" and "version" in rec:
            return "pi"
        if i >= 20:
            break
    return "claude"


def load_streams(path: Path) -> tuple[str, list[Stream]]:
    """(format, streams) — the main stream first, then subagent streams, each in time order."""
    fmt = detect_format(path)
    reader = {"claude": claude_streams, "pi": pi_streams, "codex": codex_streams}[fmt]
    streams = reader(path)
    for stream in streams:
        stream.events.sort(key=lambda e: e.ts)
    return fmt, streams
