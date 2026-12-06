#!/usr/bin/env python3
"""Usage and answer text of an external model's output (AGR-254): Pi `--mode json` and codex `exec --json`.

Usage:
  mb_team_ext_usage.py text FILE     # the model's final answer (plain text passes through unchanged)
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


def final_text(text: str) -> str:
    """The last answer of a Pi / codex JSON output; anything else is returned as is."""
    last = None
    for e in _events(text):
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        item = e.get("item") if isinstance(e.get("item"), dict) else {}
        if e.get("type") == "message_end" and msg.get("role") == "assistant":
            last = _pi_text(msg) or last
        elif e.get("type") == "item.completed" and item.get("type") == "agent_message":
            last = item.get("text") or last
    return text if last is None else last


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("text", "usage"):
        print("usage: mb_team_ext_usage.py text|usage FILE", file=sys.stderr)
        return 2
    text = Path(argv[1]).read_text(encoding="utf-8", errors="replace")
    if argv[0] == "text":
        print(final_text(text))
        return 0
    usage = parse(text)
    print(json.dumps(usage))
    return 0 if usage else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
