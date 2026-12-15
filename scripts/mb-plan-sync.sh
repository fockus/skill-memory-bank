#!/usr/bin/env bash
# mb-plan-sync.sh — synchronize a plan with checklist.md + roadmap.md + status.md.
#
# Usage:
#   mb-plan-sync.sh <plan-file> [mb_path]
#
# Effects (v3.1 — multi-active):
#   - Parse `(N, name)` pairs from the plan (`<!-- mb-stage:N -->` markers or
#     fallback to `### Stage N: <name>`).
#   - Upsert the plan's single v2 checklist block `## <title> — k/n` with one
#     `- ⬜ Stage N — <name>` line per stage. Idempotent by (marker, stage no).
#   - Upsert an entry for this plan into the `<!-- mb-active-plans --> ... -->`
#     block in BOTH roadmap.md and status.md:
#        `- [YYYY-MM-DD] [plans/<basename>](plans/<basename>) — <title>`
#     Match key = basename. Re-sync replaces the line; different plan appends.
#   - Legacy singular `<!-- mb-active-plan -->` marker auto-upgrades to plural.
#   - status.md is optional — if present, it gets the same upsert.
#   - Prune: entries of plans found nowhere (not in plans/, plans/done/ or plans/archive/,
#     where /mb compact moves closed plans) leave checklist.md and the active-plans blocks
#     of roadmap.md and status.md; each removed entry is printed. Called with the path of a
#     deleted plan that still has entries, it only prunes.
#
# Exit codes: 0 OK, 1 usage/missing file, 2 parse error.

set -euo pipefail

# shellcheck source=_lib.sh
source "$(dirname "$0")/_lib.sh"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

PLAN_FILE="${1:?Usage: mb-plan-sync.sh <plan-file> [mb_path]}"
MB_PATH=$(mb_resolve_path "${2:-}")
MB_U="$(mb_user_dir "$MB_PATH")"

CHECKLIST="$MB_U/checklist.md"
PLAN_MD="$MB_U/roadmap.md"
STATUS_MD="$MB_U/status.md"
PLANS_DIR="$MB_PATH/plans"
BASENAME=$(basename "$PLAN_FILE")

# prune_deleted_plans — drop, and print, every entry of a plan found nowhere.
prune_deleted_plans() {
  [ ! -f "$CHECKLIST" ] || python3 "$SCRIPT_DIR/mb-checklist-v2.py" prune \
    --checklist "$CHECKLIST" --plans-dir "$PLANS_DIR" | sed -n 's/^pruned /[sync] pruned /p'
  local f
  for f in "$PLAN_MD" "$STATUS_MD"; do
    [ -f "$f" ] || continue
    MB_PRUNE_FILE="$f" MB_PRUNE_PLANS="$PLANS_DIR" python3 - <<'PY'
import os, re
from pathlib import Path
path, plans = Path(os.environ["MB_PRUNE_FILE"]), Path(os.environ["MB_PRUNE_PLANS"])
lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
out, inside = [], False
for line in lines:
    if "<!-- mb-active-plans -->" in line:
        inside = True
    elif "<!-- /mb-active-plans -->" in line:
        inside = False
    elif inside:
        m = re.search(r"\]\(plans/([^)/]+\.md)\)", line)
        if m and not any((plans / sub / m.group(1)).is_file() for sub in ("", "done", "archive")):
            print(f"[sync] pruned {path.name} entry: plans/{m.group(1)}")
            continue
    out.append(line)
if out != lines:
    path.write_text("".join(out), encoding="utf-8")
PY
  done
}

