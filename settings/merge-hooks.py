#!/usr/bin/env python3
"""Merge skill hooks into ~/.claude/settings.json idempotently.

Guarantees a deterministic final state:
  1. Remove ALL existing memory-bank managed hook entries (marker-based +
     legacy-pattern-based) from every event. This prevents duplicates when
     re-installing with a new marker scheme or a different language.
  2. Append the fresh entries from hooks.json.

Net effect: any number of repeated installs produces exactly the same hook
block — no creep, no stale language variants, no unmarked legacy copies.

A managed hook the user removed (Claude Code has no per-hook switch, so removal
is how a hook is disabled) stays removed: the ids of every installed hook are
kept in a sidecar next to settings.json, and a hook recorded there but missing
from settings.json is not added back. Hooks new to this release are added.
When no managed hook is present at all (first install, or after an uninstall)
everything is installed.
"""

import contextlib
import json
import os
import re
import sys
import tempfile

MARKER = "[memory-bank-skill]"

# Match the marker AND any suffixed variant a previous installer may have written, e.g.
# `[memory-bank-skill session-memory]`. The plain `MARKER in cmd` substring check misses
# suffixed forms (the `]` sits after the suffix), so stale variants were never stripped and
# coexisted with the fresh entry → duplicate hook registration (double session-turn capture).
_MARKER_RE = re.compile(r"\[memory-bank-skill[^\]]*\]")

# Legacy signatures — commands that previous installer versions wrote WITHOUT
# the [memory-bank-skill] marker. Matched as plain substrings against the
# first hook's command. Keep these in sync with anything that ever shipped.
LEGACY_PATTERNS: list[str] = [
    "[SYSTEM] \u041f\u0440\u043e\u0447\u0438\u0442\u0430\u0439 ~/.claude/CLAUDE.md",  # Setup (legacy localized, unmarked)
    "[SYSTEM] Read ~/.claude/CLAUDE.md",  # Setup (en, unmarked)
    "'[PRE-WRITE] TDD",  # PreToolUse echo (legacy localized, unmarked)
    "'[PRE-WRITE] no TODO",  # PreToolUse echo (en, unmarked)
    "[COMPACTION] \u041f\u0435\u0440\u0435\u0434 compaction",  # PreCompact (legacy localized, unmarked)
    "[COMPACTION] Before compaction",  # PreCompact (en, unmarked)
    "[MEMORY BANK] \u0420\u0435\u043a\u043e\u043c\u0435\u043d\u0434\u0430\u0446\u0438\u044f",  # Stop (legacy localized, unmarked)
    "[MEMORY BANK] Recommendation",  # Stop (en, unmarked)
    '"Claude Code \u0436\u0434\u0451\u0442 \u0432\u043d\u0438\u043c\u0430\u043d\u0438\u044f"',  # Notification (legacy localized, unmarked)
    '"Claude Code needs attention"',  # Notification (en, unmarked)
]

# Bare-path hooks owned by the skill. Matched via exact equality to support
# the common case of a user having their own hook at the same path — we only
# strip the standalone bare form, never anything with extra wrapping.
LEGACY_BARE_PATHS: set[str] = {
    "~/.claude/hooks/block-dangerous.sh",
    "~/.claude/hooks/file-change-log.sh",
    "~/.claude/hooks/session-end-autosave.sh",
    # handoff-v2 renamed mb-compact-reminder.sh → mb-pre-compact.sh. Keep BOTH
    # entries: the new one strips fresh bare copies, the old one cleans up the
    # stale SessionEnd registration left by pre-handoff-v2 installs (idempotency).
    "~/.claude/hooks/mb-compact-reminder.sh",
    "~/.claude/hooks/mb-pre-compact.sh",
}

_STRIP_MARKER_RE = re.compile(r"\s*#\s*\[memory-bank-skill[^\]]*\]\s*$")
_SCRIPT_RE = re.compile(r"([\w.-]+\.(?:sh|py))\b")
MANIFEST = ".mb-managed-hooks.json"


def _hook_id(event: str, entry: dict, hook: dict) -> str:
    """Stable across releases and localization: event, matcher and the script it runs."""
    script = _SCRIPT_RE.search(hook.get("command", "") or "")
    return f"{event}|{entry.get('matcher', '')}|{script.group(1) if script else 'inline'}"


