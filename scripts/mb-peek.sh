#!/usr/bin/env bash
# mb-peek.sh — print the tail of another agent's context, framed as untrusted data.
#
# Thin wrapper: `mb-agents.sh peek` owns the resolution (transcript_path, the live delegation
# log, the session transcript) and the framing; this script only keeps the short name.
#
#   mb-peek.sh <agent_id> [--lines N] [--agents-dir <dir> | --mb <bank>]
#
# Exit codes: 0 ok · 1 peek unresolved · 2 usage error · 3 agents-board plugin missing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec bash "$SCRIPT_DIR/mb-agents.sh" peek "$@"
