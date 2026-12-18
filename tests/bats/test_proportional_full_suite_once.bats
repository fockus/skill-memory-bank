#!/usr/bin/env bats
# Tests run once (AGR-134; replaces the testing half of AGR-071) — scenario on a 3-stage plan.
#
# Replays the scriptable part of the verification path (no LLM):
#   1. mb-work-plan.sh --verify <cadence> emits per item `verify` / `final_verify`.
#   2. Per item the orchestrator (re)arms run-state with mb-work-state.sh init and passes
#      `baseline_ref` from `status` as `Baseline ref:` (commands/work.md steps 4, 5, 5c).
#   3. The implementer records the affected tests (agents/mb-engineering-core.md § 7):
#        mb-evidence.py test --changed-since <Baseline ref>
#   4. The verifier (agents/plan-verifier.md Step 3.5) runs
#        Final item: no  -> mb-test-run.sh --files <Item files>  (I-246)
#        Final item: yes -> mb-evidence.py test --changed-since <Baseline ref> (record reused)
#   5. /mb done -> mb-done-gates.sh; /mb verify -> Step 3.5 on the whole plan.
#   6. Publication: mb-evidence.py test --full (rules/phases/publish.md), then the push; the
#      git pre-push hook (adapters/git-hooks-fallback.sh) and the Claude Code PreToolUse hook
#      (hooks/mb-publish-gate.sh) refuse it without a full-suite record of the pushed commit.
# A PATH shim around `bats` logs every runner invocation. The fixture has a fourth, untouched
# module (delta), so only a full-suite run ever executes tests/test_delta.bats.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  command -v jq >/dev/null || skip "jq required"
  command -v git >/dev/null || skip "git required"
  REAL_BATS="$(command -v bats)" || skip "bats required"
  # Temp HOME; keep PyYAML from the real user site-packages importable.
  PYTHONUSERBASE="$(python3 -m site --user-base || true)"
  export PYTHONUSERBASE
  TMPROOT="$(mktemp -d)"
  export HOME="$TMPROOT/home"
  mkdir -p "$HOME"
  REPO="$TMPROOT/repo"
  BANK="$TMPROOT/bank"
  RUNNER_LOG="$TMPROOT/runner.log"
  VERIFY_LOG="$TMPROOT/verify.log"
  EVIDENCE="$REPO_ROOT/scripts/mb-evidence.py"
  : >"$RUNNER_LOG"
  : >"$VERIFY_LOG"

  # bats shim: one line per invocation with its file arguments.
  mkdir -p "$TMPROOT/bin"
  cat >"$TMPROOT/bin/bats" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"$RUNNER_LOG"
exec "$REAL_BATS" "\$@"
EOF
  chmod +x "$TMPROOT/bin/bats"
  export PATH="$TMPROOT/bin:$PATH"

  make_fixture
}

teardown() {
  if [ -n "${TMPROOT:-}" ] && [ -d "$TMPROOT" ]; then rm -rf "$TMPROOT"; fi
}

# Fixture repo: scripts/<m>.sh -> tests/test_<m>.bats for alpha, beta, gamma and four untouched
# modules (delta…eta), so the plan's three changed modules stay under half the suite (AGR-145).
# Fixture bank (outside the repo, so run-state never shows up in the diff):
# a 3-stage plan over alpha, beta, gamma; each stage's **Files:** is one module + its test.
make_fixture() {
  local m n=0
  mkdir -p "$REPO/scripts" "$REPO/tests" "$BANK/plans"
  printf -- '---\ntype: fix\n---\n\n# Three module plan\n\n' >"$BANK/plans/three.md"
  for m in alpha beta gamma delta epsilon zeta eta; do
    printf '#!/usr/bin/env bash\necho %s\n' "$m" >"$REPO/scripts/$m.sh"
    printf '@test "%s base" { true; }\n' "$m" >"$REPO/tests/test_$m.bats"
    case "$m" in delta | epsilon | zeta | eta) continue ;; esac
    n=$((n + 1))
    # shellcheck disable=SC2016  # literal markdown backticks
    printf '<!-- mb-stage:%d -->\n### Stage %d: %s\n\n**Files:** `scripts/%s.sh`, `tests/test_%s.bats`\n\n**DoD:**\n- [ ] %s done\n\n' \
      "$n" "$n" "$m" "$m" "$m" "$m" >>"$BANK/plans/three.md"
  done
  git -C "$REPO" init -q
  commit_all base
}