# finalize — roadmap-sync + traceability-gen (best-effort — warn, don't fail). The shared
# batch hook finalizes once after all plan upserts (MB_PLAN_SYNC_DEFER_FINALIZE=1).
finalize() {
  [ "${MB_PLAN_SYNC_DEFER_FINALIZE:-0}" = "1" ] && return 0
  if [ -x "$SCRIPT_DIR/mb-roadmap-sync.sh" ]; then
    "$SCRIPT_DIR/mb-roadmap-sync.sh" "$MB_PATH" || echo "[warn] mb-roadmap-sync.sh failed (non-fatal)" >&2
  fi
  if [ -x "$SCRIPT_DIR/mb-traceability-gen.sh" ]; then
    "$SCRIPT_DIR/mb-traceability-gen.sh" "$MB_PATH" || echo "[warn] mb-traceability-gen.sh failed (non-fatal)" >&2
  fi
  return 0
}

if [ ! -f "$PLAN_FILE" ]; then
  if grep -qF -- "$BASENAME" "$CHECKLIST" "$PLAN_MD" "$STATUS_MD" 2>/dev/null; then
    prune_deleted_plans
    echo "[sync] plan=$BASENAME removed (file deleted)"
    finalize
    exit 0
  fi
  echo "[error] Plan not found: $PLAN_FILE" >&2
  exit 1
fi

[ -f "$CHECKLIST" ] || { echo "[error] checklist.md not found: $CHECKLIST" >&2; exit 1; }
[ -f "$PLAN_MD" ]   || { echo "[error] roadmap.md not found: $PLAN_MD" >&2; exit 1; }

# Date from basename prefix YYYY-MM-DD_, fallback to today's date.
if [[ "$BASENAME" =~ ^([0-9]{4}-[0-9]{2}-[0-9]{2}) ]]; then
  PLAN_DATE="${BASH_REMATCH[1]}"
else
  PLAN_DATE=$(date +%Y-%m-%d)
fi

