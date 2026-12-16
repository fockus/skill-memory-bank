#!/usr/bin/env bash
# mb-work-close.sh — close one /mb work item in one call (`mb-work-state.sh close <item>`).
#
# Usage: mb-work-state.sh close <item_no> [--run-id ID] [--mb PATH] [--files "a b"] [--allow-protected]
#
# Runs, in order, what the loop used to thread by hand: the protected-path check
# on the item's touched files (--files; default: changed since the run's baseline), `mb-work-state.sh done`, the DoD
# checkbox flip and the bounded code-graph catch-up. The run id comes from
# --run-id / $MB_WORK_RUN_ID, else the only open run for <item_no>; the source
# path comes from that run's state. A plan stage that declares no Eval closes
# without the "eval UNVERIFIED (no Eval declaration ...)" notice.
#
# Exit codes: 0 closed · 1 protected path touched (no --allow-protected) or flip
# refused · 2 usage / no matching run · 5/6 passed through from `done`.

set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_lib.sh
source "$SCRIPT_DIR/_lib.sh"

ITEM="" RUN_ID="${MB_WORK_RUN_ID:-}" MB_ARG="" ALLOW_PROTECTED=0 FILES=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:-}"; shift 2 ;;
    --run-id=*) RUN_ID="${1#--run-id=}"; shift ;;
    --mb) MB_ARG="${2:-}"; shift 2 ;;
    --mb=*) MB_ARG="${1#--mb=}"; shift ;;
    --files) FILES="${2:-}"; shift 2 ;;
    --files=*) FILES="${1#--files=}"; shift ;;
    --allow-protected) ALLOW_PROTECTED=1; shift ;;
    -h|--help) sed -n '2,14p' "$0" >&2; exit 0 ;;
    *) [ -z "$ITEM" ] && ITEM="$1" || { echo "[work-close] unexpected arg '$1'" >&2; exit 2; }; shift ;;
  esac
done
case "$ITEM" in ''|*[!0-9]*) echo "[work-close] close <item_no> required" >&2; exit 2 ;; esac

BANK="$(mb_resolve_path "$MB_ARG")"
WS="$SCRIPT_DIR/mb-work-state.sh"

# Run id + source from the run state (the explicit run, else the only open run for the item).
STATE_JSON="$(bash "$WS" status --all --mb "$BANK")"
# Tab-separated: a source path may hold spaces.
IFS=$'\t' read -r RUN_ID SOURCE_PATH BASELINE <<EOF
$(STATES="$STATE_JSON" RUN_ID="$RUN_ID" ITEM="$ITEM" python3 - <<'PY'
import json, os
try:
    runs = json.loads(os.environ["STATES"])
except ValueError:
    runs = []
runs = [r for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []
want = os.environ["RUN_ID"]
item = int(os.environ["ITEM"])
pick = [r for r in runs if (r.get("run_id") == want if want else
                            r.get("item_no") == item and r.get("phase") != "done")]
if len(pick) == 1 and pick[0].get("item_no") == item:
    r = pick[0]
    print(r.get("run_id") or "-", r.get("source_path") or "-", r.get("baseline_ref") or "-", sep="\t")
else:
    print("-", "-", "-", sep="\t")
PY
)
EOF
if [ "$SOURCE_PATH" = "-" ]; then
  echo "[work-close] no single open run for item $ITEM${RUN_ID:+ (run $RUN_ID)} — pass --run-id" >&2
  exit 2
fi
[ "$RUN_ID" = "-" ] && RUN_ID=""
[ "$BASELINE" = "-" ] && BASELINE=""
RUN_ARGS=()
[ -n "$RUN_ID" ] && RUN_ARGS=(--run-id "$RUN_ID")

# 1. Protected paths among the item's touched files (default: changed since the run's baseline).
CHANGED=()
while IFS= read -r f; do [ -n "$f" ] && CHANGED+=("$f"); done < <(
  # shellcheck disable=SC2086  # --files is a space-separated list
  if [ -n "$FILES" ]; then printf '%s\n' $FILES | tr ',' '\n'
  else
    git diff --name-only ${BASELINE:+"$BASELINE"} 2>/dev/null || true
    git ls-files --others --exclude-standard 2>/dev/null || true
  fi | sort -u)
if [ "${#CHANGED[@]}" -gt 0 ] && ! bash "$SCRIPT_DIR/mb-work-protected-check.sh" "${CHANGED[@]}" --mb "$BANK"; then
  if [ "$ALLOW_PROTECTED" != 1 ]; then
    echo "[work-close] protected path touched — item $ITEM stays open (--allow-protected overrides)" >&2
    exit 1
  fi
  echo "[work-close] WARN: protected path touched, allowed by --allow-protected" >&2
fi

# 2. done — quiet about a missing Eval only when the item block declares none.
set +e
DONE_OUT="$(bash "$WS" "done" ${RUN_ARGS[@]+"${RUN_ARGS[@]}"} --mb "$BANK" 2>&1)"
rc=$?
set -e
if awk -v n="$ITEM" '
  /<!-- mb-(stage|task):[0-9]+ -->/ { inside = ($0 ~ "mb-(stage|task):" n " -->") }
  inside && /\*\*Eval:\*\*/ { found = 1 }
  END { exit !found }' "$SOURCE_PATH" 2>/dev/null; then
  [ -z "$DONE_OUT" ] || printf '%s\n' "$DONE_OUT"
else
  printf '%s\n' "$DONE_OUT" | grep -v 'eval UNVERIFIED (no Eval declaration resolvable' || true
fi
[ "$rc" -eq 0 ] || exit "$rc"

# 3. Flip the item's DoD checkboxes (gated on phase == done for this run).
bash "$SCRIPT_DIR/mb-work-checkbox.sh" flip "$SOURCE_PATH" "$ITEM" ${RUN_ARGS[@]+"${RUN_ARGS[@]}"} --mb "$BANK"

# 4. Bounded, fail-open graph catch-up (all guards live in the CLI).
GRAPH="$BANK/codebase/graph.json"
if [ -f "$GRAPH" ]; then
  python3 "$SCRIPT_DIR/mb-graph-query.py" catchup --graph "$GRAPH" \
    --src-root "$(git rev-parse --show-toplevel 2>/dev/null || pwd)" --json >/dev/null 2>&1 || true
fi
echo "[work-close] item $ITEM closed${RUN_ID:+ (run $RUN_ID)}"
