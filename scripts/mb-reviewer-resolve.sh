#!/usr/bin/env bash
# mb-reviewer-resolve.sh — pick the active reviewer agent name.
#
# Usage:
#   mb-reviewer-resolve.sh [--mb <path>]
#   mb-reviewer-resolve.sh --external [--mb <path>]   # cross-model reviewer JSON: model, effort,
#       max_rounds, command (team.external_review ▸ codex-cli roles.reviewer ▸ model_profiles.codex)
#
# Resolution:
#   1. Read the pipeline `mb-pipeline.sh path` resolves (named, project, bundled default).
#   2. Print the value of `roles.reviewer.agent` (default `mb-reviewer`).
#
# Used by `commands/work.md` to decide which agent to dispatch for the review
# step.
#
# Exit codes:
#   0 — successful resolution (always for valid inputs).
#   1 — argument error.
#   2 — pipeline.yaml read/parse failure.

set -euo pipefail

# shellcheck source=_lib.sh
source "$(dirname "$0")/_lib.sh"

MB_ARG=""
EXTERNAL=0
while [ $# -gt 0 ]; do
  case "$1" in
    --mb) MB_ARG="${2:-}"; shift 2 ;;
    --external) EXTERNAL=1; shift ;;
    --help|-h)
      cat <<'USAGE'
Usage: mb-reviewer-resolve.sh [--mb <path>]
       mb-reviewer-resolve.sh --external [--mb <path>]   (cross-model reviewer JSON)

Resolves the reviewer agent name from pipeline.yaml (`roles.reviewer.agent`).
USAGE
      exit 0 ;;
    --*)
      echo "[error] unknown flag: $1" >&2
      exit 1 ;;
    *) MB_ARG="$1"; shift ;;
  esac
done

MB_PATH_RAW=$(mb_resolve_path "$MB_ARG")
MB_PATH="$MB_PATH_RAW"
[ -d "$MB_PATH_RAW" ] && MB_PATH=$(cd "$MB_PATH_RAW" && pwd)

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
if [ "$EXTERNAL" = 1 ]; then
  exec python3 "$SCRIPT_DIR/mb_team_config.py" external-review --mb "$MB_PATH"
fi
PIPELINE_PATH=$(bash "$SCRIPT_DIR/mb-pipeline.sh" path "$MB_PATH" 2>/dev/null || true)
if [ -z "$PIPELINE_PATH" ] || [ ! -f "$PIPELINE_PATH" ]; then
  echo "[error] no pipeline resolved for bank $MB_PATH (mb-pipeline.sh path)" >&2
  exit 2
fi

PIPELINE_PATH="$PIPELINE_PATH" python3 - <<'PY'
import os
import re

pipeline = os.environ["PIPELINE_PATH"]

try:
    import yaml  # type: ignore
    with open(pipeline, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    agent = ((data.get("roles") or {}).get("reviewer") or {}).get("agent")
except ImportError:
    # Without PyYAML: `  reviewer: { agent: X }` or the `agent:` line of a `  reviewer:` block.
    agent, in_reviewer = None, False
    for raw in open(pipeline, encoding="utf-8").read().splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if raw.startswith("  reviewer:"):
            flow = re.search(r"\bagent:\s*([^,}\s]+)", raw)
            agent, in_reviewer = (flow.group(1) if flow else None), not flow
        elif in_reviewer and indent <= 2:
            break
        elif in_reviewer and indent == 4 and raw.lstrip().startswith("agent:"):
            agent = raw.split(":", 1)[1].strip()

print(agent or "mb-reviewer")
PY
