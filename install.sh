#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
# skill-memory-bank — Installer
# Long-term project memory + global rules + 39 dev commands
# ═══════════════════════════════════════════════════════════════
set -euo pipefail

SOURCE_SKILL_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# --scope project: the skill inside one project only, nothing global (scripts/mb-install-project.sh).
for _mb_arg in "$@"; do
  case "$_mb_arg" in
    --scope=project) exec bash "$SOURCE_SKILL_DIR/scripts/mb-install-project.sh" "$@" ;;
    --scope=*) [ "$_mb_arg" = --scope=global ] || { echo "[install.sh] --scope must be global or project" >&2; exit 1; } ;;
  esac
done
_mb_prev=""
for _mb_arg in "$@"; do
  if [ "$_mb_prev" = --scope ]; then
    case "$_mb_arg" in
      project) exec bash "$SOURCE_SKILL_DIR/scripts/mb-install-project.sh" "$@" ;;
      global) ;;
      *) echo "[install.sh] --scope must be global or project" >&2; exit 1 ;;
    esac
  fi
  _mb_prev="$_mb_arg"
done
# shellcheck disable=SC1091
. "$SOURCE_SKILL_DIR/scripts/_lib.sh"
# shellcheck source=scripts/_install_options.sh
. "$SOURCE_SKILL_DIR/scripts/_install_options.sh"
# shellcheck source=adapters/_framework.sh
. "$SOURCE_SKILL_DIR/adapters/_framework.sh"
# Interpreter that owns the memory_bank_skill package. The `memory-bank` CLI
# exports MB_PYTHON=sys.executable so pipx/pip/Homebrew installs invoke the
# venv's python (a bare system python3 cannot import the package). Falls back
# to python3 for a direct `bash install.sh` from a git checkout.
MB_PY="${MB_PYTHON:-python3}"
CLAUDE_DIR="$HOME/.claude"
CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
CURSOR_DIR="$HOME/.cursor"
OPENCODE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
OPENCODE_LEGACY_DIR="$HOME/.opencode"
PI_AGENT_DIR="$HOME/.pi/agent"
CANONICAL_SKILL_DIR="$CLAUDE_DIR/skills/skill-memory-bank"
CLAUDE_SKILL_ALIAS="$CLAUDE_DIR/skills/memory-bank"
CODEX_SKILL_ALIAS="$CODEX_DIR/skills/memory-bank"
CURSOR_SKILL_ALIAS="$CURSOR_DIR/skills/memory-bank"
PI_SKILL_ALIAS="$PI_AGENT_DIR/skills/memory-bank"
# OpenCode's own skill-root alias (B6/A-1): guarantees `/mb` commands resolve
# a skill root even on a machine with no Claude Code tree at all — commands
# read `${MB_SKILLS_ROOT:-$HOME/.claude/skills/memory-bank}` (commands/mb.md),
# and a host wrapper can point MB_SKILLS_ROOT at this alias instead.
OPENCODE_SKILL_ALIAS="$OPENCODE_DIR/skills/memory-bank"
CODEX_START_MARKER="<!-- memory-bank-codex:start -->"
CODEX_END_MARKER="<!-- memory-bank-codex:end -->"
# Own marker pair for the OpenCode global block. Before agents-md-diet Stage 3 it
# shared the project AGENTS.md pair; install_opencode_global_agents migrates it.
OPENCODE_START_MARKER="<!-- memory-bank-opencode:start -->"
OPENCODE_END_MARKER="<!-- memory-bank-opencode:end -->"
# shellcheck disable=SC2034  # read by adapters/_lib_pi_global.sh
PI_START_MARKER="<!-- memory-bank-pi:start -->"
# shellcheck disable=SC2034
PI_END_MARKER="<!-- memory-bank-pi:end -->"
# A13 (M-5): paired markers for the ~/.claude/CLAUDE.md MB section. Before this,
# refresh only had a start marker and blindly consumed start..EOF, destroying
# any user content placed after the section on every subsequent install.
CLAUDE_MB_START_MARKER="# [MEMORY-BANK-SKILL]"
CLAUDE_MB_END_MARKER="<!-- /memory-bank-skill -->"

# ─── Manifest path resolution (A12) ─────────────────────────────────────────
# pip/sudo installs frequently place SOURCE_SKILL_DIR under a root-owned
# prefix (e.g. <site-packages>/share/skill-memory-bank) a normal user cannot
# write to. Falling back silently there used to lose the uninstall rollback
# source entirely — mb_resolve_manifest_path (scripts/_lib.sh) picks a
# user-writable XDG location instead, and uninstall.sh applies the exact same
# resolution so it finds what install.sh actually wrote.
MANIFEST="$(mb_resolve_manifest_path "$SOURCE_SKILL_DIR")"
if [ -z "${MB_MANIFEST_PATH:-}" ] && [ "$MANIFEST" != "$SOURCE_SKILL_DIR/.installed-manifest.json" ]; then
  echo "[install.sh] $SOURCE_SKILL_DIR is not writable — manifest will be stored at $MANIFEST instead" >&2
fi

RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'
BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'

INSTALLED_FILES=()
BACKED_UP_FILES=()
ADAPTERS_INVOKED=()
# A17: cross-agent adapters (Step 8) that failed or were missing/not-executable.
# A non-empty array fails the top-level install (exit nonzero) after all
# adapters have had a chance to run — successful siblings still get installed.
ADAPTERS_FAILED=()
# adapter-parity T2 (REQ-001/002/004/005): host families ("pi"|"opencode")
# whose extension offer was explicitly accepted THIS run. Empty on decline/
# skip — the manifest field of the same name mirrors this array honestly.
EXTENSIONS_INSTALLED=()
# Cleanup authority survives skipped or refused Pi applies; it is not consent
# to reapply or a signal to retire fallback prompts on this run.
PI_GLOBAL_EXTENSIONS_OWNED=0
PI_NATIVE_APPLY_ATTEMPTED=0
ADAPTERS_VISITED=()
OC_BACKUP_HASHES='{}'
OC_PENDING_HASHES='{}'
MB_MANIFEST_FAILED=0

# ─── Manifest flush (A7 / H-5) ──────────────────────────────────────────────
# The manifest is the uninstall rollback source. Write it INCREMENTALLY via an
# EXIT trap so a partial failure still leaves a valid manifest of what was done
# (installed files + backups) instead of an unrecoverable orphan set. Atomic
# (tmp + os.replace). Idempotent via MB_MANIFEST_FLUSHED so the success path
# (Step 7) and the trap don't double-write.
MB_MANIFEST_FLUSHED=0
flush_manifest() {
  # A12: surface the real error instead of a bare "Manifest write failed"
  # (e.g. both the co-located and the XDG-fallback dirs are unwritable) —
  # capture stderr instead of blanket-discarding it via 2>/dev/null.
  local mf_output receipt="$MB_RUN_TMP/pi-apply"
  # The opted-in adapter signals through a descriptor opened in our private
  # run directory. Neither standalone metadata nor adapter success is a receipt.
  if [ ! -L "$receipt" ] && [ -f "$receipt" ] && [ "$(<"$receipt")" = started ]; then
    PI_GLOBAL_EXTENSIONS_OWNED=1
  fi
  if ! mf_output=$(
    INSTALLED_FILES_STR="$(printf '%s\n' ${INSTALLED_FILES[@]+"${INSTALLED_FILES[@]}"})" \
    BACKED_UP_STR="$(printf '%s\n' ${BACKED_UP_FILES[@]+"${BACKED_UP_FILES[@]}"})" \
    CLIENTS_INSTALLED_STR="$(printf '%s\n' ${ADAPTERS_INVOKED[@]+"${ADAPTERS_INVOKED[@]}"})" \
    CLIENTS_FAILED_STR="$(printf '%s\n' ${ADAPTERS_FAILED[@]+"${ADAPTERS_FAILED[@]}"})" \
    CLIENTS_VISITED_STR="$(printf '%s\n' ${ADAPTERS_VISITED[@]+"${ADAPTERS_VISITED[@]}"})" \
    MB_OC_BACKUP_HASHES="$OC_BACKUP_HASHES" \
    MB_OC_PENDING_HASHES="$OC_PENDING_HASHES" \
    EXTENSIONS_INSTALLED_STR="$(printf '%s\n' ${EXTENSIONS_INSTALLED[@]+"${EXTENSIONS_INSTALLED[@]}"})" \
    PI_GLOBAL_EXTENSIONS_OWNED="$PI_GLOBAL_EXTENSIONS_OWNED" \
    MANIFEST_PROJECT_ROOT="${PROJECT_ROOT:-}" \
    MANIFEST_LANGUAGE="${LANGUAGE:-}" \
    MANIFEST_COMMENTS_LANGUAGE="${COMMENTS_LANGUAGE:-}" \
    MANIFEST_CLIENTS_REQUESTED="${CLIENTS:-}" \
    MANIFEST_ONLY="${ONLY:-}" \
    MANIFEST_PATH="$MANIFEST" \
    MB_OC_ROOT="$OPENCODE_DIR" MB_OC_LEGACY="$OPENCODE_LEGACY_DIR" MB_OC_ALIAS="$OPENCODE_SKILL_ALIAS" MB_OC_SOURCE="$SOURCE_SKILL_DIR" \
    INSTALL_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "$MB_PY" << 'PYEOF' 2>&1
import hashlib, json, os, tempfile, sys
from pathlib import Path
sys.path.insert(0, os.path.join(os.environ["MB_OC_SOURCE"], "adapters"))
from opencode_files import absolute
from opencode_install_io import checkpoint
files = [f for f in os.environ.get("INSTALLED_FILES_STR", "").split("\n") if f]
raw_backups = [b for b in os.environ.get("BACKED_UP_STR", "").split("\n") if b]
clients = [c for c in os.environ.get("CLIENTS_INSTALLED_STR", "").split("\n") if c]
clients_failed = [c for c in os.environ.get("CLIENTS_FAILED_STR", "").split("\n") if c]
extensions_installed = [e for e in os.environ.get("EXTENSIONS_INSTALLED_STR", "").split("\n") if e]
pi_global_extensions_owned = os.environ["PI_GLOBAL_EXTENSIONS_OWNED"] == "1"


def _ordered_unique(items):
    return list(dict.fromkeys(items))


def _sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _backup_path(entry: str) -> str:
    parts = entry.split("|", 1)
    return parts[1] if len(parts) == 2 else ""


path = os.environ["MANIFEST_PATH"]
# Identity shortcuts do not create new backups. Carry the live original
# mappings across reinstall, including skill backups outside discovery dirs.
try:
    with open(path) as previous_file:
        previous = json.load(previous_file)
except (OSError, ValueError):
    previous = {}
if not isinstance(previous, dict):
    previous = {}
previous_backups = previous.get("backups", []) if isinstance(previous, dict) else []
if not isinstance(previous_backups, list):
    previous_backups = []
backups = _ordered_unique([
    b for b in [*previous_backups, *raw_backups]
    if isinstance(b, str) and os.path.lexists(_backup_path(b))
])
oc_root = os.environ["MB_OC_ROOT"].rstrip("/") + "/"
oc_roots = (oc_root, os.environ["MB_OC_LEGACY"].rstrip("/") + "/")
oc_prior = previous if previous.get("home", os.environ.get("HOME")) == os.environ.get("HOME") else {}
oc_previous = [f for f in oc_prior.get("files", []) if isinstance(f, str) and f.startswith(oc_roots)]
hashes = {f: h for f, h in (oc_prior.get("file_sha256") or {}).items() if f.startswith(oc_roots)}
alias = os.environ["MB_OC_ALIAS"]
if "home" not in oc_prior:
    oc_previous = [f for f in oc_previous if f != alias and not str(hashes.get(f, "")).startswith(("symlink:", "backup:"))]
    hashes = {f: h for f, h in hashes.items() if f in oc_previous}
hashes.update(json.loads(os.environ["MB_OC_BACKUP_HASHES"]))
hashes.update({f: _sha256(f) for f in _ordered_unique(files) if not f.startswith(oc_roots) and os.path.isfile(f) and not os.path.islink(f)})
delta = {}
for file, digest in json.loads(os.environ["MB_OC_PENDING_HASHES"]).items():
    # Overlapping roots need the most-specific requested spelling for ownership.
    for root in sorted(oc_roots, key=lambda root: len(str(absolute(root))), reverse=True):
        canonical_root = str(absolute(root)).rstrip("/") + "/"
        if file.startswith(canonical_root):
            file = root + file[len(canonical_root):]
            break
    delta[file] = digest
hashes.update({f: h for f, h in delta.items() if h is not None})
removed = {f for f, h in delta.items() if h is None}
hashes = {f: h for f, h in hashes.items() if f not in removed}
project_root = os.environ.get("MANIFEST_PROJECT_ROOT", "")
visited = os.environ.get("CLIENTS_VISITED_STR", "").splitlines()
if not visited or oc_prior.get("project_root") == project_root:
    # Early refusals leave previous successes AND failures discoverable for rollback.
    clients += [c for c in oc_prior.get("clients", []) if c not in visited]
    clients_failed += [c for c in oc_prior.get("adapters_failed", []) if c not in visited]
    if not visited and (oc_prior.get("clients") or oc_prior.get("adapters_failed")):
        project_root = oc_prior.get("project_root", "")
manifest = {
    "schema_version": 1,
    "installed_at": os.environ["INSTALL_DATE"],
    "skill": "skill-memory-bank",
    "files": [f for f in _ordered_unique([*files, *oc_previous]) if f not in removed],
    # Content of each regular file as written, so the next install can tell an
    # untouched leftover of this version from a file the user edited.
    "file_sha256": hashes,
    "backups": backups,
    # A10: per-project cross-agent adapters invoked at install time (excludes
    # claude-code, whose lifecycle is managed directly by install/uninstall.sh)
    # + the project root they were installed into, so uninstall.sh can call
    # each adapter's own `uninstall` and decrement the shared AGENTS.md refcount.
    "clients": _ordered_unique(clients),
    # A17: adapters that failed (nonzero exit) or were missing/not-executable —
    # a non-empty list here is why install.sh's own exit code is nonzero.
    "adapters_failed": _ordered_unique(clients_failed),
    # adapter-parity T2: host families ("pi"/"opencode") whose extension
    # offer was explicitly accepted this run. Empty array on decline/skip/no
    # offer shown — never inferred, always the literal accepted set (REQ-002).
    "extensions_installed": _ordered_unique(extensions_installed),
    "pi_global_extensions_owned": pi_global_extensions_owned,
    "project_root": project_root,
    # Whose install this is: saved options and owned files apply only to this HOME.
    "home": os.environ.get("HOME", ""),
    # A21: the install options as requested (language, full --clients list
    # including claude-code) so `mb-upgrade.sh` can reapply them non-interactively
    # on the next re-install instead of silently resetting to en/claude-code-only.
    "language": os.environ.get("MANIFEST_LANGUAGE", ""),
    "comments_language": os.environ.get("MANIFEST_COMMENTS_LANGUAGE", ""),
    "clients_requested": os.environ.get("MANIFEST_CLIENTS_REQUESTED", ""),
    # adapter-parity T7 (REQ-015/017): this global manifest is claude-code's
    # own manifest (it has no separate adapters/claude-code.sh manifest file —
    # its lifecycle is managed directly here). claude-code is the reference
    # tier: statusline, subagents (Task tool), lifecycle-hooks, session-memory
    # and update-notify all ship natively — nothing to declare as limited.
    "platform_limited": [],
}
if os.environ.get("MANIFEST_ONLY") == "opencode":
    # A shared record retains every other host's options and authority verbatim.
    foreign_files = [f for f in previous.get("files", []) if not f.startswith(oc_roots)]
    foreign_hashes = {f: h for f, h in (previous.get("file_sha256") or {}).items() if not f.startswith(oc_roots)}
    manifest["files"] = _ordered_unique([*foreign_files, *manifest["files"]])
    manifest["file_sha256"] = foreign_hashes | manifest["file_sha256"]
    manifest["backups"] = _ordered_unique([
        *[b for b in previous_backups if not b.split("|", 1)[0].startswith(oc_roots)],
        *[b for b in backups if b.split("|", 1)[0].startswith(oc_roots)],
    ])
    manifest["platform_limited"] = previous.get("platform_limited", [])
    manifest["extensions_installed"] = _ordered_unique([
        *[h for h in previous.get("extensions_installed", [])
          if h != "opencode" and (h != "pi" or pi_global_extensions_owned)],
        *extensions_installed,
    ])
    manifest["clients_requested"] = previous.get("clients_requested", "")
    manifest = previous | manifest | {"install_scope": "opencode"}
d = os.path.dirname(path) or "."
fd, tmp = tempfile.mkstemp(dir=d, prefix=".mb-manifest.")
try:
    with os.fdopen(fd, "w") as f:
        json.dump(manifest, f, indent=2)
    context = os.environ.get("_MB_OC_IO_CONTEXT")
    if context and Path(context, "pending.json").is_file():
        checkpoint(Path(context), path, tmp)
    else:
        os.replace(tmp, path)
except Exception:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise
PYEOF
  ); then
    echo "  Manifest write failed (target: $MANIFEST):" >&2
    while IFS= read -r line; do
      printf '    %s\n' "$line"
    done <<< "$mf_output" >&2
    MB_MANIFEST_FAILED=1
    return 1
  fi
  MB_MANIFEST_FLUSHED=1
  OC_PENDING_HASHES='{}'
}

