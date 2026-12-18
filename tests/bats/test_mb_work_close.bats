#!/usr/bin/env bats
# mb-work-state.sh close <item> — one call replaces protected-check + done + flip
# + graph catch-up, with the run id and source taken from the run state.

bats_require_minimum_version 1.5.0

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  WS="$REPO_ROOT/scripts/mb-work-state.sh"
  command -v jq >/dev/null || skip "jq required"
  TMP="$(mktemp -d)"
  # The state holds the commit it started from: equal projects need equal commit ids.
  export GIT_AUTHOR_DATE="2026-01-01T00:00:00Z" GIT_COMMITTER_DATE="2026-01-01T00:00:00Z"
}

teardown() {
  [ -n "${TMP:-}" ] && [ -d "$TMP" ] && rm -rf "$TMP"
}

# make_project <dir> — a git repo with an in-repo bank and a two-stage plan.
make_project() {
  local dir="$1"
  mkdir -p "$dir/.memory-bank/plans" "$dir/src"
  cat >"$dir/.memory-bank/plans/2026-01-01_fix_demo.md" <<'PLAN'
---
type: fix
topic: demo
---
# Plan: fix — demo

<!-- mb-stage:1 -->
### Stage 1: first

**DoD:**
- [ ] first done

<!-- mb-stage:2 -->
### Stage 2: second

**DoD:**
- [ ] second done
PLAN
  printf 'a\n' >"$dir/src/a.txt"
  git -C "$dir" init -q
  git -C "$dir" -c user.email=t@t -c user.name=t add -A
  git -C "$dir" -c user.email=t@t -c user.name=t commit -qm base
  printf 'b\n' >>"$dir/src/a.txt"
}

init_run() {  # init_run <dir> → prints run id
  (cd "$1" && bash "$WS" init plan 1 --source-path "$1/.memory-bank/plans/2026-01-01_fix_demo.md" \
    --source-topic fix_demo --mb "$1/.memory-bank")
}

state_shape() {  # the state minus timestamps and the run id
  (cd "$1" && bash "$WS" status --mb "$1/.memory-bank") |
    jq -S 'del(.updated, .run_id, .session, .source_path)'
}

@test "close: same state and checkboxes as the four separate calls, no Eval notice" {
  make_project "$TMP/four"
  make_project "$TMP/one"
  local rid1 rid2
  rid1="$(init_run "$TMP/four")"
  rid2="$(init_run "$TMP/one")"

  (cd "$TMP/four" &&
    bash "$REPO_ROOT/scripts/mb-work-protected-check.sh" src/a.txt --mb "$TMP/four/.memory-bank" &&
    bash "$WS" done --run-id "$rid1" --mb "$TMP/four/.memory-bank" >/dev/null &&
    bash "$REPO_ROOT/scripts/mb-work-checkbox.sh" flip \
      "$TMP/four/.memory-bank/plans/2026-01-01_fix_demo.md" 1 --run-id "$rid1" --mb "$TMP/four/.memory-bank")

  cd "$TMP/one"
  run bash "$WS" close 1 --mb "$TMP/one/.memory-bank"
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [[ "$output" != *"eval UNVERIFIED"* ]] || { echo "Eval notice printed: $output"; false; }
  [[ "$output" == *"item 1 closed (run $rid2)"* ]]

  diff "$TMP/four/.memory-bank/plans/2026-01-01_fix_demo.md" \
    "$TMP/one/.memory-bank/plans/2026-01-01_fix_demo.md"
  grep -q -- '- \[x\] first done' "$TMP/one/.memory-bank/plans/2026-01-01_fix_demo.md"
  grep -q -- '- \[ \] second done' "$TMP/one/.memory-bank/plans/2026-01-01_fix_demo.md"
  [ "$(state_shape "$TMP/four")" = "$(state_shape "$TMP/one")" ]
}

@test "close: a touched protected path keeps the item open" {
  make_project "$TMP/p"
  init_run "$TMP/p" >/dev/null
  printf 'X=1\n' >"$TMP/p/.env"
  cd "$TMP/p"
  run bash "$WS" close 1 --mb "$TMP/p/.memory-bank"
  [ "$status" -eq 1 ]
  [[ "$output" == *"protected path touched"* ]]
  grep -q -- '- \[ \] first done' "$TMP/p/.memory-bank/plans/2026-01-01_fix_demo.md"
  [ "$(bash "$WS" status --mb "$TMP/p/.memory-bank" | jq -r .phase)" = "in-progress" ]
}

@test "close: an item with no open run is a usage error" {
  make_project "$TMP/n"
  init_run "$TMP/n" >/dev/null
  cd "$TMP/n"
  run bash "$WS" close 2 --mb "$TMP/n/.memory-bank"
  [ "$status" -eq 2 ]
  [[ "$output" == *"no single open run for item 2"* ]]
}

@test "close: a project path with a space closes the item and flips its checkbox" {
  make_project "$TMP/my project"
  local rid
  rid="$(init_run "$TMP/my project")"

  cd "$TMP/my project"
  run bash "$WS" close 1 --mb "$TMP/my project/.memory-bank"
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [[ "$output" == *"item 1 closed (run $rid)"* ]]
  grep -q -- '- \[x\] first done' "$TMP/my project/.memory-bank/plans/2026-01-01_fix_demo.md"
}
