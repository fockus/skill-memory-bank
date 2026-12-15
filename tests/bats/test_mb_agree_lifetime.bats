#!/usr/bin/env bats
# Agreements have a lifetime (AGR-143): standing or scoped to a plan / spec / commit;
# an entry whose work is done leaves the block, `list` and recall and stays in
# `list --all`; `done N` and `supersede N --by M` record a status change (never a
# deletion); `add` names an overlapping standing rule; `review` lists candidates.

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

spec() { # spec <topic> <tasks.md body>
  mkdir -p "$BANK/specs/$1"
  printf -- '---\ntopic: %s\nstatus: ready\n---\n# R\n' "$1" > "$BANK/specs/$1/requirements.md"
  printf '%b' "$2" > "$BANK/specs/$1/tasks.md"
}

@test "add without --standing/--scope proposes the active plan" {
  run bash "$SCRIPT" add "Downloads go to a temp cache" "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "AGR-001"
  assert_substring "$output" "mb-agree.sh scope 001 2026-01-01_feature_rollout.md"
  run bash "$SCRIPT" add "Reviews have no size limit" --standing "$BANK"
  [ "$status" -eq 0 ]
  refute_substring "$output" "Scope it"
}

@test "add --supersedes N is not asked for a scope" {
  bash "$SCRIPT" add "Reviews have a size limit" --standing "$BANK"
  run bash "$SCRIPT" add "Reviews have no size limit" --supersedes 1 "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "AGR-002"
  refute_substring "$output" "Scope it"
}

@test "add without an active plan says the entry is standing" {
  rm "$BANK/plans/2026-01-01_feature_rollout.md"
  run bash "$SCRIPT" add "Reviews have no size limit" "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "AGR-001 recorded as a standing rule"
}

@test "--standing and --scope together are a usage error" {
  run bash "$SCRIPT" add "x" --standing --scope rollout "$BANK"
  [ "$status" -eq 2 ]
  [ ! -f "$BANK/agreements.md" ]
}

@test "scope N <spec-topic>: the entry expires once every spec task is ticked" {
  spec svp-core '<!-- mb-task:1 -->\n## Task 1\n- [x] a\n- [ ] b\n'
  bash "$SCRIPT" add "Zone files keep a 400-line contract" --standing "$BANK"
  run bash "$SCRIPT" scope 1 svp-core "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$(block)" "400-line contract"
  spec svp-core '<!-- mb-task:1 -->\n## Task 1\n- [x] a\n- [x] b\n'
  run bash "$SCRIPT" list "$BANK"
  refute_substring "$output" "AGR-001"
  run bash "$SCRIPT" sync "$BANK"
  assert_substring "$output" "expired AGR-001: svp-core is done"
  refute_substring "$(block)" "400-line contract"
}

@test "a spec whose requirements say done closes its scope; an open spec keeps it" {
  spec open-spec '- [ ] a\n'
  bash "$SCRIPT" add "Open spec rule" --scope open-spec "$BANK"
  spec done-spec '- [ ] a\n'
  sed -i.bak 's/status: ready/status: done/' "$BANK/specs/done-spec/requirements.md"
  bash "$SCRIPT" add "Done spec rule" --scope done-spec "$BANK"
  run bash "$SCRIPT" list "$BANK"
  assert_substring "$output" "Open spec rule"
  refute_substring "$output" "Done spec rule"
}

@test "plan moved to plans/done: absent from block, list and recall; present in list --all" {
  bash "$SCRIPT" add "Standing rule stays" --standing "$BANK"
  bash "$SCRIPT" add "One-off rollout download allowed" --scope rollout "$BANK"
  mv "$BANK/plans/2026-01-01_feature_rollout.md" "$BANK/plans/done/"
  run bash "$SCRIPT" list "$BANK"
  refute_substring "$output" "One-off rollout download"
  assert_substring "$output" "Standing rule stays"
  run bash "$SCRIPT" sync "$BANK"
  refute_substring "$(block)" "One-off rollout download"
  run bash "$SCRIPT" list --all "$BANK"
  assert_substring "$output" "One-off rollout download allowed [scope: rollout] [expired]"
  grep -q '^- AGR-002 .*\[expired\]$' "$BANK/agreements.md"

  line="$(grep -n 'One-off rollout download' "$BANK/agreements.md" | cut -d: -f1)"
  req="$(python3 -c 'import json,sys; print(json.dumps({"mode": "full", "mb": sys.argv[1], "lexical": [{"source": "agreements.md", "line": int(sys.argv[2]), "text": sys.argv[3]}], "semantic": [{"source": "agreements.md", "anchor": "p1", "text": open(sys.argv[1] + "/agreements.md").read()}]}))' "$BANK" "$line" "$(sed -n "${line}p" "$BANK/agreements.md")")"
  run bash -c 'cd "$1/hooks/lib" && printf "%s" "$2" | python3 recall_index.py' _ "$REPO_ROOT" "$req"
  refute_substring "$output" "One-off rollout download"
  assert_substring "$output" "Standing rule stays"
}