_mb_on_exit() {
  local rc=$?   # preserve the triggering exit code across the flush
  if [ -n "${_MB_OC_IO_CONTEXT:-}" ] && [ -f "$_MB_OC_IO_CONTEXT/pending.json" ]; then
    if [ ! -f "$_MB_OC_IO_CONTEXT/rollback-started" ]; then
      _mb_oc_io mark "${_MB_OC_EXPECTED_POSTS:-}" >/dev/null && _mb_oc_io abort || rc=1
    else
      rc=1
    fi
  fi
  if [ "$MB_MANIFEST_FLUSHED" != 1 ] && [ "$MB_MANIFEST_FAILED" != 1 ]; then
    flush_manifest || rc=1
  fi
  _mb_oc_close || rc=1
  rm -rf "$MB_RUN_TMP"
  return "$rc"
}

# shellcheck disable=SC1091
. "$SOURCE_SKILL_DIR/adapters/_lib_agents_md.sh"
# shellcheck source=adapters/_lib_pi_global.sh
. "$SOURCE_SKILL_DIR/adapters/_lib_pi_global.sh"
# shellcheck source=adapters/_lib_pi_owned.sh
. "$SOURCE_SKILL_DIR/adapters/_lib_pi_owned.sh"
# scripts/_lib.sh already sourced above (needed early for mb_resolve_manifest_path).

count_matching_files() {
  find "$1" -maxdepth 1 -type f -name "$2" | wc -l | tr -d ' '
}

# ═══ Arg parsing ═══
VALID_CLIENTS=("${MB_VALID_CLIENTS[@]}")
VALID_LANGUAGES=("${MB_VALID_LANGUAGES[@]}")
CLIENTS=""                  # unset sentinel — triggers interactive or default
LANGUAGE=""                 # unset sentinel — triggers interactive or default
COMMENTS_LANGUAGE=""        # empty = same as LANGUAGE
PROJECT_ROOT=""             # empty = saved project root, else PWD
NON_INTERACTIVE=0
ONLY=""
# adapter-parity T2: opt-in host parity-extension offer (pi/opencode only).
# WITH_EXTENSIONS_FLAG=1 means "don't prompt — decide from WITH_EXTENSIONS_VALUE".
# Empty value = accept every offered host; non-empty = comma list of hosts.
WITH_EXTENSIONS_FLAG=0
WITH_EXTENSIONS_VALUE=""
# --no-extensions is the explicit opt-out (same as --with-extensions=none).
NO_EXTENSIONS=0
KEY_RULES_MODE=""           # default|keep; empty = prompt on a TTY, else default/keep

