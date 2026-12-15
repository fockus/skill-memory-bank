#!/usr/bin/env bats
# Review counts are recomputed from the issue list: self-reported zero counts
# cannot hide a blocker that the issues carry (never looser than either side).

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  PARSE="$REPO_ROOT/scripts/mb-work-review-parse.sh"
  GATE="$REPO_ROOT/scripts/mb-work-severity-gate.sh"
  export PATH="$REPO_ROOT/.venv/bin:${PATH}"
  MB="$BATS_TEST_TMPDIR/.memory-bank"
  mkdir -p "$MB"
  cp "$REPO_ROOT/references/pipeline.default.yaml" "$MB/pipeline.yaml"
  LYING='{"verdict":"CHANGES_REQUESTED","counts":{"blocker":0,"major":0,"minor":0},"issues":[{"severity":"blocker","category":"logic","file":"a.py","line":3,"message":"data loss","evidence":"code: a.py:3 os.remove(path)"}]}'
}

@test "parse: zero self-reported counts with a blocker issue → counts.blocker=1" {
  run bash "$PARSE" <<<"$LYING"
  [ "$status" -eq 0 ]
  [ "$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["counts"]["blocker"])' "$output")" = "1" ]
}

@test "gate: zero counts with a blocker in issues fails the severity gate" {
  run bash "$GATE" --counts "$LYING" --gate '{"blocker":0,"major":99,"minor":99}' --mb "$MB"
  [ "$status" -eq 1 ]
  assert_substring "$output" "blocker=1 > gate=0"
}

@test "parse → gate: a lying review never reaches PASS" {
  parsed="$(bash "$PARSE" <<<"$LYING")"
  run bash "$GATE" --counts "$parsed" --gate '{"blocker":0,"major":99,"minor":99}' --mb "$MB"
  [ "$status" -eq 1 ]
}

@test "parse: self-reported counts are replaced by the issue list" {
  run bash "$PARSE" <<<'{"verdict":"CHANGES_REQUESTED","counts":{"blocker":2,"major":0,"minor":0},"issues":[{"severity":"minor","category":"style","file":"a.py","line":1,"message":"m"}]}'
  [ "$status" -eq 0 ]
  [ "$(python3 -c 'import json,sys; c=json.loads(sys.argv[1])["counts"]; print(c["blocker"], c["minor"])' "$output")" = "0 1" ]
}