commit_all() {
  git -C "$REPO" -c user.email=t@t -c user.name=t add -A
  git -C "$REPO" -c user.email=t@t -c user.name=t commit -qm "$1"
}

# A bare remote, as a project that publishes by push has.
add_remote() {
  git init -q --bare "$TMPROOT/remote.git"
  git -C "$REPO" remote add origin "$TMPROOT/remote.git"
}

# implement_item <module> — the implementer's edit for one stage (uncommitted:
# /mb work does not commit between items).
implement_item() {
  printf 'echo %s-changed\n' "$1" >>"$REPO/scripts/$1.sh"
  printf '@test "%s new" { true; }\n' "$1" >>"$REPO/tests/test_$1.bats"
}

runner_calls() { grep -c . "$RUNNER_LOG" || true; }
# The full suite = the one runner invocation that includes the untouched module's test.
full_runner_calls() { grep -c 'tests/test_delta.bats' "$RUNNER_LOG" || true; }

# run_plan <cadence> [mb-work-plan.sh args...] — drive the orchestrator, implementer and
# verifier path for every item. Keeps the plan JSON Lines in PLAN_JSONL and appends one line
# per verifier test step to VERIFY_LOG:
#   <item_no> <targeted|none|full> <selected files...> | <reason> | starts=<runner calls>
run_plan() {
  local cadence="$1" lines line item verify final module json run_id item_files before
  shift
  lines="$(bash "$REPO_ROOT/scripts/mb-work-plan.sh" --target "$BANK/plans/three.md" \
    --mb "$BANK" --verify "$cadence" "$@")"
  [ "$(printf '%s\n' "$lines" | grep -c .)" -eq 3 ]
  PLAN_JSONL="$TMPROOT/plan.jsonl"
  printf '%s\n' "$lines" >"$PLAN_JSONL"
  cd "$REPO" || return 1
  while IFS= read -r line; do
    item="$(jq -r '.item_no' <<<"$line")"
    verify="$(jq -r '.verify' <<<"$line")"
    final="$(jq -r '.final_verify' <<<"$line")"
    module="$(jq -r '.heading' <<<"$line" | sed 's/.*: //')"
    bash "$REPO_ROOT/scripts/mb-work-state.sh" init plan "$item" \
      --source-path "$(jq -r '.source_path' <<<"$line")" \
      --source-topic "$(jq -r '.source_topic' <<<"$line")" --mb "$BANK" >/dev/null
    BASELINE="$(bash "$REPO_ROOT/scripts/mb-work-state.sh" status --mb "$BANK" | jq -r '.baseline_ref')"
    run_id="$(bash "$REPO_ROOT/scripts/mb-work-state.sh" status --mb "$BANK" | jq -r '.run_id')"
    [ -n "$BASELINE" ] && [ "$BASELINE" != "null" ]
    implement_item "$module"
    # The implementer: the affected tests, recorded for this tree.
    python3 "$EVIDENCE" test --changed-since "$BASELINE" >/dev/null 2>&1
    [ "$verify" = "true" ] || continue
    before="$(runner_calls)"
    if [ "$final" = "true" ]; then
      json="$(python3 "$EVIDENCE" test --changed-since "$BASELINE" 2>/dev/null | grep '^{' | tail -1)"
    else
      # commands/work.md 5c: Item files = the stage's Files: ∩ changed since baseline.
      item_files="$(bash "$REPO_ROOT/scripts/mb-work-diff.sh" --run-id "$run_id" --name-only --mb "$BANK" |
        grep -xE "scripts/$module\.sh|tests/test_$module\.bats" | paste -sd, -)"
      json="$(bash "$REPO_ROOT/scripts/mb-test-run.sh" --files "$item_files" --out json)"
    fi
    jq -e '.tests_pass == true' <<<"$json" >/dev/null
    jq -r --arg i "$item" --arg s "$(($(runner_calls) - before))" \
      '"\($i) \(.selection // "full") \((.selected // []) | join(" ")) | \(.reason // "") | starts=\($s)"' \
      <<<"$json" >>"$VERIFY_LOG"
  done <<<"$lines"
  cd "$BATS_TEST_DIRNAME" || return 1
}

