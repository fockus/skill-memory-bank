#!/usr/bin/env bats
# EXIT traps must treat a bank path as data: quotes in a directory name neither
# break the lock release nor run as shell code. mb-coord.sh: test_mb_coord.bats.

load 'lib/assert'

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  TMPDIR_T="$(mktemp -d)"
  WORK="$TMPDIR_T/a'; touch \"\$MARKER\"; '"
  export MARKER="$TMPDIR_T/marker"
  BANK="$WORK/.memory-bank"
  mkdir -p "$BANK" "$TMPDIR_T/bin"
  printf '# Status\n' > "$BANK/status.md"
  cd "$WORK"
}

teardown() {
  cd /
  [ -n "${TMPDIR_T:-}" ] && rm -rf "$TMPDIR_T"
}

failing_mv() {
  export MV_CALLED="$TMPDIR_T/mv-called"
  printf '#!/bin/sh\n: > "$MV_CALLED"\nexit 1\n' > "$TMPDIR_T/bin/mv"
  chmod +x "$TMPDIR_T/bin/mv"
}

released() {
  [ ! -e "$MARKER" ] || { echo "a directory name ran as code"; return 1; }
  [ ! -e "$1" ] || { echo "lock left behind: $1"; return 1; }
}

@test "lock trap: mb-agree.sh add" {
  run bash "$REPO_ROOT/scripts/mb-agree.sh" add 'a decision' --mb "$BANK"
  released "$BANK/.agreements.lock"
  [ "$status" -eq 0 ] || { echo "$output"; return 1; }
}

@test "lock trap: mb-work-progress-append.sh" {
  run bash "$REPO_ROOT/scripts/mb-work-progress-append.sh" --text hello --mb "$BANK"
  released "$BANK/.work-progress.lock"
  [ "$status" -eq 0 ] || { echo "$output"; return 1; }
}

# These two release explicitly on success; the trap runs when a command fails midway.
@test "lock trap: mb-handoff.sh when publishing fails" {
  failing_mv
  mkdir -p "$BANK/handoff"; echo old > "$BANK/handoff/latest.md"
  PATH="$TMPDIR_T/bin:$PATH" run bash "$REPO_ROOT/scripts/mb-handoff.sh" --actualize "$BANK"
  [ "$status" -ne 0 ]
  [ -e "$MV_CALLED" ] || { echo "failed before publishing: $output"; return 1; }
  released "$BANK/handoff/.lock"
}

@test "lock trap: mb-flow-sync.sh when publishing fails" {
  failing_mv
  PATH="$TMPDIR_T/bin:$PATH" run bash "$REPO_ROOT/scripts/mb-flow-sync.sh" --phase build "$BANK"
  [ "$status" -ne 0 ]
  [ -e "$MV_CALLED" ] || { echo "failed before publishing: $output"; return 1; }
  released "$BANK/.flow.lock"
}

@test "lock trap: no shipped script expands a variable into trap text" {
  run grep -rnE --include='*.sh' '^[^#]*trap +"[^"]*\$' "$REPO_ROOT"/{scripts,hooks,adapters,install.sh,uninstall.sh}
  [ "$status" -eq 1 ] || { echo "$output"; return 1; }
}
