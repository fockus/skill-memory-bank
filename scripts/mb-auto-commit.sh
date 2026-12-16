#!/usr/bin/env bash
# mb-auto-commit.sh — opt-in auto-commit of .memory-bank/ changes after /mb done.
#
# Usage:
#   MB_AUTO_COMMIT=1 bash mb-auto-commit.sh [--mb <path>]
#   bash mb-auto-commit.sh --force [--mb <path>]
#
# The personal automation profile also opts in. A staged bank, a Git
# operation in progress, an alternate index or detached HEAD prevents writes.
#
# Commit subject:
#   `chore(mb): <last ### heading from progress.md>` (truncated to 60 chars)
# Fallback when no `###` heading:
#   `chore(mb): session-end <YYYY-MM-DD>`
#
# Never pushes. Push remains an explicit user action.

set -euo pipefail

# shellcheck source=_lib.sh
source "$(dirname "$0")/_lib.sh"

MAX_SUBJECT_LEN=60

MB_ARG=""
FORCE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --mb) MB_ARG="${2:-}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --help|-h)
      cat <<'USAGE'
Usage: mb-auto-commit.sh [--mb <path>] [--force]

Opt-in local bank checkpoint. MB_AUTO_COMMIT=1, personal automation profile
or --force. Preserves unrelated staging. Skips staged bank changes, operations
in progress and detached HEAD. Never pushes.

Subject: chore(mb): <last ### heading from progress.md> (≤60 chars)
Fallback: chore(mb): session-end <YYYY-MM-DD>
USAGE
      exit 0 ;;
    --*)
      echo "[error] unknown flag: $1" >&2
      exit 2 ;;
    *)
      [ -z "$MB_ARG" ] && MB_ARG="$1"
      shift ;;
  esac
done

SCRIPTS=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=_mb_automation.sh
source "$SCRIPTS/_mb_automation.sh"
if [ "$FORCE" -ne 1 ] && ! mb_commit_enabled; then
  exit 0
fi

MB_PATH_RAW=$(mb_resolve_path "$MB_ARG")
if [ ! -d "$MB_PATH_RAW" ] || [ -L "$MB_PATH_RAW" ]; then
  echo "[mb-auto-commit] skip: .memory-bank not found at $MB_PATH_RAW" >&2
  exit 0
fi
MB_PATH=$(cd "$MB_PATH_RAW" && pwd -P)
MB_U="$(mb_user_dir "$MB_PATH")"

REPO_ROOT=$(git -C "$MB_PATH" rev-parse --show-toplevel 2>/dev/null || echo "")
if [ -z "$REPO_ROOT" ]; then
  echo "[mb-auto-commit] skip: not inside a git repo" >&2
  exit 0
fi

if [ "$MB_PATH" != "$REPO_ROOT/.memory-bank" ] || [ -n "${GIT_INDEX_FILE:-}" ]; then
  echo "[mb-auto-commit] skip: not a local bank or using a custom index" >&2
  exit 0
fi
if [ "$FORCE" -ne 1 ] && ! git -C "$REPO_ROOT" cat-file -e HEAD:.memory-bank 2>/dev/null; then
  echo "[mb-auto-commit] skip: untracked bank, review the first commit manually" >&2
  exit 0
fi
mb_bank_paths .memory-bank

# Gate 3: rebase / merge / cherry-pick / bisect.
GIT_DIR=$(git -C "$REPO_ROOT" rev-parse --absolute-git-dir)
for marker in REBASE_HEAD MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD sequencer BISECT_LOG rebase-merge rebase-apply; do
  if [ -e "$GIT_DIR/$marker" ]; then
    echo "[mb-auto-commit] skip: repo is in the middle of rebase/merge/cherry-pick ($marker present)" >&2
    exit 0
  fi
done

# Gate 4: detached HEAD.
if ! git -C "$REPO_ROOT" symbolic-ref -q HEAD >/dev/null 2>&1; then
  echo "[mb-auto-commit] skip: HEAD is detached — refusing to commit" >&2
  exit 0
fi

# Build commit subject from progress.md last `### ` heading.
PROGRESS_FILE="$MB_U/progress.md"
heading=""
if [ -f "$PROGRESS_FILE" ] && [ ! -L "$PROGRESS_FILE" ] && [ "${MB_CHECKPOINT_STOP:-}" != 1 ]; then
  heading=$(awk '
    /^### / {
      sub(/^### +/, "")
      last = $0
    }
    END {
      if (last != "") print last
    }
  ' "$PROGRESS_FILE")
fi

if [ "${MB_CHECKPOINT_STOP:-}" = 1 ]; then
  subject="chore(mb): checkpoint $(date +%Y-%m-%d)"
elif [ -n "$heading" ]; then
  subject="chore(mb): $heading"
else
  subject="chore(mb): session-end $(date +%Y-%m-%d)"
fi

# Truncate subject to MAX_SUBJECT_LEN runes (UTF-8 aware via python).
subject=$(SUBJ="$subject" MAX="$MAX_SUBJECT_LEN" python3 - <<'PY'
import os
s = os.environ["SUBJ"]
n = int(os.environ["MAX"])
if len(s) > n:
    s = s[:n - 1].rstrip() + "…"
print(s)
PY
)

cd "$REPO_ROOT"
exec python3 "$SCRIPTS/mb_bank_commit.py" "$subject" "${MB_BANK_PATHS[@]}"