count() { grep -c -- "$1" "$2" || true; }

# gate_hook <command> — the Claude Code PreToolUse Bash hook on a payload for <command>.
gate_hook() {
  printf '{"hook_event_name":"PreToolUse","tool_name":"Bash","cwd":"%s","tool_input":{"command":"%s"}}' \
    "$REPO" "$1" | MB_PATH="$BANK" bash "$REPO_ROOT/hooks/mb-publish-gate.sh"
}

@test "tests-once: cadence plan -> /mb work starts the full suite 0 times; the plan-end verifier reuses the record" {
  run_plan plan
  [ "$(full_runner_calls)" -eq 0 ]
  # One verifier pass, on the last item; it started no test command.
  [ "$(grep -c . "$VERIFY_LOG")" -eq 1 ]
  assert_substring "$(cat "$VERIFY_LOG")" "3 targeted tests/test_alpha.bats tests/test_beta.bats tests/test_gamma.bats |"
  assert_substring "$(cat "$VERIFY_LOG")" "starts=0"
  # The three implementer runs are the only runner starts.
  [ "$(runner_calls)" -eq 3 ]
}

@test "tests-once: cadence stage -> per-item targeted verifier runs, the final pass reuses the record" {
  run_plan stage
  [ "$(count ' targeted ' "$VERIFY_LOG")" -eq 3 ]
  [ "$(full_runner_calls)" -eq 0 ]
  [ "$(runner_calls)" -eq 5 ]
  # Each per-item run sees only its own item's tests (I-246): the baseline does not move
  # between uncommitted items, so the item's Files: ∩ changed scopes it.
  assert_substring "$(sed -n 1p "$VERIFY_LOG")" "1 targeted tests/test_alpha.bats |"
  assert_substring "$(sed -n 2p "$VERIFY_LOG")" "2 targeted tests/test_beta.bats |"
  refute_substring "$(sed -n 2p "$VERIFY_LOG")" "test_alpha"
  refute_substring "$(sed -n 2p "$VERIFY_LOG")" "test_gamma"
  assert_substring "$(sed -n 3p "$VERIFY_LOG")" "starts=0"
}

@test "tests-once: the verifier after an edit reruns the affected tests only" {
  run_plan plan
  printf 'echo edited\n' >>"$REPO/scripts/alpha.sh"
  cd "$REPO"
  run python3 "$EVIDENCE" test --changed-since "$BASELINE"
  [ "$status" -eq 0 ]
  refute_substring "$output" "reused"
  [ "$(runner_calls)" -eq 4 ]
  [ "$(full_runner_calls)" -eq 0 ]
  assert_substring "$(tail -1 "$RUNNER_LOG")" "tests/test_alpha.bats"
}

@test "tests-once: changed root conftest.py does not turn a targeted request into a full run" {
  local base
  base="$(git -C "$REPO" rev-parse HEAD)"
  implement_item alpha
  printf '' >"$REPO/conftest.py"
  run bash "$REPO_ROOT/scripts/mb-test-run.sh" --dir "$REPO" --changed-since "$base" --out json
  [ "$status" -eq 0 ]
  jq -e '.selection == "targeted" and .selected == ["tests/test_alpha.bats"] and .tests_pass == true' <<<"$output" >/dev/null
  assert_substring "$(jq -r '.reason' <<<"$output")" "conftest.py"
  [ "$(full_runner_calls)" -eq 0 ]
}

