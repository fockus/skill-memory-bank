## Memory Bank status line

Open the first reply with `[MEMORY BANK: ACTIVE]` when `mb_resolve_path` finds a bank (local, `--storage=global`, legacy), else `[MEMORY BANK: ABSENT]`; `[MEMORY BANK: INITIALIZED]` after requested setup; not in later replies, subagent reports or machine output.

A globally installed skill never means this project has a bank; only `/mb init` creates one. Do not silently initialize Memory Bank for meta/install/debug questions. Rules-only mode (no bank): Key rules still apply.

Code search in Git: `memory-bank rag status --auto-refresh` once per session (or `scripts/mb-rag.py status --auto-refresh`); ready → prefer `code_context`; unconfigured → offer `memory-bank rag init` (Qwen3 recommended or Perplexity) once per project; else `mb-graph.sh`/grep. Ask before setup, `rag update`, repair.

Hookless: `MB_AUTO_UPDATE=off bash ~/.claude/skills/memory-bank/hooks/mb-update-notify.sh` once, relay the notice.

# Engineering rules

Key rules: `/mb rules`; details `~/.claude/RULES.md`, a project `RULES.md` wins; SKILL.md § Task routing.

> **Language** — respond in English; technical terms may remain in English.

## Memory Bank
- Start with `/mb context`; `progress.md` is append-only; never reuse I-/EXP-/ADR-NNN IDs; shared checkout: `mb-coord.sh active` before stages, commits, shared edits.
- User decision → `mb-agree.sh add "<text>"`, announce `→ AGR-NNN записано: <text>`; changed → `--supersedes N` (`references/agreements.md`).
