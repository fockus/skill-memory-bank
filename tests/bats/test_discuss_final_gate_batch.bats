#!/usr/bin/env bats
# final_gate_batch: — svp-interview-upgrade Task 2 prompt contract.
# Grilling rule 12 (final "anything to add?" gate) + Question rounds section (frontier
# rounds by default, tool limit, degradation, partial answers, parallel fact-finding,
# citation, honest sequential degradation, --deep one-question mode) + the
# one-round default and the single confirmation.
# Every clause carries BOTH assert_clause and assert_clause_load_bearing.
#
# Name convention: every @test starts with `final_gate_batch: ` (Eval red-anchor
# `not ok [0-9]+ final_gate_batch: `).

load 'lib/discuss_contract'

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  DISCUSS="$REPO_ROOT/commands/discuss.md"
  MB_DISCUSS_CLAUSES=()
  # rule 12
  MB_DISCUSS_CLAUSES+=("rule12-gate-after-close|mb_rule|12|Once the interview plan has no open topics, ask the user a final .anything to add.* question before generation|anything to add|s/Once the interview plan has no open topics, //|REQ-003")
  MB_DISCUSS_CLAUSES+=("rule12-reopen-on-addition|mb_rule|12|non-empty answer reopens.*ledger|non-empty answer reopens|s/ on the decision ledger//|REQ-004")
  MB_DISCUSS_CLAUSES+=("rule12-explicit-no|mb_rule|12|only an explicit .no. lets generation proceed|generation proceed|s/only an explicit .no./the absence of an answer/|REQ-003")
  # batch mode
  MB_DISCUSS_CLAUSES+=("deep-replaces-rounds-only|mb_section|Question rounds|.--deep. replaces the rounds with one question per turn and changes only that cadence|--deep|s/and changes only that cadence/and also skips grilling rule 8/|REQ-015")
  MB_DISCUSS_CLAUSES+=("batch-frontier-round|mb_section|Question rounds|whole current frontier.*recommendation on each|frontier|s/, with a recommendation on each question//|REQ-015")
  MB_DISCUSS_CLAUSES+=("batch-tool-limit|mb_section|Question rounds|up to 4 questions per call.*several calls|AskUserQuestion|s/ and issue several calls in one round when the frontier exceeds four//|REQ-015")
  MB_DISCUSS_CLAUSES+=("batch-degradation|mb_section|Question rounds|degrades to a numbered plain-text list.*never skipped|interactive question tool|s/degrades to a numbered plain-text list — it is never skipped/is skipped/|REQ-016")
  # REQ-022 is about the OPEN CHECKBOX, so the clause-ERE pins the literal
  # `- [ ]`. Without it the clause matched a prompt that said unanswered
  # questions "stay `- [x]`" — certifying the exact inversion of the
  # requirement. Two records: one mutates the frontier-return half, one flips
  # the checkbox, so both halves are proven load-bearing.
  MB_DISCUSS_CLAUSES+=("partial-answer-keeps-open|mb_section|Question rounds|unanswered question stays .- \\[ \\]. in the interview plan and returns in the next frontier|partially answered|s/ and returns in the next frontier//|REQ-022")
  MB_DISCUSS_CLAUSES+=("partial-answer-open-checkbox|mb_section|Question rounds|unanswered question stays .- \\[ \\]. in the interview plan and returns in the next frontier|partially answered|s/- \\[ \\]/- [x]/|REQ-022")
  # fact-finding
  MB_DISCUSS_CLAUSES+=("factfind-parallel|mb_section|Question rounds|parallel subagents, one per frontier question|fact-find|s/parallel subagents, one per frontier question/the main agent/|REQ-055")
  MB_DISCUSS_CLAUSES+=("factfind-cites|mb_section|Question rounds|must cite the found fact|recommendation|s/must cite the found fact/may guess/|REQ-015")
  MB_DISCUSS_CLAUSES+=("factfind-degrade-sequential|mb_section|Question rounds|sequentially in the main agent — never skipped|platform_limited|s/run the same fact-finding sequentially in the main agent — never skipped/skip the fact-finding/|REQ-056")
  MB_DISCUSS_CLAUSES+=("factfind-degrade-announced|mb_section|Question rounds|report the degradation to the user|platform_limited|s/ — and report the degradation to the user in one line//|REQ-056")
  MB_DISCUSS_CLAUSES+=("factfind-deep-no-parallel|mb_section|Question rounds|[Ww]ith .--deep. the interview asks one question per turn, with no parallel subagent dispatch|subagent dispatch|s/with no parallel subagent dispatch/with mandatory parallel subagent dispatch/|REQ-055")
  # batch default + single confirmation (performance-simplification Stage 6)
  MB_DISCUSS_CLAUSES+=("rounds-are-default|mb_section|Question rounds|[Ff]rontier rounds are the default cadence of grilling rule 6|--batch|s/Frontier rounds are the default cadence/Frontier rounds are an opt-in cadence/|REQ-015")
  MB_DISCUSS_CLAUSES+=("default-one-round|mb_section|Interview — one round by default|A single message: the Research digest.*every open question whose answer changes the result or the risk|Research digest|s/A single message: the Research digest/One message per question after the Research digest/|REQ-015")
  MB_DISCUSS_CLAUSES+=("no-per-phase-confirm|mb_section|Interview — one round by default|there is no confirmation after each phase|sections the task needs|s/there is no confirmation after each phase/confirm after each phase/|REQ-003")
  MB_DISCUSS_CLAUSES+=("deep-mode-flagged|mb_section|Interview — one round by default|.--deep. keeps the one-question deep interview for an unclear or contested task|Deep mode|s/keeps the one-question deep interview/drops the one-question deep interview/|REQ-015")
  MB_DISCUSS_CLAUSES+=("rule8-single-confirmation|mb_rule|8|the only confirmation the default interview asks for|explicit confirmation|s/ — the only confirmation the default interview asks for//|REQ-003")
  MB_DISCUSS_CLAUSES+=("rule12-same-message|mb_rule|12|in the same message as the rule-8 summary rather than as a separate turn|anything to add|s/in the same message as the rule-8 summary rather than as a separate turn/as a separate turn/|REQ-003")
}

