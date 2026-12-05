#!/usr/bin/env bash
# mb-install-project.sh — `install.sh --scope project`: the skill inside one project,
# nothing under $HOME. Re-run to update.
#
# Usage: install.sh --scope project [--clients claude-code,pi,codex] [--project-root <path>]
#                   [--language <code>] [--non-interactive]
#
# Where each host reads project skills:
#   claude-code  .claude/skills/memory-bank + .claude/commands/*.md (/mb ...)
#   pi           .agents/skills/memory-bank (Pi docs/skills.md: project .agents/skills/)
#                + .pi/prompts/*.md (Pi docs/configuration.md: project prompt templates)
#   codex        .agents/skills/memory-bank (Codex repo skill scope) + Memory Bank block in AGENTS.md
# Skill dirs are symlinks to this bundle (like the global aliases); commands/prompts are
# copies with the skill path rewritten. Every installed path goes into a managed block of
# the project's .gitignore. Hooks are not installed in this scope.
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
CLIENTS="claude-code" PROJECT_ROOT="$PWD"
while [ $# -gt 0 ]; do
  case "$1" in
    --scope) shift 2 ;;
    --scope=*|--non-interactive) shift ;;
    --clients) CLIENTS="${2:?--clients needs a list}"; shift 2 ;;
    --project-root) PROJECT_ROOT="${2:?--project-root needs a path}"; shift 2 ;;
    --language) export MB_LANGUAGE="${2:?--language needs a code}"; shift 2 ;;
    *) echo "[install.sh] --scope project does not support $1" >&2; exit 2 ;;
  esac
done
for c in ${CLIENTS//,/ }; do
  case "$c" in
    claude-code|pi|codex) ;;
    *) echo "[install.sh] --scope project supports claude-code, pi, codex (got: $c); install other hosts globally" >&2; exit 2 ;;
  esac
done
[ -d "$PROJECT_ROOT" ] || { echo "[install.sh] project root not found: $PROJECT_ROOT" >&2; exit 1; }
PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd)"
has() { case ",$CLIENTS," in *",$1,"*) return 0 ;; esac; return 1; }
# shellcheck source=../adapters/_lib_agents_md.sh
. "$SKILL_DIR/adapters/_lib_agents_md.sh"

INSTALLED=()

# Refuse a symlink anywhere on a project-relative target (a cloned repo could point
# .claude/commands or AGENTS.md outside the project). $2 = 1 allows the last part.
no_symlink() {
  local rel="$1" last_ok="${2:-0}" acc="$PROJECT_ROOT" part i=0
  local -a parts
  IFS=/ read -ra parts <<< "$rel"
  for part in "${parts[@]}"; do
    i=$((i + 1)); acc="$acc/$part"
    [ "$last_ok" = 1 ] && [ "$i" -eq "${#parts[@]}" ] && break
    if [ -L "$acc" ]; then
      echo "[install.sh] refusing to write $rel: $acc is a symlink" >&2
      exit 1
    fi
  done
}

link_skill() {  # $1 = project-relative skill dir
  local dest="$PROJECT_ROOT/$1"
  no_symlink "$1" 1
  mkdir -p "$(dirname "$dest")"
  if [ -L "$dest" ]; then rm -f "$dest"
  elif [ -e "$dest" ]; then echo "[install.sh] $1 exists and is not a symlink — left as is" >&2; return 1
  fi
  ln -s "$SKILL_DIR" "$dest"
  INSTALLED+=("$1")
}

copy_commands() {  # $1 = project-relative dir, $2 = skill root the copies point at
  local dir="$PROJECT_ROOT/$1" f
  no_symlink "$1"
  mkdir -p "$dir"
  for f in "$SKILL_DIR"/commands/*.md; do
    no_symlink "$1/$(basename "$f")"
    sed -e "s#[$]HOME/\.claude/skills/memory-bank#$2#g" -e "s#~/\.claude/skills/memory-bank#$2#g" "$f" > "$dir/$(basename "$f")"
    INSTALLED+=("$1/$(basename "$f")")
  done
}

if has claude-code; then
  link_skill .claude/skills/memory-bank
  copy_commands .claude/commands "$PROJECT_ROOT/.claude/skills/memory-bank"
fi
if has pi || has codex; then
  link_skill .agents/skills/memory-bank
fi
if has pi; then
  copy_commands .pi/prompts "$PROJECT_ROOT/.agents/skills/memory-bank"
fi
if has codex || has pi; then
  no_symlink AGENTS.md
  section="$(mktemp)"
  (cd "$PROJECT_ROOT" && _agents_md_mb_block .agents/skills/memory-bank 0 0 "$PROJECT_ROOT") > "$section"
  mb_upsert_marked_block "$PROJECT_ROOT/AGENTS.md" "$MB_START_MARKER" "$MB_END_MARKER" "$section" >/dev/null
  rm -f "$section"
fi

# Managed .gitignore block: replaced as a whole, so a re-run never duplicates lines.
no_symlink .gitignore
block="$(mktemp)"
{
  echo "# >>> memory-bank (install.sh --scope project) >>>"
  for p in "${INSTALLED[@]}"; do echo "/$p"; done
  echo "# <<< memory-bank <<<"
} > "$block"
mb_upsert_marked_block "$PROJECT_ROOT/.gitignore" "# >>> memory-bank (install.sh --scope project) >>>" "# <<< memory-bank <<<" "$block" >/dev/null
rm -f "$block"

echo "[install.sh] Memory Bank installed into $PROJECT_ROOT for: $CLIENTS (project scope, nothing written to \$HOME)"