show_help() {
  cat <<HELP_EOF
Usage: install.sh [OPTIONS]

Installs Memory Bank (global ~/.claude/) and optionally writes cross-agent
adapters (.cursor/, .windsurf/, .clinerules/, etc.) into a project directory.

Options:
  --only opencode        Install/update only OpenCode; keep other hosts untouched.
  --clients <list>        Comma-separated client list.
                          Valid: claude-code, cursor, windsurf, cline, kilo,
                                 opencode, pi, codex
                          If omitted and running in a TTY → interactive menu.
                          Non-TTY default: claude-code only.
  --language <code>       Language of agent responses (and, by default, code comments).
                          Valid: en, ru, es, pt, zh
                          If omitted and running in a TTY → interactive prompt.
                          Non-TTY default: en.
  --comments-language <code>
                          Language of code comments when it differs from --language
                          (e.g. --language ru --comments-language en). Same codes.
                          A project can override both: /mb language <code> [--comments <code>].
  --project-root <path>   Target directory for cross-agent adapters (default: PWD).
  --non-interactive       Never prompt; use defaults when --clients not passed.
  --key-rules <mode>      Key rules selection (the block at the top of CLAUDE.md /
                          AGENTS.md): default = catalog defaults, keep = current
                          user selection. If omitted: checklist prompt on a TTY;
                          otherwise default on first install, keep on re-install.
  --with-extensions[=<list>]
                          Opt in to pi/opencode host parity extensions (session
                          memory, subagent dispatch, GraphRAG promotion)
                          without an interactive prompt. Bare flag accepts
                          every offered host; a comma list (e.g. pi,opencode)
                          scopes acceptance to those hosts only. \`none\` is the
                          explicit opt-out. Same effect as the MB_WITH_EXTENSIONS
                          env var. Ignored unless --clients includes pi and/or
                          opencode. Recorded extension consent survives reinstall.
  --no-extensions         Explicitly decline the host parity-extension offer
                          (same as --with-extensions=none). --only opencode
                          installs the global lifecycle plugin + global agents
                          by default; use this flag to keep the base install.
  --help                  Show this message.

A re-install reuses saved scope, extension consent, language, comments
language, clients and project root; pass a flag to change supported options. With no saved
manifest (pipx install --force, a cleaned Homebrew keg) they are inferred from
~/.claude/memory-bank-config.json and the clients' adapter manifests.

Examples:
  install.sh                                         # Interactive menu (TTY)
  install.sh --non-interactive                       # claude-code only, no prompt
  install.sh --language ru                           # install Russian language rules
  install.sh --clients claude-code,cursor            # + .cursor/ adapter in PWD
  install.sh --clients cursor,windsurf,opencode     # Multi-client, no claude-code
  install.sh --clients pi,opencode --with-extensions # accept both hosts' parity extensions
HELP_EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --only)
      [ "${2:-}" = opencode ] || { echo '[install.sh] --only requires opencode' >&2; exit 1; }
      ONLY=opencode; shift 2 ;;
    --clients)
      CLIENTS="${2:-}"
      [ -z "$CLIENTS" ] && { echo "[install.sh] --clients requires an argument" >&2; exit 1; }
      shift 2
      ;;
    --project-root)
      PROJECT_ROOT="${2:-}"
      [ -z "$PROJECT_ROOT" ] && { echo "[install.sh] --project-root requires an argument" >&2; exit 1; }
      shift 2
      ;;
    --language)
      LANGUAGE="${2:-}"
      [ -z "$LANGUAGE" ] && { echo "[install.sh] --language requires an argument" >&2; exit 1; }
      shift 2
      ;;
    --comments-language)
      COMMENTS_LANGUAGE="${2:-}"
      [ -z "$COMMENTS_LANGUAGE" ] && { echo "[install.sh] --comments-language requires an argument" >&2; exit 1; }
      shift 2
      ;;
    --non-interactive)
      NON_INTERACTIVE=1; shift ;;
    --no-extensions)
      NO_EXTENSIONS=1; shift ;;
    --key-rules|--key-rules=*)
      if [ "$1" = "--key-rules" ]; then KEY_RULES_MODE="${2:-}"; shift; else KEY_RULES_MODE="${1#--key-rules=}"; fi
      shift
      case "$KEY_RULES_MODE" in
        default|keep) ;;
        *) echo "[install.sh] --key-rules must be default or keep" >&2; exit 1 ;;
      esac
      ;;
    --with-extensions)
      WITH_EXTENSIONS_FLAG=1; WITH_EXTENSIONS_VALUE=""; shift ;;
    --with-extensions=*)
      WITH_EXTENSIONS_FLAG=1
      WITH_EXTENSIONS_VALUE="${1#--with-extensions=}"
      shift
      ;;
    --help|-h)
      show_help; exit 0 ;;
    *)
      echo "[install.sh] unknown argument: $1 (use --help)" >&2
      exit 1
      ;;
  esac
done

# ═══ Interactive client picker ═══
# Triggers only when: --clients empty AND stdin is TTY AND --non-interactive not set.
# Env override: MB_CLIENTS="claude-code,cursor" bash install.sh — skip prompt too.
if [ -z "$CLIENTS" ] && [ -n "${MB_CLIENTS:-}" ]; then
  CLIENTS="$MB_CLIENTS"
fi
if [ -z "$LANGUAGE" ] && [ -n "${MB_LANGUAGE:-}" ]; then
  LANGUAGE="$MB_LANGUAGE"
fi
if [ -z "$COMMENTS_LANGUAGE" ] && [ -n "${MB_COMMENTS_LANGUAGE:-}" ]; then
  COMMENTS_LANGUAGE="$MB_COMMENTS_LANGUAGE"
fi
# adapter-parity T2 (REQ-005): MB_WITH_EXTENSIONS env has the same contract as
# --with-extensions[=<list>] — an explicit CLI flag always wins. `+x` (not
# `-n`) so an env var set to the empty string still means "accept every
# offered host", matching the bare-flag behavior.
if [ "$WITH_EXTENSIONS_FLAG" != "1" ] && [ -n "${MB_WITH_EXTENSIONS+x}" ]; then
  WITH_EXTENSIONS_FLAG=1
  WITH_EXTENSIONS_VALUE="$MB_WITH_EXTENSIONS"
fi
if [ "$NO_EXTENSIONS" = 1 ]; then
  if [ "$WITH_EXTENSIONS_FLAG" = 1 ]; then
    echo "[install.sh] --no-extensions conflicts with --with-extensions/MB_WITH_EXTENSIONS" >&2
    exit 1
  fi
  WITH_EXTENSIONS_FLAG=1
  WITH_EXTENSIONS_VALUE=none
fi

mb_opencode_install_scope || exit 1
mb_validate_opencode_scope || exit 1
if [ "$ONLY" = opencode ]; then CLIENTS=opencode; fi

# A plain re-run keeps the previous install's choices (saved in the manifest);
# whatever was passed explicitly (flag or MB_* env) wins. The project root: run
# inside a project (.git / .memory-bank, not the skill checkout itself) → that
# project, as before A21; elsewhere (pipx from ~, the skill dir) → the saved one.
CWD_IS_PROJECT=0
if { [ -e "$PWD/.git" ] || [ -d "$PWD/.memory-bank" ]; } && ! [ "$PWD" -ef "$SOURCE_SKILL_DIR" ]; then
  CWD_IS_PROJECT=1
fi
PREV_MANIFEST_SRC="$(mb_previous_manifest "$SOURCE_SKILL_DIR" "$MANIFEST")"
# Recorded consent is not inferred from installed plugin contents.
if [ "$WITH_EXTENSIONS_FLAG" = 0 ] && [ -f "$PREV_MANIFEST_SRC" ]; then
  saved_extensions=$(jq -r --arg home "$HOME" 'if .home == $home then (.extensions_installed // [] | join(",")) else "" end' "$PREV_MANIFEST_SRC") || exit 1
  if [ -n "$saved_extensions" ]; then
    WITH_EXTENSIONS_FLAG=1; WITH_EXTENSIONS_VALUE="$saved_extensions"
    if [ "$ONLY" = opencode ]; then
      case ",$saved_extensions," in *,opencode,*) WITH_EXTENSIONS_VALUE=opencode ;; *) WITH_EXTENSIONS_VALUE="none" ;; esac
      if [ "$WITH_EXTENSIONS_VALUE" = none ]; then WITH_EXTENSIONS_FLAG=0; WITH_EXTENSIONS_VALUE=""; fi
    fi
  fi
fi
# --only opencode is the native OpenCode path: accept the global lifecycle
# extension by default. An explicit --no-extensions / --with-extensions=none
# or a saved choice that excludes opencode wins.
if [ "$ONLY" = opencode ] && [ "$WITH_EXTENSIONS_FLAG" = 0 ] && [ "$NO_EXTENSIONS" = 0 ]; then
  WITH_EXTENSIONS_FLAG=1
  WITH_EXTENSIONS_VALUE=opencode
fi
# No usable manifest (pipx --force / reinstall, a cleaned brew keg): infer the
# options from what the earlier install left in $HOME and this project.
MB_INFERRED_FROM=""
if { [ -z "$CLIENTS" ] || [ -z "$LANGUAGE" ] || [ -z "$PROJECT_ROOT" ]; } \
  && { mb_saved_install_options "$PREV_MANIFEST_SRC" \
    || mb_inferred_install_options "${PROJECT_ROOT:-$PWD}"; }; then
  if [ -z "$LANGUAGE" ]; then
    LANGUAGE="$MB_SAVED_LANGUAGE"
    [ -z "$COMMENTS_LANGUAGE" ] && COMMENTS_LANGUAGE="$MB_SAVED_COMMENTS_LANGUAGE"
  fi
  [ -z "$CLIENTS" ] && CLIENTS="$MB_SAVED_CLIENTS"
  if [ -z "$PROJECT_ROOT" ] && [ "$CWD_IS_PROJECT" = 1 ]; then
    PROJECT_ROOT="$PWD"
    [ -n "$MB_SAVED_PROJECT_ROOT" ] && ! [ "$PWD" -ef "$MB_SAVED_PROJECT_ROOT" ] \
      && echo "[install.sh] installing into the current project $PWD (previous install: $MB_SAVED_PROJECT_ROOT)" >&2
  elif [ -z "$PROJECT_ROOT" ] && [ -n "$MB_SAVED_PROJECT_ROOT" ]; then
    if [ -d "$MB_SAVED_PROJECT_ROOT" ]; then
      PROJECT_ROOT="$MB_SAVED_PROJECT_ROOT"
    else
      echo "[install.sh] saved project root $MB_SAVED_PROJECT_ROOT is gone — using $PWD" >&2
    fi
  fi
  if [ -n "$MB_INFERRED_FROM" ]; then
    echo "[install.sh] no previous install manifest — options inferred from $MB_INFERRED_FROM: language=${LANGUAGE:-en} clients=${CLIENTS:-claude-code} project=${PROJECT_ROOT:-$PWD} (pass --language/--clients/--project-root to change)" >&2
  else
    echo "[install.sh] saved options: language=$LANGUAGE clients=${CLIENTS:-claude-code} project=${PROJECT_ROOT:-$PWD} (pass --language/--clients/--project-root to change)" >&2
  fi
fi
[ -z "$PROJECT_ROOT" ] && PROJECT_ROOT="$PWD"

interactive_pick_clients() {
  echo ""
  echo -e "${BOLD}Which AI coding agents do you want to enable?${NC}"
  echo "  Claude Code is recommended as the primary target."
  echo "  Cross-agent adapters write per-client config (.cursor/, .windsurf/, etc.)"
  echo "  into the current project ($PROJECT_ROOT)."
  echo ""
  local idx=1
  for c in "${VALID_CLIENTS[@]}"; do
    local marker=" "
    [ "$c" = "claude-code" ] && marker="*"
    printf "  [%d]%s %s\n" "$idx" "$marker" "$c"
    idx=$((idx + 1))
  done
  echo ""
  echo "  Enter numbers separated by spaces or commas (e.g. '1 2 5'),"
  echo "  'all' for every client, or press Enter for just claude-code."
  echo ""
  printf "> "
  local reply
  IFS= read -r reply </dev/tty || reply=""
  reply="${reply// /,}"         # spaces → commas
  reply="${reply//,,/,}"         # collapse double commas
  reply="${reply#,}"; reply="${reply%,}"

  if [ -z "$reply" ]; then
    CLIENTS="claude-code"
    echo "  → selected: claude-code (default)"
    return
  fi

  if [ "$reply" = "all" ]; then
    CLIENTS="$(IFS=,; echo "${VALID_CLIENTS[*]}")"
    echo "  → selected: $CLIENTS"
    return
  fi

  local picked=()
  IFS=',' read -ra parts <<< "$reply"
  for p in "${parts[@]}"; do
    p="${p// /}"
    [ -z "$p" ] && continue
    if ! [[ "$p" =~ ^[0-9]+$ ]]; then
      echo "[install.sh] invalid selection: '$p' (expected number 1-${#VALID_CLIENTS[@]})" >&2
      exit 1
    fi
    local i=$((p - 1))
    if [ "$i" -lt 0 ] || [ "$i" -ge "${#VALID_CLIENTS[@]}" ]; then
      echo "[install.sh] out of range: '$p' (valid: 1-${#VALID_CLIENTS[@]})" >&2
      exit 1
    fi
    picked+=("${VALID_CLIENTS[$i]}")
  done

  if [ "${#picked[@]}" -eq 0 ]; then
    CLIENTS="claude-code"
    echo "  → selected: claude-code (default)"
  else
    CLIENTS="$(IFS=,; echo "${picked[*]}")"
    echo "  → selected: $CLIENTS"
  fi
}

interactive_pick_language() {
  echo ""
  echo -e "${BOLD}Which language should Memory Bank rules use?${NC}"
  echo "  This controls the installed global language rule and comment-language guidance."
  echo ""
  echo "  [1]* en  English"
  echo "  [2]  ru  Russian"
  echo "  [3]  es  Spanish"
  echo "  [4]  pt  Portuguese"
  echo "  [5]  zh  Chinese (Simplified)"
  echo ""
  echo "  Press Enter for English."
  echo ""
  printf "> "
  local reply
  IFS= read -r reply </dev/tty || reply=""
  reply="${reply// /}"

  case "$reply" in
    ""|"1"|"en")
      LANGUAGE="en"
      echo "  -> selected language: en"
      ;;
    "2"|"ru")
      LANGUAGE="ru"
      echo "  -> selected language: ru"
      ;;
    "3"|"es") LANGUAGE="es"; echo "  -> selected language: es" ;;
    "4"|"pt") LANGUAGE="pt"; echo "  -> selected language: pt" ;;
    "5"|"zh") LANGUAGE="zh"; echo "  -> selected language: zh" ;;
    *)
      echo "[install.sh] invalid language '$reply' (valid: ${VALID_LANGUAGES[*]})" >&2
      exit 1
      ;;
  esac
}

if [ -z "$CLIENTS" ]; then
  if [ "$NON_INTERACTIVE" -eq 1 ] || [ ! -t 0 ]; then
    CLIENTS="claude-code"
  else
    interactive_pick_clients
  fi
fi

if [ -z "$LANGUAGE" ]; then
  if [ "$NON_INTERACTIVE" -eq 1 ] || [ ! -t 0 ]; then
    LANGUAGE="en"
  else
    interactive_pick_language
  fi
fi

# Validate client list
IFS=',' read -ra CLIENTS_ARR <<< "$CLIENTS"
for c in "${CLIENTS_ARR[@]}"; do
  c_trimmed="${c// /}"
  valid=0
  for v in "${VALID_CLIENTS[@]}"; do
    [ "$c_trimmed" = "$v" ] && valid=1 && break
  done
  if [ "$valid" -eq 0 ]; then
    echo "[install.sh] invalid client '$c_trimmed'. Valid: ${VALID_CLIENTS[*]}" >&2
    exit 1
  fi
done

# Validate --with-extensions / MB_WITH_EXTENSIONS values (adapter-parity T2).
# The list is a closed set {pi, opencode, none} — an unrecognized name (e.g. a typo
# like "pie") must not be silently swallowed into an honest-looking
# `extensions_installed: []`; automation could then mistake a typo'd flag for
# "ran, nothing to do". A *valid* name simply absent from --clients still
# stays a silent no-op — that's the documented REQ-002 default, enforced by
# _mb_offer_extensions only ever asking about hosts present in --clients.
if [ "$WITH_EXTENSIONS_FLAG" = "1" ] && [ -n "$WITH_EXTENSIONS_VALUE" ]; then
  case ",$WITH_EXTENSIONS_VALUE," in
    *,none,*) [ "$WITH_EXTENSIONS_VALUE" = none ] || {
      echo "[install.sh] 'none' must be used alone in --with-extensions" >&2
      exit 1
    } ;;
  esac
  IFS=',' read -ra with_ext_arr <<< "$WITH_EXTENSIONS_VALUE"
  for we in "${with_ext_arr[@]}"; do
    # Trim LEADING/TRAILING whitespace only (not internal): `${we// /}` used
    # to strip every space, so "open code" silently became the valid
    # "opencode" — a value with INTERNAL whitespace must fail the closed-set
    # check below, not be quietly repaired into something else.
    we_trimmed="$we"
    we_trimmed="${we_trimmed#"${we_trimmed%%[![:space:]]*}"}"
    we_trimmed="${we_trimmed%"${we_trimmed##*[![:space:]]}"}"
    [ -z "$we_trimmed" ] && continue
    case "$we_trimmed" in
      pi|opencode|none) ;;
      *)
        echo "[install.sh] unknown --with-extensions host '$we_trimmed'. Valid: pi, opencode" >&2
        exit 1
        ;;
    esac
  done
fi

# ═══ Extension offer (adapter-parity T2 — REQ-001/002/004/005) ═══
#
# mb_install_host_extensions <host>
# Contract (stable seam consumed by T3/pi and T5/opencode):
#   Input:  $1 = host family, always "pi" or "opencode".
#   Called: exactly once per host that the user explicitly accepted (prompt
#           reply y/yes, --with-extensions[=list], or MB_WITH_EXTENSIONS) —
#           never on decline/skip. Never called before consent exists.
#   Output: a single human-readable status line; must not prompt further.
#   Return: 0 → host is recorded in the manifest's extensions_installed[]
#           (today's stub always returns 0 and writes nothing — it exists
#           only to prove/host the call site). Non-zero → offer accepted but
#           installation failed; the host is NOT recorded, install continues
#           (never fatal, mirrors every other adapter-install failure mode).
# T3 (pi: session-memory + graph-rag) landed — see the "pi" branch below.
# T5 (opencode: parity plugin + global agents) landed too — see the
# "opencode" branch below.
mb_install_host_extensions() {
  local host="$1"
  case "$host" in
    pi)
      PI_NATIVE_APPLY_ATTEMPTED=1
      # adapter-parity T3 (REQ-006/007/010): install BOTH parity extensions
      # (session-memory + graph-rag) into the global Pi extensions dir
      # ($HOME/.pi/agent/extensions/) — no separate project-local run
      # required. adapters/pi.sh reports per-extension success/failure on
      # its own status line; this only announces the host-level action so
      # "pi parity extensions" is always a stable substring to assert on.
      echo -e "  ${GREEN}✓${NC} pi parity extensions: installing session-memory + graph-rag"
      MB_MANIFEST_FLUSHED=0  # Even an early EXIT must consume the apply receipt.
      if ! MB_LANGUAGE="$LANGUAGE" _MB_PI_FULL_APPLY=1 \
          bash "$SOURCE_SKILL_DIR/adapters/pi.sh" install-global-extensions "$PROJECT_ROOT" \
          9>"$MB_RUN_TMP/pi-apply"; then
        echo -e "  ${RED}✗${NC} pi parity extensions: install failed" >&2
        return 1
      fi
      ;;
    opencode)
      # adapter-parity T5: one accept installs both global artifacts in
      # ~/.config/opencode:
      #   1. the agent roster (~/.config/opencode/agent/*.md);
      #   2. the lifecycle plugin (~/.config/opencode/plugins/memory-bank.js),
      #      which is inert outside a bank and defers to a project-local plugin.
      # MB_OC_GLOBAL_PLUGIN=1 tells Step 8's project adapter to remove stale
      # project-local copies instead of writing a second lifecycle plugin.
      # Both exports happen only AFTER install-global-agents succeeds, so a
      # failed accept never leaves capture-enabled code or a half-recorded
      # extension behind.
      echo -e "  ${GREEN}✓${NC} opencode parity extensions: global agents + global lifecycle plugin"
      if ! MB_LANGUAGE="$LANGUAGE" bash "$SOURCE_SKILL_DIR/adapters/opencode.sh" install-global-agents "$PROJECT_ROOT"; then
        echo -e "  ${RED}✗${NC} opencode parity extensions: global agents/plugin install failed" >&2
        return 1
      fi
      export MB_OC_PARITY_ACCEPTED=1
      export MB_OC_GLOBAL_PLUGIN=1
      ;;
    *)
      echo "[install.sh] mb_install_host_extensions: unknown host '$host'" >&2
      return 1
      ;;
  esac
  return 0
}

# Prints the space-separated subset of {pi, opencode} present in CLIENTS_ARR.
_mb_extension_hosts_present() {
  local host c
  for host in pi opencode; do
    for c in "${CLIENTS_ARR[@]}"; do
      if [ "${c// /}" = "$host" ]; then
        printf '%s ' "$host"
        break
      fi
    done
  done
}

# One prompt per host family present (TTY, no flag/env); flag/env accepts
# without prompting; no TTY + no flag/env → silent skip (REQ-002 default).
_mb_offer_extensions() {
  local hosts_present
  hosts_present="$(_mb_extension_hosts_present)"
  [ -z "$hosts_present" ] && return 0

  local host accept reply
  for host in $hosts_present; do
    accept=0
    if [ "$WITH_EXTENSIONS_FLAG" = "1" ]; then
      if [ -z "$WITH_EXTENSIONS_VALUE" ]; then
        accept=1
      else
        case ",${WITH_EXTENSIONS_VALUE// /}," in
          *",$host,"*) accept=1 ;;
        esac
      fi
    elif [ "$NON_INTERACTIVE" -eq 0 ] && [ -t 0 ]; then
      echo ""
      echo -e "${BOLD}Install $host parity extensions?${NC} (session memory, subagent dispatch)"
      echo "  Opt-in only — declining leaves this install unchanged."
      printf "  [y/N] > "
      IFS= read -r reply </dev/tty || reply=""
      case "$reply" in
        y|Y|yes|Yes|YES) accept=1 ;;
        *) accept=0 ;;
      esac
    fi

    if [ "$accept" -eq 1 ]; then
      if mb_install_host_extensions "$host"; then
        EXTENSIONS_INSTALLED+=("$host")
      elif [ "$host" = opencode ]; then
        ADAPTERS_FAILED+=("opencode")
      fi
    fi
  done
}

valid_language=0
for lang in "${VALID_LANGUAGES[@]}"; do
  [ "$LANGUAGE" = "$lang" ] && valid_language=1 && break
done
if [ "$valid_language" -eq 0 ]; then
  echo "[install.sh] invalid language '$LANGUAGE'. Valid: ${VALID_LANGUAGES[*]}" >&2
  exit 1
fi
if [ -n "$COMMENTS_LANGUAGE" ]; then
  valid_language=0
  for lang in "${VALID_LANGUAGES[@]}"; do
    [ "$COMMENTS_LANGUAGE" = "$lang" ] && valid_language=1 && break
  done
  if [ "$valid_language" -eq 0 ]; then
    echo "[install.sh] invalid comments language '$COMMENTS_LANGUAGE'. Valid: ${VALID_LANGUAGES[*]}" >&2
    exit 1
  fi
fi
# Adapters (AGENTS.md rules for pi/cursor/windsurf/...) render the same language pair.
export MB_LANGUAGE="$LANGUAGE" MB_COMMENTS_LANGUAGE="$COMMENTS_LANGUAGE"

echo ""
echo -e "${BOLD}═══ Installing skill-memory-bank ═══${NC}"
echo ""
COMMAND_COUNT="$(count_matching_files "$SOURCE_SKILL_DIR/commands" '*.md')"
AGENT_COUNT="$(count_matching_files "$SOURCE_SKILL_DIR/agents" '*.md')"
HOOK_COUNT="$(count_matching_files "$SOURCE_SKILL_DIR/hooks" '*.sh')"
SCRIPT_COUNT="$(count_matching_files "$SOURCE_SKILL_DIR/scripts" 'mb-*.sh')"
echo "  • Global RULES.md (TDD, SOLID, Clean Architecture, FSD for frontend)"
echo "  • $COMMAND_COUNT dev commands (/mb, /commit, /review, /test, etc.)"
echo "  • $AGENT_COUNT agents (mb-doctor, mb-manager, plan-verifier, mb-codebase-mapper)"
echo "  • $HOOK_COUNT hooks (block-dangerous, file-change-log, session-end-autosave, mb-pre-compact)"
echo "  • $SCRIPT_COUNT mb-* scripts (plan-sync, plan-done, idea, idea-promote, adr, migrate-structure, compact, …)"
echo "  • Settings hooks (SessionStart, PreCompact, Stop, …)"
echo "  • Preferred language: $LANGUAGE"
echo ""

