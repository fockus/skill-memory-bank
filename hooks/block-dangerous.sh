#!/bin/bash
# PreToolUse hook: blocks dangerous Bash commands
# Exit 2 = hard block

command -v jq >/dev/null 2>&1 || { echo "ERROR: jq required for hook" >&2; exit 2; }

INPUT=$(cat)
COMMAND=$(echo "$INPUT" | jq -r '.tool_input.command // empty')

[ -z "$COMMAND" ] && exit 0

# The checks read BARE, one simple command per line: quoted text and here-document bodies (a commit message, a
# grep pattern, a source file being written) are data, unless a shell or an interpreter runs them. Without the
# parser every quoted text is checked as a command.
BARE=""
if printf '%s' "$COMMAND" | tr -d "\"'\\\\\n" | grep -qiE \
  'git|rm[[:space:]]+-|drop[[:space:]]|/dev/|mkfs|:\(\)|ch(mod|own)[[:space:]]|kill|curl|wget|~/\.(ssh|gnupg|aws)'; then
  BARE=$(printf '%s' "$INPUT" | python3 "$(dirname "${BASH_SOURCE[0]}")/lib/git_commands.py" --lines 2>/dev/null) \
    || BARE="$(printf '%s' "$COMMAND" | tr "\"'" '  ')"$'\n'"$(printf '%s' "$COMMAND" | tr "\"';&|" '  [\n*]')"
fi

# git_lines <subcommand> — the lines that run it, with any global options (-C <dir>, -c <k=v>, …).
git_lines() {
  printf '%s\n' "$BARE" | grep -Ei \
    "(^|[[:space:](/<\\\\\`])git([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|--?[^[:space:]]+))*[[:space:]]+$1([[:space:]]|\$)"
}

# bare <regex> — some simple command matches.
bare() { printf '%s\n' "$BARE" | grep -qEi "$1"; }

# BLOCK: destructive commands (exit 2)
# The home directory itself, not a folder inside it: removing ~/.cache/x is an ordinary cleanup.
if bare '(^|[[:space:]/])rm[[:space:]]+-rf[[:space:]]+(/|/\*|(~[[:alnum:]_-]*|\$HOME|\$\{HOME\})(/|/\*)?)([[:space:]]|$)' \
  || bare '(^|[[:space:]/])rm[[:space:]]+-rf[[:space:]]+\.[[:space:]]*$'; then
  echo "BLOCKED: rm -rf on the root/home directory" >&2
  exit 2
fi

# SQL always comes quoted or in a here-document, so it counts when a database client or an interpreter runs here.
if echo "$COMMAND" | grep -qEi 'DROP\s+(TABLE|DATABASE)' && bare \
  '(^|[[:space:]/])(psql|mysql|mariadb|sqlite3|duckdb|sqlcmd|cockroach|clickhouse[a-z-]*|(python|node|ruby|perl|php)[0-9.]*)([[:space:]]|$)'; then
  echo "BLOCKED: DROP TABLE/DATABASE" >&2
  exit 2
fi

if git_lines push | grep -E '[[:space:]](-[a-zA-Z]*f[a-zA-Z]*|--force)([[:space:])<>\`]|$)|[[:space:]]\+' \
  | grep -qE '[[:space:]:/+](main|master)([[:space:]:)<>\`]|$)'; then
  echo "BLOCKED: force push to main/master" >&2
  exit 2
fi

if git_lines reset | grep -qE '[[:space:]]--hard([[:space:])<>\`]|$)'; then
  echo "BLOCKED: git reset --hard (destructive)" >&2
  exit 2
fi

# `restore --staged` alone only unstages; with --worktree it discards edits too.
if { git_lines checkout; git_lines restore | grep -vE '[[:space:]](--staged|-S)([[:space:]]|$)'
     git_lines restore | grep -E '[[:space:]](--worktree|-W|-SW|-WS)([[:space:]]|$)'; } \
  | grep -qE '[[:space:]]\./?([[:space:])<>\`]|$)'; then
  echo "BLOCKED: this discards every uncommitted change in the tree — name the files instead" >&2
  exit 2
fi

