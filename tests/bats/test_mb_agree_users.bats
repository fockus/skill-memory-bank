#!/usr/bin/env bats
# Multi-user bank: decisions are recorded without a number and numbered on promote.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  AGREE="$REPO_ROOT/scripts/mb-agree.sh"
  PROJECT="$(mktemp -d)"
  MB="$PROJECT/.memory-bank"
  mkdir -p "$MB/users"
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 MB_AGREEMENTS_PROJECT_ROOT="$PROJECT"
  unset MB_PATH
  printf '# Project\n' > "$PROJECT/AGENTS.md"
}

teardown() {
  [ -n "${PROJECT:-}" ] && [ -d "$PROJECT" ] && rm -rf "$PROJECT"
}

@test "users mode: add writes a pending entry without a number and leaves the shared registry alone" {
  MB_USER=alice run bash "$AGREE" add "Use PostgreSQL" "$MB"
  [ "$status" -eq 0 ]
  grep -qF '@alice: Use PostgreSQL' "$MB/users/alice/agreements-pending.md"
  refute_grep 'AGR-' "$MB/users/alice/agreements-pending.md"
  [ ! -f "$MB/agreements.md" ]
  refute_grep 'mb-agreements:start' "$PROJECT/AGENTS.md"
}

@test "users mode: promote numbers every user's pending decisions in time order and syncs the block" {
  MB_USER=bob bash "$AGREE" add "First by bob" "$MB"
  MB_USER=alice bash "$AGREE" add "Second by alice" "$MB"
  MB_USER=bob bash "$AGREE" add "Third by bob" "$MB"
  MB_USER=alice run bash "$AGREE" promote "$MB"
  [ "$status" -eq 0 ]
  grep -q '^- AGR-001 .*First by bob' "$MB/agreements.md"
  grep -q '^- AGR-002 .*Second by alice' "$MB/agreements.md"
  grep -q '^- AGR-003 .*Third by bob' "$MB/agreements.md"
  grep -q 'AGR-003' "$PROJECT/AGENTS.md"
  refute_grep '@' "$MB/users/alice/agreements-pending.md" "$MB/users/bob/agreements-pending.md"
  run bash "$AGREE" promote "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *"nothing to promote"* ]]
}

@test "users mode: --supersedes of an unknown AGR is refused at add time" {
  MB_USER=alice run bash "$AGREE" add "New way" --supersedes 7 "$MB"
  [ "$status" -eq 1 ]
  [ ! -s "$MB/users/alice/agreements-pending.md" ]
}

@test "users mode: --supersedes of an active AGR moves it to Archive on promote" {
  MB_USER=alice bash "$AGREE" add "Old way" "$MB"
  bash "$AGREE" promote "$MB"
  MB_USER=bob run bash "$AGREE" add "New way" --supersedes 1 "$MB"
  [ "$status" -eq 0 ]
  bash "$AGREE" promote "$MB"
  grep -q '^- AGR-002 .*New way' "$MB/agreements.md"
  run bash "$REPO_ROOT/scripts/mb-agree.sh" list "$MB"
  [[ "$output" != *"Old way"* ]]
}

@test "users mode: question is pending too and becomes Q-NNN on promote" {
  MB_USER=alice bash "$AGREE" question "Which queue?" "$MB"
  grep -qF '@alice: Which queue?' "$MB/users/alice/agreements-pending.md"
  bash "$AGREE" promote "$MB"
  grep -q '^- Q-001.*Which queue?' "$MB/agreements.md"
}

@test "legacy mode: add still numbers immediately" {
  rmdir "$MB/users"
  run bash "$AGREE" add "Plain" "$MB"
  [ "$status" -eq 0 ]
  grep -q '^- AGR-001 .*Plain' "$MB/agreements.md"
}
