# shellcheck shell=bash
# Multi-user bank (sourced by _lib.sh). The mode is on when <bank>/users/ exists:
# personal files (MB_PERSONAL_FILES) then live in <bank>/users/<nick>/, shared
# ones (agreements.md, specs/, RULES.md, lessons.md, backlog.md, ...) stay in
# the bank root. Without users/ every helper returns the bank itself.

# Personal entries of a bank, relative to the bank (or user) dir.
# shellcheck disable=SC2034  # read by mb-users.sh
MB_PERSONAL_FILES=(status.md checklist.md roadmap.md progress.md orchestrator-console.md consoles plans notes)

mb_users_enabled() { [ -d "${1:?bank}/users" ]; }

# Nick of the current user: MB_USER; else `git config user.email` mapped through
# <bank>/users/users.json ({"users": {"<nick>": {"emails": [...]}}}); else the
# email's local part reduced to [a-z0-9-] and, in users mode, recorded in
# users.json (a taken nick gets -2, -3, ...). Exit 1 with a hint when neither
# MB_USER nor an email is available.
mb_user_nick() {
  local bank="${1:?bank}" email="" dir
  if [ -n "${MB_USER:-}" ]; then
    _mb_nick_slug "$MB_USER"
    return 0
  fi
  dir="$bank"; [ -d "$dir" ] || dir="$PWD"
  email="$(git -C "$dir" config user.email 2>/dev/null || true)"
  if [ -z "$email" ]; then
    echo "[memory-bank] cannot tell who you are: no MB_USER and no git user.email." >&2
    echo "[memory-bank] set it: export MB_USER=<nick>" >&2
    return 1
  fi
  "${MB_PYTHON:-python3}" - "$bank/users/users.json" "$email" "$(mb_users_enabled "$bank" && echo 1)" <<'PY'
import json, os, re, sys, tempfile
path, email, record = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
data = {"users": {}}
if os.path.exists(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
users = data.setdefault("users", {})
for nick in sorted(users):
    if email.lower() in (e.lower() for e in users[nick].get("emails", [])):
        # users.json is committed: a nick like ../x would steer writes out of users/.
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", nick):
            sys.exit(f"[memory-bank] invalid nick {nick!r} in {path}: use [a-z0-9][a-z0-9-]{{0,63}}")
        print(nick)
        sys.exit(0)
base = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "-", email.split("@")[0].lower())).strip("-") or "user"
nick, n = base, 1
while nick in users:
    n += 1
    nick = f"{base}-{n}"
if record:
    users[nick] = {"emails": [email]}
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)
print(nick)
PY
}

_mb_nick_slug() {
  local s
  s="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9-]+/-/g; s/-+/-/g; s/^-//; s/-$//')"
  printf '%s\n' "${s:-user}"
}

# Directory of the current user's personal files: <bank>/users/<nick> (created
# on demand) in users mode, else the bank itself. Idempotent on a user dir.
mb_user_dir() {
  local bank="${1:?bank}" nick
  if ! mb_users_enabled "$bank"; then
    printf '%s\n' "$bank"
    return 0
  fi
  nick="$(mb_user_nick "$bank")" || return 1
  case "$nick" in
    '' | -* | *[!a-z0-9-]*)
      echo "[memory-bank] invalid nick '$nick': use [a-z0-9][a-z0-9-]" >&2
      return 1
      ;;
  esac
  mkdir -p "$bank/users/$nick"
  printf '%s\n' "$bank/users/$nick"
}

# Project top (git root, else the bank's parent) and the bank path relative to it.
mb_bank_top_rel() {
  local bank="${1:?bank}" top
  top="$(git -C "$bank" rev-parse --show-toplevel 2>/dev/null || (cd "$bank/.." && pwd -P))"
  printf '%s\n%s\n' "$top" "$("${MB_PYTHON:-python3}" -c 'import os,sys; print(os.path.relpath(os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])))' "$bank" "$top")"
}

# Append LINE to FILE unless an identical line is already there.
mb_line_once() { grep -qxF -- "$2" "$1" 2>/dev/null || printf '%s\n' "$2" >> "$1"; }

# The orchestrator console is session working memory, never committed:
# <bank>/orchestrator-console.md, <bank>/consoles/ and their users/*/ twins go to .gitignore.
mb_gitignore_console() {
  local top rel
  { read -r top; read -r rel; } < <(mb_bank_top_rel "${1:?bank}")
  mb_line_once "$top/.gitignore" "$rel/orchestrator-console.md"
  mb_line_once "$top/.gitignore" "$rel/users/*/orchestrator-console.md"
  mb_line_once "$top/.gitignore" "$rel/consoles/"
  mb_line_once "$top/.gitignore" "$rel/users/*/consoles/"
}

# Rebuild the shared views after a personal write; no-op outside users mode.
mb_users_rebuild() {
  local bank="${1:?bank}"
  mb_users_enabled "$bank" || return 0
  "${MB_PYTHON:-python3}" "$(dirname "${BASH_SOURCE[0]}")/mb_users_build.py" "$bank" >/dev/null
}