@test "tests-once: with a remote the full suite starts 0 times in work, verify and done, once at the first push, 0 at the second" {
  add_remote
  bash "$REPO_ROOT/adapters/git-hooks-fallback.sh" install "$REPO" >/dev/null
  run_plan plan
  cd "$REPO"
  # /mb done (commands/done.md §0): the tests gate checks the recorded affected tests.
  MB_RULES_CHECK_CMD=true run bash "$REPO_ROOT/scripts/mb-done-gates.sh" --mb "$BANK" --dir "$REPO" --out json
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  assert_substring "$output" '"gate":"tests","pass":true'
  # /mb verify (commands/done.md §0b): plan-verifier Step 3.5 on the whole plan.
  run python3 "$EVIDENCE" test --changed-since "$BASELINE"
  [ "$status" -eq 0 ]
  assert_substring "$output" "reused passing record"
  [ "$(full_runner_calls)" -eq 0 ]
  [ "$(runner_calls)" -eq 3 ]

  # A plain commit is not a publication: it needs no full-suite record.
  run gate_hook "git commit -m done"
  [ "$status" -eq 0 ]
  run gate_hook "git commit -m 'run the suite, then git push'"
  [ "$status" -eq 0 ]
  commit_all done
  # Without the record both gates refuse the push.
  run gate_hook "git push origin HEAD"
  [ "$status" -eq 2 ]
  assert_substring "$output" "Ask the user which mode it uses"
  run gate_hook "gh pr create --fill"
  [ "$status" -eq 2 ]
  MB_PATH="$BANK" run git -C "$REPO" push -q origin HEAD:main
  [ "$status" -ne 0 ]
  assert_substring "$output" "push refused"
  [ "$(full_runner_calls)" -eq 0 ]

  # First push: the publish rules run the full suite once on the committed tree.
  run python3 "$EVIDENCE" test --full
  [ "$status" -eq 0 ]
  [ "$(full_runner_calls)" -eq 1 ]
  run gate_hook "git push origin HEAD"
  [ "$status" -eq 0 ]
  MB_PATH="$BANK" run git -C "$REPO" push -q origin HEAD:main
  [ "$status" -eq 0 ] || { echo "$output"; false; }

  # Second push on the unchanged tree: the record is reused, nothing starts.
  run python3 "$EVIDENCE" test --full
  [ "$status" -eq 0 ]
  assert_substring "$output" "reused passing record"
  MB_PATH="$BANK" run git -C "$REPO" push -q origin HEAD:second
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [ "$(full_runner_calls)" -eq 1 ]
}

@test "tests-once: without a remote /mb done starts the full suite once, reuses it, and tests an edited tree again" {
  run_plan plan
  cd "$REPO"
  MB_RULES_CHECK_CMD=true run bash "$REPO_ROOT/scripts/mb-done-gates.sh" --mb "$BANK" --dir "$REPO" --out json
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  assert_substring "$output" '"gate":"tests","pass":true'
  [ "$(full_runner_calls)" -eq 1 ]
  MB_RULES_CHECK_CMD=true run bash "$REPO_ROOT/scripts/mb-done-gates.sh" --mb "$BANK" --dir "$REPO" --out json
  [ "$status" -eq 0 ]
  [ "$(full_runner_calls)" -eq 1 ]
  printf 'echo edited\n' >>"$REPO/scripts/alpha.sh"
  MB_RULES_CHECK_CMD=true run bash "$REPO_ROOT/scripts/mb-done-gates.sh" --mb "$BANK" --dir "$REPO" --out json
  [ "$status" -eq 0 ]
  [ "$(full_runner_calls)" -eq 2 ]
}

@test "publish gate: a project without a Memory Bank is never gated; a remote-branch delete is not a publication" {
  run bash -c "printf '{\"cwd\":\"%s\",\"tool_input\":{\"command\":\"git push origin HEAD\"}}' '$REPO' | env -u MB_PATH bash '$REPO_ROOT/hooks/mb-publish-gate.sh'"
  [ "$status" -eq 0 ]
  run gate_hook "git push origin --delete old"
  [ "$status" -eq 0 ]
  run gate_hook "git -C $REPO push origin HEAD"
  [ "$status" -eq 2 ]
  run gate_hook "cd / && git -C \\\"$REPO\\\" push origin HEAD"
  [ "$status" -eq 2 ]
}

# set_mode <mode> — the project's saved choice, through the one setter (AGR-142).
set_mode() { MB_PATH="$BANK" bash "$REPO_ROOT/scripts/mb-config.sh" set publish_gate "$1"; }

# set_ci on|off — a workflow file in the repository root, committed.
set_ci() {
  if [ "$1" = on ]; then
    mkdir -p "$REPO/.github/workflows"
    printf 'on: push\n' >"$REPO/.github/workflows/ci.yml"
  else
    rm -rf "$REPO/.github"
  fi
  git -C "$REPO" -c user.email=t@t -c user.name=t add -A
  git -C "$REPO" -c user.email=t@t -c user.name=t commit -qm "ci-$1" --allow-empty
}

