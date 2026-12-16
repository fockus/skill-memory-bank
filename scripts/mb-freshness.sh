#!/usr/bin/env bash
# mb-freshness.sh — deterministic Memory-Bank-vs-code freshness signal.
#
# Answers two questions with git only (no LLM, always exit 0, fail-safe):
#   behind = commits on HEAD since the last commit that touched the bank
#   dirty  = uncommitted tracked changes + untracked files under the bank prefix
#
# Modes (default = human report):
#   --porcelain   → `behind=<N> dirty=<M>`
#   --stop-nudge  → checkpoint if enabled, otherwise nudge once per drift episode
#   --banner      → a `# Memory Bank freshness` block for SessionStart (empty when fresh)
#
# Thresholds: MB_DRIFT_WARN_COMMITS (default 5), MB_DRIFT_WARN_DIRTY_LINES (default 50).
# Not a git repo / no bank / any git failure → prints nothing, exit 0.
#
# Usage: mb-freshness.sh [--porcelain|--stop-nudge|--banner] [mb_path|repo_dir]
set -u

MODE="report"
MB_ARG=""
# Absolute path, so the remediation works from any project (not only the skill repo).
AUTO_COMMIT="$(cd "$(dirname "$0")" 2>/dev/null && pwd)/mb-auto-commit.sh"
for a in "$@"; do
  case "$a" in
    --porcelain)  MODE="porcelain" ;;
    --stop-nudge) MODE="stop-nudge" ;;
    --banner)     MODE="banner" ;;
    -h|--help)    sed -n '2,18p' "$0"; exit 0 ;;
    *)            MB_ARG="$a" ;;
  esac
done

# Resolve the bank dir from an explicit repo/bank arg, else the CWD.
cand="${MB_ARG:-$PWD}"
BANK=""
if [ -d "$cand/.memory-bank" ]; then
  BANK="$cand/.memory-bank"
elif [ -n "$MB_ARG" ] && [ -d "$cand" ]; then
  BANK="$cand"
elif [ -z "$MB_ARG" ] && [ -d "$PWD/.memory-bank" ]; then
  BANK="$PWD/.memory-bank"
fi
[ -n "$BANK" ] && [ ! -L "$BANK" ] || exit 0
BANK="$(cd "$BANK" 2>/dev/null && pwd -P)" || exit 0

REPO="$(git -C "$BANK" rev-parse --show-toplevel 2>/dev/null || true)"
[ -n "$REPO" ] || exit 0            # not a git repo → silent
rel="${BANK#"$REPO"/}"              # bank path relative to repo root

# shellcheck source=_mb_automation.sh
source "$(dirname "$AUTO_COMMIT")/_mb_automation.sh"
mb_bank_paths "$rel"

# behind — commits since the last bank-touching commit (bank never committed → all commits)
last="$(git -C "$REPO" log -1 --format=%H -- "$rel" 2>/dev/null || true)"
if [ -n "$last" ]; then
  behind="$(git -C "$REPO" rev-list --count "$last"..HEAD 2>/dev/null || echo 0)"
else
  behind="$(git -C "$REPO" rev-list --count HEAD 2>/dev/null || echo 0)"
fi
case "$behind" in ''|*[!0-9]*) behind=0 ;; esac

# dirty — uncommitted tracked changes (staged+unstaged vs HEAD) + untracked, under the bank
num="$(git -C "$REPO" diff HEAD --numstat -- "${MB_BANK_PATHS[@]}" 2>/dev/null | grep -c . || true)"
unt="$(git -C "$REPO" ls-files --others --exclude-standard -- "${MB_BANK_PATHS[@]}" 2>/dev/null | grep -c . || true)"
case "$num" in ''|*[!0-9]*) num=0 ;; esac
case "$unt" in ''|*[!0-9]*) unt=0 ;; esac
dirty=$((num + unt))

warn_commits="${MB_DRIFT_WARN_COMMITS:-5}"
warn_dirty="${MB_DRIFT_WARN_DIRTY_LINES:-50}"
over=0
[ "$behind" -ge "$warn_commits" ] && over=1
[ "$dirty" -ge "$warn_dirty" ] && over=1

