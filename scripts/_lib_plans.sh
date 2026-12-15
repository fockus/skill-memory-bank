# shellcheck shell=bash
# _lib_plans.sh — plan state shared by scripts and hooks: frontmatter status,
# "closed", and THE active plan. Sourced by _lib.sh; a hook may source it alone,
# so nothing here sets shell options or exits.

# mb_plan_status <plan-file> — the frontmatter `status:` value, lowercased and
# unquoted; empty when the file has no frontmatter or no status.
mb_plan_status() {
  awk '
    NR == 1 { if ($0 !~ /^---[[:space:]]*$/) exit; next }
    /^---[[:space:]]*$/ { exit }
    tolower($0) ~ /^status:/ {
      s = tolower($0); sub(/^status:[[:space:]]*/, "", s); gsub(/["'\''[:space:]]/, "", s)
      print s; exit
    }
  ' "$1" 2>/dev/null
}

# mb_plan_closed <plan-file> — 0 when the plan is closed and prints the evidence
# (in_done_dir | frontmatter_done). Only the plan's own location or frontmatter counts.
mb_plan_closed() {
  case "$1" in
    plans/done/* | */plans/done/*) echo "in_done_dir"; return 0 ;;
  esac
  [ "$(mb_plan_status "$1")" = "done" ] || return 1
  echo "frontmatter_done"
}

# mb_roadmap_active_links <dir> — link targets inside roadmap.md's
# <!-- mb-active-plans --> block, in order, relative to <dir>.
mb_roadmap_active_links() {
  [ -f "$1/roadmap.md" ] || return 0
  awk '
    /<!--[[:space:]]*\/mb-active-plans[[:space:]]*-->/ { exit }
    on && match($0, /\]\([^)]+\)/) { print substr($0, RSTART + 2, RLENGTH - 3) }
    /<!--[[:space:]]*mb-active-plans[[:space:]]*-->/ { on = 1 }
  ' "$1/roadmap.md"
}

# mb_in_progress_plans <dir> — top-level plans/*.md whose frontmatter says
# `status: in_progress`, newest filename first, as plans/<name>.md. Symlinks skipped.
mb_in_progress_plans() {
  local f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    [ "$(mb_plan_status "$f")" = "in_progress" ] && printf 'plans/%s\n' "${f##*/}"
  done < <(find "$1/plans" -maxdepth 1 -type f -name '*.md' 2>/dev/null | LC_ALL=C sort -r)
  return 0
}

# mb_active_plan_candidates <dir> — every plan that may be "active", best first:
# mb_in_progress_plans, then the roadmap block links not listed yet. Paths are
# relative to <dir> (the bank, or users/<nick>/ in a multi-user bank).
mb_active_plan_candidates() {
  local rel seen=$'\n'
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    case "$seen" in *$'\n'"$rel"$'\n'*) continue ;; esac
    seen="$seen$rel"$'\n'
    printf '%s\n' "$rel"
  done < <(mb_in_progress_plans "$1"; mb_roadmap_active_links "$1")
}

# mb_active_plan <dir> — THE active plan: the first candidate that exists, is not
# closed and is not paused/cancelled/blocked. Exit 1 when there is none.
# mb-work-resolve.sh reads the same candidates but refuses to guess between
# several eligible plans (it asks for an explicit target instead).
mb_active_plan() {
  local dir="$1" rel
  while IFS= read -r rel; do
    case "$rel" in /* | *..*) continue ;; esac
    [ -f "$dir/$rel" ] || continue
    mb_plan_closed "$dir/$rel" >/dev/null && continue
    case "$(mb_plan_status "$dir/$rel")" in paused | cancelled | blocked) continue ;; esac
    printf '%s\n' "$rel"
    return 0
  done < <(mb_active_plan_candidates "$dir")
  return 1
}
