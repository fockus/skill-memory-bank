#!/usr/bin/env bash
# mb-guard-level.sh — how much control a model gets, one table for every code agent (AGR-190).
#
# Usage: mb-guard-level.sh <model id> [mb_path]   → light | bounded | strict
#
#   light    only the guards against irreversible commands and writes to protected files
#   bounded  the same; a task run through mb-exec.py also needs a list of files it may change
#   strict   the same, plus rule hints, the dispatch counter, a small task and a check command
#
# The first matching glob wins, case ignored; a provider prefix (`openai/…`) is dropped. A project puts its own
# lines first with `guard_levels=<glob>:<level>,…` in <bank>/.mb-config. An unknown or missing model is strict.
# Hooks pass the `model` of their event, so a subagent gets the level of its own model.
set -eu

model="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')"
model="${model##*/}"
bank="${2:-}"
own=""
if [ -n "$bank" ] && [ -f "$bank/.mb-config" ]; then
  own="$(sed -n 's/^[[:space:]]*guard_levels[[:space:]]*=[[:space:]]*//p' "$bank/.mb-config" | tail -n 1 | tr '[:upper:]' '[:lower:]')"
fi
table="$own,*haiku*:strict,*-mini*:strict,*-nano*:strict,*opus*:light,*fable*:light,*sonnet*:light,gpt-*:bounded"

set -f # the globs are patterns for the model, not for files
if [ -n "$model" ]; then
  IFS=,
  for pair in $table; do
    pair="$(printf '%s' "$pair" | tr -d '[:space:]')"
    glob="${pair%:*}"
    # shellcheck disable=SC2254 # the glob must match as a pattern
    case "$model" in $glob)
      case "${pair##*:}" in light | bounded | strict) printf '%s\n' "${pair##*:}"; exit 0 ;; esac ;;
    esac
  done
fi
echo strict