@test "publish gate (AGR-142): every mode with and without CI, without a record and silent with one" {
  local mode ci expect
  for ci in off on; do
    set_ci "$ci"
    for mode in block warn block-without-ci; do
      set_mode "$mode"
      expect=2
      if [ "$mode" = warn ] || { [ "$mode" = block-without-ci ] && [ "$ci" = on ]; }; then expect=0; fi
      run gate_hook "git push origin HEAD"
      [ "$status" -eq "$expect" ] || { echo "$mode/$ci: $status $output"; false; }
      if [ "$expect" -eq 0 ]; then
        [ "$(jq -r '.hookSpecificOutput.additionalContext' <<<"$output" | grep -c .)" -eq 1 ]
        assert_substring "$output" "publishing anyway (publish_gate=$mode)"
      else
        assert_substring "$output" "publication refused"
      fi
    done
    # A passing full-suite record of the tree: silent in every mode.
    (cd "$REPO" && python3 "$EVIDENCE" test --full >/dev/null 2>&1)
    for mode in block warn block-without-ci; do
      set_mode "$mode"
      run gate_hook "gh pr create --fill"
      [ "$status" -eq 0 ] && [ -z "$output" ]
    done
  done
}

@test "publish gate (AGR-142): no saved choice refuses the first push once with the question; a saved one is not asked again" {
  run gate_hook "git push origin HEAD"
  [ "$status" -eq 2 ]
  assert_substring "$output" "Ask the user which mode it uses"
  assert_substring "$output" "block (the default)"
  assert_substring "$output" "set publish_gate <block|warn|block-without-ci>"
  run bash -c "MB_PATH='$BANK' bash '$REPO_ROOT/scripts/mb-config.sh' set publish_gate sometimes"
  [ "$status" -eq 2 ]
  set_mode warn
  grep -qx 'publish_gate=warn' "$BANK/.mb-config"
  run gate_hook "git push origin HEAD"
  [ "$status" -eq 0 ]
  refute_substring "$output" "Ask the user"
  run bash -c "MB_PATH='$BANK' bash '$REPO_ROOT/scripts/mb-config.sh' get publish_gate"
  [ "$output" = warn ]
}

@test "publish gate (AGR-142): an invalid saved value falls back to block with a warning" {
  printf 'publish_gate=sometimes\n' >"$BANK/.mb-config"
  run gate_hook "git push origin HEAD"
  [ "$status" -eq 2 ]
  assert_substring "$output" "invalid publish_gate='sometimes'"
  assert_substring "$output" "using block"
  refute_substring "$output" "Ask the user"
}

@test "publish gate: a push is seen through a git path and git options; other git commands are not" {
  set_ci off
  set_mode block
  local cmd
  for cmd in "/usr/bin/git push origin HEAD" "git -c core.pager=cat push" "git --no-pager push origin HEAD" "command git push"; do
    run gate_hook "$cmd"
    [ "$status" -eq 2 ] || { echo "not gated: $cmd ($status)"; false; }
  done
  for cmd in "git stash push" "git -c core.pager=cat stash push" "git log --grep push" "digit push"; do
    run gate_hook "$cmd"
    [ "$status" -eq 0 ] || { echo "gated: $cmd ($status $output)"; false; }
  done
}

@test "commit gate (AGR-160): off is silent, observe warns once, block refuses; a test record silences all" {
  printf '# changed\n' >>"$REPO/scripts/alpha.sh"
  run gate_hook "git commit -m x"   # no saved choice = observe
  [ "$status" -eq 0 ]
  [ "$(jq -r '.hookSpecificOutput.additionalContext' <<<"$output" | grep -c .)" -eq 1 ]
  assert_substring "$output" "commit_gate=observe"
  MB_PATH="$BANK" bash "$REPO_ROOT/scripts/mb-config.sh" set commit_gate off
  run gate_hook "git add -u && git commit -m x"
  [ "$status" -eq 0 ] && [ -z "$output" ]
  MB_PATH="$BANK" bash "$REPO_ROOT/scripts/mb-config.sh" set commit_gate block
  run gate_hook "git -c core.pager=cat commit -am x"
  [ "$status" -eq 2 ]
  assert_substring "$output" "commit refused"
  run gate_hook "git log --grep commit"
  [ "$status" -eq 0 ] && [ -z "$output" ]
  (cd "$REPO" && python3 "$EVIDENCE" test --changed-since HEAD >/dev/null 2>&1)
  run gate_hook "git commit -am x"
  [ "$status" -eq 0 ] && [ -z "$output" ]
}

