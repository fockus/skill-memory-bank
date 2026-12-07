#!/usr/bin/env python3
"""Usage and answer text of an external model's output (AGR-254): Pi `--mode json` and codex `exec --json`.

Usage:
  mb_team_ext_usage.py text FILE [--format json|text]  # the final answer; exit 1 when there is none.
                                     # Format: --format, else the launcher's FILE.run.json, else json (strict)
  mb_team_ext_usage.py usage FILE    # {tokens, kinds, cost_usd} as JSON; exit 1 when the output has none

Pi: every assistant `message_end` event carries message.usage {input, output, cacheRead, cacheWrite,
cost.total} (input excludes cache reads). codex: `turn.completed` events' usage {input_tokens (cached part included),
cached_input_tokens, cache_write_input_tokens, output_tokens} — input = input_tokens − cached; no cost
(subscription). kinds = {input, output, cache_read, cache_creation}; tokens = their sum.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _events(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                out.append(event)
    return out


def _num(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _pi_text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
        )
    return ""


def parse(text: str) -> dict | None:
    """Summed usage of a Pi or codex JSON output; None when the output reports no usage."""
    kinds = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
    cost, found, costed = 0.0, False, False
    for e in _events(text):
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        if (
            e.get("type") == "message_end"
            and msg.get("role") == "assistant"
            and isinstance(msg.get("usage"), dict)
        ):
            u = msg["usage"]
            kinds["input"] += _num(u.get("input"))
            kinds["output"] += _num(u.get("output"))
            kinds["cache_read"] += _num(u.get("cacheRead"))
            kinds["cache_creation"] += _num(u.get("cacheWrite"))
            total = (u.get("cost") or {}).get("total") if isinstance(u.get("cost"), dict) else None
            if isinstance(total, (int, float)) and not isinstance(total, bool):
                cost, costed = cost + total, True
            found = True
        elif (
            e.get("type") == "turn.completed"
            and isinstance(e.get("usage"), dict)
            and "input_tokens" in e["usage"]
        ):  # codex
            u = e["usage"]
            cached = _num(u.get("cached_input_tokens"))
            kinds["input"] += max(_num(u.get("input_tokens")) - cached, 0)
            kinds["cache_read"] += cached
            kinds["cache_creation"] += _num(u.get("cache_write_input_tokens"))
            kinds["output"] += _num(u.get("output_tokens"))
            found = True
    if not found:
        return None
    return {
        "tokens": sum(kinds.values()),
        "kinds": kinds,
        "cost_usd": round(cost, 6) if costed else None,
    }


def final_text(text: str, fmt: str = "json") -> str:
    """The final answer: for JSON output the text of the LAST finished reply (Pi assistant `message_end`,
    codex `agent_message`), "" when it has none — an earlier reply or the raw events are never the
    answer. Plain text only when the text format is chosen explicitly."""
    if fmt == "text":
        return text
    last = ""
    for e in _events(text):
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        item = e.get("item") if isinstance(e.get("item"), dict) else {}
        if e.get("type") == "message_end" and msg.get("role") == "assistant":
            last = _pi_text(msg)
        elif e.get("type") == "item.completed" and item.get("type") == "agent_message":
            last = item.get("text") if isinstance(item.get("text"), str) else ""
    return last.strip()


def run_format(path: Path) -> str:
    """The output format the launcher (mb_team_pi_run.py) recorded next to an output; json without one."""
    record = Path(f"{path}.run.json")
    try:
        fmt = json.loads(record.read_text(encoding="utf-8")).get("format")
    except (OSError, ValueError, AttributeError):
        return "json"
    return fmt if fmt in ("json", "text") else "json"


def main(argv: list[str]) -> int:
    fmt = None
    if len(argv) == 4 and argv[2] == "--format" and argv[3] in ("json", "text"):
        argv, fmt = argv[:2], argv[3]
    if len(argv) != 2 or argv[0] not in ("text", "usage"):
        print("usage: mb_team_ext_usage.py text FILE [--format json|text] | usage FILE", file=sys.stderr)
        return 2
    path = Path(argv[1])
    text = path.read_text(encoding="utf-8", errors="replace")
    if argv[0] == "text":
        answer = final_text(text, fmt or run_format(path))
        if not answer.strip():
            print(f"{path}: no final answer (empty or unfinished last reply)", file=sys.stderr)
            return 1
        print(answer)
        return 0
    usage = parse(text)
    print(json.dumps(usage))
    return 0 if usage else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