# ═══ Step 0: Preflight dependency check ═══
# Can be skipped via MB_SKIP_DEPS_CHECK=1 (CI / isolated envs).
if [ "${MB_SKIP_DEPS_CHECK:-0}" != "1" ]; then
  echo -e "${BLUE}[0/7] Dependency check${NC}"
  if ! bash "$SOURCE_SKILL_DIR/scripts/mb-deps-check.sh" --install-hints; then
    echo ""
    echo -e "${RED}✗${NC} Required dependencies missing. Install them first and re-run install.sh."
    echo "   (Override: MB_SKIP_DEPS_CHECK=1 bash install.sh)"
    exit 1
  fi
fi

# The previous install's manifest, read before this run rewrites it. PREV_OWNED:
# the files it wrote; PREV_UNCHANGED: those still exactly as it wrote them
# (sha256 from the manifest; a manifest without hashes: not modified after the
# manifest itself was written). An unchanged file of ours is replaced without a
# backup (I-250); an edited one keeps its backup; files only the old version
# wrote are cleaned up by remove_previous_orphans.
MB_RUN_TMP="$(mktemp -d)"
MB_RUN_START="$MB_RUN_TMP/run-start"
touch "$MB_RUN_START"
PREV_MANIFEST="$MB_RUN_TMP/prev-manifest.json"
PREV_OWNED="$MB_RUN_TMP/prev-owned.txt"
PREV_UNCHANGED="$MB_RUN_TMP/prev-unchanged.txt"
: > "$PREV_OWNED"
: > "$PREV_UNCHANGED"
if [ -n "$PREV_MANIFEST_SRC" ] && cp -p "$PREV_MANIFEST_SRC" "$PREV_MANIFEST" 2>/dev/null; then
  # Only a manifest of this HOME counts (a shared checkout can carry another HOME's list).
  MB_HOME_DIR="$HOME" "$MB_PY" - "$PREV_MANIFEST" "$PREV_OWNED" "$PREV_UNCHANGED" 2>/dev/null <<'PY' || : > "$PREV_OWNED"
import hashlib, json, os, sys
manifest, owned_out, unchanged_out = sys.argv[1:4]
prev = json.load(open(manifest))
home = os.environ["MB_HOME_DIR"].rstrip("/") + "/"
hashes = prev.get("file_sha256") or {}
written_at = os.path.getmtime(manifest)
owned = [f for f in dict.fromkeys(prev.get("files") or []) if isinstance(f, str) and f.startswith(home)]

def unchanged(path):
    # Pi settings are merge-managed and never an orphan or backup candidate.
    pi = home + ".pi/agent/"
    if path in {pi + "settings.json", *(pi + f"prompts/{name}.md" for name in ("mb", "start", "work"))}:
        return False
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    if path in hashes:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest() == hashes[path]
    return int(os.path.getmtime(path)) <= int(written_at)

with open(owned_out, "w") as fh:
    fh.write("".join(f + "\n" for f in owned))
with open(unchanged_out, "w") as fh:
    fh.write("".join(f + "\n" for f in owned if unchanged(f)))
PY
fi
# No previous manifest at all: ownership is judged per file instead
# (scripts/_install_options.sh::mb_written_by_last_install).
MB_LAST_INSTALL_AT=""
if [ -z "$PREV_MANIFEST_SRC" ] && [ -f "$CLAUDE_DIR/memory-bank-config.json" ]; then
  MB_LAST_INSTALL_AT="$(mb_mtime "$CLAUDE_DIR/memory-bank-config.json")"
fi