# A device, not a disk image in a file.
if { echo "$COMMAND" | grep -qEi '>\s*/dev/(sd|disk|rdisk|nvme|hd|vd)' && bare '/dev/(sd|disk|rdisk|nvme|hd|vd)'; } \
  || bare '(^|[[:space:]/])dd[[:space:]].*of=/dev/(sd|disk|rdisk|nvme|hd|vd)' \
  || bare '(^|[[:space:]/])mkfs(\.[a-z0-9]+)?[[:space:]].*/dev/'; then
  echo "BLOCKED: disk-destructive command" >&2
  exit 2
fi

if echo "$COMMAND" | grep -qEi ':\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:' && bare '^:$'; then
  echo "BLOCKED: fork bomb" >&2
  exit 2
fi

# BLOCK: chmod/chown recursive on system dirs
if bare 'chmod\s+-R\s+.*\s+/(etc|usr|bin|sbin|var|System)'; then
  echo "BLOCKED: recursive chmod on system directory" >&2
  exit 2
fi

if bare 'chown\s+-R\s+.*\s+/(etc|usr|bin|var|System)'; then
  echo "BLOCKED: recursive chown on system directory" >&2
  exit 2
fi

# BLOCK: killing all processes
if bare 'kill\s+-9\s+-1|killall\s+-9'; then
  echo "BLOCKED: killing all processes" >&2
  exit 2
fi

# BLOCK: curl/wget pipe to shell without review
if echo "$COMMAND" | grep -qEi 'curl\s+.*\|\s*(bash|sh|zsh)([^a-zA-Z0-9_]|$)|wget\s+.*\|\s*(bash|sh|zsh)([^a-zA-Z0-9_]|$)' \
  && bare '(^|[[:space:]/])(curl|wget)([[:space:]]|$)' && bare '^([^[:space:]]*/)?(bash|sh|zsh)([[:space:]]|$)'; then
  echo "BLOCKED: piping remote script to shell — review script first" >&2
  exit 2
fi

# BLOCK: modifying protected config files
if echo "$COMMAND" | grep -qEi '>\s*~/.ssh/|>\s*~/.gnupg/|>\s*~/.aws/credentials' \
  && bare '~/\.(ssh/|gnupg/|aws/credentials)'; then
  echo "BLOCKED: writing to protected config directory" >&2
  exit 2
fi

# BLOCK: git hooks bypass (override via MB_ALLOW_NO_VERIFY=1 for one-off needs)
if git_lines '(commit|push)' | grep -qE '[[:space:]]--no-verify([[:space:])<>\`]|$)'; then
  if [ "${MB_ALLOW_NO_VERIFY:-0}" = "1" ]; then
    echo "WARNING: --no-verify allowed by MB_ALLOW_NO_VERIFY=1 (bypass safety hooks)" >&2
  else
    echo "BLOCKED: --no-verify bypasses safety hooks" >&2
    echo "         override (one-off): MB_ALLOW_NO_VERIFY=1 git commit --no-verify ..." >&2
    exit 2
  fi
fi

# WARN: risky commands (do not block, only emit feedback)
if echo "$COMMAND" | grep -qEi 'rm\s+-rf'; then
  echo "WARNING: rm -rf detected — verify target path" >&2
fi

if git_lines push | grep -qE '[[:space:]](--force|-[a-zA-Z]*f[a-zA-Z]*([[:space:])<>\`]|$))'; then
  echo "WARNING: force push detected — verify branch" >&2
fi

if echo "$COMMAND" | grep -qEi 'git\s+clean\s+-[fd]'; then
  echo "WARNING: git clean — removes untracked files" >&2
fi

if echo "$COMMAND" | grep -qEi 'git\s+branch\s+-D'; then
  echo "WARNING: force-deleting branch — verify it's merged" >&2
fi

if echo "$COMMAND" | grep -qEi 'docker\s+(rm|rmi)\s+.*-f|docker\s+system\s+prune'; then
  echo "WARNING: docker destructive operation" >&2
fi

if echo "$COMMAND" | grep -qEi 'npm\s+publish|pip\s+.*upload|cargo\s+publish'; then
  echo "WARNING: publishing package — verify version and registry" >&2
fi

exit 0