# A Stop hook is not proof that a task passed. Checkpoint recorded work;
# batch transcript-only changes so a conversation doesn't create one commit per turn.
auto=0
if [ "$rel" = .memory-bank ] && mb_commit_enabled; then auto=1; fi
if [ "$MODE" = banner ] && [ "$auto" = 1 ] && [ "$dirty" -gt 0 ]; then
  exit 0  # Stop reports a concrete obstruction if the checkpoint cannot run.
fi
if [ "$MODE" = stop-nudge ]; then
  reason=""
  if [ "$auto" = 1 ] && [ "$dirty" -gt 0 ] && {
    [ "$over" = 1 ] || [ -n "$(git -C "$REPO" status --porcelain -- \
      .memory-bank/progress.md .memory-bank/status.md .memory-bank/checklist.md \
      .memory-bank/notes .memory-bank/lessons.md .memory-bank/contracts)" ]
  }; then
    outcome="$(MB_CHECKPOINT_STOP=1 bash "$AUTO_COMMIT" --mb "$BANK" 2>&1)" || outcome="failed"
    case "$outcome" in
      *"[mb-auto-commit] committed "*) over=0 ;;
      *"skip: "*) reason="${outcome##*skip: }"; over=1 ;;
      *) reason="checkpoint failed, check Git hooks and author settings"; over=1 ;;
    esac
  fi
  # Scope the notice to this worktree. Retry every time, notify once per reason.
  git_dir="$(git -C "$REPO" rev-parse --absolute-git-dir 2>/dev/null)" || exit 0
  marker="$git_dir/mb-freshness-notice"
  if [ "$over" = 0 ]; then
    [ ! -f "$marker" ] || rm -f -- "$marker"
    exit 0
  fi
  key="$(git -C "$REPO" symbolic-ref -q HEAD 2>/dev/null):$rel:$auto:$reason"
  if [ ! -L "$marker" ] && [ -f "$marker" ] && [ "$(cat "$marker")" = "$key" ]; then exit 0; fi
  # Replace rather than follow a pre-existing symlink.
  if tmp="$(mktemp "$marker.XXXXXX" 2>/dev/null)"; then
    printf '%s\n' "$key" > "$tmp" && mv -f "$tmp" "$marker"
  fi
  if [ -n "$reason" ]; then
    printf '[MEMORY BANK] [memory-bank-skill] drift: %s pending bank change(s), %s. Will retry at Stop.\n' "$dirty" "$reason"
    exit 0
  fi
fi

case "$MODE" in
  porcelain)
    printf 'behind=%s dirty=%s\n' "$behind" "$dirty"
    ;;
  stop-nudge)
    [ "$over" -eq 1 ] && printf '[MEMORY BANK] [memory-bank-skill] drift: %s commit(s) since the last .memory-bank commit, %s uncommitted bank change(s). Run: /mb done  (or: bash %s --force)\n' "$behind" "$dirty" "$AUTO_COMMIT"
    ;;
  banner)
    # shellcheck disable=SC2016  # backticks are literal markdown code-spans in the banner text
    [ "$over" -eq 1 ] && printf '# Memory Bank freshness\n- drift: %s commit(s) behind the last bank commit, %s uncommitted bank change(s). Mention it when relevant; `/mb done` actualizes the bank, and committing it is the user'"'"'s call.\n' "$behind" "$dirty"
    ;;
  *)
    printf 'Memory Bank freshness: behind=%s dirty=%s (warn: commits>=%s dirty>=%s)\n' "$behind" "$dirty" "$warn_commits" "$warn_dirty"
    # shellcheck disable=SC2016  # backticks are literal markdown code-spans in the report text
    [ "$over" -eq 1 ] && printf 'DRIFT: bank is stale — run `/mb done` or `bash %s --force`\n' "$AUTO_COMMIT"
    ;;
esac
exit 0
