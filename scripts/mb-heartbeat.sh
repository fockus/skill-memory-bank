#!/usr/bin/env bash
# mb-heartbeat.sh — the whole coordination heartbeat decision, usable from a cron prompt.
#
# Prints one JSON line: {"action": "digest"|"unchanged"|"quiet", "digest_text": "...", "rows": [...]}.
# It never sends anything: when action is "digest" the caller hands digest_text to
# mb-notify-send.sh once; "unchanged" and "quiet" mean do nothing.
#
# Read-only against the bank: no .pos/.qpos write, no inbox append, no board write.
#
# Options (see mb-heartbeat.sh --help): [--agents-dir <dir> | --mb <bank>] [--state <path>]
# [--now <iso>] [--min-age-minutes N]
#
# Exit codes: 0 decision printed · 2 usage · 3 agents-board plugin missing.
#
# `-P` is deliberate: the interpreter must not put the caller's working directory (or this
# script's directory) on sys.path. The helper inserts its own directory explicitly, so a CWD
# containing a hostile inspect.py/json.py cannot shadow a stdlib module.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "${MB_PYTHON:-python3}" -B -P "$SCRIPT_DIR/mb_heartbeat.py" "$@"
