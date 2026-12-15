#!/usr/bin/env bats
# Tests for scripts/mb-reviewer-resolve.sh: the reviewer is `roles.reviewer.agent`; a host
# skill (e.g. `superpowers`) in any agent skill-root does not replace it
# (performance-simplification Stage 3 removed the skill-presence override).

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  SCRIPT="$REPO_ROOT/scripts/mb-reviewer-resolve.sh"
  MB="$(mktemp -d)/.memory-bank"
  mkdir -p "$MB"
  FAKE_HOME="$(mktemp -d)"
}

teardown() {
  [ -n "${MB:-}" ] && [ -d "$(dirname "$MB")" ] && rm -rf "$(dirname "$MB")"
  [ -n "${FAKE_HOME:-}" ] && [ -d "$FAKE_HOME" ] && rm -rf "$FAKE_HOME"
}

@test "reviewer-resolve: a superpowers skill in any agent skill-root keeps mb-reviewer" {
  local root
  for root in .claude/skills .cursor/skills .codex/skills .pi/agent/skills .config/opencode/skills; do
    mkdir -p "$FAKE_HOME/$root/superpowers"
  done
  run env HOME="$FAKE_HOME" PATH="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin" \
    bash "$SCRIPT" --mb "$MB"
  [ "$status" -eq 0 ]
  [ "$output" = "mb-reviewer" ]
}

@test "reviewer-resolve: a project roles.reviewer.agent wins" {
  printf 'version: 1\nroles:\n  reviewer:  { agent: my-reviewer }\n' > "$MB/pipeline.yaml"
  run env HOME="$FAKE_HOME" PATH="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin" \
    bash "$SCRIPT" --mb "$MB"
  [ "$status" -eq 0 ]
  [ "$output" = "my-reviewer" ]
}