@test "a plan in plans/archive also closes the scope" {
  bash "$SCRIPT" add "Archived plan permission" --scope rollout "$BANK"
  mkdir -p "$BANK/plans/archive"
  mv "$BANK/plans/2026-01-01_feature_rollout.md" "$BANK/plans/archive/"
  run bash "$SCRIPT" list "$BANK"
  refute_substring "$output" "Archived plan permission"
}

@test "done N closes a one-off; supersede N --by M links to an existing newer entry" {
  bash "$SCRIPT" add "Skip the gate for one commit" --standing "$BANK"
  bash "$SCRIPT" add "Old wording of the rule" --standing "$BANK"
  bash "$SCRIPT" add "New wording of the rule" --standing "$BANK"
  run bash "$SCRIPT" done 1 "$BANK"
  [ "$status" -eq 0 ]
  run bash "$SCRIPT" supersede 2 --by 3 "$BANK"
  [ "$status" -eq 0 ]
  grep -q '^- AGR-001 .*Skip the gate for one commit \[done\]$' "$BANK/agreements.md"
  grep -q '^- AGR-002 .*Old wording of the rule \[superseded by AGR-003\]$' "$BANK/agreements.md"
  run bash "$SCRIPT" list "$BANK"
  refute_substring "$output" "AGR-001"
  refute_substring "$output" "AGR-002"
  assert_substring "$output" "AGR-003"
  refute_substring "$(block)" "Skip the gate"
}

@test "supersede refuses a missing, inactive or same target; nothing written" {
  bash "$SCRIPT" add "Only rule" --standing "$BANK"
  before="$(cat "$BANK/agreements.md")"
  run bash "$SCRIPT" supersede 1 --by 1 "$BANK"
  [ "$status" -eq 1 ]
  run bash "$SCRIPT" supersede 1 --by 9 "$BANK"
  [ "$status" -eq 1 ]
  run bash "$SCRIPT" supersede 1 "$BANK"
  [ "$status" -eq 2 ]
  [ "$(cat "$BANK/agreements.md")" = "$before" ]
}

@test "add of an overlapping statement names the active rule; it never supersedes by itself" {
  bash "$SCRIPT" add "The 400-line file size contract applies only to svp-sdd-core zone files" --standing "$BANK"
  run bash "$SCRIPT" add "The 400-line file size contract applies to the svp-sdd-core zone files checked by tests" --standing "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "close to AGR-001"
  assert_substring "$output" "mb-agree.sh supersede 001 --by 002"
  run bash "$SCRIPT" list "$BANK"
  assert_substring "$output" "AGR-001"
  run bash "$SCRIPT" add "Docs site is built with MkDocs Material" --standing "$BANK"
  refute_substring "$output" "close to"
}

@test "review lists finished scopes, uncited old standing rules and overlapping pairs" {
  cat > "$BANK/agreements.md" <<'REG'
# Agreements

## Active

- AGR-001 (2020-01-01, user-confirmed): Nobody mentions this ancient convention
- AGR-002 (2020-01-01, user-confirmed): A note cites that early decision
- AGR-003 (2026-12-01, user-confirmed): One-off rollout permission [scope: rollout]
- AGR-004 (2026-12-01, user-confirmed): The release pipeline signs every artifact with cosign
- AGR-005 (2026-12-01, user-confirmed): The release pipeline signs every artifact with cosign keys

## Deferred

## Open Questions

## Archive
REG
  mkdir -p "$BANK/notes"
  printf 'See AGR-002.\n' > "$BANK/notes/n.md"
  mv "$BANK/plans/2026-01-01_feature_rollout.md" "$BANK/plans/done/"
  run bash "$SCRIPT" review "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "review: 3 candidate(s)"
  assert_substring "$output" "AGR-001: standing for"
  refute_substring "$output" "AGR-002:"
  assert_substring "$output" "AGR-003: its scope rollout is done"
  assert_substring "$output" "AGR-004 ~ AGR-005"
  run bash "$SCRIPT" review --brief "$BANK"
  [ "$output" = "[mb-agree] 3 agreement(s) to review — /mb agree review" ]
  # read-only
  grep -q '^- AGR-003 .*\[scope: rollout\]$' "$BANK/agreements.md"
}

@test "review --brief prints nothing when there are no candidates" {
  bash "$SCRIPT" add "A fresh standing rule" --standing "$BANK"
  run bash "$SCRIPT" review --brief "$BANK"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  run bash "$SCRIPT" review "$BANK"
  assert_substring "$output" "review: 0 candidate(s)"
}