_mb_oc_preflight_existing() {
  local src kind=owned-alias
  for src in "$SOURCE_SKILL_DIR"/commands/*.md; do
    [ -f "$src" ] || continue
    _mb_oc_require_replaceable "$OPENCODE_DIR/commands/$(basename "$src")" "$PREV_MANIFEST" "$OPENCODE_DIR" >/dev/null || return $?
  done
  if [ -d "$OPENCODE_SKILL_ALIAS" ] && [ ! -L "$OPENCODE_SKILL_ALIAS" ]; then kind=owned-directory; fi
  _mb_oc_require_replaceable "$OPENCODE_SKILL_ALIAS" "$PREV_MANIFEST" "$OPENCODE_DIR" "$kind" >/dev/null
}

if [ "$ONLY" = opencode ]; then
  _mb_strict_file uninstall-manifest "$MANIFEST" "$MANIFEST" "$OPENCODE_DIR" || { rm -rf "$MB_RUN_TMP"; exit 1; }
  if [ -f "$MANIFEST" ] && ! jq -e --arg project "$PROJECT_ROOT" '
    .project_root == $project or
    ((.clients // []) + (.adapters_failed // []) | all(. == "opencode"))
  ' "$MANIFEST" >/dev/null; then
    echo "[install.sh] cannot change project for foreign host records in $MANIFEST; use the same project or a separate authoritative manifest via MB_MANIFEST_PATH" >&2
    rm -rf "$MB_RUN_TMP"
    exit 1
  fi
  _mb_oc_preflight_existing || { rm -rf "$MB_RUN_TMP"; exit 1; }
  _mb_strict_file regular "$OPENCODE_DIR/AGENTS.md" "$PREV_MANIFEST" "$OPENCODE_DIR" || { rm -rf "$MB_RUN_TMP"; exit 1; }
  MB_OC_PREFLIGHT_EXTENSIONS="$WITH_EXTENSIONS_FLAG" bash "$SOURCE_SKILL_DIR/adapters/opencode.sh" preflight "$PROJECT_ROOT" || { rm -rf "$MB_RUN_TMP"; exit 1; }
fi

# A shared checkout can hold another HOME's record. This install ignores it and
# writes its own, so set it aside instead of letting the OpenCode IO refuse it.
# An explicit MB_MANIFEST_PATH or recorded OpenCode state stays authoritative: refuse.
if [ -z "${MB_MANIFEST_PATH:-}" ] && [ -f "$MANIFEST" ] && jq -e --arg home "$HOME" '
  has("home") and .home != $home and
  ([.clients[]?, .adapters_failed[]?] | index("opencode") == null)
' "$MANIFEST" >/dev/null 2>&1; then
  mv -f "$MANIFEST" "$MANIFEST.other-home" || { rm -rf "$MB_RUN_TMP"; exit 1; }
  echo "[install.sh] manifest of another HOME kept as $MANIFEST.other-home" >&2
fi

# Probe metadata I/O and existing OpenCode authority before any user-file writer.
_mb_oc_context || { rm -rf "$MB_RUN_TMP"; exit 1; }
if ! _mb_oc_io probe "$MANIFEST" "$OPENCODE_DIR" || ! _mb_oc_preflight_existing; then
  _mb_oc_close || true
  rm -rf "$MB_RUN_TMP"
  exit 1
fi
if [ -f "$MANIFEST" ] && jq -e --arg project "$PROJECT_ROOT" '
  (.project_root // "") as $prior |
  $prior != "" and $prior != $project and
  ([.clients[]?, .adapters_failed[]?] | index("opencode") != null)
' "$MANIFEST" >/dev/null; then
  echo "[install.sh] unresolved OpenCode project ownership; uninstall the recorded project before switching" >&2
  _mb_oc_close || true
  rm -rf "$MB_RUN_TMP"
  exit 1
fi
if [ -n "$PREV_MANIFEST_SRC" ]; then
  PI_GLOBAL_EXTENSIONS_OWNED="$(_pi_full_record_owned "$SOURCE_SKILL_DIR" "$PREV_MANIFEST_SRC")" || {
    _mb_oc_close || true
    rm -rf "$MB_RUN_TMP"
    exit 1
  }
fi
export _MB_OC_INSTALL_RECORD="$MANIFEST" _MB_OC_INSTALL_ROOT="$OPENCODE_DIR"
trap _mb_on_exit EXIT
[ -f "$MANIFEST" ] || flush_manifest

# Invariant: the extension offer/install runs AFTER every argument-validation
# step above (client list, --with-extensions closed-set, language) AND AFTER
# the EXIT trap is armed. mb_install_host_extensions's stub body is a no-op
# today, but T3/T5 replace it with a real per-host installer at this exact
# seam — arming the trap first means a real installer that writes files then
# fails partway still leaves a manifest record of what landed (rollback
# source), instead of writing files with no recorded evidence they exist.
_mb_offer_extensions
[ ! -f "$_MB_OC_IO_CONTEXT/failed" ] && [ ! -f "$_MB_OC_IO_CONTEXT/pending.json" ] || exit 1

_mb_has_claude_marker() { grep -qxF -- "$CLAUDE_MB_START_MARKER" "$1"; }

backup_if_exists() {
  # Skip-when-identical backup with rotation (keeps only the latest backup).
  # Args: $1 = target path, $2 (optional) = expected content path.
  # If $2 is given and target content already matches expected, return 2 (skip marker).
  # Legacy 1-arg callers keep previous behavior: unconditional backup.
  local target="$1"
  local expected="${2:-}"
  # I-250: a file the previous install wrote and nobody edited since is ours —
  # replace it, no backup. Edited files, foreign files and directories (a real
  # checkout may sit at a skill path) keep the backup below.
  # MB_BLOCK_FILE=1: a file holding our marked block that the caller rewrites
  # keeping the user's text verbatim — ours if the previous install wrote it.
  # MB_ALWAYS_BACKUP=1 forces one for a caller that cannot keep the user's text.
  # Without a previous manifest: a file written by the last install and not
  # edited since, or a block file carrying our marker.
  local own_list="$PREV_UNCHANGED" own_now=mb_written_by_last_install
  [ "${MB_BLOCK_FILE:-0}" = 1 ] && own_list="$PREV_OWNED" && own_now=_mb_has_claude_marker
  if [ "${MB_ALWAYS_BACKUP:-0}" != 1 ] && [ -f "$target" ] && [ ! -L "$target" ] \
    && { grep -qxF -- "$target" "$own_list" || { [ -z "$PREV_MANIFEST_SRC" ] && "$own_now" "$target"; }; }; then
    rm -f -- "$target"
    return 0
  fi
  if [ -e "$target" ] || [ -L "$target" ]; then
    if [ -L "$target" ]; then
      local managed_root resolved_target
      case "$target" in
        "$CLAUDE_DIR"/*) managed_root="$CLAUDE_DIR" ;;
        "$CODEX_DIR"/*) managed_root="$CODEX_DIR" ;;
        "$CURSOR_DIR"/*) managed_root="$CURSOR_DIR" ;;
        "$OPENCODE_DIR"/*) managed_root="$OPENCODE_DIR" ;;
        "$PI_AGENT_DIR"/*) managed_root="$PI_AGENT_DIR" ;;
        *) managed_root="" ;;
      esac
      if [ -n "$managed_root" ]; then
        resolved_target=$(mb_resolve_real_path "$target")
        if ! mb_path_is_within "$resolved_target" "$managed_root"; then
          echo "[install.sh] refusing to back up symlink target outside managed dir: $target -> $resolved_target" >&2
          return 1
        fi
      fi
    fi
    if [ -n "$expected" ] && [ -f "$expected" ] && cmp -s "$target" "$expected"; then
      return 2
    fi
    # Rotation: remove any previous .pre-mb-backup.* for this target.
    # Prevents the "backup creep" problem (hundreds of stale backups accumulating
    # across repeat installs). We keep only the freshest snapshot.
    # Pi scans ~/.pi/agent/skills/* as skills, so keep Pi skill backups outside
    # that discovery directory to avoid duplicate "memory-bank" skill conflicts.
    local old backup proof
    if [ "$target" = "$PI_SKILL_ALIAS" ]; then
      mkdir -p "$PI_AGENT_DIR/.memory-bank-backups"
      for old in "$PI_AGENT_DIR/.memory-bank-backups/memory-bank.pre-mb-backup."*; do
        [ -e "$old" ] || [ -L "$old" ] || continue
        rm -rf -- "$old"
      done
      backup="$PI_AGENT_DIR/.memory-bank-backups/memory-bank.pre-mb-backup.$(date +%s)"
    elif [ "$target" = "$OPENCODE_SKILL_ALIAS" ]; then
      proof=$(_mb_strict_file backup-hash "$target" "$PREV_MANIFEST" "$OPENCODE_DIR") || return 1
      _mb_strict_file path "$OPENCODE_DIR/.memory-bank-backups/backup" "$PREV_MANIFEST" "$OPENCODE_DIR" || return 1
      mkdir -p "$OPENCODE_DIR/.memory-bank-backups"
      backup="$(mktemp -d "$OPENCODE_DIR/.memory-bank-backups/memory-bank.pre-mb-backup.XXXXXXXX")"
      rmdir "$backup"
    else
      # H-4: NEVER rotate away the OLDEST backup — it holds the user's TRUE
      # original. If one already exists, the current file is an MB artifact from a
      # prior install: prune only newer (MB-generated) backups, keep the original,
      # re-record it in this run's manifest, and take no new backup.
      # (compgen-free glob; tolerates "no match" without nullglob.)
      local mb_oldest="" mb_old
      for mb_old in "$target".pre-mb-backup.*; do
        { [ -e "$mb_old" ] || [ -L "$mb_old" ]; } || continue
        mb_oldest="$mb_old"; break   # glob is lexically sorted → oldest epoch first
      done
      if [ -n "$mb_oldest" ]; then
        for mb_old in "$target".pre-mb-backup.*; do
          { [ -e "$mb_old" ] || [ -L "$mb_old" ]; } || continue
          [ "$mb_old" = "$mb_oldest" ] && continue
          rm -rf -- "$mb_old"
        done
        BACKED_UP_FILES+=("$target|$mb_oldest")
        return 0
      fi
      backup="$target.pre-mb-backup.$(date +%s).$$"
    fi
    mv "$target" "$backup"
    BACKED_UP_FILES+=("$target|$backup")
    if [ "$target" = "$OPENCODE_SKILL_ALIAS" ]; then
      OC_BACKUP_HASHES=$(printf '%s' "$OC_BACKUP_HASHES" | jq --arg p "$backup" --arg h "$proof" '. + {($p): $h}') || return 1
    fi
  fi
}

quarantine_legacy_opencode_skill_backups() {
  # Old installers used ~/.opencode/skills/memory-bank.backup.*. OpenCode still
  # scans that root, so those backup directories can shadow the current skill.
  # Move only MB-generated backup directories, preserving them outside discovery.
  local legacy_skills="$OPENCODE_LEGACY_DIR/skills"
  local backup_root="$OPENCODE_LEGACY_DIR/.memory-bank-backups"
  local old base dest i
  [ -d "$legacy_skills" ] || return 0

  for old in "$legacy_skills"/memory-bank.backup.* "$legacy_skills"/memory-bank.pre-mb-backup.*; do
    [ -e "$old" ] || [ -L "$old" ] || continue
    [ -e "$old/SKILL.md" ] || [ -L "$old/SKILL.md" ] || continue
    if ! _mb_oc_require_replaceable "$old" "$PREV_MANIFEST" "$OPENCODE_LEGACY_DIR" owned-directory >/dev/null 2>&1; then
      echo "[install.sh] preserved unverified legacy OpenCode backup: $old" >&2
      continue
    fi
    _mb_strict_file path "$backup_root/backup" "$PREV_MANIFEST" "$OPENCODE_LEGACY_DIR" || return 1
    mkdir -p "$backup_root"
    base="$(basename "$old")"
    dest="$backup_root/$base"
    i=2
    while [ -e "$dest" ] || [ -L "$dest" ]; do
      dest="$backup_root/$base.$i"
      i=$((i + 1))
    done
    _mb_oc_apply "$MANIFEST" "$OPENCODE_LEGACY_DIR" \
      "$(jq -cn --arg path "$old" --arg retain "$dest" '[{path:$path,retain:$retain,expected:null},{path:$retain}]')" \
      oc_checkpoint oc_record_quarantine "$old" "$dest" || return 1
  done
}

quarantine_legacy_opencode_managed_plugin() {
  # OpenCode also auto-discovers ~/.opencode/plugins/*. A legacy MB-managed plugin
  # there loads alongside the project plugin, so move only marker-confirmed MB files.
  local old="$OPENCODE_LEGACY_DIR/plugins/memory-bank.js"
  local backup_root="$OPENCODE_LEGACY_DIR/.memory-bank-backups/plugins"
  local dest i
  { [ -e "$old" ] || [ -L "$old" ]; } || return 0
  if ! _mb_oc_require_replaceable "$old" "$PREV_MANIFEST" "$OPENCODE_LEGACY_DIR" >/dev/null 2>&1; then
    echo "[install.sh] preserved unverified legacy OpenCode plugin: $old" >&2
    return 0
  fi

  _mb_strict_file path "$backup_root/backup" "$PREV_MANIFEST" "$OPENCODE_LEGACY_DIR" || return 1
  mkdir -p "$backup_root"
  dest="$backup_root/memory-bank.js.pre-mb-backup.$(date +%s)"
  i=2
  while [ -e "$dest" ] || [ -L "$dest" ]; do
    dest="$backup_root/memory-bank.js.pre-mb-backup.$(date +%s).$i"
    i=$((i + 1))
  done
  _mb_oc_apply "$MANIFEST" "$OPENCODE_LEGACY_DIR" "$(_mb_oc_paths "$old" "$dest")" oc_checkpoint \
    oc_quarantine_plugin "$old" "$dest"
}

oc_quarantine_plugin() {
  mv "$1" "$2" || return 1
  oc_record_quarantine "$1" "$2"
}

oc_record_quarantine() {
  local old="$1" dest="$2"
  INSTALLED_FILES+=("$dest")
  BACKED_UP_FILES+=("$old|$dest")
}

install_file() {
  local src="$1" dst="$2"
  case "$dst" in "$OPENCODE_DIR"/*)
    local state backup=""
    state="$(_mb_oc_require_replaceable "$dst" "$PREV_MANIFEST" "$OPENCODE_DIR")" || return $?
    if [ "$state" = legacy ]; then backup="$(_mb_oc_legacy_backup "$dst" "$PREV_MANIFEST" "$OPENCODE_DIR")" || return 1; fi
    _mb_oc_apply "$MANIFEST" "$OPENCODE_DIR" "$(_mb_oc_source_paths "$dst" "$src" ${backup:+"$backup"})" oc_checkpoint \
      oc_install_file "$src" "$dst" "$backup"
    return $?
    ;;
  esac
  mkdir -p "$(dirname "$dst")"

  # Content-identity shortcut — avoid spurious .pre-mb-backup.* on repeat installs.
  if [ -f "$dst" ] && cmp -s "$src" "$dst"; then
    [[ "$dst" == *.sh || "$dst" == *.py ]] && chmod +x "$dst"
    INSTALLED_FILES+=("$dst")
    return 0
  fi

  backup_if_exists "$dst"
  cp "$src" "$dst"
  [[ "$dst" == *.sh || "$dst" == *.py ]] && chmod +x "$dst"
  INSTALLED_FILES+=("$dst")
}

oc_checkpoint() {
  OC_PENDING_HASHES="$_MB_OC_POST_HASHES"
  flush_manifest
}

oc_install_file() {
  _mb_oc_replace "$2" "$PREV_MANIFEST" "$OPENCODE_DIR" "$1" "${3:-}" || return 1
  if [ -n "${3:-}" ]; then BACKED_UP_FILES+=("$2|$3"); fi
  INSTALLED_FILES+=("$2")
}

# A18 (CDX-I4): the language-rule strings are resolved through
# memory_bank_skill._texttools (single source of truth, pytest-covered)
# instead of these bash case statements — es/zh used to fall through both
# with an empty string (`> **Language** — ` with nothing after the dash).
# Locales without a vetted translation fall back to the English strings and
# report it once via a stderr warning, resolved lazily and memoized so the
# `run_texttool` subprocess only runs once per install even though
# language_rule_full/short/comments_language_name are each called multiple
# times (CLAUDE.md merge branches, settings.json, memory-bank-config.json).
LANG_STRINGS_RESOLVED=0
LANG_RULE_FULL=""
LANG_RULE_SHORT=""
LANG_COMMENTS_NAME=""

resolve_language_strings() {
  [ "$LANG_STRINGS_RESOLVED" = "1" ] && return 0
  local out used_fallback
  out="$(run_texttool language-strings --language "$LANGUAGE" ${COMMENTS_LANGUAGE:+--comments-language "$COMMENTS_LANGUAGE"})"
  LANG_RULE_FULL="$(printf '%s\n' "$out" | sed -n 's/^RULE_FULL=//p')"
  LANG_RULE_SHORT="$(printf '%s\n' "$out" | sed -n 's/^RULE_SHORT=//p')"
  LANG_COMMENTS_NAME="$(printf '%s\n' "$out" | sed -n 's/^COMMENTS_LANGUAGE=//p')"
  used_fallback="$(printf '%s\n' "$out" | sed -n 's/^USED_FALLBACK=//p')"
  if [ "$used_fallback" = "1" ]; then
    echo "[install] language '$LANGUAGE' not yet localized — using en" >&2
  fi
  LANG_STRINGS_RESOLVED=1
}

language_rule_full() {
  resolve_language_strings
  printf '%s' "$LANG_RULE_FULL"
}

language_rule_short() {
  resolve_language_strings
  printf '%s' "$LANG_RULE_SHORT"
}

comments_language_name() {
  resolve_language_strings
  printf '%s' "$LANG_COMMENTS_NAME"
}

run_texttool() {
  PYTHONSAFEPATH=1 PYTHONPATH="$SOURCE_SKILL_DIR${PYTHONPATH:+:$PYTHONPATH}" \
    "$MB_PY" -m memory_bank_skill._texttools "$@"
}

localize_installed_file() {
  local file="$1"
  local after_marker="${2:-}"
  [ -f "$file" ] || return 0
  run_texttool localize-file \
    --path "$file" \
    --rule-full "$(language_rule_full)" \
    --rule-short "$(language_rule_short)" \
    --comments-language "$(comments_language_name)" \
    --after-marker "$after_marker"
}

# Apply localization in-place to an arbitrary file (not bound to "standard" target).
# Uses the same language-substitution logic as localize_installed_file() but skips the
# file-existence-is-acceptable short-circuit; caller guarantees the file exists.
localize_path_inplace() {
  local file="$1"
  local after_marker="${2:-}"
  [ -f "$file" ] || return 0
  run_texttool localize-file \
    --path "$file" \
    --rule-full "$(language_rule_full)" \
    --rule-short "$(language_rule_short)" \
    --comments-language "$(comments_language_name)" \
    --after-marker "$after_marker"
}

# Idempotent copy+localize: compose expected post-install content in a temp file,
# compare with the current dst, and skip the backup+write entirely when they match.
install_file_localized() {
  local src="$1" dst="$2" marker="${3:-}"
  mkdir -p "$(dirname "$dst")"

  local tmp
  tmp="$(mktemp)"
  cp "$src" "$tmp"
  localize_path_inplace "$tmp" "$marker"

  if [ -f "$dst" ] && cmp -s "$tmp" "$dst"; then
    rm -f "$tmp"
    INSTALLED_FILES+=("$dst")
    return 0
  fi

  backup_if_exists "$dst"
  mv "$tmp" "$dst"
  INSTALLED_FILES+=("$dst")
}

write_language_config() {
  local config_path="$CLAUDE_DIR/memory-bank-config.json"
  mkdir -p "$CLAUDE_DIR"
  cat > "$config_path" <<EOF
{
  "preferred_language": "$LANGUAGE",
  "comments_language": "$COMMENTS_LANGUAGE",
  "language_rule": "$(language_rule_full)"
}
EOF
  INSTALLED_FILES+=("$config_path")
}

install_symlink() {
  local source="$1"
  local dest="$2"
  if [ "$dest" = "$OPENCODE_SKILL_ALIAS" ]; then
    local ownership=owned-alias state
    [ ! -d "$dest" ] || [ -L "$dest" ] || ownership=owned-directory
    if ! state="$(_mb_oc_require_replaceable "$dest" "$PREV_MANIFEST" "$OPENCODE_DIR" "$ownership")"; then
      echo "[install.sh] preserved unmanaged alias: $dest; inspect it before retrying" >&2
      return 1
    fi
    # A legacy alias is re-created so its identity gets recorded; a foreign target is quarantined.
    if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$source" ] && [ "$state" != legacy ]; then
      INSTALLED_FILES+=("$dest")
      return 0
    fi
    local backup="" quarantine="" paths
    mkdir -p "$(dirname "$dest")" || return 1
    paths="$(jq -cn --arg path "$dest" --arg link "$source" '[{path:$path,expected:{link:$link}}]')" || return 1
    if [ "$state" = legacy ] && [ -L "$dest" ] && [ "$(readlink "$dest")" != "$source" ]; then
      quarantine="$(_mb_oc_legacy_backup "$dest" "$PREV_MANIFEST" "$OPENCODE_DIR")" || return 1
      paths="$(jq -cn --arg path "$dest" --arg link "$source" --arg q "$quarantine" --arg old "$(readlink "$dest")" \
        '[{path:$path,expected:{link:$link}},{path:$q,expected:{link:$old}}]')" || return 1
    elif [ "$ownership" = owned-directory ]; then
      _mb_strict_file path "$OPENCODE_DIR/.memory-bank-backups/backup" "$PREV_MANIFEST" "$OPENCODE_DIR" || return 1
      mkdir -p "$OPENCODE_DIR/.memory-bank-backups" || return 1
      backup="$(mktemp -d "$OPENCODE_DIR/.memory-bank-backups/memory-bank.pre-mb-backup.XXXXXXXX")" || return 1
      rmdir "$backup" || return 1
      paths="$(jq -cn --arg path "$dest" --arg retain "$backup" --arg link "$source" '[{path:$path,retain:$retain,expected:{link:$link}},{path:$retain}]')" || return 1
    fi
    _mb_oc_apply "$MANIFEST" "$OPENCODE_DIR" "$paths" oc_checkpoint oc_install_alias "$source" "$dest" "$backup" "$quarantine"
    return $?
  fi
  mkdir -p "$(dirname "$dest")"

  if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$source" ]; then
    INSTALLED_FILES+=("$dest")
    return
  fi

  if [ -L "$dest" ]; then
    # Replacing a symlink is safe: remove the link itself, never its target.
    # This supports upgrades from pipx/share aliases outside ~/.claude.
    rm -f "$dest"
  else
    backup_if_exists "$dest"
  fi
  ln -s "$source" "$dest"
  INSTALLED_FILES+=("$dest")
}

oc_install_alias() {
  local source="$1" dest="$2" backup="$3" quarantine="${4:-}"
  if [ -n "$quarantine" ]; then
    _mb_strict_file quarantine-alias "$dest" "$PREV_MANIFEST" "$OPENCODE_DIR" "$quarantine" || return 1
    BACKED_UP_FILES+=("$dest|$quarantine")
  elif [ -L "$dest" ]; then rm -f "$dest" || return 1; fi
  _mb_strict_file symlink "$dest" "$PREV_MANIFEST" "$OPENCODE_DIR" "$source" || return 1
  INSTALLED_FILES+=("$dest")
  if [ -n "$backup" ]; then BACKED_UP_FILES+=("$dest|$backup"); fi
}

resolve_dir() {
  (cd "$1" 2>/dev/null && pwd -P)
}

ensure_skill_aliases() {
  mkdir -p "$CLAUDE_DIR/skills" "$CODEX_DIR/skills" "$CURSOR_DIR/skills" "$PI_AGENT_DIR/skills" \
    "$OPENCODE_DIR/skills"
  quarantine_legacy_opencode_skill_backups
  quarantine_legacy_opencode_managed_plugin

  local source_real canonical_real
  source_real="$(resolve_dir "$SOURCE_SKILL_DIR")"
  canonical_real=""
  if [ -e "$CANONICAL_SKILL_DIR" ] || [ -L "$CANONICAL_SKILL_DIR" ]; then
    canonical_real="$(resolve_dir "$CANONICAL_SKILL_DIR")"
  fi

  if [ "$canonical_real" != "$source_real" ]; then
    install_symlink "$SOURCE_SKILL_DIR" "$CANONICAL_SKILL_DIR"
    echo -e "  ${GREEN}✓${NC} canonical skill: $CANONICAL_SKILL_DIR"
  else
    INSTALLED_FILES+=("$CANONICAL_SKILL_DIR")
    echo -e "  ${YELLOW}~${NC} canonical skill already points to source"
  fi

  install_symlink "$CANONICAL_SKILL_DIR" "$CLAUDE_SKILL_ALIAS"
  install_symlink "$CANONICAL_SKILL_DIR" "$CODEX_SKILL_ALIAS"
  install_symlink "$CANONICAL_SKILL_DIR" "$CURSOR_SKILL_ALIAS"
  install_symlink "$CANONICAL_SKILL_DIR" "$PI_SKILL_ALIAS"
  install_symlink "$CANONICAL_SKILL_DIR" "$OPENCODE_SKILL_ALIAS"
  echo -e "  ${GREEN}✓${NC} Claude/Codex/Cursor/Pi/OpenCode skill aliases"
}

# Global host blocks (Codex / OpenCode / Pi): a short host header plus the compact
# rules core (CLAUDE-GLOBAL.md). The Key rules block above them is written by
# Step 5.5 (mb-rules.sh sync --scope=user); detailed rules stay in the skill's
# rules/RULES.md (AGR-063, AGR-066).
opencode_agents_section() {
  cat <<EOF || return 1
$OPENCODE_START_MARKER

# Memory Bank — OpenCode Global Entry Point

- Native OpenCode 2 dispatch: \`subagent({agent, description, prompt, model?: "provider/model#variant", sessionID?})\`.
- On OpenCode >= 2.3 subagents always run in the background: after dispatch end the turn; the \`/mb work\` loop continues when the \`<subagent>\` report arrives, and canonical state never advances before it.
- Omit model for role pins/inheritance; \`/mb work --model inherit\` and \`--step-model role=inherit\` override pins for this run only.
- Before changes, read applicable detailed rules at the pointer below and project \`RULES.md\` / \`.memory-bank/RULES.md\`; links do not load rules.
- Without parity extensions, suggest \`install.sh --with-extensions=opencode\` once per session; stay silent once installed.

EOF
  OPENCODE_SKILL_ALIAS="$OPENCODE_SKILL_ALIAS" "$MB_PY" - "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md" <<'PY' || return 1
import os
import sys
from pathlib import Path

root = os.environ["OPENCODE_SKILL_ALIAS"]
text = Path(sys.argv[1]).read_text(encoding="utf-8")
print(text.replace("~/.claude/RULES.md", root + "/rules/RULES.md")
      .replace("~/.claude/skills/memory-bank", root))
PY
  cat <<EOF || return 1

$OPENCODE_END_MARKER
EOF
}

install_opencode_global_agents() {
  _mb_strict_file regular "$OPENCODE_DIR/AGENTS.md" "$PREV_MANIFEST" "$OPENCODE_DIR" || return 1
  _mb_oc_apply "$MANIFEST" "$OPENCODE_DIR" "$(_mb_oc_paths "$OPENCODE_DIR/AGENTS.md")" oc_checkpoint oc_install_global_block
}

oc_install_global_block() {
  local section state file="$OPENCODE_DIR/AGENTS.md" tmp legacy=1
  _mb_strict_file regular "$file" "$PREV_MANIFEST" "$OPENCODE_DIR" || return 1
  section="$(mktemp)" || return 1
  if ! opencode_agents_section > "$section"; then
    rm -f "$section"
    return 1
  fi
  # One required Python call prevents shell substitutions from hiding resolver errors.
  if ! PYTHONSAFEPATH=1 PYTHONPATH="$SOURCE_SKILL_DIR${PYTHONPATH:+:$PYTHONPATH}" \
    "$MB_PY" - "$section" "$LANGUAGE" "$COMMENTS_LANGUAGE" "$OPENCODE_START_MARKER" <<'PY'
import sys

from memory_bank_skill._texttools import localize_file, resolve_language_strings

strings = resolve_language_strings(sys.argv[2], sys.argv[3] or None)
if strings.used_fallback:
    print(f"[install] language '{sys.argv[2]}' not yet localized — using en", file=sys.stderr)
if not localize_file(sys.argv[1], rule_full=strings.rule_full, rule_short=strings.rule_short,
                     comments_language=strings.comments_language, after_marker=sys.argv[4]):
    raise FileNotFoundError(sys.argv[1])
PY
  then
    rm -f "$section"
    return 1
  fi
  if [ -f "$file" ]; then
    legacy=0
    grep -qxF -- "<!-- memory-bank:start -->" "$file" || legacy=$?
  fi
  [ "$legacy" -le 1 ] || { rm -f "$section"; return 1; }
  # Upgrade: rename the old shared marker pair in place so the upsert below
  # refreshes the block instead of appending a second one.
  if [ "$legacy" = 0 ]; then
    tmp="$(mktemp "$file.XXXXXX")" || { rm -f "$section"; return 1; }
    cp -p "$file" "$tmp" || { rm -f "$tmp" "$section"; return 1; }
    awk -v os="<!-- memory-bank:start -->" -v oe="<!-- memory-bank:end -->" \
      -v ns="$OPENCODE_START_MARKER" -v ne="$OPENCODE_END_MARKER" '
      $0 == os { $0 = ns } $0 == oe { $0 = ne } { print }
    ' "$file" > "$tmp" && mv -f "$tmp" "$file" || { rm -f "$tmp" "$section"; return 1; }
  fi
  state="$(_mb_oc_upsert "$file" "$OPENCODE_START_MARKER" "$OPENCODE_END_MARKER" "$section")" || { rm -f "$section"; return 1; }
  rm -f "$section" || return 1
  INSTALLED_FILES+=("$OPENCODE_DIR/AGENTS.md")
  echo -e "  ${GREEN}✓${NC} OpenCode AGENTS.md ($state)"
}

codex_agents_section() {
  local codex_ref="$CODEX_DIR"
  # shellcheck disable=SC2088 # Literal instruction pointer; runtime paths use CODEX_DIR.
  [ "$CODEX_DIR" != "$HOME/.codex" ] || codex_ref="~/.codex"
  cat <<EOF
$CODEX_START_MARKER

# Memory Bank — Codex Global Entry Point

Codex loads this file at startup. Skill: \`$codex_ref/skills/memory-bank/SKILL.md\`.
- Codex has no native \`/mb\` slash commands: for \`/mb <command>\` read
  \`$codex_ref/skills/memory-bank/commands/mb.md\` (it routes to \`commands/<command>.md\`) and follow it.
- Subagent roles: \`$codex_ref/agents/<name>.toml\` — dispatch by name with
  \`spawn_agent(agent_type="<name>", message=…)\`; roles carry model/effort; overrides require host support.
- Global native hooks: \`$codex_ref/hooks.json\`; review/trust with \`/hooks\`.
- Before coding, read relevant \`$codex_ref/skills/memory-bank/rules/RULES.md\` and project RULES; links do not inject contents.
- Active bank + standard/large/extra implementation: automatically use \`/mb work\`: read \`$codex_ref/skills/memory-bank/commands/work.md\`; run its helpers/named roles. Trivial/small follow Task routing.

EOF
  "$MB_PY" -c 'import pathlib, sys; print(pathlib.Path(sys.argv[1]).read_text().replace("~/.claude/RULES.md", sys.argv[2] + "/rules/RULES.md").replace("~/.claude/skills/memory-bank", sys.argv[2]), end="")' \
    "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md" "$codex_ref/skills/memory-bank"
  cat <<EOF

$CODEX_END_MARKER
EOF
}

install_codex_global_agents() {
  local section state
  # Localize the section like the Claude/Pi blocks — without this a `--language ru`
  # install left "respond in English" inside ~/.codex/AGENTS.md.
  section="$(mktemp)"
  codex_agents_section > "$section"
  localize_path_inplace "$section" "$CODEX_START_MARKER"
  state="$(mb_upsert_marked_block "$CODEX_DIR/AGENTS.md" "$CODEX_START_MARKER" "$CODEX_END_MARKER" "$section")"
  rm -f "$section"
  INSTALLED_FILES+=("$CODEX_DIR/AGENTS.md")
  echo -e "  ${GREEN}✓${NC} Codex AGENTS.md ($state)"
}

# Codex discovers subagent roles as TOML in ~/.codex/agents/ and runs them through
# `spawn_agent(agent_type=<name>)`; the renderer composes partials and maps `effort`.
# Global roles use shipped defaults; a project pipeline must not leak into other projects.
install_codex_agent_roles() {
  local f name roles_tmp count=0 pipeline="$SOURCE_SKILL_DIR/references/pipeline.default.yaml"
  roles_tmp="$(mktemp -d)"
  for f in "$SOURCE_SKILL_DIR"/agents/*.md; do
    [ -f "$f" ] || continue
    head -5 "$f" | grep -qiE '^partial:[[:space:]]*true[[:space:]]*$' && continue
    name="$(basename "$f" .md)"
    "$MB_PY" "$SOURCE_SKILL_DIR/scripts/mb-agent-render.py" "$f" --skill-dir "$SOURCE_SKILL_DIR" \
      --host codex --pipeline "$pipeline" > "$roles_tmp/$name.toml"
    install_file "$roles_tmp/$name.toml" "$CODEX_DIR/agents/$name.toml"
    count=$((count + 1))
  done
  rm -rf "$roles_tmp"
  echo -e "  ${GREEN}✓${NC} Codex subagent roles ($count in $CODEX_DIR/agents)"
}


# ═══ Step 1: Rules ═══
if [ "$ONLY" = opencode ]; then
  install_opencode_global_agents
  for f in "$SOURCE_SKILL_DIR"/commands/*.md; do
    [ -f "$f" ] || continue
    install_file "$f" "$OPENCODE_DIR/commands/$(basename "$f")"
  done
  install_symlink "$SOURCE_SKILL_DIR" "$OPENCODE_SKILL_ALIAS"
else
echo -e "${BLUE}[1/7] Rules${NC}"
install_file_localized "$SOURCE_SKILL_DIR/rules/RULES.md" "$CLAUDE_DIR/RULES.md"
echo -e "  ${GREEN}✓${NC} RULES.md"

if [ -f "$CLAUDE_DIR/CLAUDE.md" ]; then
  claude_has_start=0
  claude_has_end=0
  grep -qF -- "$CLAUDE_MB_START_MARKER" "$CLAUDE_DIR/CLAUDE.md" 2>/dev/null && claude_has_start=1
  grep -qF -- "$CLAUDE_MB_END_MARKER" "$CLAUDE_DIR/CLAUDE.md" 2>/dev/null && claude_has_end=1

  if [ "$claude_has_start" -eq 0 ]; then
    # No MB start marker at all yet — the whole current file is 100% user
    # content. Capture it BEFORE backup_if_exists moves it aside (same
    # capture-then-backup order as the paired-marker branch below) so the
    # live file stays self-contained from THIS install onward: [original
    # content][MB block]. Previously this branch backed the original up and
    # then `>>`-appended to a path backup_if_exists had already `mv`'d away,
    # which silently behaves like `>` — the live file ended up with ONLY the
    # MB block, and the original content was recoverable ONLY by uninstall.sh
    # blind-restoring the backup (which also clobbered any edits made after
    # install — CDX-I9 / A20).
    claude_orig_tmp="$CLAUDE_DIR/CLAUDE.md.orig.tmp"
    cp "$CLAUDE_DIR/CLAUDE.md" "$claude_orig_tmp"
    MB_BLOCK_FILE=1 backup_if_exists "$CLAUDE_DIR/CLAUDE.md"
    {
      if grep -q '[^[:space:]]' "$claude_orig_tmp"; then
        awk 'NF { last=NR } { lines[NR]=$0 } END { for (i=1; i<=last; i++) print lines[i] }' "$claude_orig_tmp"
        printf '\n\n'
      fi
      printf '%s\n\n' "$CLAUDE_MB_START_MARKER"
      cat "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md"
      printf '\n%s\n' "$CLAUDE_MB_END_MARKER"
    } > "$CLAUDE_DIR/CLAUDE.md"
    rm -f "$claude_orig_tmp"
    localize_installed_file "$CLAUDE_DIR/CLAUDE.md" "$CLAUDE_MB_START_MARKER"
    INSTALLED_FILES+=("$CLAUDE_DIR/CLAUDE.md")
    echo -e "  ${GREEN}✓${NC} CLAUDE.md (merged)"
  elif [ "$claude_has_end" -eq 0 ]; then
    # Legacy/hand-edited file: a start marker with no matching end marker
    # (pre-A13 files never wrote one). We do NOT try to guess where "our"
    # content ends without a paired end marker — take a full backup first
    # (recoverable via uninstall.sh's backup-restore step) and append a
    # fresh, properly paired block rather than destructively consuming
    # start..EOF (the old M-5 bug).
    MB_ALWAYS_BACKUP=1 backup_if_exists "$CLAUDE_DIR/CLAUDE.md"
    {
      printf '\n%s\n\n' "$CLAUDE_MB_START_MARKER"
      cat "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md"
      printf '\n%s\n' "$CLAUDE_MB_END_MARKER"
    } >> "$CLAUDE_DIR/CLAUDE.md"
    localize_installed_file "$CLAUDE_DIR/CLAUDE.md" "$CLAUDE_MB_START_MARKER"
    INSTALLED_FILES+=("$CLAUDE_DIR/CLAUDE.md")
    echo -e "  ${GREEN}✓${NC} CLAUDE.md (merged)"
  else
    # A13 (M-5): paired markers present — replace strictly between them,
    # preserving anything before the start marker AND after the end marker.
    # Capture both slices BEFORE backup_if_exists runs: it `mv`s the live
    # file out to the backup path on its first call for a given target, so
    # reading "$CLAUDE_DIR/CLAUDE.md" afterwards would hit a file that no
    # longer exists at that path.
    claude_before_tmp="$CLAUDE_DIR/CLAUDE.md.before.tmp"
    claude_after_tmp="$CLAUDE_DIR/CLAUDE.md.after.tmp"
    # The Key rules block is ours too (re-rendered at Step 5.5): leave it out of
    # the user slice so it never triggers a backup.
    awk -v s="$CLAUDE_MB_START_MARKER" '
      index($0, "<!-- mb-key-rules:start -->") { kr = 1 }
      kr { if (index($0, "<!-- mb-key-rules:end -->")) kr = 0; next }
      index($0, s) { exit }
      { print }
    ' "$CLAUDE_DIR/CLAUDE.md" > "$claude_before_tmp"
    awk -v e="$CLAUDE_MB_END_MARKER" '
      found { print; next }
      index($0, e) { found=1; next }
    ' "$CLAUDE_DIR/CLAUDE.md" > "$claude_after_tmp"
    # Back up ONLY when real user content lives outside our managed block. Both
    # slices are preserved verbatim by the rewrite below, so a file that is
    # nothing but our own block has nothing to lose — snapshotting it would mint
    # a fresh .pre-mb-backup.* on every repeat install and make the manifest
    # non-idempotent. When user content IS present, backup_if_exists still
    # applies H-4 (keep the oldest true original, re-record it, take no new one).
    if grep -q '[^[:space:]]' "$claude_before_tmp" || grep -q '[^[:space:]]' "$claude_after_tmp"; then
      MB_BLOCK_FILE=1 backup_if_exists "$CLAUDE_DIR/CLAUDE.md"
    fi
    {
      if grep -q '[^[:space:]]' "$claude_before_tmp"; then
        awk 'NF { last=NR } { lines[NR]=$0 } END { for (i=1; i<=last; i++) print lines[i] }' "$claude_before_tmp"
        printf '\n\n'
      fi
      printf '%s\n\n' "$CLAUDE_MB_START_MARKER"
      cat "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md"
      printf '\n%s\n' "$CLAUDE_MB_END_MARKER"
      if grep -q '[^[:space:]]' "$claude_after_tmp"; then
        printf '\n'
        cat "$claude_after_tmp"
      fi
    } > "$CLAUDE_DIR/CLAUDE.md"
    rm -f "$claude_before_tmp" "$claude_after_tmp"
    localize_installed_file "$CLAUDE_DIR/CLAUDE.md" "$CLAUDE_MB_START_MARKER"
    INSTALLED_FILES+=("$CLAUDE_DIR/CLAUDE.md")
    echo -e "  ${YELLOW}~${NC} CLAUDE.md (MB section refreshed)"
  fi
else
  mkdir -p "$CLAUDE_DIR"
  {
    printf '%s\n\n' "$CLAUDE_MB_START_MARKER"
    cat "$SOURCE_SKILL_DIR/rules/CLAUDE-GLOBAL.md"
    printf '\n%s\n' "$CLAUDE_MB_END_MARKER"
  } > "$CLAUDE_DIR/CLAUDE.md"
  localize_installed_file "$CLAUDE_DIR/CLAUDE.md" "$CLAUDE_MB_START_MARKER"
  INSTALLED_FILES+=("$CLAUDE_DIR/CLAUDE.md")
  echo -e "  ${GREEN}✓${NC} CLAUDE.md (created with marker)"
fi

write_language_config
echo -e "  ${GREEN}✓${NC} language preference ($LANGUAGE)"

# A25 (CDX-I13): these three ALWAYS run — independent of `--clients` — because
# the global agent-resources they install (skill alias + AGENTS.md + prompt
# templates under ~/.codex, ~/.config/opencode, ~/.pi/agent) are cheap,
# idempotent, and useful the moment a user opens that host, even before they
# ever pick it as a --clients target for THIS project. Gating global install
# by selected clients is a separate product decision, intentionally not
# implemented here (see docs/cross-agent-setup.md "Global agent resources").
install_opencode_global_agents
install_codex_global_agents
install_codex_agent_roles
pi_agents_state="$(SKILL_DIR="$SOURCE_SKILL_DIR" install_pi_global_agents)"
INSTALLED_FILES+=("$PI_AGENT_DIR/AGENTS.md")
echo -e "  ${GREEN}✓${NC} Pi AGENTS.md ($pi_agents_state)"
# A native installation whose own recorded files are missing or changed cannot
# authorize a settings write: leave settings and ownership metadata untouched and
# fall back to the bundled prompts. A pin-only problem is not corruption and still
# merges the skill, which keeps the retained publication proof valid.
pi_native_files_intact() {
  local f recorded
  [ -f "$PI_AGENT_DIR/.mb-global-extensions-manifest.json" ] || return 0
  # An unreadable ledger is its own diagnostic further down; do not mask it.
  [ -f "$PI_AGENT_DIR/.mb-pi-native-owned.json" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    [ -f "$f" ] && [ ! -L "$f" ] || return 1
    recorded="$(_pi_owned_sha "$f")" || return 1
    [ -n "$recorded" ] && [ "$recorded" = "$(_pi_sha256 "$f")" ] || return 1
  done < <(jq -r '.files[]? // empty' "$PI_AGENT_DIR/.mb-global-extensions-manifest.json" 2>/dev/null)
}
if ! pi_native_files_intact; then
  echo "  ! Pi settings.json: native installation files are missing or changed; settings left unchanged" >&2
elif MB_PYTHON="$MB_PY" install_pi_settings_skill; then
  INSTALLED_FILES+=("$PI_AGENT_DIR/settings.json")
  echo -e "  ${GREEN}✓${NC} Pi settings.json (memory-bank skill merged)"
else
  echo "  ! Pi settings.json: could not complete memory-bank skill merge" >&2
fi

# ═══ Step 2: Agents ═══
echo -e "${BLUE}[2/7] Agents${NC}"
agents_installed=0
agents_render_dir="$(mktemp -d)"
for f in "$SOURCE_SKILL_DIR"/agents/*.md; do
  [ -f "$f" ] || continue
  # Skip partials (frontmatter `partial: true`, e.g. mb-engineering-core): they are
  # composed into the agents that declare `compose:` (scripts/mb-agent-render.py),
  # not standalone subagents — keep them out of the ~/.claude/agents/ registry.
  if head -5 "$f" | grep -qiE '^partial:[[:space:]]*true[[:space:]]*$'; then
    # A copy placed there by hand is listed to the model as a dispatchable agent:
    # unchanged → removed, edited → moved aside (same rule as remove_previous_orphans).
    stray="$CLAUDE_DIR/agents/$(basename "$f")"
    if [ -f "$stray" ] && [ ! -L "$stray" ]; then
      if cmp -s "$f" "$stray"; then
        rm -f "$stray"
      else
        stray_backup="$stray.pre-mb-backup.$(date +%s)"
        mv "$stray" "$stray_backup"
        echo -e "  ${YELLOW}!${NC} $stray is a partial, not an agent, but was edited — moved to $stray_backup" >&2
      fi
    fi
    continue
  fi
  "$MB_PY" "$SOURCE_SKILL_DIR/scripts/mb-agent-render.py" "$f" --skill-dir "$SOURCE_SKILL_DIR" \
    > "$agents_render_dir/$(basename "$f")"
  install_file "$agents_render_dir/$(basename "$f")" "$CLAUDE_DIR/agents/$(basename "$f")"
  agents_installed=$((agents_installed + 1))
done
rm -rf "$agents_render_dir"
echo -e "  ${GREEN}✓${NC} ${agents_installed} agents (partials excluded from registry)"
# The MB Team track loop and large /mb work runs are Claude Code Workflow scripts; user-level workflows load from any project.
for wf in mb-team-track mb-work; do
  install_file "$SOURCE_SKILL_DIR/workflows/$wf.js" "$CLAUDE_DIR/workflows/$wf.js"
done
echo -e "  ${GREEN}✓${NC} workflows mb-team-track, mb-work (~/.claude/workflows/)"

# ═══ Step 3: Hooks ═══
echo -e "${BLUE}[3/7] Hooks${NC}"
# Bash hooks + the semantic-recall python CLI (mb-semantic.py) live side by side.
for f in "$SOURCE_SKILL_DIR"/hooks/*.sh "$SOURCE_SKILL_DIR"/hooks/*.py; do
  [ -f "$f" ] || continue
  install_file "$f" "$CLAUDE_DIR/hooks/$(basename "$f")"
done
# Shared helpers sourced/imported by the hooks via "$HOOK_DIR/lib/..." — bash session
# helpers AND the semantic python libs (semantic_*.py, indexer.py, searcher.py). The
# copied-path hooks (e.g. ~/.claude/hooks/mb-recall.sh) need lib/ as a sibling.
if [ -d "$SOURCE_SKILL_DIR/hooks/lib" ]; then
  mkdir -p "$CLAUDE_DIR/hooks/lib"
  for f in "$SOURCE_SKILL_DIR"/hooks/lib/*.sh "$SOURCE_SKILL_DIR"/hooks/lib/*.py; do
    [ -f "$f" ] || continue
    install_file "$f" "$CLAUDE_DIR/hooks/lib/$(basename "$f")"
  done
fi
echo -e "  ${GREEN}✓${NC} $(count_matching_files "$SOURCE_SKILL_DIR/hooks" '*.sh') hooks + semantic CLI"

# ═══ Step 4: Commands ═══
pi_native_commands_available() {
  # Availability is independent of consent to apply and grants no rollback
  # authority. A partial/suspect record or changed runtime keeps the fallback.
  MB_PYTHON="$MB_PY" pi_settings_tintin available >/dev/null 2>&1 || return 1
  local dest_dir="$PI_AGENT_DIR/extensions" f extension recorded
  local extensions=("$dest_dir/memory-bank-subagent.ts" "$dest_dir/pi_subagent_dispatch_core.mjs")
  for f in "$SOURCE_SKILL_DIR"/adapters/pi_native_*.mjs; do
    [ -f "$f" ] || continue
    extensions+=("$dest_dir/$(basename "$f")")
  done
  jq -es --arg package "$PI_TINTIN_PACKAGE" --args '
    length == 1 and (.[0] | .adapter == "pi" and .install_state == "complete" and
    .subagent_dispatch == true and .native.tintin_package == $package and
    (.files | type == "array") and ($ARGS.positional - .files | length == 0))
  ' "${extensions[@]}" >/dev/null 2>&1 < "$PI_AGENT_DIR/.mb-global-extensions-manifest.json" || return 1
  for extension in "${extensions[@]}"; do
    [ -f "$extension" ] && [ ! -L "$extension" ] || return 1
    recorded="$(_pi_owned_sha "$extension")" || return 1
    [ -n "$recorded" ] && [ "$recorded" = "$(_pi_sha256 "$extension")" ] || return 1
  done
}

pi_local_tintin_available() (
  # Use ordinary Pi's package path, but never activate it here or honor
  # Node preload flags while checking the shipped artifact.
  cd "$PROJECT_ROOT" || return 1
  command -v node >/dev/null 2>&1 || return 1
  local package="${PI_TINTIN_PACKAGE#npm:}"
  NODE_OPTIONS='' NODE_PATH='' node "$SOURCE_SKILL_DIR/adapters/pi_tintin_artifact.mjs" \
    "${MB_PI_TINTIN_ROOT:-$PI_AGENT_DIR/npm/node_modules/${package%@*}}" "$PI_TINTIN_PACKAGE"
)

update_pi_prompt() {
  # Same strict hash/regular-leaf/containment authority in both directions.
  # A preserved replacement is not added to INSTALLED_FILES or backed up.
  local mode="$1" source="$2" prompt="$3" result
  result=$("$MB_PY" - "$SOURCE_SKILL_DIR/adapters" "$mode" "$source" "$prompt" \
    "$PREV_MANIFEST" "$PI_AGENT_DIR" <<'PY'
import sys
import tempfile
from pathlib import Path

adapter_dir, mode, source, prompt, record, root = sys.argv[1:]
sys.path.insert(0, adapter_dir)
from opencode_files import contained, existing, owned, write

try:
    path = contained(prompt, root)
    if mode == "retire":
        if existing(path) is None or not owned(prompt, record, root):
            sys.exit(0)
        backups = contained(str(Path(root) / ".memory-bank-backups" / "unused"), root).parent
        backups.mkdir(exist_ok=True)
        backup = Path(tempfile.mkdtemp(prefix=f"{path.stem}-prompt.", dir=backups)) / path.name
        path.rename(backup)
        print(f"  ~ retired legacy Pi /{path.stem} prompt; backup: {backup}")
    else:
        write(source, prompt, record, root)
        print("written")
except ValueError:
    # Unmanaged/modified regular files, links and unsafe parents stay in place.
    sys.exit(0)
PY
  ) || return 1
  if [ "$result" = written ]; then
    INSTALLED_FILES+=("$prompt")
  elif [ -n "$result" ]; then
    printf '%s\n' "$result"
  fi
}

echo -e "${BLUE}[4/7] Commands${NC}"
pi_prompt_mode="write"
if pi_native_commands_available; then
  if pi_local_tintin_available; then
    if { [ "$PI_GLOBAL_EXTENSIONS_OWNED" != 1 ] || MB_PYTHON="$MB_PY" _pi_settings_edit legacy-remove; } &&
        MB_PYTHON="$MB_PY" _pi_settings_edit legacy-ready; then
      pi_prompt_mode="retire"
    fi
  else
    if [ "$PI_GLOBAL_EXTENSIONS_OWNED" = 1 ] && [ "$PI_NATIVE_APPLY_ATTEMPTED" = 0 ] &&
        [[ "$(_mb_extension_hosts_present)" == *'pi '* ]]; then
      MB_PYTHON="$MB_PY" _pi_settings_edit legacy-add || true
    fi
    echo "  ! Pi native commands not ready: keeping bundled Pi prompts (local Tintin $PI_TINTIN_PACKAGE unavailable). Provision the exact package in Pi, then rerun the regular installer; no native reapply needed." >&2
  fi
elif [ -e "$PI_AGENT_DIR/.mb-global-extensions-manifest.json" ] || [ -L "$PI_AGENT_DIR/.mb-global-extensions-manifest.json" ]; then
  echo "  ! Pi native installation could not be verified; keeping bundled prompts. Restore the exact local Tintin package and repair unsafe native state before retrying." >&2
fi
for f in "$SOURCE_SKILL_DIR"/commands/*.md; do
  [ -f "$f" ] || continue
  name="${f##*/}"
  # Claude Code has its own short /work (AGR-159); the other hosts keep commands/work.md.
  claude_src="$f"
  [ "$name" != work.md ] || claude_src="$SOURCE_SKILL_DIR/references/claude/work.md"
  install_file "$claude_src" "$CLAUDE_DIR/commands/$name"
  install_file "$f" "$OPENCODE_DIR/commands/$name"
  # Codex CLI reads slash-commands from ~/.codex/prompts/ (unknown frontmatter
  # fields are ignored by Codex, so the same source file is reused as-is).
  install_file "$f" "$CODEX_DIR/prompts/$name"
  pi_prompt="$PI_AGENT_DIR/prompts/$name"
  case "$name" in
    mb.md|start.md|work.md) update_pi_prompt "$pi_prompt_mode" "$f" "$pi_prompt" ;;
    *) install_file "$f" "$pi_prompt" ;;
  esac