@test "commit gate (AGR-160): documentation alone, a project without a bank and a broken check never block" {
  MB_PATH="$BANK" bash "$REPO_ROOT/scripts/mb-config.sh" set commit_gate block
  printf 'text\n' >"$REPO/NOTES.md"
  run gate_hook "git commit -am docs"
  [ "$status" -eq 0 ] && [ -z "$output" ]
  printf '# changed\n' >>"$REPO/scripts/alpha.sh"
  run bash -c "printf '{\"cwd\":\"$REPO\",\"tool_input\":{\"command\":\"git commit -am x\"}}' | env -u MB_PATH bash '$REPO_ROOT/hooks/mb-publish-gate.sh'"
  [ "$status" -eq 0 ] && [ -z "$output" ]
  mkdir -p "$TMPROOT/broken/hooks" "$TMPROOT/broken/scripts"
  cp "$REPO_ROOT"/hooks/mb-publish-gate.sh "$REPO_ROOT"/hooks/_skill_root.sh "$TMPROOT/broken/hooks/"
  cp "$REPO_ROOT"/scripts/_lib.sh "$TMPROOT/broken/scripts/"
  printf 'raise SystemExit(9)\n' >"$TMPROOT/broken/scripts/mb-evidence.py"
  run bash -c "printf '{\"cwd\":\"$REPO\",\"tool_input\":{\"command\":\"git commit -am x\"}}' | MB_PATH='$BANK' bash '$TMPROOT/broken/hooks/mb-publish-gate.sh'"
  [ "$status" -eq 0 ]
}

gate_json() {  # gate_hook for a command with line breaks
  jq -n --arg d "$REPO" --arg c "$1" '{cwd: $d, tool_input: {command: $c}}' |
    MB_PATH="$BANK" bash "$REPO_ROOT/hooks/mb-publish-gate.sh"
}

@test "commit gate (AGR-160): text in a here-document or a multi-line message is no command, the body of bash is; requirements.txt is gated" {
  MB_PATH="$BANK" bash "$REPO_ROOT/scripts/mb-config.sh" set commit_gate block
  printf 'x==1\n' >"$REPO/requirements.txt"
  run gate_json $'cat > notes.md <<EOF\nthen git commit -m x\nEOF'
  [ "$status" -eq 0 ] && [ -z "$output" ]
  run gate_json $'echo "first line\ngit commit -m x\nlast"'
  [ "$status" -eq 0 ] && [ -z "$output" ]
  run gate_json $'cat > f.txt <<EOF && git commit -m x\ntext\nEOF'
  [ "$status" -eq 2 ]
  run gate_json $'bash <<EOF\ngit commit -m x\nEOF'
  [ "$status" -eq 2 ]
  run gate_json $'git commit -m "$(cat <<\'EOF\'\nit\'s about git push\nEOF\n)"'
  [ "$status" -eq 2 ]
  assert_substring "$output" "commit refused"
  refute_substring "$output" "publication"
}

@test "publish gate (AGR-142): pre-push with no saved choice blocks and prints the setter" {
  add_remote
  bash "$REPO_ROOT/adapters/git-hooks-fallback.sh" install "$REPO" >/dev/null
  set_ci on
  MB_PATH="$BANK" run git -C "$REPO" push -q origin HEAD:main
  [ "$status" -ne 0 ]
  assert_substring "$output" "applying the default block"
  assert_substring "$output" "mb-config.sh set publish_gate"
  refute_substring "$output" "Ask the user"
  set_mode block-without-ci
  MB_PATH="$BANK" run git -C "$REPO" push -q origin HEAD:main
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [ "$(grep -c 'publishing anyway' <<<"$output")" -eq 1 ]
}

@test "tests-once: work.md 5c and plan-verifier Step 3.5 hand a non-final item its Files ∩ changed (I-246)" {
  assert_substring "$(cat "$REPO_ROOT/commands/work.md")" 'Item files: <'
  assert_substring "$(cat "$REPO_ROOT/agents/plan-verifier.md")" 'mb-test-run.sh" --files <Item files>'
}

