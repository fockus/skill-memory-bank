#!/usr/bin/env bats
# One-off permissions scoped to a plan (or a plan stage): `add --scope` and
# `scope N` tag the entry `[scope: <plan>[#stage]]`; `sync` keeps it in the managed
# block while the plan is open and drops it once the plan is in plans/done/ (or its
# frontmatter says done); sync then moves the entry to Archive marked [expired].

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  SCRIPT="$REPO_ROOT/scripts/mb-agree.sh"
  TMPROOT="$(mktemp -d)"
  PROJECT_ROOT="$TMPROOT/project"
  BANK="$PROJECT_ROOT/.memory-bank"
  mkdir -p "$BANK/plans/done"
  printf -- '---\nstatus: in_progress\n---\n# P\n' > "$BANK/plans/2026-01-01_feature_rollout.md"
  printf '# Project\n' > "$PROJECT_ROOT/CLAUDE.md"
  export MB_AGREEMENTS_PROJECT_ROOT="$PROJECT_ROOT"
  export MB_AGREEMENTS_LOCK_TIMEOUT=2
  unset MB_AGREEMENTS || true
}

teardown() { [ -n "${TMPROOT:-}" ] && rm -rf "$TMPROOT"; }

block() { awk '/<!-- mb-agreements:start -->/,/<!-- mb-agreements:end -->/' "$PROJECT_ROOT/CLAUDE.md"; }

@test "scope: a scoped agreement leaves the block when its plan is done" {
  run bash "$SCRIPT" add "Standing rule stays" "$BANK"
  [ "$status" -eq 0 ]
  run bash "$SCRIPT" add "One-off download allowed for the rollout" --scope "rollout#Stage 5" "$BANK"
  [ "$status" -eq 0 ]
  grep -q 'One-off download allowed for the rollout \[scope: rollout#Stage 5\]' "$BANK/agreements.md"
  assert_substring "$(block)" "One-off download allowed"

  mv "$BANK/plans/2026-01-01_feature_rollout.md" "$BANK/plans/done/"
  run bash "$SCRIPT" sync "$BANK"
  [ "$status" -eq 0 ]
  refute_substring "$(block)" "One-off download allowed"
  assert_substring "$(block)" "Standing rule stays"
  # expired: out of `list`, kept in the registry (Archive) and in `list --all`
  run bash "$SCRIPT" list "$BANK"
  refute_substring "$output" "AGR-002"
  run bash "$SCRIPT" list --all "$BANK"
  assert_substring "$output" "One-off download allowed for the rollout [scope: rollout#Stage 5] [expired]"
}

@test "scope: frontmatter done also closes the scope" {
  run bash "$SCRIPT" add "One-off permission" --scope plans/2026-01-01_feature_rollout.md "$BANK"
  [ "$status" -eq 0 ]
  printf -- '---\nstatus: done\n---\n# P\n' > "$BANK/plans/2026-01-01_feature_rollout.md"
  run bash "$SCRIPT" sync "$BANK"
  refute_substring "$(block)" "One-off permission"
}

@test "scope N: marks an existing agreement and sync drops it once closed" {
  run bash "$SCRIPT" add "Old one-off permission" "$BANK"
  run bash "$SCRIPT" scope 1 rollout "$BANK"
  [ "$status" -eq 0 ]
  grep -q '^- AGR-001 .*Old one-off permission \[scope: rollout\]$' "$BANK/agreements.md"
  assert_substring "$(block)" "Old one-off permission"
  mv "$BANK/plans/2026-01-01_feature_rollout.md" "$BANK/plans/done/"
  run bash "$SCRIPT" sync "$BANK"
  refute_substring "$(block)" "Old one-off permission"
}

@test "scope N: the same scope again leaves agreements.md untouched" {
  run bash "$SCRIPT" add "Old one-off permission" "$BANK"
  run bash "$SCRIPT" scope 1 rollout "$BANK"
  touch -t 202001010000 "$BANK/agreements.md"
  # GNU form first: on Linux `stat -f` prints file-system counters that change between calls.
  before="$(stat -c %Y "$BANK/agreements.md" 2>/dev/null || stat -f %m "$BANK/agreements.md")"
  run bash "$SCRIPT" scope 1 rollout "$BANK"
  [ "$status" -eq 0 ]
  after="$(stat -c %Y "$BANK/agreements.md" 2>/dev/null || stat -f %m "$BANK/agreements.md")"
  [ "$before" = "$after" ]
}

@test "scope: a value with ] or --> is a usage error, nothing written" {
  run bash "$SCRIPT" add "x" --scope "a]b" "$BANK"
  [ "$status" -eq 2 ]
  [ ! -f "$BANK/agreements.md" ]
  run bash "$SCRIPT" add "x" --scope "a-->b" "$BANK"
  [ "$status" -eq 2 ]
}
