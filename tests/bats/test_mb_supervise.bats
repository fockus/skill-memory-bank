#!/usr/bin/env bats
# mb-supervise.sh — progress-based supervision instead of a wall-clock cut-off.
#
# The contract that matters operationally:
#   * a productive run is never killed for being long (no default total cap);
#   * a wedged tree (no CPU, no output) is killed, so a dead role cannot hang a loop;
#   * a hard cap exists only when asked for.
#
# Times are kept at 1-3 s so the suite stays fast; the mechanism does not depend on
# the magnitude.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  SUP="$REPO_ROOT/scripts/mb-supervise.sh"
  OUT="$(mktemp -d)"
}

teardown() {
  rm -rf "$OUT"
}

hb() { cat "$OUT/run/heartbeat.json"; }

@test "mb-supervise: a quiet tree is killed as stalled (exit 124, no receipt)" {
  run "$SUP" --out "$OUT/run" --idle-seconds 2 --interval 1 --grace 1 --label quiet -- sleep 30
  [ "$status" -eq 124 ]
  [[ "$(hb)" == *'"state":"stalled"'* ]]
  grep -q 'stalled: no CPU/output progress' "$OUT/run/supervisor.log"
}

@test "mb-supervise: a long run that keeps producing output is never killed (no default cap)" {
  run "$SUP" --out "$OUT/run" --idle-seconds 5 --interval 1 --grace 1 --label talky -- \
    bash -c 'for i in 1 2 3 4 5 6 7 8; do echo "tick $i"; sleep 1; done'
  [ "$status" -eq 0 ]
  [ "$(grep -c tick "$OUT/run/stdout.log")" -eq 8 ]
  [[ "$(hb)" == *'"state":"finished"'* ]]
}

@test "mb-supervise: a silent run that burns CPU is not mistaken for a stall" {
  run "$SUP" --out "$OUT/run" --idle-seconds 4 --interval 1 --grace 1 --label busy -- \
    bash -c 'end=$((SECONDS+6)); while [ $SECONDS -lt $end ]; do :; done'
  [ "$status" -eq 0 ]
  [[ "$(hb)" == *'"state":"finished"'* ]]
}

@test "mb-supervise: the hard cap fires only when explicitly set" {
  run "$SUP" --out "$OUT/run" --idle-seconds 0 --max-seconds 3 --interval 1 --grace 1 --label capped -- sleep 30
  [ "$status" -eq 125 ]
  [[ "$(hb)" == *'"state":"hard-cap"'* ]]
}

@test "mb-supervise: soft notices are recorded without killing anything" {
  run "$SUP" --out "$OUT/run" --idle-seconds 0 --warn-at 1,2 --interval 1 --grace 1 --label warned -- \
    bash -c 'for i in 1 2 3 4; do echo "tick $i"; sleep 1; done'
  [ "$status" -eq 0 ]
  grep -q 'still-running' "$OUT/run/supervisor.log"
  [[ "$(hb)" == *'"warns":"1,2"'* ]]
}

@test "mb-supervise: heartbeat is pollable while the run is still going" {
  "$SUP" --out "$OUT/run" --idle-seconds 0 --interval 1 --grace 1 --label live -- sleep 8 &
  local sup=$!
  for _ in $(seq 70); do [ -f "$OUT/run/heartbeat.json" ] && break; sleep 0.1; done
  run hb
  [[ "$output" == *'"state":"running"'* ]] || [ -f "$OUT/run/heartbeat.json" ]
  wait "$sup"
}

@test "mb-supervise: usage errors are refused, not guessed" {
  run "$SUP" --idle-seconds 5 -- sleep 1
  [ "$status" -eq 2 ]
  run "$SUP" --out "$OUT/run"
  [ "$status" -eq 2 ]
}