# pipeline-presets-cost-tiers Stage 5 — each complexity preset at cost tier
# `optimal` on claude-code, clean path (no fix cycles). Resolution follows
# commands/work.md steps 1-3: mb-workflow.sh -> verify_cadence ->
# mb-work-plan.sh --verify=<cadence> --cost --host. Dispatches are counted the
# way 5a-5e issue them: 1 implementer per item; 1 plan-verifier per
# `verify: true` item; review = 1 reviewer (single) or every
# review_ensemble.reviewers entry + lead_role (ensemble); judge = 1.
review_dispatches() {
  "${MB_PYTHON:-python3}" - "$(bash "$REPO_ROOT/scripts/mb-pipeline.sh" path "$BANK")" "$1" <<'PY'
import sys
import yaml

cfg = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
wf = cfg["workflows"][sys.argv[2]]
print(len(cfg["review_ensemble"]["reviewers"]) + 1 if wf.get("review_profile") == "ensemble" else 1)
PY
}

# assert_preset <preset> <cadence> <dispatches/item> <verifier runs>
# Every preset: the full suite starts 0 times in /mb work (AGR-134); the runner starts only for
# the 3 implementer runs, the plan-end verifier reuses their record.
assert_preset() {
  local preset="$1" cadence="$2" per_item="$3" verifies="$4"
  local wf steps items per=1 measured row
  wf="$(bash "$REPO_ROOT/scripts/mb-workflow.sh" --workflow "$preset" --host claude-code --mb "$BANK" --json)"
  [ "$(jq -r .verify_cadence <<<"$wf")" = "$cadence" ]
  steps=" $(jq -r '.steps | join(" ")' <<<"$wf") "
  run_plan "$cadence" --workflow "$preset" --cost optimal --host claude-code

  if [[ "$steps" == *" review "* ]]; then per=$((per + $(review_dispatches "$preset"))); fi
  if [[ "$steps" == *" judge "* ]]; then per=$((per + 1)); fi
  items="$(grep -c . "$PLAN_JSONL")"
  measured=$((items * per + $(jq -s '[.[] | select(.verify)] | length' "$PLAN_JSONL")))
  printf '%s dispatches=%s verify=%s full=%s\n' "$preset" "$measured" \
    "$(grep -c . "$VERIFY_LOG" || true)" "$(full_runner_calls)" >&3

  [ "$per" -eq "$per_item" ]
  [ "$measured" -eq $((3 * per_item + verifies)) ]
  [ "$(grep -c . "$VERIFY_LOG" || true)" -eq "$verifies" ]
  [ "$(full_runner_calls)" -eq 0 ]
  [ "$(runner_calls)" -eq 3 ]

  # Cheap hands, expensive eyes (references/pipeline.default.yaml cost_tiers.optimal):
  # implementer + verifier mid (sonnet), reviewer + judge premium (opus).
  jq -se 'all(.model == "sonnet" and .model_source == "profile" and .cost == "optimal"
    and .host == "claude-code"
    and .step_models == {"verifier": "sonnet", "reviewer": "opus", "judge": "opus"})' \
    "$PLAN_JSONL" >/dev/null

  # The same numbers are what commands/work.md § Cost ladder promises.
  row="$(awk -F'|' -v p="\`$preset\`" 'index($2, p) == 2 {print $3}' "$REPO_ROOT/commands/work.md")"
  assert_substring "$row" " $per_item "
  if [ "$verifies" -eq 1 ]; then
    assert_substring "$row" "+1 verifier per plan"
  else
    refute_substring "$row" "verifier"
  fi
}

@test "preset-matrix: simple + optimal -> 3 dispatches, 0 verifier, 0 full suite" {
  assert_preset simple off 1 0
}

@test "preset-matrix: medium + optimal -> 4 dispatches, 1 verifier, 0 full suite" {
  assert_preset medium plan 1 1
}

@test "preset-matrix: complex + optimal -> 7 dispatches, 1 verifier, 0 full suite" {
  assert_preset complex plan 2 1
}

@test "preset-matrix: governed + optimal -> 25 dispatches, 1 verifier, 0 full suite" {
  assert_preset governed plan 8 1
}
