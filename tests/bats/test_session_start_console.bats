#!/usr/bin/env bats
# SessionStart injects <bank>/orchestrator-console.md only while it is live: its plan
# is open and a track is running or a question is open. Otherwise no console section.

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  HOOK="$REPO_ROOT/hooks/mb-session-start.sh"
  command -v jq >/dev/null 2>&1 || skip "jq not available"
  PROJECT="$(mktemp -d)"
  mkdir -p "$PROJECT/.memory-bank/session" "$PROJECT/.memory-bank/plans/done"
  printf '# Recent\nsomething\n' > "$PROJECT/.memory-bank/session/_recent.md"
  printf -- '---\nstatus: in_progress\n---\n# P\n' > "$PROJECT/.memory-bank/plans/2026-01-01_fix_p.md"
  CONSOLE="$PROJECT/.memory-bank/orchestrator-console.md"
  cd "$PROJECT" || return 1
}

teardown() { rm -rf "$PROJECT"; }

ctx() { printf '{"cwd":"%s","source":"compact"}' "$PROJECT" | MB_FRESHNESS_BANNER=off bash "$HOOK" | jq -r '.hookSpecificOutput.additionalContext'; }

# $1 = running-section body, $2 = open-questions body, $3 = extra tail
console() {
  printf '# Console\nPlan: plans/2026-01-01_fix_p.md\n\n## Running\n%s\n\n## Open questions for the owner\n%s\n%s' \
    "$1" "$2" "${3:-}" > "$CONSOLE"
}

@test "console present: content leads the context" {
  console "- agent A running" "- (none)"
  run ctx
  [ "$status" -eq 0 ]
  [[ "$output" == "# Orchestrator console"* ]]
  [[ "$output" == *"agent A running"* ]]
  [[ "$output" == *"# Recent Sessions"* ]]
}

@test "console absent: no console section" {
  run ctx
  [[ "$output" != *"Orchestrator console"* ]]
  [[ "$output" == *"# Recent Sessions"* ]]
}

@test "console over the cap is truncated with a marker" {
  console "- agent A running" "- (none)" "$(head -c 6000 /dev/zero | tr '\0' 'x')"
  run ctx
  [[ "$output" == *"[console truncated]"* ]]
}

@test "console of a closed plan: no console body" {
  console "- agent A running" "- confirm the release"
  mv "$PROJECT/.memory-bank/plans/2026-01-01_fix_p.md" "$PROJECT/.memory-bank/plans/done/"
  run ctx
  [ "$status" -eq 0 ]
  [[ "$output" != *"Orchestrator console"* ]]
  [[ "$output" != *"agent A running"* ]]
  [[ "$output" == *"# Recent Sessions"* ]]
}

@test "console with nothing running and no open question: no console body" {
  console "- (none)" "- none"
  run ctx
  [[ "$output" != *"Orchestrator console"* ]]
}

@test "console with finished auto tracks only: no console body" {
  printf '# Console\n\n## Tracks (auto: mb-team.sh track set)\n- T1 [done 12-01 10:00]: merged\n' > "$CONSOLE"
  run ctx
  [[ "$output" != *"Orchestrator console"* ]]
}

@test "template console with an open question: injected" {
  printf '# Console\n\n## Open questions to the user\n- confirm the release\n\n## Running agents / tracks\n| id | doing | status |\n|----|-------|--------|\n' > "$CONSOLE"
  run ctx
  [[ "$output" == "# Orchestrator console"* ]]
  [[ "$output" == *"confirm the release"* ]]
}

@test "console with an owner decision pending under another heading: injected" {
  printf '# Console\nPlan: plans/2026-01-01_fix_p.md\n\n## Waiting on the owner\n- approve the paid run\n\n## Done\n- stage 1\n' > "$CONSOLE"
  run ctx
  [[ "$output" == "# Orchestrator console"* ]]
  [[ "$output" == *"approve the paid run"* ]]
}

@test "console with only finished and decided sections: no console body" {
  printf '# Console\nPlan: plans/2026-01-01_fix_p.md\n\n## Done\n- stage 1\n\n## Decided\n- ship it\n' > "$CONSOLE"
  run ctx
  [[ "$output" != *"Orchestrator console"* ]]
}
