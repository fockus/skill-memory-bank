#!/usr/bin/env bash
# mb-users.sh — multi-user Memory Bank (personal files under users/<nick>/).
#
# Usage:
#   mb-users.sh whoami [bank]                         # print the current nick
#   mb-users.sh build [bank]                          # rebuild shared status/roadmap/checklist
#   mb-users.sh enable [bank]                         # create users/, users.json entry, .gitattributes
#   mb-users.sh migrate [--user <nick>] [--dry-run] [bank]
#                                                     # move root personal files to users/<nick>/
# Run `build` by hand after a git merge that touched users/*/.
# Exit: 0 ok · 1 domain error (no users/, conflict, unknown user) · 2 usage.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_lib.sh
source "$SCRIPT_DIR/_lib.sh"

usage() { sed -n '4,11p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

sub="${1:-}"; [ -n "$sub" ] || usage; shift
user="" dry=0 bank_arg=""
while [ $# -gt 0 ]; do
  case "$1" in
    --user) user="${2:?--user needs a nick}"; shift 2 ;;
    --dry-run) dry=1; shift ;;
    -h|--help) usage ;;
    *) bank_arg="$1"; shift ;;
  esac
done
bank="$(mb_resolve_path "$bank_arg")"

# Record <nick> (with the git email, when there is one) in users.json.
register_user() {
  local nick="$1" email
  email="$(git -C "$bank" config user.email 2>/dev/null || true)"
  "${MB_PYTHON:-python3}" - "$bank/users/users.json" "$nick" "$email" <<'PY'
import json, os, sys
path, nick, email = sys.argv[1:]
data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"users": {}}
users = data.setdefault("users", {})
if nick not in users:
    users[nick] = {"emails": [email] if email else []}
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    os.replace(path + ".tmp", path)
PY
}

# merge=union keeps both sides of progress.md on a git merge (append-only log).
ensure_gitattributes() {
  local top rel
  { read -r top; read -r rel; } < <(mb_bank_top_rel "$bank")
  mb_line_once "$top/.gitattributes" "$rel/progress.md merge=union"
  mb_line_once "$top/.gitattributes" "$rel/users/*/progress.md merge=union"
  mb_gitignore_console "$bank"
}

current_nick() {
  if [ -n "$user" ]; then _mb_nick_slug "$user"; else mb_user_nick "$bank"; fi
}

case "$sub" in
  whoami) mb_user_nick "$bank" ;;
  build)
    mb_users_enabled "$bank" || { echo "[mb-users] $bank/users/ not found — run 'mb-users.sh migrate' first" >&2; exit 1; }
    exec "${MB_PYTHON:-python3}" "$SCRIPT_DIR/mb_users_build.py" "$bank"
    ;;
  enable)
    nick="$(current_nick)"
    mkdir -p "$bank/users/$nick"
    register_user "$nick"
    ensure_gitattributes
    mb_users_rebuild "$bank"
    echo "[mb-users] multi-user mode on; you are @$nick"
    ;;
  migrate)
    [ -d "$bank" ] || { echo "[mb-users] no Memory Bank at $bank" >&2; exit 1; }
    nick="$(current_nick)"
    moves=()
    for entry in "${MB_PERSONAL_FILES[@]}"; do
      [ -e "$bank/$entry" ] || continue
      "${MB_PYTHON:-python3}" -c 'import sys; sys.path.insert(0, sys.argv[1]); import mb_users_build as b, pathlib; sys.exit(0 if b.is_built(pathlib.Path(sys.argv[2])) else 1)' \
        "$SCRIPT_DIR" "$bank/$entry" && continue
      if [ -e "$bank/users/$nick/$entry" ]; then
        echo "[mb-users] users/$nick/$entry already exists — move or merge $entry by hand, nothing changed" >&2
        exit 1
      fi
      moves+=("$entry")
    done
    for entry in "${moves[@]+"${moves[@]}"}"; do echo "$entry -> users/$nick/$entry"; done
    [ "${#moves[@]}" -gt 0 ] || echo "[mb-users] nothing to move"
    if [ "$dry" = 1 ]; then
      echo "[mb-users] dry run: also users/users.json (@$nick), .gitattributes merge=union, .gitignore console, shared views build"
      exit 0
    fi
    mkdir -p "$bank/users/$nick"
    for entry in "${moves[@]+"${moves[@]}"}"; do mv "$bank/$entry" "$bank/users/$nick/$entry"; done
    # Moved files keep their relative links on the same targets (plans/ → users/<nick>/plans/).
    [ "${#moves[@]}" -gt 0 ] && "${MB_PYTHON:-python3}" "$SCRIPT_DIR/mb_users_build.py" rebase "$bank" "$nick" "${moves[@]}"
    register_user "$nick"
    ensure_gitattributes
    mb_users_rebuild "$bank"
    echo "[mb-users] migrated to users/$nick/"
    ;;
  *) usage ;;
esac
