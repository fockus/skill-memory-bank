# Session Memory — contract v2

## Contents

- [Design principles](#design-principles)
- [File layout](#file-layout)
- [Session file schema v2](#session-file-schema-v2)
  - [Section `## Live log`](#section--live-log)
  - [Section `## Summary`](#section--summary)
- [Lifecycle states](#lifecycle-states)
- [Adapter contracts](#adapter-contracts)
  - [Claude Code adapter](#claude-code-adapter)
  - [Pi adapter](#pi-adapter)
  - [Codex adapter](#codex-adapter)
  - [OpenCode / Cursor / Windsurf / others](#opencode--cursor--windsurf--others)
- [Recall subsystem](#recall-subsystem)
- [Doctor checks](#doctor-checks)
- [Environment variables](#environment-variables)
- [Privacy and redaction](#privacy-and-redaction)
- [Failure modes](#failure-modes)

Agent-agnostic session-memory subsystem inside Memory Bank. Records every agent session as
structured Markdown in `.memory-bank/session/`, summarizes finished sessions, maintains a
rolling `_recent.md` handoff window, and exposes lexical/semantic recall.

- **Session memory (cross-chat):** lifecycle hooks log each session to `.memory-bank/session/*.md`; **`/mb recall <query>`** does lexical recall over `session/` + `notes/`. Off: `MB_SESSION_CAPTURE=off`. Distinct from `/mb search` (core files) and `mb-graph.sh search` (code graph).

## Design principles

1. **Agent-agnostic core.** The same schema and scripts work for Claude Code, Pi, Codex,
   OpenCode, Cursor, Windsurf, and any future agent that can capture lifecycle events.
2. **Adapters, not bridges.** Each agent has a thin adapter that translates its native
   lifecycle events into core calls. No agent must depend on another agent's runtime.
3. **Fail-open everywhere.** Missing summarizer, venv, network, or semantic model must
   never block session capture or lexical recall.
4. **Summarization is best-effort.** Without a configured model, sessions are recorded as
   raw Live log and the doctor can still rebuild `_recent.md` from available summaries.
5. **Consolidation is opt-in.** Sessions stay as individual files until explicit
   consolidation archives them and optionally promotes findings to notes/lessons/ADR.

## File layout

```text
.memory-bank/session/
  2026-06-26_2130_claude_<sid>.md    # raw session file
  2026-06-26_2145_pi_<sid>.md        # Pi session
  _recent.md                          # rolling window of last N summarized sessions
  archive/                            # archived session files (consolidation target)
.memory-bank/.index/                  # optional semantic index
```

## Session file schema v2

Every session file is Markdown with YAML frontmatter and the sections below. This lists
the fields the Claude Code adapter (`hooks/mb-session-turn.sh`, `hooks/mb-session-summarize.sh`,
`hooks/mb-session-end.sh`) actually emits today — `agent`, `ended`, `mtime`, and
`summary_backend` are **not currently written** by that adapter and must not be relied upon for Claude Code records. The Codex adapter below writes `agent: codex`.

```yaml
---
session_id: <agent-specific id>    # e.g. Pi session file UUID, Claude JSONL session_id
transcript: <path>                 # optional, agent-native transcript location; backfilled once known
started: ISO-8601 timestamp
branch: <name>                     # optional, git branch or user label
turns: <N>
last_turn: <uuid>                  # anchor uuid of the last captured turn, used for Stop-hook dedup
summarized: true | false           # whether `## Summary` has been written
summary_schema: v2                 # optional, only set once a v2 summary has been written
judged: true                       # optional, only set once the gated Sonnet judge has run
---
```

### Section `## Live log`

Turn-level raw audit entries. One **single line per completed turn**. Required even when no
summary is available.

```markdown
## Live log

- 14:23 — User: "refactor auth module" · tools: Write auth.go, Edit main.go · files: auth/auth.go, main.go · ok · +12/-4
- 14:30 — User: "run the tests" · tools: bash go test ./... · files: auth/auth_test.go · ok
```

Format (`hooks/mb-session-turn.sh`): `- HH:MM — User: "<text>" · tools: <T> · files: <F> ·
<ok|err(N)>[ · +A/-B]`. The trailing `+A/-B` diffstat segment only appears inside a git work
tree. Each line is a turn marker. The format is human-readable and grep-friendly.

### Section `## Summary`

Compiled summary in standard but human-readable structure. This is the section that
`_recent.md` consumes and that recall surfaces. Exactly **4** headings, in this order
(`hooks/mb-session-summarize.sh`); each heading writes `(none)` when there is nothing to
report rather than being omitted.

```markdown
## Summary

### What changed
- <files and high-level description>

### Decisions
- <architecture choices, ADR links if applicable>

### Open questions
- <unresolved items>

### Files
- <paths of files read or modified>
```

## Lifecycle states

```
[agent session starts]
  └─► SessionStart event
        ├─► catchup: summarize any stale summarized:false files from prior sessions
        ├─► rebuild _recent.md if stale
        └─► inject _recent.md as one line per session (≤3; sessions that open with a
            subagent brief are skipped) and the orchestrator console while it is live

[each turn]
  └─► append turn entry to Live log (idempotent by turn index/sequence)

[agent session ends]
  └─► SessionEnd event
        ├─► finalize Live log
        ├─► write summary via configured backend (claude-code, pi, command, none)
        ├─► mark summarized: true (or leave false if the backend is `none`/failed)
        └─► rebuild _recent.md

[compaction / context overflow]
  └─► PreCompact event
        └─► write handoff capsule: compact summary of all turns since last handoff
```

## Adapter contracts

### Claude Code adapter

- Hook events: `SessionStart`, `Stop` (per turn), `SessionEnd`, `PreCompact`, `UserPromptSubmit`
- Session id from Claude JSONL `session_id`
- Transcript path from Claude `~/.claude/projects/<slug>/<uuid>.jsonl`
- Summary backend: `claude -p` or external `command`

### Pi adapter

- Extension events: `session_start`, `input`, `tool_execution_end`, `agent_end`/`turn_end`,
  `session_before_compact`, `session_shutdown`
- Session id from `ctx.sessionManager.getSessionFile()` (Pi session JSONL path)
- No transcript hook — Pi sessions are JSONL inside `~/.pi/agent/sessions/`
- Summary backend: `pi` (through `ctx` model) or external `command`

### Codex adapter

- Eight global native events include root lifecycle capture and `SubagentStart` context.
- Root Stop persists sanitized user requests and final assistant messages from the
  host-provided Codex JSONL; PreCompact and bounded SessionEnd provide fallback.
- Summary backend is model-free extractive (`summary_mode: extractive`,
  `summarized: true`). Atomic cursor/state makes repeated hooks and resume idempotent.
- Long sessions retain indexed 1 MiB parts; recent history can show multiple parts.
- `MB_SESSION_CAPTURE=off` disables persistence. `MB_AUTO_CAPTURE` controls the legacy
  progress stub, which Codex does not create. Existing banks only; POSIX/WSL capture.
- Recall/recent consume the records. Existing Claude `/mb recap` looks up legacy
  filenames and replaces a progress stub; it does not process Codex extractive parts.
- Native execution requires trust; see [Codex native hooks](codex-native-hooks.md)
  for privacy filters, schema limits, child behavior and the end deadline.

### OpenCode / Cursor / Windsurf / others

- Each agent has its own adapter via `adapters/<name>.sh` or `adapters/<name>.ts`.
- Full parity requires session start context injection, turn-level capture and
  session-end summarization (best-effort); check each host's installed transport.

## Recall subsystem

```
/mb recall <query>
  ├─► lexical: ripgrep/grep over .memory-bank/session/ + notes/ (always works)
  └─► semantic: optional vector index (requires fastembed venv + mb-reindex.sh)
        └─► when unavailable → silently fall back to lexical
```

Lexical recall skips `notes/archive/`. Per-prompt injection (`mb-semantic-recall.sh`) keeps at
most two hits whose idf-weighted query coverage clears the floor in `hooks/lib/recall_floor.py`
(method and numbers next to the constant; `MB_RECALL_FLOOR`, 0 = off); none clears it → nothing
is injected. Agreements retired by `mb-agree.sh` (`[superseded by AGR-N]`, `[rejected]`) are
labelled and ranked last.

## Doctor checks

`mb-session-doctor.sh` (or `/mb doctor` session-memory section) must detect:

| Check | Severity | Remedy |
|-------|----------|--------|
| `.memory-bank/session/*.md` contains `summarized: false` files | WARN | `mb-session-catchup.sh` |
| `.memory-bank/session/_recent.md` is missing or stale | WARN | `mb-session-recent-rebuild.sh` |
| Installed Claude hooks are missing `mb-session-catchup.sh`, `mb-session-summarize.sh`, `mb-pre-compact.sh` | WARN | run adapter install |
| Semantic index has `chunks=0, sources=0` | INFO | `mb-reindex.sh --full` |
| `session-end-autosave.sh` is active with `MB_AUTO_CAPTURE=auto` | INFO | set `MB_AUTO_CAPTURE=off` or remove from hooks |
| Pi adapter is not installed | INFO | `adapters/pi.sh install` |
| `progress.md` contains auto-capture stubs (`### Auto-capture`) | WARN | `mb-consolidate.sh --dry-run` |

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MB_SESSION_CAPTURE` | on | Master off-switch for session logging |
| `MB_SUMMARY_BACKEND` | none | `claude-code`, `pi`, `command`, `none` |
| `MB_SUMMARIZE_BIN` | (auto) | Override summarizer command |
| `MB_CATCHUP_MAX` | 2 | Max stale sessions to summarize per SessionStart |
| `MB_RECENT_KEEP` | 5 | Number of recent sessions in `_recent.md` |
| `MB_SEMANTIC` | auto | `auto` (venv if available), `off`, `on` |
| `MB_SEMANTIC_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Embedding model |
| `MB_AUTO_CAPTURE` | auto | Legacy progress-stub writer; `auto` writes progress stubs, `off` disables, `strict` skips with a hint |

## Privacy and redaction

Session log and summary must not contain:
- API keys (regex `sk-...`, `sk-ant-...`, `Bearer <long>`)
- Email addresses
- OAuth tokens

The capture helper must redact before writing. Transcript references (`transcript:` field) may
remain as paths; the file content is agent-private.

## Failure modes

| Failure | Behavior |
|---------|----------|
| Summarizer command missing | `summarized: false`, doctor reports, fallback to none |
| Summarizer timeout (>30s) | `summarized: false` with diagnostics, catchup retries later |
| Session file corrupted | skip with warning in doctor, other sessions unaffected |
| No write permission | fail loudly, log to stderr, exit 0 (never crash the agent) |
| Semantic model venv missing | lexical recall still works, doctor explains bootstrap command |