done
echo -e "  ${GREEN}✓${NC} $(count_matching_files "$SOURCE_SKILL_DIR/commands" '*.md') commands/prompts"

# ═══ Step 5: Skill files ═══
echo -e "${BLUE}[5/7] Skill registration${NC}"
ensure_skill_aliases

# Global registration uses the installed alias and never grants hook trust.
"$MB_PY" "$CODEX_SKILL_ALIAS/adapters/codex-native-hooks.py" install "$CODEX_DIR"
INSTALLED_FILES+=("$CODEX_DIR/hooks.json" "$CODEX_DIR/config.toml")
# Migrate only the selected project; global installation must not scan user projects.
if [ -f "$PROJECT_ROOT/.codex/hooks.json" ] && [ ! "$PROJECT_ROOT/.codex/hooks.json" -ef "$CODEX_DIR/hooks.json" ]; then
  "$MB_PY" "$CODEX_SKILL_ALIAS/adapters/codex-native-hooks.py" uninstall "$PROJECT_ROOT/.codex"
fi
# Idempotency guard: install-global is safe to repeat but wasteful on every run
# (redundant writes + backup rotation). Skip it ONLY when the Cursor global
# manifest already records BOTH the current skill version AND the requested
# locale — a version bump OR a language switch (e.g. re-running with
# --language ru after an en install) must force a re-install so the localized
# rules are regenerated; a version-only guard would leave stale-language rules.
_cursor_global_up_to_date() {
  local manifest="$CURSOR_DIR/.mb-manifest.json" want have want_lang have_lang
  [ -f "$manifest" ] || return 1
  command -v jq >/dev/null 2>&1 || return 1
  want="$(cat "$SOURCE_SKILL_DIR/VERSION" 2>/dev/null || echo unknown)"
  have="$(jq -r '.skill_version // empty' "$manifest" 2>/dev/null || true)"
  want_lang="${LANGUAGE:-en}"
  have_lang="$(jq -r '.lang // empty' "$manifest" 2>/dev/null || true)"
  [ -n "$have" ] && [ "$have" = "$want" ] && [ "$have_lang" = "$want_lang" ] || return 1
  # Same VERSION can still ship a changed ~/.cursor/AGENTS.md section: compare its hash.
  [ "$(jq -r '.section_sha // empty' "$manifest" 2>/dev/null)" = \
    "$(bash "$SOURCE_SKILL_DIR/adapters/cursor.sh" section-sha 2>/dev/null)" ] || return 1
  # Version + language alone left installs that predate ~/.cursor/agents (or lost
  # files since) without them: every managed file must exist, subagents included.
  local f agents=0
  while IFS= read -r f; do
    [ -e "$f" ] || return 1
    case "$f" in */.cursor/agents/*) agents=1 ;; esac
  done < <(jq -r '.files[]? // empty' "$manifest" 2>/dev/null)
  [ "$agents" -eq 1 ]
}
if _cursor_global_up_to_date; then
  echo -e "  ${GREEN}✓${NC} Cursor global artifacts already current (skip)"
elif MB_LANGUAGE="$LANGUAGE" bash "$SOURCE_SKILL_DIR/adapters/cursor.sh" install-global; then
  echo -e "  ${GREEN}✓${NC} Cursor global artifacts via adapter"
else
  echo -e "  ${YELLOW}~${NC} Cursor global adapter install failed" >&2
fi

if [ -f "$HOME/.cursor/memory-bank-user-rules.md" ]; then
  echo -e "  ${BLUE}→${NC} Cursor User Rules: paste ~/.cursor/memory-bank-user-rules.md into Settings → Rules → User Rules"
  if [ -t 0 ]; then
    echo -e "       (interactive paste prompt runs at end of cursor adapter install-global)"
  fi
fi

# ═══ Step 5.5: Key rules ═══
# The managed `## Key rules` block at the top of the global CLAUDE.md / AGENTS.md
# files (scripts/mb-rules.sh). The selection lives in the user rules profile.
# On a TTY, `init --interactive` asks the checklist, own rules, then the Quality
# step (architecture, TDD, Trophy, coverage — memory_bank_skill/key_rules_prompt.py).
MB_RULES_SH="$SOURCE_SKILL_DIR/scripts/mb-rules.sh"
if [ -z "$KEY_RULES_MODE" ] && [ "$NON_INTERACTIVE" -eq 0 ] && [ -t 0 ]; then
  MB_PYTHON="$MB_PY" bash "$MB_RULES_SH" init --interactive --scope=user
elif [ "$KEY_RULES_MODE" = default ]; then
  MB_PYTHON="$MB_PY" bash "$MB_RULES_SH" init --scope=user >/dev/null
fi
MB_PYTHON="$MB_PY" bash "$MB_RULES_SH" sync --scope=user >/dev/null
# The shared sync targets the legacy directory; render OpenCode's native XDG
# block only after this install's rule selection has been finalized.
if [ "$OPENCODE_DIR" != "$HOME/.config/opencode" ]; then
  opencode_key_rules_section="$(mktemp)"
  if ! MB_PYTHON="$MB_PY" bash "$MB_RULES_SH" render --target=global --host=opencode > "$opencode_key_rules_section"; then
    rm -f "$opencode_key_rules_section"
    exit 1
  fi
  if ! OPENCODE_SKILL_ALIAS="$OPENCODE_SKILL_ALIAS" "$MB_PY" - "$opencode_key_rules_section" <<'PY'
import os
import sys
from pathlib import Path

file = Path(sys.argv[1])
file.write_text(file.read_text(encoding="utf-8").replace(
    "~/.config/opencode/skills/memory-bank", os.environ["OPENCODE_SKILL_ALIAS"]
), encoding="utf-8")
PY
  then
    rm -f "$opencode_key_rules_section"
    exit 1
  fi
  if ! _mb_oc_apply "$MANIFEST" "$OPENCODE_DIR" "$(_mb_oc_paths "$OPENCODE_DIR/AGENTS.md")" oc_checkpoint \
    _mb_oc_upsert "$OPENCODE_DIR/AGENTS.md" '<!-- mb-key-rules:start -->' '<!-- mb-key-rules:end -->' "$opencode_key_rules_section" >/dev/null; then
    rm -f "$opencode_key_rules_section"
    exit 1
  fi
  rm -f "$opencode_key_rules_section"
fi
echo -e "  ${GREEN}✓${NC} Key rules + Quality (/mb rules to change)"

# ═══ Step 6: Settings hooks ═══
echo -e "${BLUE}[6/7] Settings${NC}"
if [ -f "$SOURCE_SKILL_DIR/settings/hooks.json" ] && command -v "$MB_PY" &>/dev/null; then
  "$MB_PY" "$SOURCE_SKILL_DIR/settings/merge-hooks.py" \
    "$CLAUDE_DIR/settings.json" \
    "$SOURCE_SKILL_DIR/settings/hooks.json" \
    2>/dev/null && echo -e "  ${GREEN}✓${NC} Hooks merged" \
    || echo -e "  ${YELLOW}~${NC} Manual hook setup may be needed"
  localize_installed_file "$CLAUDE_DIR/settings.json"
  # The CLAUDE.md Key rules leave the build rules to mb-phase-context.sh only once it is
  # registered (AGR-137): re-sync now that settings.json carries the hooks.
  MB_PYTHON="$MB_PY" bash "$MB_RULES_SH" sync --scope=user >/dev/null || true
  INSTALLED_FILES+=("$CLAUDE_DIR/settings.json")
else
  echo -e "  ${YELLOW}~${NC} Skipped (python3 required for merge)"
fi

# ═══ Step 6.5: superpowers reviewer probe (informational) ═══
# Detects whether the `superpowers` skill / plugin (e.g. for the
# `requesting-code-review` flow) is installed alongside this skill.
# Detection is informational only — `scripts/mb-reviewer-resolve.sh` reads
# pipeline.yaml at /mb work runtime to honour the override, regardless of
# what this probe prints.
SUPERPOWERS_DIR="$CLAUDE_DIR/skills/superpowers"
if [ -d "$SUPERPOWERS_DIR" ]; then
  echo -e "  ${GREEN}✓${NC} superpowers skill detected — /mb work review will route to superpowers:requesting-code-review when pipeline.yaml override is enabled"
else
  echo -e "  ${YELLOW}~${NC} superpowers skill not detected — /mb work review uses bundled mb-reviewer (default)"
fi

# ═══ Step 7: Manifest ═══
fi
# Single canonical writer is flush_manifest() (defined up top). Calling it here on
# the success path sets MB_MANIFEST_FLUSHED so the EXIT trap becomes a no-op; on a
# partial failure BEFORE this line, the trap flushes the same manifest instead.
echo -e "${BLUE}[7/7] Manifest${NC}"
flush_manifest

# ═══ Step 8: Cross-agent adapters (optional) ═══
# A17: a failing (or missing/not-executable) adapter no longer disappears into
# a stderr line while the top-level install reports success — it's collected
# in ADAPTERS_FAILED and fails the overall exit code AFTER every adapter has
# had its turn, so one broken adapter can't block its healthy siblings.
# Cursor runs last: its .mdc leaves out the Key rules when the project AGENTS.md
# (written by the codex/opencode/pi adapters) already carries them.
ORDERED_CLIENTS=()
for c in "${CLIENTS_ARR[@]}"; do [ "${c// /}" = cursor ] || ORDERED_CLIENTS+=("$c"); done
for c in "${CLIENTS_ARR[@]}"; do [ "${c// /}" != cursor ] || ORDERED_CLIENTS+=("$c"); done
for c in "${ORDERED_CLIENTS[@]}"; do
  c_trimmed="${c// /}"
  [ "$c_trimmed" = "claude-code" ] && continue  # already done above
  if [ "$c_trimmed" = opencode ]; then
    # An unsuccessful extension upgrade must not rewrite an already-extended plugin.
    case " ${ADAPTERS_FAILED[*]-} " in *" opencode "*) continue ;; esac
  fi
  ADAPTERS_VISITED+=("$c_trimmed")
  if [ "$c_trimmed" = opencode ]; then
    ADAPTERS_FAILED+=("opencode")
    flush_manifest || exit 1
  fi
  adapter="$SOURCE_SKILL_DIR/adapters/$c_trimmed.sh"
  if [ ! -x "$adapter" ]; then
    echo -e "  ${RED}✗${NC} adapter missing or not executable: $adapter" >&2
    ADAPTERS_FAILED+=("$c_trimmed")
    continue
  fi
  echo -e "${BLUE}[8/8] Cross-agent: $c_trimmed${NC}"
  if MB_LANGUAGE="$LANGUAGE" bash "$adapter" install "$PROJECT_ROOT"; then
    ADAPTERS_INVOKED+=("$c_trimmed")
    if [ "$c_trimmed" = opencode ]; then
      kept_failures=()
      for failed_client in ${ADAPTERS_FAILED[@]+"${ADAPTERS_FAILED[@]}"}; do
        [ "$failed_client" = opencode ] || kept_failures+=("$failed_client")
      done
      ADAPTERS_FAILED=(${kept_failures[@]+"${kept_failures[@]}"})
    fi
  else
    echo -e "  ${RED}✗${NC} adapter $c_trimmed failed" >&2
    [ "$c_trimmed" = opencode ] || ADAPTERS_FAILED+=("$c_trimmed")
  fi
  [ ! -f "$_MB_OC_IO_CONTEXT/failed" ] && [ ! -f "$_MB_OC_IO_CONTEXT/pending.json" ] || exit 1
done

# Files the previous install wrote and this one did not (an older version's
# leftovers, e.g. a retired hook). Unchanged since then (sha256 recorded in the
# manifest; older manifests: not modified after their install time) → removed.
# Edited → moved to <file>.pre-mb-backup.<epoch> with a warning. Only regular
# files and symlinks under the global dirs this script manages; anything this
# run (re)wrote, adapters included, is skipped.
remove_previous_orphans() {
  [ -s "$PREV_OWNED" ] || return 0
  INSTALLED_FILES_STR="$(printf '%s\n' ${INSTALLED_FILES[@]+"${INSTALLED_FILES[@]}"})" \
  MB_OC_ROOT="$OPENCODE_DIR" MB_PREV_MANIFEST="$PREV_MANIFEST" MB_SOURCE="$SOURCE_SKILL_DIR" \
  MB_PI_AGENT_DIR="$PI_AGENT_DIR" \
  MB_ROOTS="$(printf '%s\n' "$CLAUDE_DIR" "$CODEX_DIR" "$OPENCODE_DIR" "$PI_AGENT_DIR")" \
    "$MB_PY" - "$PREV_OWNED" "$PREV_UNCHANGED" "$MB_RUN_START" <<'PY'
import os, sys, time
sys.path.insert(0, os.path.join(os.environ["MB_SOURCE"], "adapters"))
import opencode_files
owned, unchanged = ([l for l in open(p).read().split("\n") if l] for p in sys.argv[1:3])
unchanged = set(unchanged)
run_start = os.path.getmtime(sys.argv[3])
current = set(os.environ.get("INSTALLED_FILES_STR", "").split("\n"))
pi = os.environ["MB_PI_AGENT_DIR"]
pi_handoff = {f"{pi}/settings.json", *(f"{pi}/prompts/{name}.md" for name in ("mb", "start", "work"))}
roots = [r.rstrip("/") + "/" for r in os.environ["MB_ROOTS"].split("\n") if r]
removed = 0
for path in owned:
    # The Pi handoff already decided whether to back this up. Do not treat
    # a retained user prompt as an orphan, or record it as this run's output.
    if path in pi_handoff:
        continue
    if path in current or not any(path.startswith(r) for r in roots):
        continue
    if path.startswith(os.environ["MB_OC_ROOT"].rstrip("/") + "/"):
        try:
            if opencode_files.owned(path, os.environ["MB_PREV_MANIFEST"], os.environ["MB_OC_ROOT"]):
                os.unlink(path)
                removed += 1
            elif os.path.lexists(path):
                print(f"  ! preserved modified/unmanaged orphan: {path}", file=sys.stderr)
        except (OSError, ValueError) as exc:
            print(f"  ! preserved {path}: {exc}", file=sys.stderr)
            if isinstance(exc, OSError):
                raise
        continue
    if os.path.islink(path) or path in unchanged:
        os.unlink(path)
        removed += 1
    elif os.path.isfile(path) and os.path.getmtime(path) < run_start:
        backup = f"{path}.pre-mb-backup.{int(time.time())}"
        os.replace(path, backup)
        print(f"  ! {path} is no longer part of Memory Bank but was edited — moved to {backup}", file=sys.stderr)
if removed:
    print(f"  ~ removed {removed} file(s) left by the previous version")
PY
}
if [ "$ONLY" != opencode ]; then remove_previous_orphans; fi

# A10/A17: re-flush the manifest now that ADAPTERS_INVOKED/ADAPTERS_FAILED/
# PROJECT_ROOT are known, so uninstall.sh can look up which per-project
# adapters to uninstall and the manifest reflects any adapter failure.
flush_manifest
echo "  Manifest saved"

echo ""
if [ "${#ADAPTERS_FAILED[@]}" -gt 0 ]; then
  echo -e "${YELLOW}═══ Memory Bank partially installed — adapter failures ═══${NC}"
else
  echo -e "${GREEN}═══ Memory Bank installed ═══${NC}"
fi
if [ "${#ADAPTERS_INVOKED[@]}" -gt 0 ]; then
  echo -e "  Cross-agent adapters: ${ADAPTERS_INVOKED[*]} (project: $PROJECT_ROOT)"
fi
if [ "${#EXTENSIONS_INSTALLED[@]}" -gt 0 ]; then
  echo -e "  Parity extensions accepted: ${EXTENSIONS_INSTALLED[*]}"
fi
echo ""
echo "  Next: /mb init — init .memory-bank/ + auto-generate CLAUDE.md (--full, default)"
if [ "$ONLY" = opencode ]; then
  echo "  OpenCode alias: $OPENCODE_SKILL_ALIAS -> $SOURCE_SKILL_DIR"
  echo "  Uninstall: $SOURCE_SKILL_DIR/uninstall.sh --only opencode"
else
echo "  Canonical skill: $CANONICAL_SKILL_DIR"
echo "  Claude alias:    $CLAUDE_SKILL_ALIAS"
echo "  Codex alias:     $CODEX_SKILL_ALIAS"
echo "  Cursor alias:    $CURSOR_SKILL_ALIAS"
echo "  Pi alias:        $PI_SKILL_ALIAS"
echo "  Pi prompts:      $PI_AGENT_DIR/prompts/"
echo "  Uninstall: $SOURCE_SKILL_DIR/uninstall.sh"
fi
echo ""
echo "  Optional — multi-language code graph (Go/JS/TS/Rust/Java via tree-sitter):"
echo "    bash $SOURCE_SKILL_DIR/hooks/mb-semantic-bootstrap.sh  (tree-sitter + grammars + networkx)"
echo "  Without these, /mb graph covers Python/Bash/Bats only (stdlib ast/re), no clusters."

# A17: surface adapter failures in the exit code. Everything else above has
# already run to completion (global install + every other adapter) — this is
# reported last, after the user sees what DID succeed, and is the reason the
# script exits nonzero despite the "installed" banner above.
if [ "${#ADAPTERS_FAILED[@]}" -gt 0 ]; then
  echo ""
  echo -e "${RED}✗${NC} ${#ADAPTERS_FAILED[@]} adapter(s) failed: ${ADAPTERS_FAILED[*]} (see errors above)" >&2
  exit 1
fi
echo ""
