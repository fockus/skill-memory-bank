"""MB Team orchestrator rules for the guard hook: the reference text, once per orchestrator session.

`rules_output` returns the PreToolUse JSON carrying references/team-orchestrator-rules.md as
hookSpecificOutput.additionalContext the first time it is asked for a session, else "". It never raises:
a missing or unreadable reference means no injection (the guard stays fail-open).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / "references" / "team-orchestrator-rules.md"


def rules_output(once: Callable[[str, str], bool], sid: str, path: Path = RULES) -> str:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not text or not once(sid, "rules"):
        return ""
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}
    )