_clause_pair() {
  run assert_clause "$DISCUSS" "$1"
  [ "$status" -eq 0 ]
  run assert_clause_load_bearing "$DISCUSS" "$1"
  [ "$status" -eq 0 ]
}

@test "final_gate_batch: rule 12 asks the final gate before generation" { _clause_pair rule12-gate-after-close; }
@test "final_gate_batch: rule 12 reopens the iteration and updates the ledger on an addition" { _clause_pair rule12-reopen-on-addition; }
@test "final_gate_batch: rule 12 lets generation proceed only on an explicit no" { _clause_pair rule12-explicit-no; }
@test "final_gate_batch: --deep replaces only the round cadence of grilling rule 6" { _clause_pair deep-replaces-rounds-only; }
@test "final_gate_batch: frontier rounds are the default cadence" { _clause_pair rounds-are-default; }
@test "final_gate_batch: the default interview is one message with the digest and every decisive question" { _clause_pair default-one-round; }
@test "final_gate_batch: the default interview asks no confirmation after each phase" { _clause_pair no-per-phase-confirm; }
@test "final_gate_batch: the one-question deep interview stays behind --deep" { _clause_pair deep-mode-flagged; }
@test "final_gate_batch: rule 8 is the only confirmation of the default interview" { _clause_pair rule8-single-confirmation; }
@test "final_gate_batch: rule 12 rides on the rule-8 message, not a separate turn" { _clause_pair rule12-same-message; }
@test "final_gate_batch: batch asks the whole frontier with a recommendation on each" { _clause_pair batch-frontier-round; }
@test "final_gate_batch: batch respects the 4-question tool limit with multiple calls" { _clause_pair batch-tool-limit; }
@test "final_gate_batch: batch degrades to numbered plain text, never skipped" { _clause_pair batch-degradation; }
@test "final_gate_batch: partial answers keep unanswered questions in the next frontier" { _clause_pair partial-answer-keeps-open; }
@test "final_gate_batch: partial answers keep the unanswered checkbox OPEN" { _clause_pair partial-answer-open-checkbox; }

@test "final_gate_batch: flipping the REQ-022 checkbox to - [x] is caught" {
  # Direct anti-regression for the review finding: mutate the command file the
  # way a broken implementation would (unanswered questions recorded as CLOSED)
  # and require the clause assertion to FAIL. Before the fix both assert_clause
  # and assert_clause_load_bearing returned 0 on this mutant.
  local broken="$BATS_TEST_TMPDIR/discuss-broken.md"
  sed 's/unanswered question stays `- \[ \]`/unanswered question stays `- [x]`/' "$DISCUSS" > "$broken"
  # The mutation must actually have applied, else the test proves nothing.
  grep -q 'unanswered question stays `- \[x\]`' "$broken"
  run assert_clause "$broken" partial-answer-keeps-open
  [ "$status" -ne 0 ]
  run assert_clause "$broken" partial-answer-open-checkbox
  [ "$status" -ne 0 ]
}
@test "final_gate_batch: fact-finding runs in parallel subagents per frontier question" { _clause_pair factfind-parallel; }
@test "final_gate_batch: each recommendation cites the found fact" { _clause_pair factfind-cites; }
@test "final_gate_batch: fact-finding degrades to sequential main-agent work, not skip" { _clause_pair factfind-degrade-sequential; }
@test "final_gate_batch: the sequential degradation is announced to the user" { _clause_pair factfind-degrade-announced; }
@test "final_gate_batch: --deep asks one question per turn without parallel dispatch" { _clause_pair factfind-deep-no-parallel; }

@test "final_gate_batch: mandatory subagent dispatch requires Task in allowed-tools (REQ-055)" {
  # The batch fact-finding clauses mandate Task-based subagent dispatch; on a
  # host that enforces allowed-tools this is impossible unless Task is granted.
  # Bind the mandatory clause to the allowlist capability so a green clause
  # text can never mask a missing permission.
  _clause_pair factfind-parallel
  _clause_pair factfind-deep-no-parallel
  run assert_tool_allowed "$DISCUSS" Task
  [ "$status" -eq 0 ]
}

@test "final_gate_batch: harness rejects a vacuous rule-12 clause" {
  # Bare clause: clause-ERE == topic-anchor == `generation` on the single-line
  # rule 12; a real mutation leaves the word, so the assertion is vacuous.
  MB_DISCUSS_CLAUSES+=("bare-generation|mb_rule|12|generation|generation|s/before generation/after generation/|REQ-003")
  run assert_clause_load_bearing "$DISCUSS" bare-generation
  [ "$status" -ne 0 ]
  echo "$output" | grep -Eq 'reason=(vacuous|mutation_removed_topic)'
}
