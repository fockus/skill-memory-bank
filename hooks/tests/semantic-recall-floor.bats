#!/usr/bin/env bats
# mb-semantic-recall.sh: per-prompt recall injects nothing when no hit clears the
# relevance floor (hooks/lib/recall_floor.py) and at most two hits otherwise.
# Real BM25 index over a fixture bank; no model, no network.

setup() {
  BIN="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
  HOOK="$BIN/mb-semantic-recall.sh"
  command -v jq >/dev/null 2>&1 || skip "jq required"
  TMP="$(mktemp -d)"
  PROJ="$TMP/proj"; MB="$PROJ/.memory-bank"
  mkdir -p "$MB/notes" "$MB/session"
  printf '# Stop hook closure guard has no retry cap\nThe Stop-hook closure guard runs the test suite on every stop and blocks closure forever on a red flow.\n' \
    > "$MB/notes/closure-guard.md"
  printf '# Stop hook test suite hang\nThe closure guard ran the whole test suite synchronously on Stop.\n' \
    > "$MB/notes/stop-hang.md"
  printf '# Stop hook closure guard budget\nThe closure guard test run now has a 20 s budget on Stop.\n' \
    > "$MB/notes/guard-budget.md"
  printf '# Release checklist\nTag the version, publish to PyPI and npm, update the changelog.\n' \
    > "$MB/notes/release.md"
  for i in 1 2 3 4 5 6; do
    printf 'How does the team run a review and write the notes to the bank? We add a test, then run it, and the result goes to the log. Session %s.\n' "$i" \
      > "$MB/session/2026-01-0${i}_s.md"
  done
}
teardown() { rm -rf "$TMP"; }

_recall() {  # $1 = prompt
  jq -n --arg p "$1" --arg c "$PROJ" '{prompt:$p, cwd:$c}' \
    | MB_SEMANTIC_PY="$(command -v python3)" MB_SEMANTIC_BACKEND=bm25 bash "$HOOK"
}

@test "recall floor: an unrelated prompt injects nothing" {
  run _recall "add a retry to the http client and write a test"
  [ "$status" -eq 0 ]
  [ "$output" = "{}" ]
}

@test "recall floor: a related prompt injects at most two hits" {
  run _recall "how does the stop hook closure guard run the test suite"
  [ "$status" -eq 0 ]
  ctx="$(printf '%s' "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  [[ "$ctx" == *"# Relevant Memory"* ]]
  [ "$(printf '%s\n' "$ctx" | grep -c ' · notes/')" -ge 1 ]
  [ "$(printf '%s\n' "$ctx" | grep -c ' · notes/')" -le 2 ]
}