# Plan title = first H1 minus optional `# <kind>:` prefix.
plan_title=$(awk '
  /^# /{
    sub(/^# [^:：]+[:：][[:space:]]*/, "")
    sub(/^# /, "")
    print
    exit
  }
' "$PLAN_FILE")
[ -n "$plan_title" ] || plan_title="$BASENAME"

# ═══════════════════════════════════════════════════════════════
# Stage parsing
# ═══════════════════════════════════════════════════════════════
parse_stages() {
  awk '
    BEGIN { use_markers = 0 }
    /<!-- mb-stage:[0-9]+ -->/ {
      use_markers = 1
      match($0, /[0-9]+/)
      pending = substr($0, RSTART, RLENGTH)
      next
    }
    pending != "" && /^#{2,4} (Task|Stage|Phase|Sprint) [0-9]+:/ {
      sub(/^#{2,4} (Task|Stage|Phase|Sprint) [0-9]+:[[:space:]]*/, "")
      printf "%s\t%s\n", pending, $0
      pending = ""
      next
    }
    END {
      if (use_markers == 0) exit 42
    }
  ' "$PLAN_FILE"
}

stages=$(parse_stages) || rc=$?
rc=${rc:-0}

if [ "$rc" -eq 42 ] || [ -z "$stages" ]; then
  stages=$(awk '
    /^#{2,4} (Task|Stage|Phase|Sprint) [0-9]+:/ {
      line = $0
      match(line, /[0-9]+/)
      n = substr(line, RSTART, RLENGTH)
      sub(/^#{2,4} (Task|Stage|Phase|Sprint) [0-9]+:[[:space:]]*/, "", line)
      printf "%s\t%s\n", n, line
    }
  ' "$PLAN_FILE")
fi

if [ -z "$stages" ]; then
  echo "[error] Failed to extract stages from $PLAN_FILE" >&2
  exit 2
fi

# ═══════════════════════════════════════════════════════════════
# Upsert the plan's v2 block in checklist.md (Sprint 1 Stage 5).
#
# One `<!-- mb-plan:<basename> -->` block per plan, `## <title> — k/n`, one
# `- ⬜ Stage N — <name>` line per stage. Idempotent by (marker, stage number):
# a re-sync adds only stages the block does not have yet and never resets a ✅.
# Pre-existing v1 per-stage blocks of the same plan fold into that block; legacy
# sections without any marker are not ours and stay untouched.
# ═══════════════════════════════════════════════════════════════
added_count=$(printf '%s\n' "$stages" | python3 "$SCRIPT_DIR/mb-checklist-v2.py" \
  upsert --checklist "$CHECKLIST" --plan "$PLAN_FILE" | sed -n 's/^added=//p')

# ═══════════════════════════════════════════════════════════════
# Upsert entry into <!-- mb-active-plans --> block of a file
# ═══════════════════════════════════════════════════════════════
# Args: <file> <basename> <date> <title>
# If the file does not contain plural markers, try to upgrade singular ones
# or insert a new block after `## Active plan(s)` / at EOF.
upsert_active_plan_entry() {
  local file="$1" basename="$2" plan_date="$3" title="$4"
  local entry tmp
  entry="- [${plan_date}] [plans/${basename}](plans/${basename}) — ${title}"
  tmp=$(mktemp)

  if grep -q '<!-- mb-active-plans -->' "$file"; then
    awk -v entry="$entry" -v bn="$basename" '
      BEGIN { inside=0; replaced=0 }
      /<!-- mb-active-plans -->/ { inside=1; print; next }
      /<!-- \/mb-active-plans -->/ {
        if (inside && replaced==0) { print entry; replaced=1 }
        inside=0
        print
        next
      }
      {
        if (inside) {
          if (index($0, bn) > 0) {
            if (replaced==0) { print entry; replaced=1 }
            next
          }
          print
        } else {
          print
        }
      }
    ' "$file" > "$tmp"
    mv "$tmp" "$file"
    return 0
  fi

  # Legacy singular markers → upgrade to plural + insert entry
  if grep -q '<!-- mb-active-plan -->' "$file"; then
    awk -v entry="$entry" '
      BEGIN { inside=0; inserted=0 }
      /<!-- mb-active-plan -->/ {
        print "<!-- mb-active-plans -->"
        if (inserted==0) { print entry; inserted=1 }
        inside=1
        next
      }
      /<!-- \/mb-active-plan -->/ {
        print "<!-- /mb-active-plans -->"
        inside=0
        next
      }
      !inside { print }
    ' "$file" > "$tmp"

    # Upgrade heading `## Active plan` → `## Active plans` if present
    sed -i.bak -E 's/^## Active plan[[:space:]]*$/## Active plans/' "$tmp" 2>/dev/null || true
    rm -f "$tmp.bak"

    mv "$tmp" "$file"
    return 0
  fi

  # No markers at all — add block after `## Active plans` heading or EOF
  if grep -qE '^## Active plans[[:space:]]*$' "$file"; then
    awk -v entry="$entry" '
      /^## Active plans[[:space:]]*$/ && !done {
        print
        print ""
        print "<!-- mb-active-plans -->"
        print entry
        print "<!-- /mb-active-plans -->"
        done=1
        next
      }
      { print }
    ' "$file" > "$tmp"
    mv "$tmp" "$file"
    return 0
  fi

  {
    cat "$file"
    printf '\n## Active plans\n\n'
    printf '<!-- mb-active-plans -->\n'
    printf '%s\n' "$entry"
    printf '<!-- /mb-active-plans -->\n'
  } > "$tmp"
  mv "$tmp" "$file"
}

upsert_active_plan_entry "$PLAN_MD"   "$BASENAME" "$PLAN_DATE" "$plan_title"
if [ -f "$STATUS_MD" ]; then
  upsert_active_plan_entry "$STATUS_MD" "$BASENAME" "$PLAN_DATE" "$plan_title"
fi
prune_deleted_plans

# ═══════════════════════════════════════════════════════════════
# Report
# ═══════════════════════════════════════════════════════════════
stage_count=$(printf '%s\n' "$stages" | grep -c . || true)
echo "[sync] plan=$BASENAME stages=$stage_count added=$added_count"

finalize