def _managed_ids(hooks_by_event: dict) -> set[str]:
    ids = set()
    for event, entries in hooks_by_event.items():
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                continue
            ids |= {
                _hook_id(event, entry, hook)
                for hook in entry["hooks"]
                if isinstance(hook, dict) and _is_mb_managed(hook.get("command", "") or "")
            }
    return ids


def _without(event: str, entries: list, removed: set[str]) -> list:
    kept = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
            kept.append(entry)
            continue
        hooks = [h for h in entry["hooks"] if not isinstance(h, dict) or _hook_id(event, entry, h) not in removed]
        if hooks:
            kept.append({**entry, "hooks": hooks})
    return kept


def _read_manifest(path: str) -> set[str]:
    try:
        with open(path) as f:
            ids = json.load(f)
    except (OSError, ValueError):
        return set()
    return {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()


def _first_cmd(entry: object) -> str:
    if not isinstance(entry, dict):
        return ""
    hooks = entry.get("hooks")
    if not isinstance(hooks, list) or not hooks:
        return ""
    first = hooks[0]
    if not isinstance(first, dict):
        return ""
    return first.get("command", "") or ""


def _is_mb_managed(cmd: str) -> bool:
    """True if a hook command is owned by the memory-bank skill."""
    if _MARKER_RE.search(cmd):
        return True
    stripped = _STRIP_MARKER_RE.sub("", cmd).strip()
    if stripped in LEGACY_BARE_PATHS:
        return True
    return any(pat in cmd for pat in LEGACY_PATTERNS)


def _strip_mb_managed_from_entry(entry: object) -> object | None:
    if not isinstance(entry, dict):
        return entry

    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return entry

    cleaned_hooks = []
    removed_any = False
    for hook in hooks:
        if not isinstance(hook, dict):
            cleaned_hooks.append(hook)
            continue

        command = hook.get("command", "") or ""
        if _is_mb_managed(command):
            removed_any = True
            continue
        cleaned_hooks.append(hook)

    if not removed_any:
        return entry
    if not cleaned_hooks:
        return None

    cleaned_entry = dict(entry)
    cleaned_entry["hooks"] = cleaned_hooks
    return cleaned_entry


def _strip_mb_managed(entries: list) -> list:
    cleaned = []
    for entry in entries:
        stripped = _strip_mb_managed_from_entry(entry)
        if stripped is not None:
            cleaned.append(stripped)
    return cleaned


def merge_hooks(settings_path: str, hooks_path: str) -> None:
    try:
        with open(settings_path) as f:
            settings = json.load(f)
    except FileNotFoundError:
        settings = {}

    with open(hooks_path) as f:
        new_hooks = json.load(f)

    existing_hooks = settings.setdefault("hooks", {})
    manifest = os.path.join(os.path.dirname(settings_path) or ".", MANIFEST)
    present = _managed_ids(existing_hooks)
    removed = _read_manifest(manifest) - present if present else set()

    # Idempotent: strip every MB-managed entry first, then append fresh copies.
    for event in list(existing_hooks.keys()):
        cleaned = _strip_mb_managed(existing_hooks[event])
        if cleaned:
            existing_hooks[event] = cleaned
        else:
            # Drop empty event arrays so we don't leave "Foo": [] behind.
            del existing_hooks[event]

    for event, entries in new_hooks.items():
        kept = _without(event, entries, removed)
        if kept:
            existing_hooks.setdefault(event, []).extend(kept)

    settings["hooks"] = existing_hooks

    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(settings_path) or ".",
        suffix=".tmp",
    )
    try:
        with os.fdopen(tmp_fd, "w") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, settings_path)
    except Exception:
        os.unlink(tmp_path)
        raise
    # Best effort: without the sidecar the next install only re-adds removed hooks.
    with contextlib.suppress(OSError), open(manifest, "w") as f:
        json.dump(sorted(_managed_ids(new_hooks) | removed), f, indent=2)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <settings.json> <hooks.json>")
        sys.exit(1)
    merge_hooks(sys.argv[1], sys.argv[2])
