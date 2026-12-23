#!/usr/bin/env bash
# mb-note.sh — create a note in Memory Bank.
# Usage: mb-note.sh [--track <name>] <topic> [mb_path]
# --track names the board track the note belongs to (the `track:` of its console).
# Creates `notes/YYYY-MM-DD_HH-MM_<topic>.md`.
# On filename collision, adds suffix `_2`, `_3` instead of failing.

set -euo pipefail

# shellcheck source=_lib.sh
source "$(dirname "$0")/_lib.sh"

USAGE="Usage: mb-note.sh [--track <name>] <topic> [mb_path]"
TRACK=""
if [[ "${1:-}" == "--track" ]]; then
  TRACK="$(printf '%s' "${2:?$USAGE}" | tr -d '\n"')"
  shift 2
fi
TOPIC="${1:?$USAGE}"
# An option in place of the topic would become a note named after it.
case "$TOPIC" in
  -h | --help) echo "$USAGE"; exit 0 ;;
  -*) echo "$USAGE" >&2; exit 2 ;;
esac
MB_PATH=$(mb_resolve_path "${2:-}")
MB_U="$(mb_user_dir "$MB_PATH")"
NOTES_DIR="$MB_U/notes"

SAFE_TOPIC=$(mb_sanitize_topic "$TOPIC")

if [[ -z "$SAFE_TOPIC" ]]; then
  echo "Topic has no Latin or Cyrillic letters and no digits — cannot build a filename: $TOPIC" >&2
  exit 1
fi

TIMESTAMP=$(date +"%Y-%m-%d_%H-%M")
FILENAME="${TIMESTAMP}_${SAFE_TOPIC}.md"
FILEPATH=$(mb_collision_safe_filename "$NOTES_DIR/$FILENAME")

mkdir -p "$NOTES_DIR"

DATE_NOW=$(date +"%Y-%m-%d %H:%M")
# YAML frontmatter so mb-index-json.py records type/tags/importance (not null).
printf -- '---\ntype: note\ntags: []\nimportance: medium\nsource: manual\n%s---\n\n' "${TRACK:+track: \"$TRACK\"
}" > "$FILEPATH"
printf '# %s\nDate: %s\n' "$TOPIC" "$DATE_NOW" >> "$FILEPATH"
cat >> "$FILEPATH" << 'EOF'

## What was done
-

## New knowledge
-
EOF

echo "$FILEPATH"
